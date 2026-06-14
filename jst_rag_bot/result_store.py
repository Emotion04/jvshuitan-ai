from __future__ import annotations

import gzip
import json
import re
import uuid
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from config import RESULT_ARCHIVE_DIR, RESULT_INLINE_GZIP_MAX_BYTES, RESULT_SAMPLE_ROW_LIMIT
from result_analyzer import analyze_table_data


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            pass
    return str(value)


def json_dumps(value: Any, default: Any) -> str:
    payload = default if value in (None, "") else value
    return json.dumps(payload, ensure_ascii=False, default=_json_default)


def json_loads(value: str, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except Exception:
        return default


def gzip_json(value: Any) -> bytes:
    return gzip.compress(json.dumps(value, ensure_ascii=False, default=_json_default).encode("utf-8"))


def ungzip_json(value: bytes | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(gzip.decompress(value).decode("utf-8"))
    except Exception:
        return default


def _normalize_headers_rows(table_data: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    table_data = table_data if isinstance(table_data, dict) else {}
    headers = table_data.get("headers") if isinstance(table_data.get("headers"), list) else []
    rows = table_data.get("rows") if isinstance(table_data.get("rows"), list) else []
    normalized_headers = [str(item) for item in headers]
    normalized_rows = [row for row in rows if isinstance(row, dict)]
    return normalized_headers, normalized_rows


def _normalize_analysis_items(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _build_table_payload(table_data: dict[str, Any]) -> dict[str, Any]:
    source = table_data if isinstance(table_data, dict) else {}
    headers, rows = _normalize_headers_rows(source)
    payload = {
        "headers": headers,
        "rows": rows,
    }
    column_keys = source.get("column_keys")
    if isinstance(column_keys, list) and len(column_keys) == len(headers):
        payload["column_keys"] = column_keys
    analysis_text = str(source.get("analysis_text", "") or "").strip()
    if analysis_text:
        payload["analysis_text"] = analysis_text
    analysis_items = _normalize_analysis_items(source.get("analysis_insights"))
    if not analysis_items:
        analysis_items = _normalize_analysis_items(source.get("analysis"))
    if analysis_items:
        payload["analysis_insights"] = analysis_items
        payload["analysis"] = analysis_items
    return payload


def build_recent_result_payload(response: dict[str, Any]) -> dict[str, Any]:
    response = response if isinstance(response, dict) else {}
    table_data = _build_table_payload(response.get("table_data") or {})
    headers, rows = _normalize_headers_rows(table_data)
    stats = analyze_table_data(table_data)
    sample_rows = rows[:RESULT_SAMPLE_ROW_LIMIT]
    analysis_text = str(table_data.get("analysis_text") or response.get("analysis") or "").strip()
    return {
        "user_input": str(response.get("user_input", "") or ""),
        "api_url": str(response.get("api_url", "") or ""),
        "tool_name": str(response.get("tool_name", "") or ""),
        "route_type": str(response.get("route_type", "") or ""),
        "analysis": analysis_text,
        "biz": response.get("biz", {}) if isinstance(response.get("biz"), dict) else {},
        "summary": response.get("result", {}) if isinstance(response.get("result"), dict) else {},
        "result_reference": response.get("result_reference", {}) if isinstance(response.get("result_reference"), dict) else {},
        "result_query_trace": response.get("result_query_trace", {}) if isinstance(response.get("result_query_trace"), dict) else {},
        "result_compare": response.get("result_compare", {}) if isinstance(response.get("result_compare"), dict) else {},
        "total_rows": len(rows),
        "table_data": table_data,
        "result_stats": stats,
        "sample_rows": sample_rows,
    }


def _build_summary_payload(response: dict[str, Any], recent_result_payload: dict[str, Any]) -> dict[str, Any]:
    td = recent_result_payload.get("table_data") or {}
    return {
        "user_input": recent_result_payload.get("user_input", ""),
        "api_url": recent_result_payload.get("api_url", ""),
        "tool_name": recent_result_payload.get("tool_name", ""),
        "route_type": recent_result_payload.get("route_type", ""),
        "analysis": recent_result_payload.get("analysis", ""),
        "biz": recent_result_payload.get("biz", {}),
        "api_summary": recent_result_payload.get("summary", {}),
        "result_reference": recent_result_payload.get("result_reference", {}),
        "result_query_trace": recent_result_payload.get("result_query_trace", {}),
        "result_compare": recent_result_payload.get("result_compare", {}),
        "total_rows": recent_result_payload.get("total_rows", 0),
        "headers_preview": td.get("headers", [])[:12],
        "column_keys": td.get("column_keys", []),
        "analysis_insights": recent_result_payload.get("analysis_insights", []),
        "analysis_overview": recent_result_payload.get("analysis_overview"),
        "analysis_amount": recent_result_payload.get("analysis_amount"),
        "analysis_suggestions": recent_result_payload.get("analysis_suggestions", []),
    }


def _detect_result_type(payload: dict[str, Any]) -> str:
    table_data = payload.get("table_data") or {}
    rows = table_data.get("rows") or []
    headers = table_data.get("headers") or []
    if headers or rows:
        return "table"
    return "object"


def _safe_session_key(session_id: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(session_id or "").strip())
    return cleaned or "default"


def _archive_file_path(session_id: str) -> Path:
    now = datetime.now()
    archive_dir = Path(RESULT_ARCHIVE_DIR) / _safe_session_key(session_id) / now.strftime("%Y%m%d")
    archive_dir.mkdir(parents=True, exist_ok=True)
    return archive_dir / f"{now.strftime('%H%M%S')}_{uuid.uuid4().hex}.json.gz"


def build_result_archive_record(session_id: str, response: dict[str, Any]) -> dict[str, Any]:
    payload = build_recent_result_payload(response)
    gzip_bytes = gzip_json(payload)
    storage_type = "db_gzip"
    blob_path = ""
    result_json_gzip = gzip_bytes

    if len(gzip_bytes) > RESULT_INLINE_GZIP_MAX_BYTES:
        file_path = _archive_file_path(session_id)
        file_path.write_bytes(gzip_bytes)
        storage_type = "file_gzip"
        blob_path = str(file_path)
        result_json_gzip = None

    table_data = payload.get("table_data") or {}
    headers = table_data.get("headers") or []
    rows = table_data.get("rows") or []
    column_keys = table_data.get("column_keys") or []
    stats = payload.get("result_stats") or {}
    sample_rows = payload.get("sample_rows") or []
    return {
        "result_type": _detect_result_type(payload),
        "row_count": len(rows),
        "headers_json": headers,
        "column_keys_json": column_keys,
        "summary_json": _build_summary_payload(response, payload),
        "stats_json": stats,
        "sample_rows_json": sample_rows,
        "tool_calls_json": response.get("tool_calls_made") if isinstance(response.get("tool_calls_made"), list) else [],
        "result_json_gzip": result_json_gzip,
        "blob_storage_type": storage_type,
        "blob_path": blob_path,
        "storage_size_bytes": len(gzip_bytes),
        "recent_result_payload": payload,
    }


def load_archived_result_payload(
    result_json_gzip: bytes | None = None,
    blob_storage_type: str = "",
    blob_path: str = "",
    fallback_summary: dict[str, Any] | None = None,
    fallback_stats: dict[str, Any] | None = None,
    fallback_headers: list[str] | None = None,
    fallback_sample_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    payload = ungzip_json(result_json_gzip, {})
    if isinstance(payload, dict) and payload:
        return payload

    if blob_storage_type == "file_gzip" and blob_path:
        file_path = Path(blob_path)
        if file_path.exists() and file_path.is_file():
            try:
                return json.loads(gzip.decompress(file_path.read_bytes()).decode("utf-8"))
            except Exception:
                pass

    summary = fallback_summary if isinstance(fallback_summary, dict) else {}
    stats = fallback_stats if isinstance(fallback_stats, dict) else {}
    headers = fallback_headers if isinstance(fallback_headers, list) else []
    sample_rows = fallback_sample_rows if isinstance(fallback_sample_rows, list) else []
    return {
        "user_input": summary.get("user_input", ""),
        "api_url": summary.get("api_url", ""),
        "tool_name": summary.get("tool_name", ""),
        "route_type": summary.get("route_type", ""),
        "analysis": summary.get("analysis", ""),
        "biz": summary.get("biz", {}),
        "summary": summary.get("api_summary", {}),
        "result_reference": summary.get("result_reference", {}),
        "result_query_trace": summary.get("result_query_trace", {}),
        "result_compare": summary.get("result_compare", {}),
        "total_rows": stats.get("row_count", len(sample_rows)),
        "table_data": {
            "headers": headers,
            "rows": sample_rows,
            "column_keys": summary.get("column_keys") if isinstance(summary.get("column_keys"), list) else [],
            "analysis_text": summary.get("analysis", ""),
            "analysis_insights": summary.get("analysis_insights", []),
            "analysis_overview": summary.get("analysis_overview"),
            "analysis_amount": summary.get("analysis_amount"),
            "analysis_suggestions": summary.get("analysis_suggestions", []),
        },
        "result_stats": stats,
        "sample_rows": sample_rows,
    }
