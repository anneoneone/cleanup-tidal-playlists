import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AlbumOut, JobEvent, JobOut } from "../api/types";
import Artists from "./Artists";

const album: AlbumOut = {
  id: 1,
  title: "Kid A",
  artist: "Radiohead",
  year: 2000,
  cover_url: "https://example.test/kid-a.jpg",
  saved: true,
  folder: "Artists/Radiohead/Kid A",
  tracks_total: 10,
  tracks_with_file: 10,
  tracks_unavailable: 0,
  tracks_to_download: 0,
  tracks_on_player: 4,
};
const missing = { ...album, tracks_with_file: 0, tracks_to_download: 10 };
const other: AlbumOut = {
  ...album,
  id: 2,
  title: "Kind of Blue",
  artist: "Miles Davis",
  saved: false,
  tracks_on_player: 0,
};

function json(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status }));
}

class FakeEventSource {
  static last: FakeEventSource;
  private listeners = new Map<string, (event: { data: string }) => void>();
  constructor() {
    FakeEventSource.last = this;
  }
  addEventListener(kind: string, listener: (event: { data: string }) => void) {
    this.listeners.set(kind, listener);
  }
  close() {
    this.listeners.clear();
  }
  emit(event: Partial<JobEvent> & Pick<JobEvent, "seq" | "kind">) {
    const data = JSON.stringify({ message: "", step: null, time: 1, ...event });
    act(() => this.listeners.get(event.kind)?.({ data }));
  }
}

const server = {
  player: { player_folder: "/Volumes/PLAYER", player_problem: null as string | null },
  owned: { owned_files: 0, owned_files_on_player: 0 },
  job: null as Partial<JobOut> | null,
};

function setup(albums: AlbumOut[], path = "/artists") {
  const fetchMock = vi.fn((url: string, _init?: RequestInit) => {
    if (url === "/api/albums") return json({ albums, ...server.owned, ...server.player });
    if (url.endsWith("/cancel")) return json({ cancelled: true });
    if (url.startsWith("/api/albums/")) return json({ detail: "Sync is running" }, 409);
    if (url.startsWith("/api/jobs/")) return json(server.job);
    return json(null);
  });
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("EventSource", FakeEventSource);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Artists />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const posts = () =>
    fetchMock.mock.calls
      .filter(([, init]) => init?.method === "POST")
      .map(([url, init]) => [url, init?.body]);
  return { ...view, posts };
}

const button = (name: string | RegExp) => screen.findByRole("button", { name });
const stage = async (name: string) =>
  within(await screen.findByRole("region", { name })).getAllByRole("paragraph");

async function click(name: string) {
  const target = await button(name);
  await vi.waitFor(() => expect(target).toBeEnabled());
  await userEvent.click(target);
}

afterEach(() => {
  vi.unstubAllGlobals();
  server.player = { player_folder: "/Volumes/PLAYER", player_problem: null };
  server.owned = { owned_files: 0, owned_files_on_player: 0 };
  server.job = null;
});

