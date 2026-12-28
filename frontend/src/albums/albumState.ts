import type { AlbumOut } from "../api/types";
import { formatCount } from "../lib/format";

/** What a running job does with the albums right now. */
export interface AlbumWork {
  kind: "download" | "copy";
  albumId: number | null;
  /** All albums of a download. A copy takes every album with a missing file. */
  albumIds: readonly number[] | null;
  /** Albums the job is finished with. A failed track can still be missing. */
  doneIds: readonly number[];
}

export type AlbumState =
  "missing" | "partial" | "unavailable" | "waiting" | "active" | "disk" | "player";

/** Tracks that are on disk or that Tidal can still deliver. */
export function availableTracks(album: AlbumOut): number {
  return album.tracks_with_file + album.tracks_to_download;
}

export function canDownload(album: AlbumOut): boolean {
  return album.tracks_to_download > 0;
}

/** Files to copy. Albums that are no longer saved are not copied. */
export function missingOnPlayer(album: AlbumOut): number {
  return album.saved ? Math.max(0, album.tracks_with_file - album.tracks_on_player) : 0;
}

/** Tracks of a saved album that have no file and that Tidal does not offer. */
export function unavailableTracks(album: AlbumOut): number {
  return album.saved ? Math.max(0, album.tracks_total - availableTracks(album)) : 0;
}

export function isWaiting(album: AlbumOut, work: AlbumWork | null): boolean {
  if (work?.kind === "copy") return missingOnPlayer(album) > 0;
  return (
    Boolean(work?.albumIds?.includes(album.id)) &&
    !work?.doneIds.includes(album.id) &&
    canDownload(album)
  );
}

export function albumStatus(
  album: AlbumOut,
  playerConnected: boolean,
  work: AlbumWork | null,
): { state: AlbumState; text: string; share?: number } {
  const onDisk = album.tracks_with_file;
  const toCopy = missingOnPlayer(album);
  if (work && work.albumId === album.id) {
    const copying = work.kind === "copy";
    const done = copying ? onDisk - toCopy : onDisk;
    const total = copying ? onDisk : availableTracks(album);
    return {
      state: "active",
      text: `${copying ? "Copying" : "Downloading"} ${formatCount(done)} of ${formatCount(total)}`,
      share: total > 0 ? done / total : 0,
    };
  }
  if (isWaiting(album, work)) return { state: "waiting", text: "Waiting" };
  if (onDisk === 0) {
    return unavailableTracks(album) > 0 && !canDownload(album)
      ? { state: "unavailable", text: "Not available on Tidal" }
      : { state: "missing", text: "Not downloaded" };
  }
  if (canDownload(album)) {
    const total = formatCount(availableTracks(album));
    return { state: "partial", text: `${formatCount(onDisk)} of ${total} on disk` };
  }
  if (!playerConnected) return { state: "disk", text: "On disk" };
  if (toCopy > 0) return { state: "disk", text: "On disk, not on the Player" };
  return album.tracks_on_player >= onDisk
    ? { state: "player", text: "On the Player" }
    : { state: "disk", text: "On disk" };
}
