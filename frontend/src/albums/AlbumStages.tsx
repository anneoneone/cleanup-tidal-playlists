import { type ReactNode, useId } from "react";
import { ProgressBar } from "../components/ProgressBar";

// Wide: the button sits next to the number. Narrow: it goes to the bottom.
const stageGrid =
  "grid content-start gap-x-3 gap-y-2.5 px-3.5 py-4 grid-cols-1 grid-rows-[auto_auto_auto_1fr_auto] [grid-template-areas:'label'_'value'_'bar'_'detail'_'action'] @3xl:grid-cols-[minmax(0,1fr)_auto] @3xl:grid-rows-none @3xl:px-5 @3xl:[grid-template-areas:'label_label'_'value_action'_'bar_bar'_'detail_detail']";

/** The way of an album: saved on Tidal, on disk, on the Player. */
export function AlbumStages({
  children,
  footer,
}: {
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <div className="overflow-hidden rounded-lg border border-line bg-surface">
      <div className="grid divide-y divide-line @lg:grid-cols-3 @lg:divide-x @lg:divide-y-0 @3xl:grid-cols-[0.8fr_1.3fr_1.15fr]">
        {children}
      </div>
      {footer}
    </div>
  );
}

export function Stage({
  label,
  value,
  progress,
  detail,
  detailTitle,
  logToggle,
  action,
}: {
  label: string;
  value: string;
  progress?: { current: number; total: number };
  detail: ReactNode;
  /** Full text of a detail that may be cut off. */
  detailTitle?: string;
  logToggle?: ReactNode;
  action: ReactNode;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className={stageGrid}>
      <div className="flex h-5 items-center justify-between gap-2 [grid-area:label]">
        <h2 id={id} className="truncate text-[13px] font-medium text-muted">
          {label}
        </h2>
        {logToggle}
      </div>
      <p className="tabular self-center text-xl font-semibold tracking-tight [grid-area:value]">
        {value}
      </p>
      <div className="h-1.5 [grid-area:bar]">
        {progress && (
          <ProgressBar
            label={`${label}: progress`}
            current={progress.current}
            total={Math.max(1, progress.total)}
          />
        )}
      </div>
      <p
        title={detailTitle}
        // A fixed number of lines: the list below must not move while a job runs.
        className="line-clamp-2 min-h-10 min-w-0 text-[13px] leading-5 break-words text-muted [grid-area:detail] @3xl:line-clamp-1 @3xl:min-h-5 @3xl:break-all"
      >
        {detail}
      </p>
      <div className="grid [grid-area:action]">{action}</div>
    </section>
  );
}