describe("Artists", () => {
  it("shows how far the albums got", async () => {
    setup([other, album, { ...missing, id: 3, title: "Amnesiac" }]);
    const texts = async (name: string) =>
      (await stage(name)).map((line) => line.textContent);
    // Albums that are no longer saved do not count for Tidal and the Player.
    expect(await texts("Saved on Tidal")).toEqual(["2 albums", "20 tracks by 1 artist"]);
    expect((await texts("On disk"))[0]).toBe("20 of 30 tracks");
    expect(await texts("On the Player")).toEqual(["4 of 10 files", "Player connected"]);
    expect(screen.getByText("No longer saved on Tidal")).toBeInTheDocument();
  });

  it("filters by state and text", async () => {
    const user = userEvent.setup();
    setup([other, album, { ...missing, id: 3, title: "Amnesiac" }]);
    const titles = () =>
      screen.queryAllByRole("heading", { level: 3 }).map((title) => title.textContent);
    await screen.findByText("Kid A");
    await user.click(await button("To download 1"));
    expect(titles()).toEqual(["Amnesiac"]);
    await user.click(await button("To copy 1"));
    expect(titles()).toEqual(["Kid A"]);
    await user.type(screen.getByRole("searchbox"), "miles");
    expect(titles()).toEqual([]);
    await user.click(await button("Show all albums"));
    expect(titles()).toEqual(["Kind of Blue", "Kid A", "Amnesiac"]);
  });

  it("starts a refresh, a copy and downloads", async () => {
    const { posts } = setup([
      { ...missing, id: 3, title: "Amnesiac" },
      missing,
      { ...missing, id: 4, artist: "Miles Davis", title: "Kind of Blue" },
      { ...album, id: 5, artist: "Moondog", title: "Moondog" },
    ]);
    await click("Download 30 tracks");
    expect(await screen.findByText("Sync is running")).toBeInTheDocument();
    await click("Download 2 albums by Radiohead");
    await click("Download Kid A");
    await click("Copy 6 files");
    await click("Refresh from Tidal");
    expect(posts()).toEqual([
      ["/api/albums/download", '{"album_ids":[3,1,4]}'],
      ["/api/albums/download", '{"album_ids":[3,1]}'],
      ["/api/albums/download", '{"album_ids":[1]}'],
      ["/api/albums/copy", undefined],
      ["/api/albums/refresh", undefined],
    ]);
    // One album has one button; nothing is missing of Moondog.
    expect(screen.queryByRole("button", { name: /by Miles/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Moondog/ })).not.toBeInTheDocument();
  });

  it("offers only a refresh while there are no albums", async () => {
    setup([]);
    expect(await screen.findByText("No albums yet")).toBeInTheDocument();
    expect(await button("Refresh from Tidal")).toBeEnabled();
    expect(await button("Nothing to download")).toBeDisabled();
  });

  it("says why it cannot copy", async () => {
    server.player.player_problem = "Player not connected";
    const { unmount } = setup([album]);
    expect(await screen.findByText("Not connected")).toBeInTheDocument();
    expect(await button("Copy to Player")).toBeDisabled();
    expect(screen.queryByRole("button", { name: /To copy/ })).not.toBeInTheDocument();
    unmount();

    server.player.player_problem = null;
    setup([{ ...album, tracks_on_player: 10 }]);
    expect(await button("All copied")).toBeDisabled();
    expect(await button("All downloaded")).toBeDisabled();
  });

  it("counts owned files for the Player", async () => {
    server.owned = { owned_files: 5, owned_files_on_player: 2 };
    setup([{ ...album, tracks_on_player: 10 }]);
    expect(await button("Copy 3 files")).toBeEnabled();
    const lines = (await stage("On the Player")).map((line) => line.textContent);
    expect(lines).toEqual(["12 of 15 files", "Player connected, 5 owned"]);
  });

  it("shows a cover, or a placeholder when it does not load", async () => {
    const { container } = setup([album]);
    await screen.findByText("Kid A");
    const image = container.querySelector("img");
    expect(image).toHaveAttribute("src", album.cover_url);
    if (image) fireEvent.error(image);
    expect(container.querySelector("img")).toBeNull();
  });

  it("follows a running download and stops it", async () => {
    server.job = {
      id: "j1",
      kind: "download",
      label: "Download albums",
      status: "running",
    };
    // Opened from the menu: the page finds the running job by itself.
    setup([
      { ...missing, tracks_with_file: 3, tracks_to_download: 7 },
      { ...missing, id: 3, title: "Amnesiac" },
      { ...missing, id: 4, title: "Hail to the Thief" },
    ]);
    const cancel = await button("Cancel");
    const source = FakeEventSource.last;
    source.emit({ seq: 1, kind: "step", step: "Download", album_ids: [1, 3] });
    source.emit({
      seq: 2,
      kind: "progress",
      step: "Download",
      current: 4,
      total: 17,
      message: "Radiohead - Idioteque",
      album_id: 1,
    });
    expect(screen.getByText("Now: Radiohead - Idioteque")).toBeInTheDocument();
    expect(screen.getByText("Downloading 3 of 10")).toBeInTheDocument();
    expect(screen.getByText("Waiting")).toBeInTheDocument();
    expect(await button("Download Hail to the Thief")).toBeDisabled();

    await userEvent.click(cancel);
    expect(await screen.findByText("Stopping after this file")).toBeInTheDocument();
    expect(await button("Stopping…")).toBeDisabled();
    source.emit({ seq: 3, kind: "cancelled" });
    expect(await screen.findByText("Stopped")).toBeInTheDocument();
  });

  it("reports failed tracks and a failed job", async () => {
    server.job = {
      id: "j1",
      kind: "download",
      label: "Download albums",
      status: "succeeded",
      result: { skipped: null, downloaded: 8, failed: 1, unavailable: 1 },
    };
    const { unmount } = setup([album], "/artists?job=j1");
    await button("Show log");
    FakeEventSource.last.emit({ seq: 1, kind: "finished" });
    expect(await screen.findByText("Downloaded 8 files")).toBeInTheDocument();
    expect(
      screen.getByText(/1 track could not be downloaded, see the log/),
    ).toBeInTheDocument();
    unmount();

    server.job = { ...server.job, status: "failed", result: null };
    setup([album], "/artists?job=j1");
    await button("Show log");
    FakeEventSource.last.emit({ seq: 1, kind: "failed", message: "No login" });
    expect(await screen.findByText("Download albums failed")).toBeInTheDocument();
    expect(screen.getByText("No login")).toBeInTheDocument();
    expect(screen.getByRole("log")).toBeInTheDocument(); // opens by itself
  });
});
