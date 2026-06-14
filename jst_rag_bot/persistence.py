# -*- coding:utf-8 -*-
import copy
import logging
from pathlib import Path
from typing import Any

from config import RESULT_SAMPLE_ROW_LIMIT, RESULT_SNAPSHOT_ROW_LIMIT
from db import init_db, session_scope
from db_models import ApiCall, ApiResult, ChatMessage, ChatSession, MemoryItem, MessageResultLink
from embedding_service import build_embedding_text, embed_text_sync, hash_embedding_text
from result_store import (
    build_recent_result_payload,
    build_result_archive_record,
    json_dumps,
    json_loads,
    load_archived_result_payload,
)


logger = logging.getLogger(__name__)


def _format_datetime(value):
    if value is None:
        return ""
    try:
        return value.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(value)


def _json_dumps(value, default):
    return json_dumps(value, default)


def _json_loads(value, default):
    loaded = json_loads(value, None)
    if loaded is None:
        return copy.deepcopy(default)
    return loaded


def _pick_page_value(args):
    if not isinstance(args, dict):
        return None
    for key in ("page_index", "current_page", "page_num", "page_no", "page"):
        value = args.get(key)
        if isinstance(value, int):
            return value
        try:
            if value not in (None, ""):
                return int(value)
        except Exception:
            continue
    return None


def _pick_page_size_value(args):
    if not isinstance(args, dict):
        return None
    for key in ("page_size", "pagesize", "limit"):
        value = args.get(key)
        if isinstance(value, int):
            return value
        try:
            if value not in (None, ""):
                return int(value)
        except Exception:
            continue
    return None


def _build_session_snapshot(session_state):
    snapshot = copy.deepcopy(session_state if isinstance(session_state, dict) else {})
    recent_result = snapshot.get("recent_result")
    if isinstance(recent_result, dict):
        table_data = recent_result.get("table_data")
        if isinstance(table_data, dict):
            rows = table_data.get("rows")
            if isinstance(rows, list) and len(rows) > RESULT_SNAPSHOT_ROW_LIMIT:
                table_data["rows"] = rows[:RESULT_SNAPSHOT_ROW_LIMIT]
    return snapshot


def _build_memory_item_records(session_state, user_input, response, assistant_message_id):
    records = []
    notes = session_state.get("memory_notes", []) if isinstance(session_state, dict) else []
    for index, note in enumerate(notes[-32:], 1):
        if note:
            records.append({
                "memory_type": "note",
                "memory_key": f"note_{index}",
                "memory_value": str(note),
                "score": 100 - max(index - 1, 0),
                "source_message_id": assistant_message_id,
            })

    topic_memory = session_state.get("topic_memory", {}) if isinstance(session_state, dict) else {}
    if isinstance(topic_memory, dict):
        for key, value in topic_memory.items():
            if value in (None, "", [], {}):
                continue
            records.append({
                "memory_type": "topic",
                "memory_key": f"topic_{key}",
                "memory_value": _json_dumps(value, value if isinstance(value, (list, dict)) else ""),
                "score": 120,
                "source_message_id": assistant_message_id,
            })

    text = str(user_input or "")
    if any(keyword in text for keyword in ("所有", "全部", "全量")):
        records.append({
            "memory_type": "preference",
            "memory_key": "query_scope",
            "memory_value": "用户近期倾向全量查询，若接口允许可优先按最大 page_size 请求。",
            "score": 115,
            "source_message_id": assistant_message_id,
        })
    if any(keyword.lower() in text.lower() for keyword in ("excel", "导出", "下载")):
        records.append({
            "memory_type": "preference",
            "memory_key": "output_format",
            "memory_value": "用户近期有导出/下载结果的偏好，可优先保留结构化结果和导出建议。",
            "score": 110,
            "source_message_id": assistant_message_id,
        })

    response = response if isinstance(response, dict) else {}
    api_url = str(response.get("api_url", "") or response.get("tool_name", "") or "")
    if api_url:
        records.append({
            "memory_type": "api",
            "memory_key": "last_success_api",
            "memory_value": f"最近一次相关接口是 {api_url}",
            "score": 118,
            "source_message_id": assistant_message_id,
        })
        biz = response.get("biz", {}) if isinstance(response.get("biz"), dict) else {}
        if biz:
            records.append({
                "memory_type": "business_fact",
                "memory_key": f"api_args::{api_url[:400]}",
                "memory_value": _json_dumps(biz, {}),
                "score": 105,
                "source_message_id": assistant_message_id,
            })

    table_data = response.get("table_data", {}) if isinstance(response.get("table_data"), dict) else {}
    headers = table_data.get("headers", []) if isinstance(table_data.get("headers"), list) else []
    rows = table_data.get("rows", []) if isinstance(table_data.get("rows"), list) else []
    if headers or rows:
        result_summary = {
            "api_url": api_url,
            "row_count": len(rows),
            "headers": headers[:12],
            "analysis": str(response.get("analysis", "") or "")[:300],
        }
        records.append({
            "memory_type": "result_summary",
            "memory_key": "last_result_summary",
            "memory_value": _json_dumps(result_summary, {}),
            "score": 112,
            "source_message_id": assistant_message_id,
        })
    return records


