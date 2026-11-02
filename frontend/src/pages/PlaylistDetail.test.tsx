import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { PlaylistDetailOut, TrackOut } from "../api/types";
import PlaylistDetail from "./PlaylistDetail";

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    headers: { "Content-Type": "application/json" },
  });
}

function track(id: number, title: string, fields: Partial<TrackOut> = {}): TrackOut {
  return {
    id,
    title,
    artist: "Artist",
    album: null,
    version: null,
    isrc: null,
    position: id,
    added_at: null,
    sources: ["tidal"],
    tidal_track: true,
    removed_from_tidal: null,
    download: "present",
    rekordbox: "present",
    sticks: [],
    file_path: null,
    download_status: "downloaded",
    download_error: null,
    tidal_unavailable: false,
    ...fields,
  };
}

const PLAYLIST: PlaylistDetailOut = {
  id: 1,
  name: "Carlparty 🎉",
  sources: ["tidal"],
  gone: false,
  folder: ["Events"],
  rekordbox_name: "Carlparty",
  in_rekordbox: true,
  tracks_total: 3,
  tracks_tidal: 3,
  tracks_bandcamp: 0,
  tracks_library: 0,
  tracks_with_file: 1,
  tracks_to_download: 1,
  tracks_missing: 1,
  tracks_in_rekordbox: 2,
  tracks_not_in_rekordbox: 1,
  tracks_unsynced: 0,
  tracks: [
    track(1, "Synced"),
    track(2, "Gone", { download: "missing" }),
    track(3, "New", { download: "absent", rekordbox: "absent" }),
  ],
};

function show(playlist: PlaylistDetailOut) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => Promise.resolve(json(url === "/api/sticks" ? [] : playlist))),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/playlists/1"]}>
        <Routes>
          <Route path="/playlists/:playlistId" element={<PlaylistDetail />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function titles(): string[] {
  const table = screen.getByRole("table");
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .map((row) => within(row).getAllByRole("cell")[0]?.textContent ?? "");
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("PlaylistDetail counts", () => {
  it("groups counts per column and shows a count's tracks when clicked", async () => {
    const user = userEvent.setup();
    show(PLAYLIST);

    const download = await screen.findByRole("region", { name: "Download" });
    const missing = within(download).getByRole("button", { name: /File missing/ });
    expect(missing).toHaveTextContent("1");
    expect(missing).toHaveAttribute("aria-pressed", "false");
    expect(titles()).toHaveLength(3);

    await user.click(missing);
    expect(missing).toHaveAttribute("aria-pressed", "true");
    expect(titles()).toEqual([expect.stringContaining("Gone")]);

    await user.click(missing);
    expect(titles()).toHaveLength(3);

    const rekordbox = screen.getByRole("region", { name: "Rekordbox" });
    await user.click(within(rekordbox).getByRole("button", { name: /Not in Rekordbox/ }));
    expect(titles()).toEqual([expect.stringContaining("New")]);
  });

  it("says when files can't be checked on disk", async () => {
    show({ ...PLAYLIST, files_problem: "Music folder /x has no Playlists folder." });
    expect(await screen.findByText("Files can't be checked")).toBeInTheDocument();
    expect(screen.getByText("Music folder /x has no Playlists folder.")).toBeVisible();
    expect(screen.getByText("File states show the last refresh.")).toBeVisible();
  });
});
