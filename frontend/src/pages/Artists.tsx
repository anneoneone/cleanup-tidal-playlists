import { useSearchParams } from "react-router";
import {
  isRunning,
  useAlbums,
  useCopyAlbums,
  useCurrentJob,
  useRefreshAlbums,
} from "../api/queries";
import type {
  AlbumOut,
  AlbumsJobResult,
  AlbumsOut,
  CopyJobResult,
  JobOut,
} from "../api/types";
import { Badge } from "../components/Badge";
import { Button } from "../components/Button";
import { cx } from "../components/cx";
import { EmptyState, ErrorNotice, Loading, Notice } from "../components/Feedback";
import { TextInput } from "../components/form";
import { PageHeader } from "../components/PageHeader";
import { StartJobError } from "../jobs/JobConflict";
import { JobPanel } from "../jobs/JobPanel";
import { formatCount, plural } from "../lib/format";

export default function Artists() {
  const albums = useAlbums();
  const currentJob = useCurrentJob();
  const refresh = useRefreshAlbums();
  const copy = useCopyAlbums();
  const [params, setParams] = useSearchParams();
  const query = params.get("q") ?? "";
  const jobId = params.get("job");

  const update = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const all = albums.data?.albums ?? [];
  const missing = all.reduce((sum, album) => sum + missingOnPlayer(album), 0);
  const problem = albums.data?.player_problem;
  const running = isRunning(currentJob.data);
  const showJob = { onSuccess: (job: JobOut) => update("job", job.id) };

  return (
    <>
      <PageHeader
        title="Artists"
        description="The albums you saved on Tidal, by artist. They stay out of Rekordbox."
        actions={
          <>
            <Button
              disabled={running}
              busy={refresh.isPending}
              onClick={() => refresh.mutate(undefined, showJob)}
            >
              Refresh from Tidal
            </Button>
            <Button
              variant="primary"
              disabled={Boolean(problem) || missing === 0 || running}
              busy={copy.isPending}
              onClick={() => copy.mutate(undefined, showJob)}
            >
              Copy to Player
            </Button>
          </>
        }
      />
      <div className="space-y-4">
        {refresh.error && (
          <StartJobError error={refresh.error} title="Could not refresh the albums" />
        )}
        {copy.error && (
          <StartJobError error={copy.error} title="Could not copy the albums" />
        )}
        {jobId && (
          <JobPanel key={jobId} jobId={jobId}>
            {(job) =>
              job.status === "succeeded" &&
              job.result && <Notice tone="success">{jobSummary(job)}</Notice>
            }
          </JobPanel>
        )}
        {albums.isPending && <Loading />}
        {albums.isError && (
          <ErrorNotice
            error={albums.error}
            title="Could not load the albums"
            onRetry={() => void albums.refetch()}
          />
        )}
        {albums.data && all.length === 0 && (
          <EmptyState title="No albums yet">
            Load the albums you saved on Tidal with "Refresh from Tidal". A sync also
            downloads them.
          </EmptyState>
        )}
        {albums.data && all.length > 0 && (
          <>
            <div>
              <label htmlFor="album-search" className="sr-only">
                Search albums
              </label>
              <TextInput
                id="album-search"
                type="search"
                placeholder="Search artist or album"
                value={query}
                onChange={(event) => update("q", event.target.value)}
              />
            </div>
            <p className="text-xs text-muted">
              {problem ?? `${plural(missing, "file")} not on the Player yet.`}
            </p>
            <AlbumTable data={albums.data} query={query} />
          </>
        )}
      </div>
    </>
  );
}

function jobSummary(job: JobOut): string {
  if (job.kind === "albums") {
    const { albums, albums_created } = job.result as unknown as AlbumsJobResult;
    return `${plural(albums, "album")} saved on Tidal, ${formatCount(albums_created)} new. A sync downloads missing files.`;
  }
  const { copied } = job.result as unknown as CopyJobResult;
  return `Copied ${plural(copied, "file")} to the Player.`;
}

function missingOnPlayer(album: AlbumOut): number {
  return album.saved ? Math.max(0, album.tracks_with_file - album.tracks_on_player) : 0;
}

function AlbumTable({ data, query }: { data: AlbumsOut; query: string }) {
  const needle = query.trim().toLowerCase();
  const byArtist = new Map<string, AlbumOut[]>();
  for (const album of data.albums) {
    if (!`${album.artist} ${album.title}`.toLowerCase().includes(needle)) continue;
    byArtist.set(album.artist, [...(byArtist.get(album.artist) ?? []), album]);
  }
  if (byArtist.size === 0) return <EmptyState title="No album matches the search" />;
  return (
    <div className="overflow-x-auto rounded-lg border border-line bg-surface">
      <table className="w-full min-w-[36rem] text-sm">
        <thead className="border-b border-line text-left text-xs text-muted">
          <tr>
            <th scope="col" className="px-3 py-2 font-medium">
              Album
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              Year
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              On disk
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              On the Player
            </th>
          </tr>
        </thead>
        {[...byArtist].map(([artist, albums]) => (
          <tbody key={artist} className="border-b border-line last:border-b-0">
            <tr className="bg-surface-2">
              <th
                scope="rowgroup"
                colSpan={4}
                className="px-3 py-2 text-left font-semibold"
              >
                {artist}
              </th>
            </tr>
            {albums.map((album) => (
              <AlbumRow
                key={album.id}
                album={album}
                playerConnected={!data.player_problem}
              />
            ))}
          </tbody>
        ))}
      </table>
    </div>
  );
}

function AlbumRow({
  album,
  playerConnected,
}: {
  album: AlbumOut;
  playerConnected: boolean;
}) {
  const total = formatCount(album.tracks_total);
  const incomplete = album.tracks_with_file < album.tracks_total;
  return (
    <tr>
      <td className="min-w-56 px-3 py-2.5" title={album.folder}>
        <div className="flex flex-wrap items-center gap-2">
          <span className="break-words">{album.title}</span>
          {!album.saved && <Badge tone="amber">no longer saved on Tidal</Badge>}
          {album.tracks_unavailable > 0 && (
            <Badge>{formatCount(album.tracks_unavailable)} not available on Tidal</Badge>
          )}
        </div>
      </td>
      <td className="tabular px-3 py-2.5 text-right text-muted">{album.year ?? "–"}</td>
      <td
        className={cx(
          "tabular px-3 py-2.5 text-right",
          incomplete && "font-medium text-amber-700 dark:text-amber-300",
        )}
      >
        {formatCount(album.tracks_with_file)} / {total}
      </td>
      <td
        className={cx(
          "tabular px-3 py-2.5 text-right",
          playerConnected &&
            missingOnPlayer(album) > 0 &&
            "font-medium text-amber-700 dark:text-amber-300",
        )}
      >
        {playerConnected ? `${formatCount(album.tracks_on_player)} / ${total}` : "–"}
      </td>
    </tr>
  );
}