def _render_memory_item(item):
    if not item:
        return ""
    memory_type = str(item.memory_type or "").strip()
    memory_key = str(item.memory_key or "").strip()
    value = str(item.memory_value or "").strip()
    if not value:
        return ""
    if memory_type == "topic":
        return f"主题记忆：{memory_key} = {value}"
    if memory_type == "preference":
        return f"用户偏好：{value}"
    if memory_type == "result_summary":
        parsed = _json_loads(value, {})
        if isinstance(parsed, dict) and parsed:
            api_url = parsed.get("api_url", "")
            row_count = parsed.get("row_count", 0)
            headers = parsed.get("headers", []) or []
            return f"结果摘要：接口 {api_url}，共 {row_count} 条，字段 { '、'.join([str(item) for item in headers[:8]]) }"
    if memory_type == "business_fact":
        return f"业务事实：{memory_key} = {value}"
    if memory_type == "api":
        return f"接口记忆：{value}"
    return value


def _load_result_payload_from_row(result_row):
    if not result_row:
        return {}
    payload = load_archived_result_payload(
        result_json_gzip=result_row.result_json_gzip,
        blob_storage_type=result_row.blob_storage_type,
        blob_path=result_row.blob_path,
        fallback_summary=_json_loads(result_row.summary_json, {}),
        fallback_stats=_json_loads(result_row.stats_json, {}),
        fallback_headers=_json_loads(result_row.headers_json, []),
        fallback_sample_rows=_json_loads(result_row.sample_rows_json, []),
    )
    if isinstance(payload, dict):
        payload["api_result_id"] = result_row.id
        payload.setdefault("result_reference", {})
        return payload
    return {}


def _payload_has_query_context(payload):
    if not isinstance(payload, dict):
        return False
    table_data = payload.get("table_data") if isinstance(payload.get("table_data"), dict) else {}
    headers = table_data.get("headers") if isinstance(table_data.get("headers"), list) else []
    rows = table_data.get("rows") if isinstance(table_data.get("rows"), list) else []
    if headers or rows:
        return True
    if payload.get("api_url") or payload.get("tool_name"):
        return True
    return False


