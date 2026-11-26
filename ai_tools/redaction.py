"""Shrink and redact report results before they are sent to the external AI provider.

Customer names, IDs and amounts may be sent (decided by the business owner); phone numbers,
addresses, emails and identity numbers never are. Results are also cut to a small size so a
single answer cannot export a whole report.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

REDACTED = "[redacted]"
MAX_STRING = 200
MAX_DEPTH = 5
_SENSITIVE_PARTS = ("phone", "mobile", "address", "email", "contact_person", "whatsapp")
_SENSITIVE_EXACT = {"nid", "bin", "passport", "trade_license", "tin"}
# 10-15 digits, optionally separated by spaces or dashes, with an optional leading "+".
_PHONE_RE = re.compile(r"(?<![\w.])\+?(?:\d[\s-]?){9,14}\d(?![\w.])")


def is_sensitive_key(key: str) -> bool:
    lower = str(key).lower()
    return lower in _SENSITIVE_EXACT or any(part in lower for part in _SENSITIVE_PARTS)


def mask_text(text: str) -> str:
    masked = _PHONE_RE.sub(REDACTED, text)
    return masked if len(masked) <= MAX_STRING else masked[:MAX_STRING - 1] + "…"


def shrink(value: Any, max_rows: int, depth: int = 0) -> Any:
    """Return a redacted, size-limited, JSON-safe copy of a report result."""
    if depth > MAX_DEPTH:
        return None
    if isinstance(value, dict):
        return {str(k): shrink(v, max_rows, depth + 1) for k, v in value.items()
                if not str(k).startswith("_") and not is_sensitive_key(k)}
    if isinstance(value, (list, tuple)):
        items = [shrink(item, max_rows, depth + 1) for item in list(value)[:max_rows]]
        if len(value) > max_rows:
            return {"items": items, "total_items": len(value), "truncated": True}
        return items
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return mask_text(str(value))


def compact(value: Any, max_rows: int, max_chars: int) -> Any:
    """Shrink a result, lowering the row limit until its JSON fits within max_chars."""
    rows = max_rows
    while True:
        result = shrink(value, rows)
        text = json.dumps(result, ensure_ascii=False, default=str)
        if len(text) <= max_chars or rows <= 1:
            return result if len(text) <= max_chars else {"error": "Result too large to summarise.", "truncated": True}
        rows = max(1, rows // 2)
