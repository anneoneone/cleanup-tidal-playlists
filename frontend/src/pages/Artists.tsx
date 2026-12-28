import { useSearchParams } from "react-router";
import {
  isRunning,
  useAlbums,
  useCopyAlbums,
  useCurrentJob,
  useDownloadAlbums,
  useRefreshAlbums,
} from "../api/queries";
import type {
  AlbumOut,
  AlbumsJobResult,
  AlbumsOut,
  CopyJobResult,
  DownloadJobResult,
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
  const download = useDownloadAlbums();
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
  const showJob = {
    onSuccess: (job: JobOut) => {
      update("job", job.id);
      window.scrollTo(0, 0); // the job shows above the table
    },
  };
  const downloadsLocked = running || download.isPending;
  const startDownload = (chosen: AlbumOut[]) =>
    download.mutate(
      chosen.filter(canDownload).map((album) => album.id),
      showJob,
    );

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
              disabled={downloadsLocked || !all.some(canDownload)}
              onClick={() => startDownload(all)}
            >
              Download all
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
        {download.error && (
          <StartJobError error={download.error} title="Could not download the albums" />
        )}
        {copy.error && (
          <StartJobError error={copy.error} title="Could not copy the albums" />
        )}
        {jobId && (
          <JobPanel key={jobId} jobId={jobId}>
            {(job) => job.status === "succeeded" && job.result && <JobNotice job={job} />}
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
            Load the albums you saved on Tidal with "Refresh from Tidal", then download
            them. A sync does both.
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
            <AlbumTable
              data={albums.data}
              query={query}
              downloadsLocked={downloadsLocked}
              onDownload={startDownload}
            />
          </>
        )}
      </div>
    </>
  );
}

function JobNotice({ job }: { job: JobOut }) {
  if (job.kind === "albums") {
    const { albums, albums_created } = job.result as unknown as AlbumsJobResult;
    return (
      <Notice tone="success">
        {plural(albums, "album")} saved on Tidal, {formatCount(albums_created)} new.
      </Notice>
    );
  }
  if (job.kind === "download") {
    const result = job.result as unknown as DownloadJobResult;
    if (result.skipped) return <Notice tone="warning">{result.skipped}</Notice>;
    return (
      <Notice tone={result.failed > 0 ? "warning" : "success"}>
        Downloaded {plural(result.downloaded, "file")}.
        {result.failed > 0 && ` ${formatCount(result.failed)} failed, see the log.`}
        {result.unavailable > 0 &&
          ` ${formatCount(result.unavailable)} not available on Tidal.`}
      </Notice>
    );
  }
  const { copied } = job.result as unknown as CopyJobResult;
  return <Notice tone="success">Copied {plural(copied, "file")} to the Player.</Notice>;
}

function canDownload(album: AlbumOut): boolean {
  return album.tracks_to_download > 0;
}

function missingOnPlayer(album: AlbumOut): number {
  return album.saved ? Math.max(0, album.tracks_with_file - album.tracks_on_player) : 0;
}

function DownloadButton({
  name,
  albums,
  disabled,
  onDownload,
}: {
  name: string;
  albums: AlbumOut[];
  disabled: boolean;
  onDownload: (albums: AlbumOut[]) => void;
}) {
  if (!albums.some(canDownload)) return null;
  return (
    <Button
      size="sm"
      className="ml-auto"
      disabled={disabled}
      aria-label={`Download ${name}`}
      onClick={() => onDownload(albums)}
    >
      Download
    </Button>
  );
}

function AlbumTable({
  data,
  query,
  downloadsLocked,
  onDownload,
}: {
  data: AlbumsOut;
  query: string;
  downloadsLocked: boolean;
  onDownload: (albums: AlbumOut[]) => void;
}) {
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
              <th scope="rowgroup" className="px-3 py-2 text-left font-semibold">
                <div className="flex min-h-8 items-center gap-2">
                  <span className="break-words">{artist}</span>
                  <DownloadButton
                    name={`all albums by ${artist}`}
                    albums={albums}
                    disabled={downloadsLocked}
                    onDownload={onDownload}
                  />
                </div>
              </th>
              <td colSpan={3} />
            </tr>
            {albums.map((album) => (
              <AlbumRow
                key={album.id}
                album={album}
                playerConnected={!data.player_problem}
                downloadsLocked={downloadsLocked}
                onDownload={onDownload}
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
  downloadsLocked,
  onDownload,
}: {
  album: AlbumOut;
  playerConnected: boolean;
  downloadsLocked: boolean;
  onDownload: (albums: AlbumOut[]) => void;
}) {
  const total = formatCount(album.tracks_total);
  const incomplete = album.tracks_with_file < album.tracks_total;
  return (
    <tr>
      <td className="min-w-56 px-3 py-2.5" title={album.folder}>
        <div className="flex min-h-8 flex-wrap items-center gap-2">
          <span className="break-words">{album.title}</span>
          {!album.saved && <Badge tone="amber">no longer saved on Tidal</Badge>}
          {album.tracks_unavailable > 0 && (
            <Badge>{formatCount(album.tracks_unavailable)} not available on Tidal</Badge>
          )}
          <DownloadButton
            name={album.title}
            albums={[album]}
            disabled={downloadsLocked}
            onDownload={onDownload}
          />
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
