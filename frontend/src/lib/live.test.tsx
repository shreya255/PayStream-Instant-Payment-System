import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const toast = vi.fn();
vi.mock("sonner", () => ({ toast: (...args: unknown[]) => toast(...args) }));
const api = vi.fn();
vi.mock("./api", () => ({ api: (...args: unknown[]) => api(...args) }));

const { useLiveNotifications } = await import("./live");
const { keys } = await import("./queries");

class FakeSocket {
  static OPEN = 1;
  static made: FakeSocket[] = [];
  readyState = 0;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string) {
    FakeSocket.made.push(this);
  }
  send(data: string) {
    this.sent.push(data);
  }
  close() {
    this.readyState = 3;
  }
}

function Live() {
  useLiveNotifications(true);
  return null;
}

async function mount(client: QueryClient) {
  const div = document.createElement("div");
  const root = createRoot(div);
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <Live />
      </QueryClientProvider>,
    );
  });
  return root;
}

const flush = () => act(async () => {});

describe("live notifications", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    FakeSocket.made = [];
    toast.mockReset();
    api.mockReset().mockResolvedValue({ ticket: "t-123" });
    vi.stubGlobal("WebSocket", FakeSocket);
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("connects with a single-use ticket, never the access token", async () => {
    const root = await mount(new QueryClient());
    await flush();
    expect(api).toHaveBeenCalledWith("/api/v1/notifications/ws-ticket", { method: "POST" });
    expect(FakeSocket.made).toHaveLength(1);
    expect(FakeSocket.made[0].url).toBe(`ws://${window.location.host}/api/v1/notifications/ws?ticket=t-123`);
    act(() => root.unmount());
  });

  it("sets the unread count, then toasts and refreshes on a notification", async () => {
    const client = new QueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    const root = await mount(client);
    await flush();
    const socket = FakeSocket.made[0];

    act(() => socket.onmessage!({ data: JSON.stringify({ type: "hello", unread: 3 }) }));
    expect(client.getQueryData(keys.unread)).toEqual({ unread: 3 });

    const notification = { id: 9, kind: "money_received", title: "You received $5.00", body: "From Alice", transaction_id: 4, created_at: "2026-12-29T10:00:00Z", read: false };
    act(() => socket.onmessage!({ data: JSON.stringify({ type: "notification", notification }) }));
    expect(toast).toHaveBeenCalledWith("You received $5.00", { description: "From Alice" });
    const refreshed = invalidate.mock.calls.map(([f]) => JSON.stringify(f?.queryKey));
    expect(refreshed).toContain(JSON.stringify(keys.wallet));
    expect(refreshed).toContain(JSON.stringify(keys.unread));
    act(() => root.unmount());
  });

  it("reconnects with a fresh ticket after the socket drops", async () => {
    const root = await mount(new QueryClient());
    await flush();
    act(() => FakeSocket.made[0].onclose!());
    expect(api).toHaveBeenCalledTimes(1);
    await act(async () => {
      vi.advanceTimersByTime(2_000);
    });
    await flush();
    expect(api).toHaveBeenCalledTimes(2);
    expect(FakeSocket.made).toHaveLength(2);
    act(() => root.unmount());
  });

  it("stops reconnecting once signed out", async () => {
    const root = await mount(new QueryClient());
    await flush();
    act(() => root.unmount());
    await act(async () => {
      vi.advanceTimersByTime(60_000);
    });
    expect(api).toHaveBeenCalledTimes(1);
  });
});
