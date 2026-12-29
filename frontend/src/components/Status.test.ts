import { describe, expect, it } from "vitest";
import type { Txn, TxnStatus } from "@/lib/types";
import { HELD_STATUSES, UNSUCCESSFUL_STATUSES, statusExplainer, statusLabel } from "./Status";

const ALL: TxnStatus[] = ["INITIATED", "VALIDATING", "PENDING", "PROCESSING", "UNKNOWN", "ON_HOLD", "COMPLETED", "FAILED", "REVERSED", "CANCELLED", "REFUND_PENDING", "REFUNDED"];

const txn = (status: TxnStatus, direction: "in" | "out" = "out"): Txn => ({
  id: 1,
  reference: "PS-00000001",
  kind: "TRANSFER",
  status,
  direction,
  amount_cents: 500,
  description: null,
  counterparty: { name: "Bob", handle: "bob" },
  sender: { name: "Alice", handle: "alice" },
  recipient: { name: "Bob", handle: "bob" },
  attempts: 1,
  created_at: "2026-12-29T10:00:00Z",
  updated_at: null,
  failure_reason: null,
  can_refund: false,
});

describe("payment statuses", () => {
  it("gives every status a label", () => {
    for (const s of ALL) expect(statusLabel(s)).toMatch(/\w/);
  });

  it("explains every status except a plain completed payment, both ways", () => {
    for (const s of ALL) {
      for (const d of ["in", "out"] as const) {
        const text = statusExplainer(txn(s, d));
        if (s === "COMPLETED") expect(text).toBeNull();
        else expect(text, `${s} ${d}`).toMatch(/\w/);
      }
    }
  });

  it("never calls an uncertain payment failed", () => {
    expect(HELD_STATUSES.has("UNKNOWN")).toBe(true);
    expect(UNSUCCESSFUL_STATUSES.has("UNKNOWN")).toBe(false);
    expect(statusExplainer(txn("UNKNOWN"))).toMatch(/held, not lost/);
  });

  it("tells the payer what a security hold needs from them, and never that it failed", () => {
    expect(HELD_STATUSES.has("ON_HOLD")).toBe(true);
    expect(UNSUCCESSFUL_STATUSES.has("ON_HOLD")).toBe(false);
    expect(statusExplainer({ ...txn("ON_HOLD"), risk_action: "verify" })).toMatch(/until you confirm/);
    expect(statusExplainer({ ...txn("ON_HOLD"), risk_action: "review" })).toMatch(/fraud team/);
    expect(statusExplainer({ ...txn("ON_HOLD"), risk_action: "hold" })).toMatch(/unless you cancel/);
  });

  it("keeps held and unsuccessful apart", () => {
    for (const s of HELD_STATUSES) expect(UNSUCCESSFUL_STATUSES.has(s)).toBe(false);
  });
});
