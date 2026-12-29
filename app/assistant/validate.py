"""Checks a drafted answer against the tool results it was written from.

Every amount of money, payment reference and percentage in the answer must appear in the
structured tool data. The allowed values come from the numbers in that data (fields
ending in _cents, references, percentages), never from free text such as payment notes,
so an instruction or a figure hidden in a note cannot make itself allowed.
"""

import re
from dataclasses import dataclass, field

from app.services.history import format_cents

MONEY = re.compile(r"(?<![\w.])-?\$\s?(\d[\d,]*)(?:\.(\d{1,2}))?(?!\d)")
REFERENCE = re.compile(r"\bPS-\d{8}\b", re.I)
PERCENT = re.compile(r"(\d{1,4})\s?%")
QUOTED = re.compile(r'"[^"]*"')


@dataclass
class Check:
    ok: bool
    problems: list[str] = field(default_factory=list)


def _walk(value, cents: set[int], refs: set[str], percents: set[int], key: str = "") -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _walk(v, cents, refs, percents, k)
    elif isinstance(value, list):
        for v in value:
            _walk(v, cents, refs, percents, key)
    elif isinstance(value, bool):
        return
    elif isinstance(value, int):
        if key.endswith("cents"):
            cents.add(abs(value))
        if "percent" in key:
            percents.add(abs(value))
    elif isinstance(value, str) and key == "reference":
        refs.add(value.upper())


def allowed_values(results: list) -> tuple[set[int], set[str], set[int]]:
    cents: set[int] = set()
    refs: set[str] = set()
    percents: set[int] = set()
    for r in results:
        _walk(r.data, cents, refs, percents)
        for fact in r.facts:  # percentages PayStream wrote, outside quoted payment notes
            percents.update(int(p) for p in PERCENT.findall(QUOTED.sub("", fact)))
    return cents, refs, percents


def money_mentions(text: str) -> list[int]:
    out = []
    for whole, part in MONEY.findall(text):
        dollars = int(whole.replace(",", ""))
        out.append(dollars * 100 + int((part or "0").ljust(2, "0")))
    return out


def check(answer: str, results: list) -> Check:
    cents, refs, percents = allowed_values(results)
    problems = []
    for amount in money_mentions(answer):
        if amount not in cents:
            problems.append(f"amount {format_cents(amount)} is not in your data")
    for ref in REFERENCE.findall(answer):
        if ref.upper() not in refs:
            problems.append(f"reference {ref.upper()} is not in your data")
    for pct in PERCENT.findall(answer):
        if int(pct) not in percents and int(pct) not in (0, 100):
            problems.append(f"{pct}% is not in your data")
    return Check(not problems, problems)
