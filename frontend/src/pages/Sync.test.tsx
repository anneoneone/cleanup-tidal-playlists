import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Sync from "./Sync";

afterEach(() => vi.unstubAllGlobals());

it("shows a finished sync without a Plan when Rekordbox is turned off", async () => {
  const job = {
    id: "j1",
    kind: "sync",
    label: "Sync",
    status: "succeeded",
    started_at: 1,
    finished_at: 2,
    result: { run_id: 7 },
  };
  const fetchMock = vi.fn((url: string) =>
    Promise.resolve(new Response(JSON.stringify(url === "/api/jobs/j1" ? job : null))),
  );
  vi.stubGlobal("fetch", fetchMock);
  // The event stream says that the job is done.
  vi.stubGlobal(
    "EventSource",
    class {
      addEventListener(kind: string, listener: (event: { data: string }) => void) {
        const event = { seq: 1, kind, message: "", step: null, time: 1 };
        if (kind === "finished")
          queueMicrotask(() => act(() => listener({ data: JSON.stringify(event) })));
      }
      close() {}
    },
  );
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={["/sync?job=j1"]}>
        <Sync />
      </MemoryRouter>
    </QueryClientProvider>,
  );

  expect(await screen.findByText("Sync finished")).toBeInTheDocument();
  expect(
    screen.getByRole("link", { name: "See the details in History" }),
  ).toHaveAttribute("href", "/history/7");
  expect(screen.queryByText("Plan review")).not.toBeInTheDocument();
  expect(fetchMock.mock.calls.some(([url]) => url.startsWith("/api/plans"))).toBe(false);
});