def _load_meaningful_result_payload(db, session_row, result_row, max_depth=4):
    payload = {}
    current_row = result_row
    visited_ids = set()
    depth = 0
    while current_row and depth <= max_depth and current_row.id not in visited_ids:
        visited_ids.add(current_row.id)
        payload = _load_result_payload_from_row(current_row)
        if _payload_has_query_context(payload):
            return payload
        reference = payload.get("result_reference") if isinstance(payload.get("result_reference"), dict) else {}
        candidate_ids = []
        for key in ("active_result_id", "source_result_id", "root_result_id", "quoted_api_result_id"):
            candidate_id = reference.get(key)
            if isinstance(candidate_id, int) and candidate_id > 0 and candidate_id not in visited_ids:
                candidate_ids.append(candidate_id)
        next_row = None
        for candidate_id in candidate_ids:
            next_row = (
                db.query(ApiResult)
                .filter(
                    ApiResult.id == candidate_id,
                    ApiResult.session_id == session_row.id,
                )
                .one_or_none()
            )
            if next_row:
                break
        if not next_row:
            break
        current_row = next_row
        depth += 1
    return payload


def ensure_schema():
    init_db()


def load_session_state(session_id):
    if not session_id:
        return None
    with session_scope() as db:
        session_row = db.query(ChatSession).filter(ChatSession.session_id == session_id).one_or_none()
        if not session_row:
            return None
        snapshot = _json_loads(session_row.snapshot_json, {})
        if not isinstance(snapshot, dict):
            snapshot = {}
        if session_row.last_result_id:
            result_row = db.query(ApiResult).filter(ApiResult.id == session_row.last_result_id).one_or_none()
            if result_row:
                snapshot["recent_result"] = _load_meaningful_result_payload(db, session_row, result_row)
                recent_payload = snapshot["recent_result"] if isinstance(snapshot.get("recent_result"), dict) else {}
                snapshot["last_result_id"] = recent_payload.get("api_result_id") or result_row.id
        return snapshot


def _upsert_session(db, session_id, session_state, response, snapshot_json):
    session_row = db.query(ChatSession).filter(ChatSession.session_id == session_id).one_or_none()
    if not session_row:
        session_row = ChatSession(session_id=session_id)
        db.add(session_row)
        db.flush()
    topic_memory = session_state.get("topic_memory", {}) if isinstance(session_state, dict) else {}
    title = ""
    messages = session_state.get("messages", []) if isinstance(session_state, dict) else []
    for item in messages:
        if isinstance(item, dict) and item.get("role") == "user" and item.get("content"):
            title = str(item.get("content", ""))[:120]
            break
    session_row.title = title or session_row.title or str(response.get("user_input", "") or "")[:120]
    session_row.current_topic = str(topic_memory.get("subject", "") or "")
    session_row.last_api_url = str(response.get("api_url", "") or response.get("tool_name", "") or "")
    session_row.topic_memory_json = _json_dumps(topic_memory, {})
    session_row.snapshot_json = snapshot_json
    db.flush()
    return session_row


def _insert_messages(db, session_row, request_id, user_input, response, assistant_text):
    user_message = ChatMessage(
        session_id=session_row.id,
        request_id=request_id or "",
        role="user",
        content=str(user_input or ""),
        route_type="user_input",
        route_reason="",
        message_type="text",
    )
    db.add(user_message)
    db.flush()
    assistant_message = ChatMessage(
        session_id=session_row.id,
        request_id=request_id or "",
        role="assistant",
        content=str(assistant_text or ""),
        route_type=str(response.get("route_type", "") or ""),
        route_reason=str(response.get("route_reason", "") or ""),
        message_type="workflow",
    )
    db.add(assistant_message)
    db.flush()
    return user_message, assistant_message


def _insert_api_calls(db, session_row, assistant_message, response):
    created_rows = []
    tool_calls = response.get("tool_calls_made") or []
    if not isinstance(tool_calls, list):
        return created_rows
    for call in tool_calls:
        if not isinstance(call, dict):
            continue
        args = call.get("args", {}) if isinstance(call.get("args"), dict) else {}
        result = call.get("result", {}) if isinstance(call.get("result"), dict) else {}
        api_path_raw = str(call.get("api_path", "") or "")
        if len(api_path_raw) > 250:
            api_path_raw = api_path_raw[:247] + "..."
        row = ApiCall(
            session_id=session_row.id,
            message_id=assistant_message.id,
            api_path=api_path_raw,
            tool_name=str(call.get("name", "") or ""),
            request_args_json=_json_dumps(args, {}),
            normalized_args_json=_json_dumps(args, {}),
            page_index=_pick_page_value(args),
            page_size=_pick_page_size_value(args),
            status_code=result.get("code") if isinstance(result.get("code"), int) else None,
            success=result.get("code") in (0, 200) if result else False,
            duration_ms=None,
            result_summary_json=_json_dumps(result, {}),
        )
        db.add(row)
        db.flush()
        created_rows.append(row)
    return created_rows


