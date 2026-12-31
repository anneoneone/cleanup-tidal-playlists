import { type ReactNode, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { AlbumList, type AlbumListProps } from "../albums/AlbumList";
import { AlbumStages, Stage } from "../albums/AlbumStages";
import {
  type AlbumWork,
  availableTracks,
  canDownload,
  missingOnPlayer,
  unavailableTracks,
} from "../albums/albumState";
import {
  isRunning,
  useAlbums,
  useCancelJob,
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
import { Button } from "../components/Button";
import { cx } from "../components/cx";
import { EmptyState, ErrorNotice, Loading, Notice } from "../components/Feedback";
import { TextInput } from "../components/form";
import { PageHeader } from "../components/PageHeader";
import { StartJobError } from "../jobs/JobConflict";
import { JobLog } from "../jobs/JobPanel";
import { isTerminal } from "../jobs/jobState";
import { useJobStream } from "../jobs/useJobStream";
import { formatCount, plural } from "../lib/format";

type StageName = "tidal" | "disk" | "player";
type JobStream = ReturnType<typeof useJobStream>;

/** The stage that shows a job of this kind; other jobs are not shown here. */
const STAGE_OF_JOB: Partial<Record<string, StageName>> = {
  albums: "tidal",
  download: "disk",
  player: "player",
};

const sum = (albums: AlbumOut[], count: (album: AlbumOut) => number) =>
  albums.reduce((total, album) => total + count(album), 0);

export default function Artists() {
  const current = useCurrentJob().data;
  const [params, setParams] = useSearchParams();
  const jobId = params.get("job");
  const running = isRunning(current) && STAGE_OF_JOB[current.kind] ? current.id : null;

  // Also picks up a job that was started before this page was opened.
  useEffect(() => {
    if (!running || running === jobId) return;
    setParams(
      (now) => {
        const next = new URLSearchParams(now);
        next.set("job", running);
        return next;
      },
      { replace: true },
    );
  }, [running, jobId, setParams]);

  return jobId ? <FollowedJob key={jobId} jobId={jobId} /> : <ArtistsPage />;
}

function FollowedJob({ jobId }: { jobId: string }) {
  return <ArtistsPage stream={useJobStream(jobId)} />;
}

function ArtistsPage({ stream }: { stream?: JobStream }) {
  const currentJob = useCurrentJob().data;
  const albums = useAlbums(isRunning(currentJob));
  return (
    <div className="@container">
      <PageHeader
        title="Artists"
        description="The albums you saved on Tidal, by artist. They stay out of Rekordbox."
      />
      {albums.isPending && <Loading />}
      {albums.isError && (
        <ErrorNotice
          error={albums.error}
          title="Could not load the albums"
          onRetry={() => void albums.refetch()}
        />
      )}
      {albums.data && (
        <Content data={albums.data} stream={stream} currentJob={currentJob} />
      )}
    </div>
  );
}

function Content({
  data,
  stream,
  currentJob,
}: {
  data: AlbumsOut;
  stream: JobStream | undefined;
  currentJob: JobOut | null | undefined;
}) {
  const refresh = useRefreshAlbums();
  const download = useDownloadAlbums();
  const copy = useCopyAlbums();
  const cancel = useCancelJob();
  const [logChoice, setLogChoice] = useState<boolean | null>(null);

  const all = data.albums;
  const saved = all.filter((album) => album.saved);
  const connected = !data.player_problem;
  const onDisk = sum(all, (album) => album.tracks_with_file);
  const available = sum(all, availableTracks);
  const unavailable = sum(all, unavailableTracks);
  const toCopy =
    sum(all, missingOnPlayer) + data.owned_files - data.owned_files_on_player;
  const copyable = sum(saved, (album) => album.tracks_with_file) + data.owned_files;
  const left = available - onDisk;

  const job = stream?.job;
  const jobStage = job && STAGE_OF_JOB[job.kind];
  const following =
    stream !== undefined && !isTerminal(stream.state.status) && !stream.state.lost;
  const activeStage = following ? jobStage : undefined;
  const step = stream?.state.steps.at(-1);
  const work: AlbumWork | null =
    activeStage === "disk" || activeStage === "player"
      ? {
          kind: activeStage === "disk" ? "download" : "copy",
          albumId: step?.albumId ?? null,
          albumIds: step?.albumIds ?? null,
          doneIds: step?.doneAlbumIds ?? [],
        }
      : null;
  const locked =
    isRunning(currentJob) || refresh.isPending || download.isPending || copy.isPending;
  const logOpen = logChoice ?? stream?.state.status === "failed";
  // The log line also tells it after a reload of the page.
  const stopping =
    cancel.data?.cancelled === true ||
    Boolean(stream?.state.logs.some((line) => line.message === "Cancel requested"));

  const startDownload = (albums: AlbumOut[]) =>
    download.mutate(albums.filter(canDownload).map((album) => album.id));

  /** The parts of a stage that change while its job runs and after it. */
  const stage = (name: StageName, detail: string, action: ReactNode) => {
    let text = detail;
    if (activeStage === name) {
      if (stopping) text = `Stopping after this ${name === "tidal" ? "album" : "file"}`;
      else if (stream?.state.reconnecting) text = "Connection lost, reconnecting…";
      else text = step?.message ? `Now: ${step.message}` : "Starting…";
    } else if (jobStage === name && stream) {
      text = outcome(stream) ?? detail;
    }
    return {
      detail: text,
      detailTitle: text,
      logToggle: jobStage === name && (
        <button
          type="button"
          aria-expanded={logOpen}
          onClick={() => setLogChoice(!logOpen)}
          className="-my-1 rounded py-1 text-[13px] whitespace-nowrap text-accent hover:underline"
        >
          {logOpen ? "Hide log" : "Show log"}
        </button>
      ),
      action:
        activeStage === name && job ? (
          <Button
            busy={cancel.isPending}
            disabled={stopping}
            onClick={() => cancel.mutate(job.id)}
          >
            {stopping ? "Stopping…" : "Cancel"}
          </Button>
        ) : (
          action
        ),
    };
  };

  const artists = new Set(saved.map((album) => album.artist)).size;
  const tidal = stage(
    "tidal",
    `${plural(
      sum(saved, (album) => album.tracks_total),
      "track",
    )} by ${plural(artists, "artist")}`,
    <Button
      variant={all.length === 0 ? "primary" : "secondary"}
      disabled={locked}
      busy={refresh.isPending}
      aria-label="Refresh from Tidal"
      onClick={() => refresh.mutate()}
    >
      Refresh
    </Button>,
  );
  const disk = stage(
    "disk",
    isRunning(currentJob) && currentJob.id !== job?.id
      ? `${currentJob.label} is running`
      : unavailable > 0
        ? `${formatCount(unavailable)} more ${unavailable === 1 ? "is" : "are"} not available on Tidal`
        : "Files are in the Tidal albums folder",
    <Button
      variant={left > 0 ? "primary" : "secondary"}
      disabled={locked || left === 0}
      busy={download.isPending}
      onClick={() => startDownload(all)}
    >
      {left > 0
        ? `Download ${plural(left, "track")}`
        : onDisk > 0
          ? "All downloaded"
          : "Nothing to download"}
    </Button>,
  );
  const player = stage(
    "player",
    connected
      ? (toCopy > 0 ? "Player connected" : "Nothing left to copy") +
          (data.owned_files > 0 ? `, ${formatCount(data.owned_files)} owned` : "")
      : `Plug it in. No Rockbox at ${data.player_folder}`,
    <Button
      variant={connected && toCopy > 0 && left === 0 ? "primary" : "secondary"}
      disabled={locked || !connected || toCopy === 0}
      busy={copy.isPending}
      onClick={() => copy.mutate()}
    >
      {!connected
        ? "Copy to Player"
        : toCopy > 0
          ? `Copy ${plural(toCopy, "file")}`
          : "All copied"}
    </Button>,
  );

  return (
    <div className="space-y-5">
      {refresh.error && (
        <StartJobError error={refresh.error} title="Could not refresh the albums" />
      )}
      {download.error && (
        <StartJobError error={download.error} title="Could not download the albums" />
      )}
      {copy.error && (
        <StartJobError error={copy.error} title="Could not copy the albums" />
      )}
      <AlbumStages
        footer={
          stream &&
          logOpen && <JobLog logs={stream.state.logs} className="border-t border-line" />
        }
      >
        <Stage
          label={activeStage === "tidal" ? "Reading Tidal" : "Saved on Tidal"}
          value={plural(saved.length, "album")}
          progress={
            activeStage === "tidal" && step?.current != null && step.total != null
              ? { current: step.current, total: step.total }
              : undefined
          }
          {...tidal}
        />
        <Stage
          label={activeStage === "disk" ? "Downloading" : "On disk"}
          value={`${formatCount(onDisk)} of ${plural(available, "track")}`}
          progress={{ current: onDisk, total: available }}
          {...disk}
        />
        <Stage
          label={activeStage === "player" ? "Copying" : "On the Player"}
          value={
            connected
              ? `${formatCount(copyable - toCopy)} of ${plural(copyable, "file")}`
              : data.player_folder
                ? "Not connected"
                : "Not set up"
          }
          progress={{ current: connected ? copyable - toCopy : 0, total: copyable }}
          {...player}
          {...(!data.player_folder && {
            detail: (
              <Link to="/settings" className="text-accent hover:underline">
                Choose its folder in the Settings
              </Link>
            ),
          })}
        />
      </AlbumStages>
      {stream && <JobProblems stream={stream} />}
      {all.length === 0 ? (
        <EmptyState title="No albums yet">
          Load the albums you saved on Tidal with "Refresh", then download them. A sync
          does both.
        </EmptyState>
      ) : (
        <FilteredAlbums
          albums={all}
          playerConnected={connected}
          work={work}
          locked={locked}
          onDownload={startDownload}
        />
      )}
    </div>
  );
}

function FilteredAlbums({ albums, ...props }: AlbumListProps) {
  const [params, setParams] = useSearchParams();
  const query = params.get("q") ?? "";
  const show = params.get("show");
  const update = (values: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(values)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next, { replace: true });
  };

  const filters: { key: string; label: string; test: (album: AlbumOut) => boolean }[] = [
    { key: "all", label: "All", test: () => true },
    { key: "download", label: "To download", test: canDownload },
    ...(props.playerConnected
      ? [
          {
            key: "copy",
            label: "To copy",
            test: (album: AlbumOut) => missingOnPlayer(album) > 0,
          },
        ]
      : []),
    {
      key: "unavailable",
      label: "Not available",
      test: (album) => unavailableTracks(album) > 0,
    },
  ];
  const active = filters.find((filter) => filter.key === show);
  const needle = query.trim().toLowerCase();
  const shown = albums.filter(
    (album) =>
      (active?.test(album) ?? true) &&
      `${album.artist} ${album.title}`.toLowerCase().includes(needle),
  );
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <div className="max-w-90 flex-[1_1_16rem]">
          <label htmlFor="album-search" className="sr-only">
            Search artist or album
          </label>
          <TextInput
            id="album-search"
            type="search"
            placeholder="Search artist or album"
            value={query}
            onChange={(event) => update({ q: event.target.value })}
          />
        </div>
        <div role="group" aria-label="Show" className="flex flex-wrap gap-1">
          {filters.map(({ key, label, test }) => {
            const pressed = key === (active?.key ?? "all");
            return (
              <button
                key={key}
                type="button"
                aria-pressed={pressed}
                onClick={() => update({ show: key === "all" ? "" : key })}
                className={cx(
                  "h-9 rounded-md px-3 text-sm whitespace-nowrap",
                  pressed
                    ? "bg-surface-2 font-medium text-fg"
                    : "text-muted hover:bg-surface-2 hover:text-fg",
                )}
              >
                {label}{" "}
                <span className="tabular ml-1">
                  {formatCount(albums.filter(test).length)}
                </span>
              </button>
            );
          })}
        </div>
      </div>
      {shown.length > 0 ? (
        <AlbumList albums={shown} {...props} />
      ) : (
        <EmptyState title="No album matches">
          <Button size="sm" className="mt-2" onClick={() => update({ q: "", show: "" })}>
            Show all albums
          </Button>
        </EmptyState>
      )}
    </>
  );
}

