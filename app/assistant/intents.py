"""Understanding a question: rules first, the language model only when they can't tell.

classify() gives an intent, the agent that handles it, and the arguments it found (a
month, a category, a count, a payment reference). plan() turns that into tool calls.
"""

import re
from dataclasses import dataclass, field
from datetime import date

from app.services import insights

INTENTS = {
    # intent: (agent, what it answers)
    "balance": ("transactions", "how much money is in the wallet"),
    "history": ("transactions", "recent payments"),
    "status": ("transactions", "the status of one payment, by reference"),
    "failed": ("transactions", "failed or cancelled payments and why"),
    "largest": ("transactions", "the largest payments"),
    "spending": ("analytics", "how much was spent or received in a month"),
    "category": ("analytics", "spending in one category, or by category"),
    "compare": ("analytics", "spending in one month against another"),
    "summary": ("analytics", "a monthly financial summary"),
    "budget": ("budget", "budgets and whether spending is within them"),
    "fraud": ("fraud", "suspicious or flagged payments"),
}
HELP = "help"
UNKNOWN = "unknown"

_NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}
_MONTHS = {
    m: i
    for i, names in enumerate(
        [
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ],
        start=1,
    )
    for m in names
}
# Everyday words for the built-in categories.
CATEGORY_WORDS = {
    "food": "Food & drink",
    "eating out": "Food & drink",
    "restaurants": "Food & drink",
    "coffee": "Food & drink",
    "drinks": "Food & drink",
    "groceries": "Groceries",
    "grocery": "Groceries",
    "shopping": "Shopping",
    "travel": "Travel",
    "trips": "Travel",
    "transport": "Transport",
    "taxi": "Transport",
    "taxis": "Transport",
    "entertainment": "Entertainment",
    "bills": "Bills & utilities",
    "utilities": "Bills & utilities",
    "rent": "Rent & housing",
    "housing": "Rent & housing",
    "health": "Health",
    "gifts": "Gifts",
    "gaming": "Gaming",
    "games": "Gaming",
    "friends": "Friends & family",
    "family": "Friends & family",
}

_RULES: list[tuple[str, re.Pattern]] = [
    ("status", re.compile(r"\bPS-\d{8}\b|\bstatus of\b", re.I)),
    (
        "fraud",
        re.compile(
            r"\b(suspicious|fraud\w*|flagged|scam\w*|security check|on hold|held|risky|risk)\b",
            re.I,
        ),
    ),
    (
        "failed",
        re.compile(
            r"\b(fail\w*|declined|didn'?t go through|did not go through|rejected|cancell?ed|"
            r"reversed|bounced)\b",
            re.I,
        ),
    ),
    ("budget", re.compile(r"\b(budgets?|overspend\w*|exceed\w*|on track|over my limit)\b", re.I)),
    (
        "compare",
        re.compile(
            r"\b(compare\w*|comparison|versus|vs\.?|last two months|past two months|"
            r"month before|than last month|previous month)\b",
            re.I,
        ),
    ),
    ("summary", re.compile(r"\b(summary|summari[sz]e|overview|report|recap)\b", re.I)),
    ("largest", re.compile(r"\b(largest|biggest|highest|most expensive|top \w+)\b", re.I)),
    (
        "spending",
        re.compile(
            r"\b(spend|spent|spending|expenses?|outgoings|received|income|earned|got paid)\b",
            re.I,
        ),
    ),
    (
        "balance",
        re.compile(
            r"\b(balance|how much (money )?(do i have|have i got|is (there )?in)|in my wallet|"
            r"available)\b",
            re.I,
        ),
    ),
    (
        "history",
        re.compile(
            r"\b(transactions?|payments?|history|recent|activity|last \w+ (payments|transfers))\b",
            re.I,
        ),
    ),
]
_HELP = re.compile(r"^\s*(hi|hello|hey|help|thanks|thank you|what can you do|who are you)\b", re.I)


@dataclass
class Intent:
    name: str
    agent: str | None
    args: dict = field(default_factory=dict)
    source: str = "rules"  # rules, carried (from the last question) or model