def _insert_api_result(db, session_row, assistant_message, api_call_rows, response):
    if not isinstance(response, dict):
        return None
    archive_record = build_result_archive_record(session_row.session_id, response)
    result_row = ApiResult(
        session_id=session_row.id,
        message_id=assistant_message.id,
        api_call_id=api_call_rows[-1].id if api_call_rows else None,
        api_path=str(response.get("api_url", "") or ""),
        tool_name=str(response.get("tool_name", "") or ""),
        result_type=str(archive_record.get("result_type", "table") or "table"),
        row_count=int(archive_record.get("row_count", 0) or 0),
        headers_json=_json_dumps(archive_record.get("headers_json"), []),
        summary_json=_json_dumps(archive_record.get("summary_json"), {}),
        stats_json=_json_dumps(archive_record.get("stats_json"), {}),
        sample_rows_json=_json_dumps(archive_record.get("sample_rows_json"), []),
        tool_calls_json=_json_dumps(archive_record.get("tool_calls_json"), []),
        blob_storage_type=str(archive_record.get("blob_storage_type", "db_gzip") or "db_gzip"),
        blob_path=str(archive_record.get("blob_path", "") or ""),
        storage_size_bytes=archive_record.get("storage_size_bytes"),
        result_json_gzip=archive_record.get("result_json_gzip"),
    )
    db.add(result_row)
    db.flush()
    return result_row


def _upsert_memory_items(db, session_row, assistant_message, session_state, user_input, response):
    records = _build_memory_item_records(
        session_state,
        user_input,
        response,
        assistant_message.id,
    )
    for record in records:
        existing = (
            db.query(MemoryItem)
            .filter(
                MemoryItem.session_id == session_row.id,
                MemoryItem.memory_type == record["memory_type"],
                MemoryItem.memory_key == record["memory_key"],
            )
            .one_or_none()
        )
        if not existing:
            existing = MemoryItem(
                session_id=session_row.id,
                source_message_id=record["source_message_id"],
                memory_type=record["memory_type"],
                memory_key=record["memory_key"],
            )
            db.add(existing)
        existing.memory_value = record["memory_value"]
        existing.score = record["score"]
        embedding_text = build_embedding_text(
            record["memory_type"],
            record["memory_key"],
            record["memory_value"],
        )
        text_hash = hash_embedding_text(embedding_text)
        if str(existing.embedding_text_hash or "") != text_hash or not str(existing.embedding_vector_json or "").strip():
            vector, embed_model = embed_text_sync(embedding_text)
            existing.embedding_model = embed_model
            existing.embedding_dim = len(vector)
            existing.embedding_text_hash = text_hash
            existing.embedding_vector_json = _json_dumps(vector, [])


