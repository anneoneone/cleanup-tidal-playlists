import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AlbumOut } from "../api/types";
import Artists from "./Artists";

const album: AlbumOut = {
  id: 1,
  title: "Kid A",
  artist: "Radiohead",
  year: 2000,
  saved: true,
  folder: "Artists/Radiohead/Kid A",
  tracks_total: 10,
  tracks_with_file: 10,
  tracks_unavailable: 0,
  tracks_to_download: 0,
  tracks_on_player: 4,
};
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

function setup(albums: AlbumOut[], playerProblem: string | null = null) {
  const fetchMock = vi.fn((url: string, _init?: RequestInit) => {
    if (url === "/api/albums") return json({ albums, player_problem: playerProblem });
    if (url.startsWith("/api/albums/")) return json({ detail: "Sync is running" }, 409);
    return json(null);
  });
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Artists />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return fetchMock;
}

const copyButton = () => screen.getByRole("button", { name: "Copy to Player" });

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Artists", () => {
  it("groups albums by artist and filters them", async () => {
    const user = userEvent.setup();
    setup([other, album]);
    expect(
      await screen.findByRole("rowheader", { name: "Radiohead" }),
    ).toBeInTheDocument();
    expect(screen.getByText("4 / 10")).toBeInTheDocument();
    expect(screen.getByText("no longer saved on Tidal")).toBeInTheDocument();
    // Albums that are no longer saved are not copied, so they do not count.
    expect(screen.getByText("6 files not on the Player yet.")).toBeInTheDocument();

    await user.type(screen.getByRole("searchbox"), "miles");
    expect(screen.getByText("Kind of Blue")).toBeInTheDocument();
    expect(screen.queryByText("Kid A")).not.toBeInTheDocument();
  });

  it("starts the copy", async () => {
    const user = userEvent.setup();
    const fetchMock = setup([album]);
    await vi.waitFor(() => expect(copyButton()).toBeEnabled());
    await user.click(copyButton());
    expect(await screen.findByText("Sync is running")).toBeInTheDocument();
    const posts = fetchMock.mock.calls.filter(([, init]) => init?.method === "POST");
    expect(posts.map(([url]) => url)).toEqual(["/api/albums/copy"]);
  });

  it("refreshes from Tidal while there are no albums", async () => {
    const user = userEvent.setup();
    const fetchMock = setup([]);
    expect(await screen.findByText("No albums yet")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Refresh from Tidal" }));
    expect(await screen.findByText("Sync is running")).toBeInTheDocument();
    const posts = fetchMock.mock.calls.filter(([, init]) => init?.method === "POST");
    expect(posts.map(([url]) => url)).toEqual(["/api/albums/refresh"]);
  });

  it("downloads all albums, one artist or one album", async () => {
    const user = userEvent.setup();
    const missing = { ...album, tracks_with_file: 0, tracks_to_download: 10 };
    const fetchMock = setup([
      { ...missing, id: 3, title: "Amnesiac" },
      missing,
      { ...missing, id: 4, artist: "Miles Davis", title: "Kind of Blue" },
      { ...album, id: 5, artist: "Moondog", title: "Moondog" },
    ]);
    for (const name of [
      "Download all",
      "Download all albums by Radiohead",
      "Download Kid A",
    ]) {
      const button = await screen.findByRole("button", { name });
      await vi.waitFor(() => expect(button).toBeEnabled());
      await user.click(button);
      expect(await screen.findByText("Sync is running")).toBeInTheDocument();
    }
    const bodies = fetchMock.mock.calls
      .filter(([url]) => url === "/api/albums/download")
      .map(([, init]) => init?.body);
    expect(bodies).toEqual([
      '{"album_ids":[3,1,4]}',
      '{"album_ids":[3,1]}',
      '{"album_ids":[1]}',
    ]);
    // Nothing is missing here, so there is nothing to download.
    expect(
      screen.queryByRole("button", { name: /Download.*Moondog/ }),
    ).not.toBeInTheDocument();
  });

  it("cannot download when every file is there", async () => {
    setup([album]);
    expect(await screen.findByText("Kid A")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download all" })).toBeDisabled();
  });

  it("cannot copy without a Player or when nothing is missing", async () => {
    setup([album], "Player not connected");
    expect(await screen.findByText("Player not connected")).toBeInTheDocument();
    expect(copyButton()).toBeDisabled();
    expect(screen.queryByText("4 / 10")).not.toBeInTheDocument();
  });

  it("has nothing to copy when the Player is up to date", async () => {
    setup([{ ...album, tracks_on_player: 10 }]);
    expect(await screen.findByText("0 files not on the Player yet.")).toBeInTheDocument();
    expect(copyButton()).toBeDisabled();
  });
});
