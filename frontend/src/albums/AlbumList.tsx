import { type ComponentType, type SVGProps, useState } from "react";
import type { AlbumOut } from "../api/types";
import { Button } from "../components/Button";
import { cx } from "../components/cx";
import {
  AlertIcon,
  CheckIcon,
  CircleIcon,
  ClockIcon,
  DiscIcon,
  DownloadIcon,
  PlayerIcon,
} from "../components/icons";
import { formatCount, plural } from "../lib/format";
import {
  type AlbumState,
  type AlbumWork,
  albumStatus,
  canDownload,
  isWaiting,
  unavailableTracks,
} from "./albumState";

const amber = "text-amber-700 dark:text-amber-300";
const looks: Record<
  AlbumState,
  { icon: ComponentType<SVGProps<SVGSVGElement>>; className: string }
> = {
  missing: { icon: CircleIcon, className: "text-muted" },
  partial: { icon: CircleIcon, className: amber },
  unavailable: { icon: AlertIcon, className: amber },
  waiting: { icon: ClockIcon, className: "text-muted" },
  active: { icon: DownloadIcon, className: "text-accent" },
  disk: { icon: CheckIcon, className: "text-fg" },
  player: { icon: PlayerIcon, className: "text-emerald-700 dark:text-emerald-300" },
};

export interface AlbumListProps {
  albums: AlbumOut[];
  playerConnected: boolean;
  work: AlbumWork | null;
  /** True while any job runs: no second one can start. */
  locked: boolean;
  onDownload: (albums: AlbumOut[]) => void;
}

/** Albums in the given order, grouped by artist. */
export function AlbumList({ albums, ...props }: AlbumListProps) {
  const byArtist = new Map<string, AlbumOut[]>();
  for (const album of albums) {
    byArtist.set(album.artist, [...(byArtist.get(album.artist) ?? []), album]);
  }
  return (
    <div className="divide-y divide-line border-y border-line">
      {[...byArtist].map(([artist, own]) => (
        <ArtistGroup key={artist} artist={artist} albums={own} {...props} />
      ))}
    </div>
  );
}

function ArtistGroup({ artist, albums, ...props }: AlbumListProps & { artist: string }) {
  const missing = albums.filter(
    (album) => canDownload(album) && !isWaiting(album, props.work),
  );
  return (
    <section
      aria-label={artist}
      className="grid gap-x-2 py-2 @lg:grid-cols-[8.75rem_minmax(0,1fr)] @3xl:grid-cols-[12.5rem_minmax(0,1fr)] @3xl:gap-x-4"
    >
      <div className="pt-2 @lg:py-3">
        <h2 className="text-[15px] leading-5 font-semibold break-words">{artist}</h2>
        {/* With one album, its own button is enough. */}
        {missing.length > 1 && (
          <Button
            variant="quiet"
            size="sm"
            className="mt-1 -ml-3"
            disabled={props.locked}
            aria-label={`Download ${missing.length} albums by ${artist}`}
            onClick={() => props.onDownload(missing)}
          >
            Download {missing.length} albums
          </Button>
        )}
      </div>
      <ul>
        {albums.map((album) => (
          <AlbumRow key={album.id} album={album} {...props} />
        ))}
      </ul>
    </section>
  );
}

function AlbumRow({
  album,
  playerConnected,
  work,
  locked,
  onDownload,
}: Omit<AlbumListProps, "albums"> & { album: AlbumOut }) {
  const { state, text, share } = albumStatus(album, playerConnected, work);
  const { icon: Icon, className } = looks[state];
  const unavailable = unavailableTracks(album);
  const note = !album.saved
    ? "No longer saved on Tidal"
    : unavailable > 0 && state !== "unavailable"
      ? `${formatCount(unavailable)} not available on Tidal`
      : null;
  return (
    <li
      title={album.folder}
      className="grid min-h-16 content-center gap-x-2.5 rounded-lg py-1.5 [grid-template-areas:'cover_title_title_action'_'cover_meta_state_action'] grid-cols-[2.75rem_auto_minmax(0,1fr)_auto] hover:bg-surface @3xl:grid-cols-[3rem_minmax(0,1fr)_13.75rem_6.5rem] @3xl:gap-x-3.5 @3xl:px-2 @3xl:[grid-template-areas:'cover_title_state_action'_'cover_meta_state_action']"
    >
      <Cover key={album.cover_url} url={album.cover_url} />
      <h3 className="self-end text-[15px] leading-5 font-medium break-words [grid-area:title]">
        {album.title}
      </h3>
      <p className="text-[13px] whitespace-nowrap text-muted [grid-area:meta]">
        {album.year && `${album.year}, `}
        {plural(album.tracks_total, "track")}
      </p>
      <div className="text-[13px] [grid-area:state] @3xl:self-center">
        <p className={cx("flex items-center gap-1.5", className)}>
          <Icon className="size-3.5 shrink-0" />
          <span className="tabular">{text}</span>
        </p>
        {share !== undefined && (
          <div
            className="mt-1 h-[3px] overflow-hidden rounded-full bg-surface-2"
            aria-hidden="true"
          >
            <div
              className="h-full bg-accent transition-[width] duration-300"
              style={{ width: `${Math.round(share * 100)}%` }}
            />
          </div>
        )}
        {note && <p className={amber}>{note}</p>}
      </div>
      <div className="self-center justify-self-end [grid-area:action]">
        {canDownload(album) && state !== "active" && state !== "waiting" && (
          <Button
            variant="quiet"
            disabled={locked}
            aria-label={`Download ${album.title}`}
            onClick={() => onDownload([album])}
          >
            Download
          </Button>
        )}
      </div>
    </li>
  );
}

function Cover({ url }: { url?: string | null }) {
  const [failed, setFailed] = useState(false);
  return (
    <span className="grid aspect-square place-items-center self-center overflow-hidden rounded bg-surface-2 text-muted [grid-area:cover]">
      {url && !failed ? (
        <img
          src={url}
          alt=""
          loading="lazy"
          referrerPolicy="no-referrer"
          className="size-full object-cover"
          onError={() => setFailed(true)}
        />
      ) : (
        <DiscIcon className="size-5" />
      )}
    </span>
  );
}