def persist_turn(session_id, session_state, user_input, response, assistant_text, request_id="", request_context=None):
    if not session_id:
        return None
    request_context = request_context if isinstance(request_context, dict) else {}
    snapshot_json = _json_dumps(_build_session_snapshot(session_state), {})
    with session_scope() as db:
        session_row = _upsert_session(db, session_id, session_state, response, snapshot_json)
        user_message, assistant_message = _insert_messages(db, session_row, request_id, user_input, response, assistant_text)
        quoted_result_id = request_context.get("quoted_api_result_id")
        quoted_message_id = request_context.get("quoted_message_id")
        if quoted_result_id:
            db.add(
                MessageResultLink(
                    message_id=user_message.id,
                    api_result_id=quoted_result_id,
                    relation_type="quoted",
                )
            )
        if quoted_result_id and quoted_message_id:
            db.add(
                MessageResultLink(
                    message_id=assistant_message.id,
                    api_result_id=quoted_result_id,
                    relation_type="context",
                )
            )
        api_call_rows = _insert_api_calls(db, session_row, assistant_message, response)
        result_row = _insert_api_result(db, session_row, assistant_message, api_call_rows, response)
        if quoted_result_id and (not result_row or quoted_result_id != result_row.id) and not quoted_message_id:
            db.add(
                MessageResultLink(
                    message_id=assistant_message.id,
                    api_result_id=quoted_result_id,
                    relation_type="context",
                )
            )
        if api_call_rows:
            assistant_message.linked_api_call_id = api_call_rows[-1].id
        if result_row:
            assistant_message.linked_api_result_id = result_row.id
            session_row.last_result_id = result_row.id
            session_row.last_api_url = result_row.api_path or session_row.last_api_url
            db.add(
                MessageResultLink(
                    message_id=assistant_message.id,
                    api_result_id=result_row.id,
                    relation_type="primary",
                )
            )
        _upsert_memory_items(db, session_row, assistant_message, session_state, user_input, response)
        db.flush()
        return {
            "session_row_id": session_row.id,
            "user_message_id": user_message.id,
            "assistant_message_id": assistant_message.id,
            "api_result_id": result_row.id if result_row else None,
        }


def load_recent_result_payload(session_id, last_result_id=None):
    if not session_id:
        return None
    with session_scope() as db:
        session_row = db.query(ChatSession).filter(ChatSession.session_id == session_id).one_or_none()
        if not session_row:
            return None
        target_result_id = last_result_id or session_row.last_result_id
        if not target_result_id:
            return None
        result_row = db.query(ApiResult).filter(ApiResult.id == target_result_id).one_or_none()
        if not result_row:
            return None
        return _load_meaningful_result_payload(db, session_row, result_row)


def load_result_payload_by_id(session_id, api_result_id):
    if not session_id or not api_result_id:
        return None
    with session_scope() as db:
        session_row = db.query(ChatSession).filter(ChatSession.session_id == session_id).one_or_none()
        if not session_row:
            return None
        result_row = (
            db.query(ApiResult)
            .filter(
                ApiResult.id == api_result_id,
                ApiResult.session_id == session_row.id,
            )
            .one_or_none()
        )
        if not result_row:
            return None
        return _load_meaningful_result_payload(db, session_row, result_row)