def find_month(text: str, today: date) -> str | None:
    lower = text.lower()
    if re.search(r"\blast month\b|\bprevious month\b", lower):
        return insights.month_key(insights.shift_month(date(today.year, today.month, 1), -1))
    if re.search(r"\bthis month\b", lower):
        return None
    if m := re.search(r"\b(20\d\d)-(0[1-9]|1[0-2])\b", lower):
        return f"{m.group(1)}-{m.group(2)}"
    for word in re.findall(r"[a-z]+", lower):
        if word in _MONTHS and not (word == "may" and "may i" in lower):
            number = _MONTHS[word]
            year = today.year if number <= today.month else today.year - 1
            return f"{year:04d}-{number:02d}"
    return None


def find_count(text: str) -> int | None:
    lower = text.lower()
    if m := re.search(r"\b(?:top|largest|biggest|last|first)\s+(\d{1,2})\b", lower):
        return int(m.group(1))
    if m := re.search(
        r"\b(\d{1,2})\s+(?:largest|biggest|highest|most|payments|transactions)", lower
    ):
        return int(m.group(1))
    for word, number in _NUMBERS.items():
        if re.search(rf"\b{word}\b", lower):
            return number
    return None


def find_category(text: str, names: list[str]) -> str | None:
    lower = text.lower()
    for name in sorted(names, key=len, reverse=True):
        if re.search(rf"\b{re.escape(name.lower())}\b", lower):
            return name
    for word, name in CATEGORY_WORDS.items():
        if re.search(rf"\b{re.escape(word)}\b", lower):
            return name
    return None


def find_reference(text: str) -> str | None:
    m = re.search(r"\bPS-\d{8}\b", text, re.I)
    return m.group(0).upper() if m else None


def arguments(text: str, today: date, categories: list[str]) -> dict:
    found = {
        "month": find_month(text, today),
        "n": find_count(text),
        "category": find_category(text, categories),
        "reference": find_reference(text),
        "direction": "in"
        if re.search(r"\b(received|income|incoming|paid me|got paid)\b", text, re.I)
        else None,
    }
    return {k: v for k, v in found.items() if v is not None}


def classify(text: str, today: date, categories: list[str], last: Intent | None = None) -> Intent:
    args = arguments(text, today, categories)
    if _HELP.search(text) and len(text.split()) <= 6:
        return Intent(HELP, None, args)
    for name, pattern in _RULES:
        if pattern.search(text):
            if name == "spending" and "category" in args:
                name = "category"
            if name == "history" and "n" in args and re.search(r"largest|biggest", text, re.I):
                name = "largest"
            return Intent(name, INTENTS[name][0], args)
    if "category" in args:
        return Intent("category", "analytics", args)
    # A short follow-up ("and last month?") keeps the last question's intent.
    if last and last.name in INTENTS and args and len(text.split()) <= 8:
        return Intent(last.name, last.agent, {**last.args, **args}, source="carried")
    return Intent(UNKNOWN, None, args)


def plan(intent: Intent) -> list[tuple[str, dict]]:
    """The tool calls that answer an intent, without a language model."""
    a = intent.args
    month = a.get("month")
    match intent.name:
        case "balance":
            return [("get_wallet_balance", {})]
        case "history":
            return [
                (
                    "get_transaction_history",
                    {"limit": min(a.get("n", 10), 20), "direction": a.get("direction")},
                )
            ]
        case "status":
            if "reference" in a:
                return [("get_transaction_status", {"reference": a["reference"]})]
            return [("get_transaction_history", {"limit": 5})]
        case "failed":
            return [("get_failed_transactions", {"limit": min(a.get("n", 5), 20)})]
        case "largest":
            return [
                (
                    "get_largest_transactions",
                    {
                        "n": min(a.get("n", 5), 20),
                        "month": month,
                        "direction": a.get("direction", "out"),
                    },
                )
            ]
        case "spending":
            return [("get_monthly_expenses", {"month": month})]
        case "category":
            return [("get_category_spending", {"category": a.get("category"), "month": month})]
        case "compare":
            return [("compare_monthly_spending", {"month": month})]
        case "summary":
            return [("generate_spending_summary", {"month": month})]
        case "budget":
            return [("get_budget_status", {"month": month})]
        case "fraud":
            return [("get_fraud_alerts", {"days": 90})]
    return []
