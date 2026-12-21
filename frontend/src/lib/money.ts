/** Money is integer cents end to end. No floating point touches an amount. */

const MAX_CENTS = 99_999_999_999; // just under the API's 10^12 limit

export function formatCents(cents: number, opts: { sign?: boolean } = {}): string {
  const negative = cents < 0;
  const abs = Math.abs(cents);
  const dollars = Math.floor(abs / 100).toLocaleString("en-US");
  const rest = String(abs % 100).padStart(2, "0");
  const sign = negative ? "−" : opts.sign ? "+" : "";
  return `${sign}$${dollars}.${rest}`;
}

/** Short form for chart axes: $1.2K, $15K, $2.4M. */
export function compactCents(cents: number): string {
  const dollars = Math.round(cents / 100);
  if (Math.abs(dollars) < 1000) return `$${dollars}`;
  return `$${new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(dollars)}`;
}

/**
 * Reads what a person typed ("12", "12.5", "$1,200.05") as cents.
 * Returns null for anything that isn't a positive amount with at most two decimals.
 */
export function parseAmount(input: string): number | null {
  const text = input.trim().replace(/^\$/, "").replace(/,/g, "");
  const match = /^(\d{1,9})(?:\.(\d{0,2}))?$/.exec(text) ?? /^()\.(\d{1,2})$/.exec(text);
  if (!match) return null;
  const whole = match[1] ? Number.parseInt(match[1], 10) : 0;
  const frac = Number.parseInt((match[2] ?? "").padEnd(2, "0") || "0", 10);
  const cents = whole * 100 + frac;
  return cents > 0 && cents <= MAX_CENTS ? cents : null;
}

/** Cents back to an editable string: 1250 -> "12.50". */
export function centsToInput(cents: number): string {
  return `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, "0")}`;
}