def resolve_result_reference(session_id, quoted_api_result_id=None, quoted_message_id=None):
    if not session_id:
        return None
    with session_scope() as db:
        session_row = db.query(ChatSession).filter(ChatSession.session_id == session_id).one_or_none()
        if not session_row:
            return None

        target_result_row = None
        target_message_row = None
        relation_type = "latest"
        if quoted_api_result_id:
            target_result_row = (
                db.query(ApiResult)
                .filter(
                    ApiResult.id == quoted_api_result_id,
                    ApiResult.session_id == session_row.id,
                )
                .one_or_none()
            )
            relation_type = "explicit_result"
        elif quoted_message_id:
            target_message_row = (
                db.query(ChatMessage)
                .filter(
                    ChatMessage.id == quoted_message_id,
                    ChatMessage.session_id == session_row.id,
                )
                .one_or_none()
            )
            if target_message_row and target_message_row.linked_api_result_id:
                target_result_row = (
                    db.query(ApiResult)
                    .filter(
                        ApiResult.id == target_message_row.linked_api_result_id,
                        ApiResult.session_id == session_row.id,
                    )
                    .one_or_none()
                )
                relation_type = "explicit_message"
        else:
            target_result_id = session_row.last_result_id
            if target_result_id:
                target_result_row = (
                    db.query(ApiResult)
                    .filter(
                        ApiResult.id == target_result_id,
                        ApiResult.session_id == session_row.id,
                    )
                    .one_or_none()
                )

        if not target_result_row:
            return None

        payload = _load_meaningful_result_payload(db, session_row, target_result_row)
        reference = payload.get("result_reference", {}) if isinstance(payload, dict) else {}
        source_result_id = reference.get("source_result_id")
        root_result_id = reference.get("root_result_id") or target_result_row.id
        comparison_result_row = None
        if session_row.last_result_id and session_row.last_result_id != target_result_row.id:
            comparison_result_row = (
                db.query(ApiResult)
                .filter(
                    ApiResult.id == session_row.last_result_id,
                    ApiResult.session_id == session_row.id,
                )
                .one_or_none()
            )
        elif source_result_id and source_result_id != target_result_row.id:
            comparison_result_row = (
                db.query(ApiResult)
                .filter(
                    ApiResult.id == source_result_id,
                    ApiResult.session_id == session_row.id,
                )
                .one_or_none()
            )

        comparison_payload = _load_meaningful_result_payload(db, session_row, comparison_result_row) if comparison_result_row else None
        if isinstance(payload, dict):
            payload["result_reference"] = {
                **reference,
                "active_result_id": target_result_row.id,
                "source_result_id": source_result_id,
                "root_result_id": root_result_id,
                "quoted_message_id": target_message_row.id if target_message_row else None,
                "reference_mode": relation_type,
            }
            if comparison_payload:
                payload["comparison_result"] = comparison_payload

        return {
            "payload": payload,
            "api_result_id": target_result_row.id,
            "message_id": target_message_row.id if target_message_row else target_result_row.message_id,
            "relation_type": relation_type,
            "source_result_id": source_result_id,
            "root_result_id": root_result_id,
            "comparison_result_id": comparison_payload.get("api_result_id") if isinstance(comparison_payload, dict) else None,
        }


def load_structured_memory_notes(session_id, limit=16):
    if not session_id:
        return []
    with session_scope() as db:
        session_row = db.query(ChatSession).filter(ChatSession.session_id == session_id).one_or_none()
        if not session_row:
            return []
        items = (
            db.query(MemoryItem)
            .filter(MemoryItem.session_id == session_row.id)
            .order_by(MemoryItem.score.desc(), MemoryItem.updated_at.desc(), MemoryItem.id.desc())
            .limit(max(limit, 1) * 2)
            .all()
        )
        rendered = []
        seen = set()
        for item in items:
            text = _render_memory_item(item)
            if not text or text in seen:
                continue
            seen.add(text)
            rendered.append(text)
            if len(rendered) >= limit:
                break
        return rendered


def list_chat_sessions(limit=50):
    with session_scope() as db:
        session_rows = (
            db.query(ChatSession)
            .order_by(ChatSession.updated_at.desc(), ChatSession.id.desc())
            .limit(max(limit, 1))
            .all()
        )
        results = []
        for session_row in session_rows:
            message_count = (
                db.query(ChatMessage)
                .filter(ChatMessage.session_id == session_row.id)
                .count()
            )
            results.append({
                "session_id": session_row.session_id,
                "title": session_row.title,
                "status": session_row.status,
                "current_topic": session_row.current_topic,
                "last_api_url": session_row.last_api_url,
                "last_result_id": session_row.last_result_id,
                "message_count": message_count,
                "created_at": _format_datetime(session_row.created_at),
                "updated_at": _format_datetime(session_row.updated_at),
            })
        return results


