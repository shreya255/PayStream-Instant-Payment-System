import { describe, expect, it } from "vitest";
import { centsToInput, compactCents, formatCents, parseAmount } from "./money";

describe("parseAmount", () => {
  it.each([
    ["12", 1200],
    ["12.5", 1250],
    ["12.50", 1250],
    ["$1,200.05", 120005],
    [".5", 50],
    ["0.01", 1],
    [" 7 ", 700],
    ["0.10", 10],
    ["12.", 1200], // mid-typing
    ["19.99", 1999], // the classic float trap: 19.99 * 100 = 1998.9999...
  ])("reads %s as %i cents", (text, cents) => {
    expect(parseAmount(text)).toBe(cents);
  });

  it.each(["", "0", "0.00", "-5", "1.234", "abc", "1e3", "1,2,3.4.5", "9999999999"])(
    "rejects %s",
    (text) => {
      expect(parseAmount(text)).toBeNull();
    },
  );
});

describe("formatCents", () => {
  it("formats whole cents without floating point", () => {
    expect(formatCents(0)).toBe("$0.00");
    expect(formatCents(5)).toBe("$0.05");
    expect(formatCents(123456789)).toBe("$1,234,567.89");
    expect(formatCents(-1250)).toBe("−$12.50");
    expect(formatCents(1250, { sign: true })).toBe("+$12.50");
  });

  it("round-trips through the editable form", () => {
    expect(parseAmount(centsToInput(1999))).toBe(1999);
    expect(centsToInput(5)).toBe("0.05");
  });

  it("shortens axis labels", () => {
    expect(compactCents(99_900)).toBe("$999");
    expect(compactCents(1_520_000)).toBe("$15.2K");
  });
});
