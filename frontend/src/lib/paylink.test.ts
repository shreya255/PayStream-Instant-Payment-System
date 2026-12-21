import { describe, expect, it } from "vitest";
import { buildPayUrl, parseScanned, readPayParams, sendSearch } from "./paylink";

const ORIGIN = "http://localhost:8000";

describe("payment links", () => {
  it("round-trips a request through a QR code", () => {
    const url = buildPayUrl(ORIGIN, { to: "alice", amountCents: 1250, note: "Dinner" });
    expect(url).toBe("http://localhost:8000/pay?to=alice&amount=1250&note=Dinner");
    expect(parseScanned(url, ORIGIN)).toEqual({ ok: true, request: { to: "alice", amountCents: 1250, note: "Dinner" } });
  });

  it("accepts a bare handle", () => {
    expect(parseScanned("@Bob", ORIGIN)).toEqual({ ok: true, request: { to: "bob" } });
  });

  it("refuses codes for other websites", () => {
    const result = parseScanned("https://evil.example/pay?to=alice&amount=100", ORIGIN);
    expect(result.ok).toBe(false);
  });

  it("refuses PayStream URLs that aren't payment links", () => {
    expect(parseScanned(`${ORIGIN}/settings`, ORIGIN).ok).toBe(false);
    expect(parseScanned(`${ORIGIN}/pay?to=a b`, ORIGIN).ok).toBe(false);
    expect(parseScanned("WIFI:S:home;T:WPA;P:secret;;", ORIGIN).ok).toBe(false);
  });

  it("drops a bad amount instead of guessing", () => {
    expect(readPayParams(new URLSearchParams("to=alice&amount=12.50"))).toEqual({ to: "alice" });
    expect(readPayParams(new URLSearchParams("to=alice&amount=-5"))).toEqual({ to: "alice" });
    expect(readPayParams(new URLSearchParams("amount=5"))).toBeNull();
  });

  it("caps the note and builds the send page query", () => {
    const req = readPayParams(new URLSearchParams(`to=alice&note=${"x".repeat(300)}`));
    expect(req?.note).toHaveLength(140);
    expect(sendSearch({ to: "alice", amountCents: 500 })).toBe("?to=alice&amount=500");
  });
});
