import { afterEach, describe, expect, it, vi } from "vitest";
import { stream } from "./api";

/** A streamed reply that arrives in the given pieces, as a network might cut it. */
function reply(pieces: string[]): Response {
  const bytes = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const piece of pieces) controller.enqueue(bytes.encode(piece));
      controller.close();
    },
  });
  return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("streamed assistant replies", () => {
  it("reads events whole, however the network splits them", async () => {
    const fetch = vi.fn().mockResolvedValue(
      reply([
        'data: {"type":"token","te',
        'xt":"Hel"}\n',
        '\ndata: {"type":"token","text":"lo"}\n\ndata: {"type":"done","answer":"Hello"}',
        "\n\n",
      ]),
    );
    vi.stubGlobal("fetch", fetch);
    const seen: unknown[] = [];
    await stream("/api/v1/assistant/chat", { message: "hi" }, (e) => seen.push(e));
    expect(seen).toEqual([
      { type: "token", text: "Hel" },
      { type: "token", text: "lo" },
      { type: "done", answer: "Hello" },
    ]);
    const [path, init] = fetch.mock.calls[0];
    expect(path).toBe("/api/v1/assistant/chat");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ message: "hi" });
  });

  it("ignores lines that aren't data, like keep-alive comments", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(reply([': ping\n\ndata: {"type":"done"}\n\n'])));
    const seen: unknown[] = [];
    await stream("/x", {}, (e) => seen.push(e));
    expect(seen).toEqual([{ type: "done" }]);
  });

  it("reports a refused request instead of reading it", async () => {
    const refused = new Response(JSON.stringify({ detail: "Too many requests" }), { status: 429, headers: { "Content-Type": "application/json" } });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(refused));
    const onEvent = vi.fn();
    await expect(stream("/x", {}, onEvent)).rejects.toMatchObject({ status: 429 });
    expect(onEvent).not.toHaveBeenCalled();
  });
});

describe("device id", () => {
  it("sends the same random id with every request from this browser", async () => {
    const fetch = vi.fn().mockImplementation(() => Promise.resolve(reply([])));
    vi.stubGlobal("fetch", fetch);
    await stream("/a", {}, () => {});
    await stream("/b", {}, () => {});
    const first = fetch.mock.calls[0][1].headers["X-Device-Id"];
    expect(first).toMatch(/^[0-9a-f-]{36}$/);
    expect(fetch.mock.calls[1][1].headers["X-Device-Id"]).toBe(first);
  });
});
