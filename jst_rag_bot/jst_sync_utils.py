from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Iterable


def stable_json_dumps(data: Any) -> str:
    return json.dumps(data or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def hash_dimension(dimension: dict[str, Any]) -> str:
    raw = stable_json_dumps(dimension)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def parse_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    text = text.replace("T", " ")
    try:
        return datetime.fromisoformat(text)
    except Exception:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except Exception:
            continue
    return None


def to_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except Exception:
        return None


def chunked(items: Iterable[Any], size: int) -> list[list[Any]]:
    size = max(int(size), 1)
    out: list[list[Any]] = []
    buf: list[Any] = []
    for item in items:
        buf.append(item)
        if len(buf) >= size:
            out.append(buf)
            buf = []
    if buf:
        out.append(buf)
    return out

