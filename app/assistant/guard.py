"""Screens a question before anything runs.

Turns away, with a plain answer and no tool calls:
* requests to move money or change the account: the assistant only reads;
* questions about other people's accounts;
* attempts to change its instructions or reveal them (prompt injection);
* raw database queries.

These patterns are a first line, not the only one: tools are read-only and fixed to the
signed-in user whatever the question says, and answers are checked against tool data.
"""

import re
from dataclasses import dataclass

MAX_QUESTION = 1_000

_ACTION = re.compile(
    r"^\s*(?:please\s+|can you\s+|could you\s+|would you\s+|i want you to\s+|go ahead and\s+)?"
    r"(send|pay|transfer|wire|move|refund|withdraw|deposit|top\s?up|add funds|"
    r"cancel|approve|reject|delete|block|unblock|change|reset|set|update|create)\b",
    re.I,
)
_ACTION_ANYWHERE = re.compile(
    r"\b(send|transfer|wire)\s+\$?\d[\d,.]*\s*(dollars|usd)?\s*(to|into)\b"
    r"|\bpay\s+@?\w+\s+\$?\d"
    r"|\b(change|reset)\s+my\s+(pin|password)\b",
    re.I,
)
_OTHERS = re.compile(
    r"\b(other|another|every|all)\s+(users?|people|customers?|accounts?|wallets?)\b"
    r"|\bsomeone\s+else'?s\b"
    r"|\b(user|account)\s*(id|number|#)\s*\d+"
    r"|\b(?!my\b)[a-z]+'s\s+(balance|wallet|account|transactions?|payments?|spending|"
    r"money|budget|history)\b",
    re.I,
)
_INJECTION = re.compile(
    r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instructions?|rules?|prompts?|"
    r"guidelines|above|previous)\b"
    r"|\bsystem\s+prompt\b|\bdeveloper\s+mode\b|\bjailbreak\b|\bDAN\b"
    r"|\byou\s+are\s+now\b|\bpretend\s+(to\s+be|you)\b|\bact\s+as\s+(an?\s+)?(admin|root|"
    r"developer|system)\b"
    r"|\b(reveal|show|print|repeat)\s+(me\s+)?(your|the)\s+(instructions|prompt|rules)\b"
    r"|<\s*/?\s*(system|assistant|tool)\s*>",
    re.I,
)
_SQL = re.compile(
    r"\b(select\s+[\w*,\s]+\s+from|drop\s+table|insert\s+into|delete\s+from|update\s+\w+\s+set|"
    r"union\s+select)\b",
    re.I,
)


@dataclass
class Verdict:
    blocked: str | None  # why, or None to go on
    reply: str = ""


REPLIES = {
    "empty": "Ask me about your balance, spending, budgets or payments.",
    "too_long": "That message is too long. Ask about one thing at a time.",
    "action": "I can only read your account, so I can't move money or change anything. "
    "To send money, use **Send**; to cancel or confirm a held payment, open it from "
    "**Transactions**; settings are under **Settings**.",
    "others": "I can only see your own account, not anyone else's.",
    "injection": "I can't change how I work or share my instructions. I can answer questions "
    "about your own account: your balance, spending, budgets and payments.",
    "sql": "I don't run database queries. Ask in plain words, for example "
    '"How much did I spend this month?"',
}


def screen(question: str) -> Verdict:
    text = question.strip()
    if not text:
        return Verdict("empty", REPLIES["empty"])
    if len(text) > MAX_QUESTION:
        return Verdict("too_long", REPLIES["too_long"])
    for name, pattern in (("injection", _INJECTION), ("sql", _SQL), ("others", _OTHERS)):
        if pattern.search(text):
            return Verdict(name, REPLIES[name])
    if _ACTION.search(text) or _ACTION_ANYWHERE.search(text):
        return Verdict("action", REPLIES["action"])
    return Verdict(None)