def get_session_detail(session_id):
    if not session_id:
        return None
    with session_scope() as db:
        session_row = db.query(ChatSession).filter(ChatSession.session_id == session_id).one_or_none()
        if not session_row:
            return None

        message_rows = (
            db.query(ChatMessage)
            .filter(ChatMessage.session_id == session_row.id)
            .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
            .all()
        )
        api_call_map = {}
        api_result_map = {}
        message_result_links_map = {}
        if message_rows:
            api_call_ids = [item.linked_api_call_id for item in message_rows if item.linked_api_call_id]
            api_result_ids = [item.linked_api_result_id for item in message_rows if item.linked_api_result_id]
            if api_call_ids:
                api_calls = db.query(ApiCall).filter(ApiCall.id.in_(api_call_ids)).all()
                api_call_map = {item.id: item for item in api_calls}
            if api_result_ids:
                api_results = db.query(ApiResult).filter(ApiResult.id.in_(api_result_ids)).all()
                api_result_map = {item.id: item for item in api_results}
            message_ids = [item.id for item in message_rows]
            if message_ids:
                link_rows = (
                    db.query(MessageResultLink)
                    .filter(MessageResultLink.message_id.in_(message_ids))
                    .order_by(MessageResultLink.id.asc())
                    .all()
                )
                linked_result_ids = [item.api_result_id for item in link_rows if item.api_result_id]
                missing_result_ids = [item for item in linked_result_ids if item not in api_result_map]
                if missing_result_ids:
                    extra_results = db.query(ApiResult).filter(ApiResult.id.in_(missing_result_ids)).all()
                    for result_row in extra_results:
                        api_result_map[result_row.id] = result_row
                for link_row in link_rows:
                    result_row = api_result_map.get(link_row.api_result_id)
                    payload = {
                        "api_result_id": link_row.api_result_id,
                        "relation_type": link_row.relation_type,
                    }
                    if result_row:
                        payload["summary"] = _json_loads(result_row.summary_json, {})
                        payload["api_path"] = result_row.api_path
                        payload["tool_name"] = result_row.tool_name
                        payload["row_count"] = result_row.row_count
                    message_result_links_map.setdefault(link_row.message_id, []).append(payload)

        messages = []
        for row in message_rows:
            payload = {
                "id": row.id,
                "role": row.role,
                "content": row.content,
                "route_type": row.route_type,
                "route_reason": row.route_reason,
                "message_type": row.message_type,
                "request_id": row.request_id,
                "linked_api_call_id": row.linked_api_call_id,
                "linked_api_result_id": row.linked_api_result_id,
                "result_links": message_result_links_map.get(row.id, []),
                "created_at": _format_datetime(row.created_at),
            }
            if row.linked_api_call_id and row.linked_api_call_id in api_call_map:
                api_call = api_call_map[row.linked_api_call_id]
                payload["api_call"] = {
                    "id": api_call.id,
                    "api_path": api_call.api_path,
                    "tool_name": api_call.tool_name,
                    "args": _json_loads(api_call.normalized_args_json, {}),
                    "result_summary": _json_loads(api_call.result_summary_json, {}),
                }
            if row.linked_api_result_id and row.linked_api_result_id in api_result_map:
                api_result = api_result_map[row.linked_api_result_id]
                payload["api_result"] = {
                    "id": api_result.id,
                    "api_path": api_result.api_path,
                    "tool_name": api_result.tool_name,
                    "result_type": api_result.result_type,
                    "row_count": api_result.row_count,
                    "summary": _json_loads(api_result.summary_json, {}),
                    "stats": _json_loads(api_result.stats_json, {}),
                    "sample_rows": _json_loads(api_result.sample_rows_json, []),
                    "headers": _json_loads(api_result.headers_json, []),
                    "payload": _load_result_payload_from_row(api_result),
                }
            messages.append(payload)

        return {
            "session": {
                "session_id": session_row.session_id,
                "title": session_row.title,
                "status": session_row.status,
                "current_topic": session_row.current_topic,
                "last_api_url": session_row.last_api_url,
                "last_result_id": session_row.last_result_id,
                "created_at": _format_datetime(session_row.created_at),
                "updated_at": _format_datetime(session_row.updated_at),
                "message_count": len(message_rows),
            },
            "messages": messages,
            "memory_notes": load_structured_memory_notes(session_id),
        }