/** One line about a job that has ended. */
function outcome({ state, finalJob }: JobStream): string | null {
  if (state.status === "cancelled") return "Stopped";
  if (state.status === "failed") return "Failed, see below";
  if (finalJob?.status !== "succeeded" || !finalJob.result) return null;
  switch (finalJob.kind) {
    case "albums": {
      const { albums_created } = finalJob.result as unknown as AlbumsJobResult;
      return `Refreshed, ${plural(albums_created, "new album")}`;
    }
    case "download": {
      const { downloaded } = finalJob.result as unknown as DownloadJobResult;
      return `Downloaded ${plural(downloaded, "file")}`;
    }
    case "player": {
      const { copied } = finalJob.result as unknown as CopyJobResult;
      return `Copied ${plural(copied, "file")}`;
    }
    default:
      return null;
  }
}

/** What went wrong in a job that has ended. */
function JobProblems({ stream: { state, finalJob } }: { stream: JobStream }) {
  if (state.lost) {
    return (
      <Notice tone="warning" title="Lost track of the job">
        {state.lost}
      </Notice>
    );
  }
  if (state.status === "failed") {
    return (
      <Notice tone="danger" title={`${finalJob?.label ?? "The job"} failed`}>
        {state.message || finalJob?.error || "Unknown error"}
      </Notice>
    );
  }
  if (finalJob?.kind !== "download" || !finalJob.result) return null;
  const result = finalJob.result as unknown as DownloadJobResult;
  if (result.skipped) return <Notice tone="warning">{result.skipped}</Notice>;
  if (result.failed + result.unavailable === 0) return null;
  return (
    <Notice tone="warning">
      {result.failed > 0 &&
        `${plural(result.failed, "track")} could not be downloaded, see the log. `}
      {result.unavailable > 0 &&
        `${plural(result.unavailable, "track")} not available on Tidal.`}
    </Notice>
  );
}
