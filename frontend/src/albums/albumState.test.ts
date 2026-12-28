import { describe, expect, it } from "vitest";
import type { AlbumOut } from "../api/types";
import { type AlbumWork, albumStatus, unavailableTracks } from "./albumState";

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
  tracks_on_player: 0,
};
const absent = { ...album, tracks_with_file: 0, tracks_to_download: 10 };
const partial = { ...album, tracks_with_file: 3, tracks_to_download: 7 };

function text(value: AlbumOut, connected = true, work: AlbumWork | null = null) {
  return albumStatus(value, connected, work).text;
}

describe("albumStatus", () => {
  it("names the place an album has reached", () => {
    expect(text(absent)).toBe("Not downloaded");
    expect(text(partial)).toBe("3 of 10 on disk");
    expect(text(album, false)).toBe("On disk");
    expect(text(album)).toBe("On disk, not on the Player");
    expect(text({ ...album, tracks_on_player: 10 })).toBe("On the Player");
    // An album that is no longer saved is not copied.
    expect(text({ ...album, saved: false })).toBe("On disk");
  });

  it("tells an album that Tidal does not offer from a missing download", () => {
    const gone = { ...absent, tracks_to_download: 0 };
    expect(text(gone)).toBe("Not available on Tidal");
    expect(unavailableTracks(gone)).toBe(10);
    expect(text({ ...gone, saved: false })).toBe("Not downloaded");
    expect(unavailableTracks({ ...gone, saved: false })).toBe(0);
  });

  it("follows a download", () => {
    const work: AlbumWork = {
      kind: "download",
      albumId: 1,
      albumIds: [1, 2, 3, 5],
      doneIds: [5],
    };
    expect(albumStatus(partial, false, work)).toEqual({
      state: "active",
      text: "Downloading 3 of 10",
      share: 0.3,
    });
    expect(text({ ...absent, id: 2 }, false, work)).toBe("Waiting");
    expect(text({ ...album, id: 3 }, false, work)).toBe("On disk");
    expect(text({ ...absent, id: 4 }, false, work)).toBe("Not downloaded");
    // Some tracks failed, and the job is past this album.
    expect(text({ ...partial, id: 5 }, false, work)).toBe("3 of 10 on disk");
  });

  it("follows a copy", () => {
    const work: AlbumWork = {
      kind: "copy",
      albumId: 1,
      albumIds: null,
      doneIds: [],
    };
    expect(text({ ...album, tracks_on_player: 4 }, true, work)).toBe("Copying 4 of 10");
    expect(text({ ...album, id: 2 }, true, work)).toBe("Waiting");
    expect(text({ ...absent, id: 3 }, true, work)).toBe("Not downloaded");
  });
});