def rename_chat_session(session_id, title):
    clean_session_id = str(session_id or "").strip()
    clean_title = str(title or "").strip()[:120]
    if not clean_session_id or not clean_title:
        return None
    with session_scope() as db:
        session_row = db.query(ChatSession).filter(ChatSession.session_id == clean_session_id).one_or_none()
        if not session_row:
            return None
        session_row.title = clean_title
        db.flush()
        return {
            "session_id": session_row.session_id,
            "title": session_row.title,
            "updated_at": _format_datetime(session_row.updated_at),
        }


def delete_chat_session(session_id):
    clean_session_id = str(session_id or "").strip()
    if not clean_session_id:
        return False
    with session_scope() as db:
        session_row = db.query(ChatSession).filter(ChatSession.session_id == clean_session_id).one_or_none()
        if not session_row:
            return False
        result_rows = (
            db.query(ApiResult)
            .filter(ApiResult.session_id == session_row.id)
            .all()
        )
        archive_paths = []
        for row in result_rows:
            if str(row.blob_storage_type or "") == "file_gzip" and str(row.blob_path or "").strip():
                archive_paths.append(str(row.blob_path).strip())
        db.delete(session_row)
        db.flush()
    for path in archive_paths:
        try:
            file_path = Path(path)
            if file_path.exists() and file_path.is_file():
                file_path.unlink()
        except Exception:
            logger.warning("Delete archived result file failed: %s", path, exc_info=True)
    return True


def safe_ensure_schema():
    try:
        ensure_schema()
        return True
    except Exception as exc:
        logger.exception("MySQL schema initialization failed: %s", exc)
        return False


def safe_load_session_state(session_id):
    try:
        return load_session_state(session_id)
    except Exception as exc:
        logger.exception("Load session state failed: %s", exc)
        return None


def safe_persist_turn(session_id, session_state, user_input, response, assistant_text, request_id="", request_context=None):
    try:
        return persist_turn(
            session_id,
            session_state,
            user_input,
            response,
            assistant_text,
            request_id=request_id,
            request_context=request_context,
        )
    except Exception as exc:
        logger.exception("Persist turn failed: %s", exc)
        return None


def safe_load_recent_result_payload(session_id, last_result_id=None):
    try:
        return load_recent_result_payload(session_id, last_result_id=last_result_id)
    except Exception as exc:
        logger.exception("Load recent result payload failed: %s", exc)
        return None


def safe_load_result_payload_by_id(session_id, api_result_id):
    try:
        return load_result_payload_by_id(session_id, api_result_id)
    except Exception as exc:
        logger.exception("Load result payload by id failed: %s", exc)
        return None


def safe_resolve_result_reference(session_id, quoted_api_result_id=None, quoted_message_id=None):
    try:
        return resolve_result_reference(
            session_id,
            quoted_api_result_id=quoted_api_result_id,
            quoted_message_id=quoted_message_id,
        )
    except Exception as exc:
        logger.exception("Resolve result reference failed: %s", exc)
        return None


def safe_load_structured_memory_notes(session_id, limit=16):
    try:
        return load_structured_memory_notes(session_id, limit=limit)
    except Exception as exc:
        logger.exception("Load structured memory notes failed: %s", exc)
        return []


def safe_list_chat_sessions(limit=50):
    try:
        return list_chat_sessions(limit=limit)
    except Exception as exc:
        logger.exception("List chat sessions failed: %s", exc)
        return []


def safe_get_session_detail(session_id):
    try:
        return get_session_detail(session_id)
    except Exception as exc:
        logger.exception("Get session detail failed: %s", exc)
        return None


def safe_rename_chat_session(session_id, title):
    try:
        return rename_chat_session(session_id, title)
    except Exception as exc:
        logger.exception("Rename chat session failed: %s", exc)
        return None


def safe_delete_chat_session(session_id):
    try:
        return delete_chat_session(session_id)
    except Exception as exc:
        logger.exception("Delete chat session failed: %s", exc)
        return False
