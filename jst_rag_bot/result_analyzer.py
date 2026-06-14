from __future__ import annotations

import re
from collections import Counter
from typing import Any


_CATEGORICAL_HINTS = ("名称", "名字", "状态", "类型", "店铺", "供应商", "仓库", "平台", "物流")
_NUMERIC_HINTS = ("数量", "金额", "成本", "价格", "价", "数", "库存", "重量")
_TIME_HINTS = ("时间", "日期")


def _is_empty_cell(value: Any) -> bool:
    if value in (None, "", [], {}):
        return True
    text = str(value).strip()
    return text == "" or text.lower() in {"null", "none", "nan"}


def _coerce_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    text = str(value).strip().replace(",", "")
    if not text:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group(0))
    except Exception:
        return None


def _parse_datetime_like(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    match = re.search(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?)?", text)
    if match:
        return match.group(0)
    return ""


def _build_first_row_preview(rows: list[dict[str, Any]], headers: list[str]) -> dict[str, Any]:
    if not rows:
        return {}
    first_row = rows[0]
    preview = {}
    for header in headers[:6]:
        if header in first_row:
            preview[header] = first_row.get(header)
    return preview


def analyze_table_data(table_data: dict[str, Any], scan_limit: int = 500) -> dict[str, Any]:
    table_data = table_data if isinstance(table_data, dict) else {}
    headers = table_data.get("headers") or []
    rows = table_data.get("rows") or []
    headers = [str(item).strip() for item in headers if str(item).strip()]
    dict_rows = [row for row in rows if isinstance(row, dict)]
    scanned_rows = dict_rows[:scan_limit]

    stats: dict[str, Any] = {
        "row_count": len(dict_rows),
        "header_count": len(headers),
        "headers_preview": headers[:12],
        "scanned_row_count": len(scanned_rows),
        "first_row_preview": _build_first_row_preview(dict_rows, headers),
    }
    if not scanned_rows:
        return stats

    categorical_summaries = []
    for header in headers[:30]:
        if not any(hint.lower() in header.lower() for hint in _CATEGORICAL_HINTS):
            continue
        counter = Counter()
        for row in scanned_rows:
            value = row.get(header)
            if _is_empty_cell(value):
                continue
            text = str(value).strip()
            if len(text) > 40:
                continue
            counter[text] += 1
        if len(counter) >= 2:
            categorical_summaries.append({
                "field": header,
                "top_values": [
                    {"value": value, "count": count}
                    for value, count in counter.most_common(5)
                ],
            })

    numeric_summaries = []
    for header in headers[:30]:
        if not any(hint.lower() in header.lower() for hint in _NUMERIC_HINTS):
            continue
        numeric_values = []
        for row in scanned_rows:
            value = _coerce_float(row.get(header))
            if value is not None:
                numeric_values.append(value)
        if len(numeric_values) >= 3:
            numeric_summaries.append({
                "field": header,
                "min": min(numeric_values),
                "max": max(numeric_values),
            })

    time_summaries = []
    for header in headers[:20]:
        if not any(hint in header for hint in _TIME_HINTS):
            continue
        values = []
        for row in scanned_rows:
            parsed = _parse_datetime_like(row.get(header))
            if parsed:
                values.append(parsed)
        if values:
            values = sorted(values)
            time_summaries.append({
                "field": header,
                "min": values[0],
                "max": values[-1],
            })

    empty_value_summaries = []
    for header in headers[:30]:
        empty_count = 0
        for row in scanned_rows:
            if _is_empty_cell(row.get(header)):
                empty_count += 1
        if empty_count:
            empty_value_summaries.append({
                "field": header,
                "empty_count": empty_count,
            })
    empty_value_summaries = sorted(
        empty_value_summaries,
        key=lambda item: (-item["empty_count"], item["field"]),
    )[:8]

    if categorical_summaries:
        stats["categorical_summaries"] = categorical_summaries[:6]
    if numeric_summaries:
        stats["numeric_summaries"] = numeric_summaries[:4]
    if time_summaries:
        stats["time_summaries"] = time_summaries[:4]
    if empty_value_summaries:
        stats["empty_value_summaries"] = empty_value_summaries
    return stats
