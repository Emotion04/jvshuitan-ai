# -*- coding:utf-8 -*-
import jst_perf
import json
import asyncio
import uuid
import time
import re
import logging
from pathlib import Path
from typing import Any

from quart import Quart, Response, make_response, render_template, request, send_file, stream_with_context

from assistant_service import stream_user_query
from llm_service import _find_api_meta, should_resume_pending_param_fill
from memory_service import build_memory_prompt_notes
from result_compare_service import build_result_compare_payload
from config import (
    OLLAMA_MODEL,
    SESSION_HISTORY_MAX_MESSAGES,
    SESSION_MEMORY_MAX_ITEMS,
    SESSION_TTL_SECONDS,
)
from persistence import (
    safe_delete_chat_session,
    safe_ensure_schema,
    safe_get_session_detail,
    safe_load_result_payload_by_id,
    safe_list_chat_sessions,
    safe_load_recent_result_payload,
    safe_resolve_result_reference,
    safe_load_session_state,
    safe_persist_turn,
    safe_rename_chat_session,
)
from sync_scheduler import get_scheduler, start_scheduler as _start_scheduler, stop_scheduler as _stop_scheduler


app = Quart(__name__)
logger = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIST_DIR = PROJECT_ROOT / "jst_rag_frontend" / "dist"
FRONTEND_INDEX_FILE = FRONTEND_DIST_DIR / "index.html"
ACTIVE_TASKS = {}
SYNC_TASKS = {}
SESSION_STORE = {}
TOPIC_KEYWORD_GROUPS = (
    ("商品", ("商品", "货品", "sku", "SKU", "款式", "商品资料")),
    ("供应商", ("供应商", "供货商")),
    ("订单", ("订单", "单号", "出库单", "销售单")),
    ("库存", ("库存", "库存数", "可用数", "在库")),
    ("店铺", ("店铺", "店名", "网店")),
    ("仓库", ("仓库", "仓")),
    ("物流", ("物流", "快递", "运单", "发货")),
    ("客户", ("客户", "会员", "买家")),
)
TOPIC_ACTION_GROUPS = (
    ("分析", ("分析", "总结", "汇总", "概括", "归纳", "对比", "统计", "规律", "异常")),
    ("查询", ("查询", "查看", "查一下", "查下", "获取", "看看", "检索")),
    ("修改", ("新增", "修改", "更新", "保存", "删除", "同步")),
)

safe_ensure_schema()


@app.before_serving
async def _startup_scheduler():
    """应用启动时自动启动后台同步调度器，通过 SSE 广播进度"""
    global _STARTUP_BATCH_ID
    try:
        sched = get_scheduler()
        # 注入回调：每次同步完成时广播 SSE 事件
        sched.set_on_sync_complete(_on_scheduler_sync_done)
        await _start_scheduler()
        logger.info("Sync scheduler auto-started on app startup")
    except Exception:
        logger.exception("Failed to auto-start sync scheduler")


def _on_scheduler_sync_done(resource: str, result: dict):
    """调度器单资源同步完成回调 -> 广播 SSE 事件"""
    row_count = result.get("total_rows", result.get("row_count", 0)) if isinstance(result, dict) else 0
    _broadcast_sync_event({
        "type": "scheduler_sync_done",
        "resource": resource,
        "rows": row_count,
        "status": "ok" if (isinstance(result, dict) and result.get("ok")) else "failed",
    })


@app.after_serving
async def _shutdown_scheduler():
    """应用关闭时优雅停止后台同步调度器"""
    try:
        await _stop_scheduler()
        logger.info("Sync scheduler stopped on app shutdown")
    except Exception:
        logger.exception("Failed to stop sync scheduler")


def _json_default(obj):
    """JSON 序列化兜底：处理 Decimal、datetime 等不可直接序列化的类型"""
    try:
        # 检查是否是 Decimal 类型（避免直接 import，因为可能不存在）
        if type(obj).__name__ == 'Decimal':
            return float(obj)
    except (ValueError, TypeError):
        pass
    if hasattr(obj, 'isoformat'):
        return obj.isoformat()
    return str(obj)


def _compact_json(value, limit=160):
    if value in (None, "", [], {}):
        return ""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=_json_default)
    if len(text) > limit:
        return text[:limit - 3] + "..."
    return text


def _truncate_text(text, limit=280):
    text = (text or "").strip()
    if len(text) > limit:
        return text[:limit - 3] + "..."
    return text


def _normalize_chat_mode(raw_mode):
    mode = (raw_mode or "auto").strip().lower()
    if mode not in {"auto", "api", "chat"}:
        return "auto"
    return mode


def _set_no_cache_headers(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


async def _serve_frontend_dist(frontend_path=""):
    normalized_path = str(frontend_path or "").strip().lstrip("/")
    if normalized_path:
        file_path = FRONTEND_DIST_DIR / normalized_path
        if file_path.exists() and file_path.is_file():
            response = await make_response(await send_file(file_path))
            return _set_no_cache_headers(response)

    response = await make_response(await send_file(FRONTEND_INDEX_FILE))
    return _set_no_cache_headers(response)


def _cleanup_sessions():
    now = time.time()
    expired_ids = [
        session_id
        for session_id, state in SESSION_STORE.items()
        if now - state.get("updated_at", 0) > SESSION_TTL_SECONDS
    ]
    for session_id in expired_ids:
        SESSION_STORE.pop(session_id, None)


def _get_session_state(session_id):
    _cleanup_sessions()
    if session_id not in SESSION_STORE:
        loaded = safe_load_session_state(session_id)
        if isinstance(loaded, dict) and loaded:
            SESSION_STORE[session_id] = loaded
        else:
            SESSION_STORE[session_id] = {
                "updated_at": 0,
                "messages": [],
                "memory_notes": [],
                "topic_memory": {},
                "pending_api_selection": None,
                "pending_params_fill": None,
                "last_result_id": None,
                "current_result_ref": {},
                "recent_result": {},
            }
    state = SESSION_STORE[session_id]
    state["updated_at"] = time.time()
    return state


def _refresh_recent_result_from_db(session_id, session_state):
    if not session_id or not isinstance(session_state, dict):
        return session_state.get("recent_result", {}) if isinstance(session_state, dict) else {}
    payload = safe_load_recent_result_payload(session_id, last_result_id=session_state.get("last_result_id"))
    if isinstance(payload, dict) and payload:
        session_state["recent_result"] = payload
        if payload.get("api_result_id"):
            session_state["last_result_id"] = payload["api_result_id"]
        return payload
    return dict(session_state.get("recent_result") or {})


def _remember(session_state, note):
    note = _truncate_text(note, 220)
    if not note:
        return
    notes = [item for item in session_state.get("memory_notes", []) if item != note]
    notes.append(note)
    session_state["memory_notes"] = notes[-SESSION_MEMORY_MAX_ITEMS:]


def _normalize_int_id(value):
    try:
        return int(value)
    except Exception:
        return None


def _extract_topic_keywords(*texts):
    combined = " ".join([str(text or "") for text in texts if text]).strip()
    if not combined:
        return []
    lowered = combined.lower()
    keywords = []
    for label, aliases in TOPIC_KEYWORD_GROUPS:
        if any(str(alias or "").lower() in lowered for alias in aliases):
            keywords.append(label)
    return keywords


def _detect_topic_action(text):
    normalized = str(text or "").strip().lower()
    if not normalized:
        return ""
    for label, aliases in TOPIC_ACTION_GROUPS:
        if any(str(alias or "").lower() in normalized for alias in aliases):
            return label
    return ""


def _build_topic_subject(keywords, api_description="", api_url=""):
    ordered = [str(item).strip() for item in (keywords or []) if str(item).strip()]
    if "商品" in ordered and "供应商" in ordered:
        return "商品供应商关系"
    if len(ordered) >= 2:
        return "、".join(ordered[:2])
    if len(ordered) == 1:
        return ordered[0]
    if api_description:
        return _truncate_text(api_description, 40)
    if api_url:
        return api_url
    return ""


def _build_topic_memory_text(topic_memory):
    if not isinstance(topic_memory, dict):
        return ""
    subject = (topic_memory.get("subject") or "").strip()
    keywords = [str(item).strip() for item in (topic_memory.get("keywords") or []) if str(item).strip()]
    action = (topic_memory.get("action") or "").strip()
    goal = (topic_memory.get("last_user_goal") or "").strip()
    api_url = (topic_memory.get("api_url") or "").strip()
    if not subject and not keywords and not goal and not api_url:
        return ""
    parts = []
    if subject:
        parts.append(f"当前持续话题是 {subject}")
    if keywords:
        parts.append(f"围绕对象包括 {'、'.join(keywords[:6])}")
    if action:
        parts.append(f"当前主要动作是{action}")
    if goal:
        parts.append(f"最近用户目标是“{goal}”")
    if api_url:
        parts.append(f"关联接口是 {api_url}")
    return "；".join(parts) + "。后续若用户继续省略表达、追问、筛选、汇总或分析，优先沿着这个主题理解。"


def _update_topic_memory(session_state, user_input, response):
    current = session_state.get("topic_memory") or {}
    response = response if isinstance(response, dict) else {}
    selected_api = response.get("selected_api") or {}
    api_url = (response.get("api_url") or response.get("tool_name") or current.get("api_url") or "").strip()
    api_description = ""
    if isinstance(selected_api, dict):
        api_description = (selected_api.get("description") or "").strip()
    analysis = (response.get("analysis") or "").strip()
    route_type = (response.get("route_type") or current.get("route_type") or "").strip()

    new_keywords = _extract_topic_keywords(user_input, analysis, api_description, api_url)
    existing_keywords = [str(item).strip() for item in (current.get("keywords") or []) if str(item).strip()]

    if new_keywords and existing_keywords:
        overlap = set(new_keywords) & set(existing_keywords)
        if overlap:
            keywords = list(dict.fromkeys(existing_keywords + new_keywords))
        else:
            keywords = new_keywords
    else:
        keywords = new_keywords or existing_keywords

    if route_type in {"recent_result_followup", "context_chat"} and not new_keywords:
        keywords = keywords or existing_keywords

    action = _detect_topic_action(user_input) or _detect_topic_action(analysis) or current.get("action", "")
    subject = _build_topic_subject(keywords, api_description=api_description or current.get("api_description", ""), api_url=api_url)
    last_goal = _truncate_text(user_input or response.get("user_input", "") or current.get("last_user_goal", ""), 120)

    if not subject and not keywords and not last_goal and not api_url:
        return

    topic_memory = {
        "subject": subject,
        "keywords": keywords[:6],
        "action": action,
        "api_url": api_url,
        "api_description": _truncate_text(api_description or current.get("api_description", ""), 120),
        "last_user_goal": last_goal,
        "route_type": route_type,
        "updated_at": time.time(),
    }
    session_state["topic_memory"] = topic_memory
    topic_note = _build_topic_memory_text(topic_memory)
    if topic_note:
        _remember(session_state, topic_note)


def _build_assistant_memory_text(response):
    parts = []
    analysis = (response.get("analysis") or "").strip()
    route_type = (response.get("route_type") or "").strip()
    if analysis:
        if route_type in {"general_chat", "context_chat", "recent_result_followup"}:
            parts.append(f"助手回复：{_truncate_text(analysis, 260)}")
        else:
            parts.append(f"结果说明：{_truncate_text(analysis, 220)}")

    api_url = response.get("api_url") or response.get("tool_name") or ""
    if api_url:
        parts.append(f"调用接口：{api_url}")

    selected_api = response.get("selected_api") or {}
    if isinstance(selected_api, dict) and selected_api.get("description"):
        parts.append(f"接口含义：{selected_api.get('description')}")

    args_text = _compact_json(response.get("biz", {}), limit=260)
    if args_text:
        parts.append(f"请求参数：{args_text}")

    table_data = response.get("table_data") or {}
    rows = table_data.get("rows") if isinstance(table_data, dict) else []
    headers = table_data.get("headers") if isinstance(table_data, dict) else []
    if isinstance(headers, list) and headers:
        parts.append(f"结果字段：{'、'.join([str(item) for item in headers[:12]])}")
    if isinstance(rows, list) and rows:
        parts.append(f"结果条数：{len(rows)}")
        sample = _compact_json(rows[:3], limit=260)
        if sample:
            parts.append(f"结果样例：{sample}")

    # 缺参数场景：优先记录待补全信息
    if response.get("requires_user_input"):
        missing = response.get("missing_required_params") or []
        missing_names = [p.get("name", "") for p in missing if p.get("name")]
        if api_url and missing_names:
            parts.insert(0, f"等待补全 {api_url} 参数{'、'.join(missing_names)}")
        elif missing_names:
            parts.insert(0, f"等待补全参数{'、'.join(missing_names)}")

    return "；".join(parts) or "本轮已完成查询。"


def _build_assistant_transcript_text(response):
    if not isinstance(response, dict):
        return ""
    analysis = _truncate_text(response.get("analysis", ""), 900)
    if analysis:
        return analysis

    api_url = response.get("api_url") or response.get("tool_name") or ""
    if response.get("requires_user_input"):
        missing = response.get("missing_required_params") or []
        missing_names = [item.get("name", "") for item in missing if item.get("name")]
        if api_url and missing_names:
            return f"要继续调用 {api_url}，还缺少参数：{'、'.join(missing_names)}。"
        if missing_names:
            return f"还缺少这些必要参数：{'、'.join(missing_names)}。"
    if response.get("requires_api_selection"):
        return "我筛到多个可能相关的接口，等待你选择最匹配的一项。"
    if response.get("no_match_found"):
        return "这次在当前已加载的 API 文档里，还没有找到明确对应的可调用接口。"
    if api_url:
        return f"我已经处理了 {api_url} 相关请求。"
    return "我已经处理完这轮请求。"


def _is_empty_cell(value):
    if value in (None, "", [], {}):
        return True
    text = str(value).strip()
    return text == "" or text.lower() in {"null", "none", "nan"}


def _coerce_float(value):
    if value in (None, ""):
        return None
    text = str(value).strip()
    if not text:
        return None
    text = text.replace(",", "")
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group(0))
    except Exception:
        return None


def _parse_datetime_like(value):
    text = str(value or "").strip()
    if not text:
        return ""
    match = re.search(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?)?", text)
    if match:
        return match.group(0)
    return ""


def _build_result_insight_notes(response):
    response = response if isinstance(response, dict) else {}
    table_data = response.get("table_data") or {}
    if not isinstance(table_data, dict):
        return []
    headers = table_data.get("headers") or []
    rows = table_data.get("rows") or []
    if not isinstance(headers, list) or not isinstance(rows, list) or not rows:
        return []

    headers = [str(item).strip() for item in headers if str(item).strip()]
    dict_rows = [row for row in rows if isinstance(row, dict)]
    if not dict_rows:
        return []

    scanned_rows = dict_rows[:200]
    notes = []
    key_headers = []
    for keyword in ("名称", "编码", "编号", "状态", "创建时间", "时间", "日期", "店铺", "供应商", "仓库"):
        for header in headers:
            if keyword in header and header not in key_headers:
                key_headers.append(header)
    if not key_headers:
        key_headers = headers[:8]
    notes.append(f"上一轮结果共 {len(dict_rows)} 条；关键字段：{'、'.join(key_headers[:10])}。")

    categorical_candidates = []
    for header in headers:
        if any(term in header for term in ("名称", "状态", "类型", "店铺", "供应商", "仓库")):
            categorical_candidates.append(header)
    categorical_candidates = list(dict.fromkeys(categorical_candidates))[:4]
    for header in categorical_candidates:
        counts = {}
        for row in scanned_rows:
            value = row.get(header)
            if _is_empty_cell(value):
                continue
            text = str(value).strip()
            if not text or len(text) > 30:
                continue
            counts[text] = counts.get(text, 0) + 1
        if len(counts) >= 2:
            top_items = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:4]
            parts = [f"{name}×{count}" for name, count in top_items]
            notes.append(f"{header}分布（前{len(scanned_rows)}条）：{'，'.join(parts)}。")

    time_headers = [h for h in headers if ("时间" in h or "日期" in h)][:2]
    for header in time_headers:
        values = []
        for row in scanned_rows:
            parsed = _parse_datetime_like(row.get(header))
            if parsed:
                values.append(parsed)
        if values:
            values = sorted(values)
            notes.append(f"{header}范围（前{len(scanned_rows)}条）：{values[0]} ~ {values[-1]}。")

    empty_counts = []
    for header in headers[:30]:
        empty = 0
        for row in scanned_rows:
            if _is_empty_cell(row.get(header)):
                empty += 1
        if empty:
            empty_counts.append((header, empty))
    if empty_counts:
        empty_counts.sort(key=lambda item: (-item[1], item[0]))
        parts = [f"{name}空{count}" for name, count in empty_counts[:4]]
        notes.append(f"空值较多字段（前{len(scanned_rows)}条）：{'，'.join(parts)}。")

    numeric_headers = [h for h in headers if any(term in h for term in ("数量", "金额", "成本", "价格", "价", "数"))][:2]
    for header in numeric_headers:
        values = []
        for row in scanned_rows:
            num = _coerce_float(row.get(header))
            if isinstance(num, float):
                values.append(num)
        if len(values) >= 3:
            notes.append(f"{header}范围（前{len(scanned_rows)}条）：{min(values):g} ~ {max(values):g}。")

    return notes[:6]


def _build_recent_result_snapshot(response):
    if not isinstance(response, dict):
        return {}
    table_data = response.get("table_data") or {}
    headers = table_data.get("headers") if isinstance(table_data, dict) else []
    rows = table_data.get("rows") if isinstance(table_data, dict) else []
    api_url = response.get("api_url", "")
    tool_name = response.get("tool_name", "")
    biz = response.get("biz", {}) if isinstance(response.get("biz"), dict) else {}
    if not api_url and not tool_name and not headers and not rows and not biz:
        return {}
    return {
        "user_input": _truncate_text(response.get("user_input", ""), 300),
        "api_url": api_url,
        "tool_name": tool_name,
        "route_type": response.get("route_type", ""),
        "analysis": _truncate_text(response.get("analysis", ""), 500),
        "biz": biz,
        "result_reference": response.get("result_reference", {}) if isinstance(response.get("result_reference"), dict) else {},
        "result_query_trace": response.get("result_query_trace", {}) if isinstance(response.get("result_query_trace"), dict) else {},
        "result_compare": response.get("result_compare", {}) if isinstance(response.get("result_compare"), dict) else {},
        "total_rows": len(rows) if isinstance(rows, list) else 0,
        "table_data": {
            "headers": headers if isinstance(headers, list) else [],
            "rows": rows if isinstance(rows, list) else [],
            "analysis": response.get("table_data", {}).get("analysis") if isinstance(response.get("table_data"), dict) else [],
        },
    }


def _build_result_reference_meta(reference_result, resolved_reference=None, session_state=None):
    reference_result = reference_result if isinstance(reference_result, dict) else {}
    resolved_reference = resolved_reference if isinstance(resolved_reference, dict) else {}
    session_state = session_state if isinstance(session_state, dict) else {}
    result_reference = reference_result.get("result_reference", {}) if isinstance(reference_result.get("result_reference"), dict) else {}
    active_result_id = reference_result.get("api_result_id") or resolved_reference.get("api_result_id")
    last_result_id = session_state.get("last_result_id")
    payload = {
        "active_result_id": active_result_id,
        "source_result_id": result_reference.get("source_result_id"),
        "root_result_id": result_reference.get("root_result_id") or active_result_id,
        "quoted_message_id": resolved_reference.get("message_id"),
        "quoted_api_result_id": resolved_reference.get("api_result_id"),
        "comparison_result_id": resolved_reference.get("comparison_result_id"),
        "reference_mode": resolved_reference.get("relation_type") or result_reference.get("reference_mode") or "latest",
        "is_explicit_reference": bool(resolved_reference.get("api_result_id") or resolved_reference.get("message_id")),
        "api_path": reference_result.get("api_url") or reference_result.get("tool_name") or "",
        "tool_name": reference_result.get("tool_name") or "",
        "row_count": reference_result.get("total_rows") if isinstance(reference_result.get("total_rows"), int) else 0,
    }
    if last_result_id and last_result_id != active_result_id and not payload.get("comparison_result_id"):
        payload["comparison_result_id"] = last_result_id
    return payload


def _attach_result_compare(response, reference_result=None):
    response = response if isinstance(response, dict) else {}
    reference_result = reference_result if isinstance(reference_result, dict) else {}
    comparison_result = reference_result.get("comparison_result") if isinstance(reference_result.get("comparison_result"), dict) else {}
    if response.get("table_data") and reference_result.get("table_data"):
        response_rows = ((response.get("table_data") or {}).get("rows") or []) if isinstance(response.get("table_data"), dict) else []
        compare_payload = build_result_compare_payload(
            {
                **response,
                "total_rows": len(response_rows),
            },
            reference_result,
        )
        if compare_payload:
            response["result_compare"] = compare_payload
            return
    if reference_result and comparison_result:
        compare_payload = build_result_compare_payload(reference_result, comparison_result)
        if compare_payload:
            response["result_compare"] = compare_payload


def _resolve_request_result_reference(session_id, session_state, payload, user_input):
    session_state = session_state if isinstance(session_state, dict) else {}
    quoted_api_result_id = _normalize_int_id(payload.get("quoted_api_result_id"))
    quoted_message_id = _normalize_int_id(payload.get("quoted_message_id"))
    quoted_reference = payload.get("quoted_reference") if isinstance(payload.get("quoted_reference"), dict) else {}
    if not quoted_api_result_id:
        quoted_api_result_id = _normalize_int_id(quoted_reference.get("quoted_api_result_id"))
    if not quoted_message_id:
        quoted_message_id = _normalize_int_id(quoted_reference.get("quoted_message_id"))

    if quoted_api_result_id or quoted_message_id:
        resolved = safe_resolve_result_reference(
            session_id,
            quoted_api_result_id=quoted_api_result_id,
            quoted_message_id=quoted_message_id,
        )
        if isinstance(resolved, dict) and isinstance(resolved.get("payload"), dict):
            return resolved

    active_ref = session_state.get("current_result_ref") or {}
    active_result_id = _normalize_int_id(active_ref.get("api_result_id"))
    followup_terms = ("继续", "刚才", "上一个", "这个", "那个", "再", "筛", "过滤", "排序", "统计", "对比", "展开", "看")
    if active_result_id and any(term in (user_input or "") for term in followup_terms):
        payload = safe_load_result_payload_by_id(session_id, active_result_id)
        if isinstance(payload, dict) and payload:
            return {
                "payload": payload,
                "api_result_id": active_result_id,
                "message_id": active_ref.get("message_id"),
                "relation_type": active_ref.get("reference_mode") or "active_target",
                "source_result_id": active_ref.get("source_result_id"),
                "root_result_id": active_ref.get("root_result_id") or active_result_id,
                "comparison_result_id": active_ref.get("comparison_result_id"),
            }
    return None


def _update_session_memory(session_id, session_state, user_input, response, request_id="", request_context=None):
    messages = session_state.setdefault("messages", [])
    messages.append({"role": "user", "content": _truncate_text(user_input, 300)})
    messages.append({"role": "assistant", "content": _build_assistant_transcript_text(response)})
    session_state["messages"] = messages[-SESSION_HISTORY_MAX_MESSAGES:]
    session_state["updated_at"] = time.time()

    assistant_memory = _build_assistant_memory_text(response)
    if assistant_memory:
        _remember(session_state, assistant_memory)

    if any(keyword in (user_input or "") for keyword in ("所有", "全部", "全量")):
        _remember(session_state, "用户近期倾向查询全量数据，若接口文档存在 page_size 最大值则优先按最大值请求。")

    api_url = response.get("api_url") or response.get("tool_name") or ""
    if api_url:
        _remember(session_state, f"最近一次成功匹配的接口是 {api_url}。")

    if response.get("requires_user_input") and api_url:
        missing = response.get("missing_required_params") or []
        missing_names = [p.get("name", "") for p in missing if p.get("name")]
        if missing_names:
            _remember(session_state, f"上一轮尝试调用 {api_url}，但缺少参数 {'、'.join(missing_names)}，等待用户补充。")

    biz_text = _compact_json(response.get("biz", {}), limit=180)
    if biz_text:
        _remember(session_state, f"最近一次查询参数为 {biz_text}。")

    recent_snapshot = _build_recent_result_snapshot(response)
    if recent_snapshot:
        session_state["recent_result"] = recent_snapshot
        headers = recent_snapshot.get("table_data", {}).get("headers", [])
        if headers:
            _remember(session_state, f"上一轮结果可继续追问这些字段：{'、'.join([str(item) for item in headers[:12]])}。")
        for note in _build_result_insight_notes(response):
            _remember(session_state, note)
    elif isinstance(request_context, dict) and request_context.get("quoted_api_result_id"):
        session_state["current_result_ref"] = {
            "api_result_id": request_context.get("quoted_api_result_id"),
            "message_id": request_context.get("quoted_message_id"),
            "reference_mode": request_context.get("reference_mode") or "explicit_result",
            "source_result_id": request_context.get("source_result_id"),
            "root_result_id": request_context.get("root_result_id") or request_context.get("quoted_api_result_id"),
            "comparison_result_id": request_context.get("comparison_result_id"),
        }

    _update_topic_memory(session_state, user_input, response)
    persist_result = safe_persist_turn(
        session_id,
        session_state,
        user_input,
        response,
        _build_assistant_transcript_text(response),
        request_id=request_id,
        request_context=request_context,
    )
    if persist_result and persist_result.get("api_result_id"):
        session_state["last_result_id"] = persist_result["api_result_id"]
        if isinstance(session_state.get("recent_result"), dict):
            session_state["recent_result"]["api_result_id"] = persist_result["api_result_id"]
            session_state.setdefault("recent_result", {}).setdefault("result_reference", {})
            if isinstance(session_state["recent_result"].get("result_reference"), dict):
                session_state["recent_result"]["result_reference"]["active_result_id"] = persist_result["api_result_id"]
                session_state["recent_result"]["result_reference"].setdefault("root_result_id", persist_result["api_result_id"])
        reference_meta = response.get("result_reference", {}) if isinstance(response.get("result_reference"), dict) else {}
        session_state["current_result_ref"] = {
            "api_result_id": persist_result["api_result_id"],
            "message_id": persist_result.get("assistant_message_id"),
            "reference_mode": "latest",
            "source_result_id": reference_meta.get("quoted_api_result_id") or reference_meta.get("source_result_id"),
            "root_result_id": reference_meta.get("root_result_id") or persist_result["api_result_id"],
            "comparison_result_id": reference_meta.get("comparison_result_id"),
        }
        logger.info("session %s persisted with api_result_id=%s", session_id, persist_result["api_result_id"])
    return persist_result


def _build_conversation_context(session_state):
    return list(session_state.get("messages", []))


def _build_memory_notes(session_id, session_state, user_input=""):
    return build_memory_prompt_notes(
        session_id,
        session_state=session_state,
        user_input=user_input,
    )


def _resolve_selected_api(session_state, payload, user_input):
    selection = payload.get("api_selection")
    pending = session_state.get("pending_api_selection") or {}
    if not isinstance(selection, dict):
        return user_input, {}

    selected_name = (selection.get("name") or "").strip()
    selected_api_path = (selection.get("api_path") or "").strip()
    selected_description = (selection.get("description") or "").strip()
    candidates = pending.get("candidates") or []
    matched = next(
        (
            item for item in candidates
            if item.get("name") == selected_name and item.get("api_path") == selected_api_path
        ),
        None,
    )
    if not matched and candidates:
        matched = next(
            (
                item for item in candidates
                if item.get("api_path") == selected_api_path or item.get("name") == selected_name or (
                    selected_description and selected_description == (item.get("description") or "").strip()
                )
            ),
            None,
        )
    if not matched and (selected_api_path or selected_name):
        matched = _find_api_meta(api_path=selected_api_path, func_name=selected_name)

    if not matched and (selected_api_path or selected_name):
        matched = {
            "name": selected_name,
            "api_path": selected_api_path,
            "description": selection.get("description", ""),
        }

    if not matched and selected_api_path:
        matched = {
            "name": selected_name,
            "api_path": selected_api_path,
            "description": selected_description,
        }

    if not matched:
        return user_input, {}

    original_query = (pending.get("original_query") or "").strip() or user_input
    return original_query, {
        "name": matched.get("name", ""),
        "api_path": matched.get("api_path", ""),
        "description": matched.get("description", ""),
        "user_selected": True,
        "force_selected": True,
    }


@app.route("/", methods=["GET"])
async def index():
    if FRONTEND_INDEX_FILE.exists():
        return await _serve_frontend_dist()
    response = await make_response(await render_template("index.html", model_name=OLLAMA_MODEL))
    return _set_no_cache_headers(response)


@app.route("/legacy", methods=["GET"])
async def legacy_index():
    response = await make_response(await render_template("index.html", model_name=OLLAMA_MODEL))
    return _set_no_cache_headers(response)


@app.route("/chat", methods=["POST"])
async def chat():
    payload = await request.get_json(silent=True) or {}
    user_input = (payload.get("message") or "").strip()
    chat_mode = _normalize_chat_mode(payload.get("chat_mode"))
    force_api_selection = bool(payload.get("force_api_selection"))
    explicit_api_selection = isinstance(payload.get("api_selection"), dict)
    if force_api_selection or explicit_api_selection:
        chat_mode = "api"
    request_id = (payload.get("request_id") or "").strip() or str(uuid.uuid4())
    session_id = (payload.get("session_id") or "").strip() or request_id

    if not user_input:
        error_payload = {"type": "error", "message": "请输入查询内容"}
        response = Response(
            json.dumps(error_payload, ensure_ascii=False) + "\n",
            mimetype="application/x-ndjson",
        )
        return _set_no_cache_headers(response)

    @stream_with_context
    async def generate():
        event_queue = asyncio.Queue()
        sentinel = object()
        session_state = _get_session_state(session_id)
        conversation_context = _build_conversation_context(session_state)
        memory_notes = _build_memory_notes(session_id, session_state, user_input=user_input)
        recent_result = _refresh_recent_result_from_db(session_id, session_state)
        resolved_reference = _resolve_request_result_reference(session_id, session_state, payload, user_input)
        if isinstance(resolved_reference, dict) and isinstance(resolved_reference.get("payload"), dict):
            recent_result = resolved_reference.get("payload") or recent_result
            session_state["current_result_ref"] = {
                "api_result_id": resolved_reference.get("api_result_id"),
                "message_id": resolved_reference.get("message_id"),
                "reference_mode": resolved_reference.get("relation_type") or "explicit_result",
                "source_result_id": resolved_reference.get("source_result_id"),
                "root_result_id": resolved_reference.get("root_result_id") or resolved_reference.get("api_result_id"),
                "comparison_result_id": resolved_reference.get("comparison_result_id"),
            }
        explicit_api_selection = isinstance(payload.get("api_selection"), dict)
        if chat_mode == "chat":
            effective_user_input, selected_api = user_input, {}
        else:
            effective_user_input, selected_api = _resolve_selected_api(session_state, payload, user_input)

        force_api_selection = bool(payload.get("force_api_selection"))
        if chat_mode == "api" and explicit_api_selection and selected_api:
            # Once the user explicitly picks an API card, execute deterministically
            # against that API and avoid inheriting stale chat/result context from
            # earlier turns in the same session.
            conversation_context = []
            memory_notes = []
            recent_result = {}
            force_api_selection = True
            session_state["pending_api_selection"] = {
                "original_query": effective_user_input,
                "candidates": [selected_api],
            }

        pending_fill = session_state.get("pending_params_fill")
        if force_api_selection and selected_api:
            conversation_context = []
            memory_notes = []
            recent_result = {}
            session_state["pending_api_selection"] = {
                "original_query": effective_user_input,
                "candidates": [selected_api],
            }
        if chat_mode != "chat" and pending_fill and not selected_api:
            if should_resume_pending_param_fill(
                user_input,
                missing_required_params=pending_fill.get("missing_params", []),
            ):
                effective_user_input = f"{pending_fill.get('original_query', '')} {user_input}".strip()
                pending_api_url = pending_fill.get("api_url", "")
                pending_tool_name = pending_fill.get("tool_name", "")
                if pending_api_url:
                    selected_api = {
                        "name": pending_tool_name,
                        "api_path": pending_api_url,
                        "description": "",
                        "missing_required_params": pending_fill.get("missing_params", []),
                    }
                session_state["pending_params_fill"] = None
            else:
                # A clearly new question should not inherit the previous
                # "waiting for params" state.
                session_state["pending_params_fill"] = None

        async def callback(event):
            await event_queue.put(event)

        async def worker():
            try:
                response = await stream_user_query(
                    effective_user_input,
                    callback,
                    conversation_context=conversation_context,
                    memory_notes=memory_notes,
                    recent_result=recent_result,
                    selected_api=selected_api,
                    force_mode=chat_mode,
                )
                response["result_reference"] = _build_result_reference_meta(
                    recent_result,
                    resolved_reference=resolved_reference,
                    session_state=session_state,
                )
                _attach_result_compare(response, reference_result=recent_result)
                if response.get("requires_api_selection"):
                    session_state["pending_api_selection"] = {
                        "original_query": effective_user_input,
                        "candidates": response.get("api_candidates", []),
                    }
                else:
                    session_state["pending_api_selection"] = None

                if response.get("requires_user_input") and response.get("api_url"):
                    session_state["pending_params_fill"] = {
                        "original_query": effective_user_input,
                        "api_url": response.get("api_url", ""),
                        "tool_name": response.get("tool_name", ""),
                        "missing_params": response.get("missing_required_params", []),
                    }
                else:
                    session_state["pending_params_fill"] = None

                persist_result = _update_session_memory(
                    session_id,
                    session_state,
                    user_input or effective_user_input,
                    response,
                    request_id=request_id,
                    request_context=response.get("result_reference", {}),
                )
                if persist_result:
                    await event_queue.put({
                        "type": "persisted",
                        "request_id": request_id,
                        "assistant_message_id": persist_result.get("assistant_message_id"),
                        "user_message_id": persist_result.get("user_message_id"),
                        "api_result_id": persist_result.get("api_result_id"),
                        "result_reference": response.get("result_reference", {}),
                    })
            except Exception as e:
                await event_queue.put({"type": "error", "message": f"服务异常: {e}"})
            finally:
                await event_queue.put(sentinel)

        task = asyncio.create_task(worker())
        ACTIVE_TASKS[request_id] = task

        try:
            while True:
                event = await event_queue.get()
                if event is sentinel:
                    break
                event = dict(event)
                event.setdefault("request_id", request_id)
                if event.get("type") == "final":
                    event["response"] = dict(event.get("response", {}))
                yield (json.dumps(event, ensure_ascii=False, default=_json_default) + "\n").encode("utf-8")
        except asyncio.CancelledError:
            task.cancel()
        except GeneratorExit:
            task.cancel()
        finally:
            ACTIVE_TASKS.pop(request_id, None)

    response = Response(generate(), mimetype="application/x-ndjson")
    response.timeout = None
    return _set_no_cache_headers(response)


@app.route("/sessions", methods=["GET"])
async def list_sessions():
    limit_raw = (request.args.get("limit") or "").strip()
    try:
        limit = int(limit_raw) if limit_raw else 50
    except Exception:
        limit = 50
    sessions = safe_list_chat_sessions(limit=max(1, min(limit, 200)))
    return {"items": sessions}


@app.route("/sessions/<session_id>", methods=["GET"])
async def session_detail(session_id):
    detail = safe_get_session_detail(session_id)
    if not detail:
        return {"error": "session not found"}, 404
    state = _get_session_state(session_id)
    recent_result = _refresh_recent_result_from_db(session_id, state)
    detail["recent_result"] = recent_result or {}
    return detail


@app.route("/sessions/<session_id>", methods=["PATCH"])
async def rename_session(session_id):
    payload = await request.get_json(silent=True) or {}
    title = (payload.get("title") or "").strip()
    if not title:
        return {"error": "title is required"}, 400
    result = safe_rename_chat_session(session_id, title)
    if not result:
        return {"error": "session not found"}, 404
    return {"ok": True, "item": result}


@app.route("/sessions/<session_id>", methods=["DELETE"])
async def delete_session(session_id):
    deleted = safe_delete_chat_session(session_id)
    if not deleted:
        return {"error": "session not found"}, 404
    SESSION_STORE.pop(session_id, None)
    return {"ok": True}


@app.route("/cancel", methods=["POST"])
async def cancel():
    payload = await request.get_json(silent=True) or {}
    request_id = (payload.get("request_id") or "").strip()
    task = ACTIVE_TASKS.get(request_id)
    if task and not task.done():
        task.cancel()
        return {"ok": True}
    return {"ok": False}


@app.route("/admin/sync", methods=["POST"])
async def admin_sync():
    payload = await request.get_json(silent=True) or {}
    resource = (payload.get("resource") or "").strip()
    if not resource:
        return {"error": "resource is required"}, 400
    task_id = uuid.uuid4().hex
    SYNC_TASKS[task_id] = {"status": "running", "resource": resource, "started_at": time.time()}

    async def worker():
        try:
            from jst_sync_service import run_sync

            result = await run_sync(resource, payload)
            SYNC_TASKS[task_id] = {
                "status": "done",
                "resource": resource,
                "finished_at": time.time(),
                "result": result,
            }
        except Exception as e:
            SYNC_TASKS[task_id] = {
                "status": "error",
                "resource": resource,
                "finished_at": time.time(),
                "error": str(e),
            }

    asyncio.create_task(worker())
    return {"ok": True, "task_id": task_id}


@app.route("/admin/sync/<task_id>", methods=["GET"])
async def admin_sync_status(task_id):
    item = SYNC_TASKS.get(task_id)
    if not item:
        return {"error": "not found"}, 404
    return {"ok": True, "task_id": task_id, "item": item}


# ---- 调度器管理 API ----

@app.route("/admin/scheduler/status", methods=["GET"])
async def scheduler_status():
    """查看调度器状态及所有资源的同步进度"""
    from sync_scheduler import SYNC_INTERVALS
    sched = get_scheduler()
    status = sched.get_all_status()
    agg_status = sched.aggregate_status()
    # 始终返回全部配置资源，确保前端表格完整
    all_status = {}
    for res in sorted(SYNC_INTERVALS.keys()):
        all_status[res] = status.get(res, {"running": False, "paused": True})
    return {
        "resources": all_status,
        "running": sched.running,
        "started_at": sched.started_at,
        "aggregate_status": agg_status,
    }


@app.route("/admin/sync/live", methods=["GET"])
async def admin_sync_live():
    """实时同步心跳 + 最新写入的数据样本"""
    from db import session_scope
    from jst_sync_service import JstSyncJob
    from jst_models.sync import JstSyncCheckpoint
    from datetime import datetime, timedelta
    from sqlalchemy import text as st

    total_rows = 0
    info = "等待首次同步..."
    sample = ""

    try:
        with session_scope() as s:
            r = s.execute(st("SELECT SUM(TABLE_ROWS) FROM information_schema.TABLES WHERE TABLE_SCHEMA='db_jushuitan' AND TABLE_NAME LIKE 't_jst_%'")).scalar()
            if r: total_rows = int(r)

            # 最新checkpoint
            cp = s.query(JstSyncCheckpoint).order_by(JstSyncCheckpoint.updated_at.desc()).first()
            if cp:
                ts = cp.updated_at.strftime("%H:%M:%S") if cp.updated_at else "?"
                cur = cp.cursor_datetime.strftime("%m-%d %H:%M") if cp.cursor_datetime else "?"
                info = f"[{ts}] {cp.resource} 同步到 {cur}"

            # 采样最新数据：查最近更新的3个checkpoint，从对应表取一行
            cps = s.query(JstSyncCheckpoint).order_by(JstSyncCheckpoint.updated_at.desc()).limit(3).all()
            samples = []
            for c in cps:
                tbl = f"t_jst_{c.resource}"
                try:
                    row = s.execute(st(f"SELECT * FROM `{tbl}` LIMIT 1")).fetchone()
                    if row:
                        keys = [k for k in row._mapping.keys() if not k.startswith('_')]
                        vals = []
                        for k in keys[:3]:
                            v = row._mapping[k]
                            if v is not None and str(v).strip():
                                sv = str(v)[:25]
                                vals.append(f"{sv}")
                        if vals:
                            samples.append(f"{c.resource}({'|'.join(vals[:2])})")
                except Exception:
                    pass
            if samples:
                sample = "  ".join(samples)

            running = s.query(JstSyncJob).filter(JstSyncJob.status == "running").count()
            cutoff = datetime.now() - timedelta(seconds=120)
            recent_ok = s.query(JstSyncCheckpoint).filter(JstSyncCheckpoint.last_success_at >= cutoff).count()
            total = s.query(JstSyncCheckpoint).count()

            if running == 0 and recent_ok >= total and total > 0:
                info = "✅ 本轮同步完成 — " + info
            elif running > 0:
                info += f" | {running}个运行中"
            else:
                info += f" | 空闲 ({recent_ok}/{total}已同步)"
    except Exception:
        pass

    return {"total_rows": total_rows, "info": info, "sample": sample}


@app.route("/admin/scheduler/pause-all", methods=["POST"])
async def scheduler_pause_all():
    """暂停所有正在运行的同步"""
    from sync_scheduler import pause_all_syncs
    count = pause_all_syncs()
    return {"ok": True, "paused": count}


@app.route("/admin/aggregates/pause", methods=["POST"])
async def aggregates_pause():
    """取消所有正在运行的聚合操作"""
    from sync_scheduler import cancel_aggregate_operations, get_aggregate_operation_status
    count = cancel_aggregate_operations()
    status = get_aggregate_operation_status()
    return {"ok": True, "cancelled": count, "status": status}


@app.route("/admin/aggregates/status", methods=["GET"])
async def aggregates_status():
    """获取聚合操作状态"""
    from sync_scheduler import get_aggregate_operation_status
    return get_aggregate_operation_status()


@app.route("/admin/scheduler/status-old", methods=["GET"])
async def scheduler_status_raw():
    """查看调度器状态"""
    sched = get_scheduler()
    return {
        "running": sched.running,
        "started_at": sched.started_at,
        "resources": sched.get_all_status(),
    }


@app.route("/admin/scheduler/pause/<resource>", methods=["POST"])
async def scheduler_pause(resource):
    """暂停某资源的定时同步"""
    sched = get_scheduler()
    sched.pause(resource)
    return {"ok": True, "resource": resource, "action": "paused"}


@app.route("/admin/scheduler/resume/<resource>", methods=["POST"])
async def scheduler_resume(resource):
    """恢复某资源的定时同步"""
    sched = get_scheduler()
    sched.resume(resource)
    return {"ok": True, "resource": resource, "action": "resumed"}


@app.route("/admin/scheduler/trigger/<resource>", methods=["POST"])
async def scheduler_trigger(resource):
    """立即触发某资源的同步（异步，不等待完成）。?force=1 强制取消旧任务"""
    from quart import request as req
    force = req.args.get("force", "0") == "1"
    sched = get_scheduler()
    ok = sched.trigger_now(resource, force=force)
    return {"ok": ok, "resource": resource, "force": force}


# ---- 全量同步/校准 API ----

@app.route("/admin/sync/bootstrap/<resource>", methods=["POST"])
async def admin_bootstrap(resource):
    """对指定资源触发全量引导同步"""
    payload = await request.get_json(silent=True) or {}
    task_id = uuid.uuid4().hex
    SYNC_TASKS[task_id] = {"status": "bootstrap_running", "resource": resource, "started_at": time.time()}

    async def worker():
        try:
            from sync_bootstrap import bootstrap_resource
            result = await bootstrap_resource(resource, **payload)
            SYNC_TASKS[task_id] = {
                "status": "done",
                "resource": resource,
                "finished_at": time.time(),
                "result": result,
            }
        except Exception as e:
            SYNC_TASKS[task_id] = {
                "status": "error",
                "resource": resource,
                "finished_at": time.time(),
                "error": str(e),
            }

    asyncio.create_task(worker())
    return {"ok": True, "task_id": task_id, "resource": resource}


# ---- 批量同步 API ----

BATCH_TASKS: dict[str, dict[str, Any]] = {}
_SYNC_EVENT_QUEUES: list[asyncio.Queue] = []
_STARTUP_BATCH_ID: str | None = None


def _broadcast_sync_event(event: dict[str, Any]) -> None:
    """向所有 SSE 监听者广播同步事件"""
    dead_queues = []
    for q in _SYNC_EVENT_QUEUES:
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            dead_queues.append(q)
    for q in dead_queues:
        try:
            _SYNC_EVENT_QUEUES.remove(q)
        except ValueError:
            pass


# 批量操作时的资源执行顺序：核心业务表优先，参考数据表延后
_BATCH_RESOURCE_ORDER = [
    # 先跑轻量基础数据（秒级完成）
    "shop", "supplier", "category", "logistics_company", "wms_partner", "company_user",
    "sku", "item", "combine_sku", "skumap", "item_sku_up", "bom", "supplier_sku",
    "cb_channel", "cb_item_declare", "drp_partner",
    # 再跑高频核心（数据量大但最重要）
    "order", "order_archive", "inventory", "aftersale", "aftersale_archive", "outbound", "outbound_archive",
    # 中频业务
    "purchasein", "purchase", "allocate", "logistic", "logistic_archive",
    "otherinout", "aftersale_received", "inventory_count",
    "order_action_log", "purchaseout", "purchase_booking", "manufacture",
    "pack_inventory", "produced_batch",
    # 低频
    "cb_order", "cb_refund", "as_express_register", "allocate_fee",
    "sku_history_cost_price",
]


def _iter_batch_resources() -> list[str]:
    """获取所有应参与批量操作的资源列表"""
    from sync_scheduler import SYNC_INTERVALS
    ordered = [r for r in _BATCH_RESOURCE_ORDER if r in SYNC_INTERVALS]
    remaining = [r for r in sorted(SYNC_INTERVALS) if r not in _BATCH_RESOURCE_ORDER]
    return ordered + remaining


async def _batch_worker(batch_id: str, mode: str):
    """后台执行批量同步（并行，每批5个资源同时跑），实时广播进度事件"""
    resources = _iter_batch_resources()
    results_list = []
    BATCH_TASKS[batch_id] = {
        "batch_id": batch_id,
        "mode": mode,
        "total": len(resources),
        "completed": 0,
        "total_rows": 0,
        "current_resource": "",
        "running": True,
        "results": results_list,
    }
    _broadcast_sync_event({
        "type": "batch_start",
        "batch_id": batch_id,
        "mode": mode,
        "total": len(resources),
        "resources": resources,
    })

    sem = asyncio.Semaphore(20)  # 最多12个资源并行

    async def _run_one(resource):
        entry = {"resource": resource, "status": "running"}
        results_list.append(entry)
        BATCH_TASKS[batch_id]["current_resource"] = resource
        _broadcast_sync_event({
            "type": "resource_start",
            "batch_id": batch_id,
            "resource": resource,
            "completed": BATCH_TASKS[batch_id]["completed"],
            "total": len(resources),
            "total_rows": BATCH_TASKS[batch_id]["total_rows"],
        })
        async with sem:
            rows = 0
            for attempt in range(3):
                try:
                    if mode == "bootstrap":
                        from sync_bootstrap import bootstrap_resource
                        result = await bootstrap_resource(resource)
                    else:
                        from jst_sync_service import run_sync
                        result = await run_sync(resource, {})
                    entry["status"] = "ok" if result.get("ok") else "failed"
                    rows = result.get("row_count", 0) or 0
                    entry["rows"] = rows
                    entry["error"] = str(result.get("last_error") or "")[:120]
                    break
                except Exception as e:
                    err_str = str(e)
                    if "180" in err_str or "timestamp" in err_str.lower() and attempt < 2:
                        await asyncio.sleep(3 * (attempt + 1))  # 递增退避
                        continue
                    entry["status"] = "error"
                    entry["error"] = err_str[:200]
                    break
            BATCH_TASKS[batch_id]["completed"] += 1
            BATCH_TASKS[batch_id]["total_rows"] += rows
        completed = BATCH_TASKS[batch_id]["completed"]
        _broadcast_sync_event({
            "type": "resource_done",
            "batch_id": batch_id,
            "resource": resource,
            "status": entry["status"],
            "rows": rows,
            "completed": completed,
            "total": len(resources),
            "total_rows": BATCH_TASKS[batch_id]["total_rows"],
        })

    tasks = [asyncio.create_task(_run_one(r)) for r in resources]
    await asyncio.gather(*tasks)
    BATCH_TASKS[batch_id]["running"] = False
    _broadcast_sync_event({
        "type": "batch_done",
        "batch_id": batch_id,
        "mode": mode,
        "total": len(resources),
        "completed": BATCH_TASKS[batch_id]["completed"],
        "total_rows": BATCH_TASKS[batch_id]["total_rows"],
    })


@app.route("/admin/scheduler/bootstrap-all", methods=["POST"])
async def admin_bootstrap_all():
    """全部资源全量同步（从2020年开始时间分片）"""
    batch_id = uuid.uuid4().hex[:12]
    asyncio.create_task(_batch_worker(batch_id, "bootstrap"))
    return {"ok": True, "batch_id": batch_id, "mode": "bootstrap"}


@app.route("/admin/scheduler/sync-all", methods=["POST"])
async def admin_sync_all():
    """全部资源增量同步（最近7天变更）"""
    batch_id = uuid.uuid4().hex[:12]
    asyncio.create_task(_batch_worker(batch_id, "sync"))
    return {"ok": True, "batch_id": batch_id, "mode": "sync"}


@app.route("/admin/scheduler/batch-status/<batch_id>", methods=["GET"])
async def admin_batch_status(batch_id):
    """查询批量同步进度"""
    info = BATCH_TASKS.get(batch_id)
    if info is None:
        return {"ok": False, "error": "batch not found"}, 404
    return {"ok": True, **info}


@app.route("/admin/scheduler/batch-running", methods=["GET"])
async def admin_batch_running():
    """获取当前正在运行的批量任务列表"""
    running = []
    for batch_id, info in BATCH_TASKS.items():
        if info.get("running"):
            running.append({"batch_id": batch_id, "mode": info.get("mode", "unknown"), "total": info.get("total", 0), "completed": info.get("completed", 0)})
    return {"ok": True, "batches": running}


# ---- 同步进度 SSE 实时推送 ----

@app.route("/admin/sync/stream", methods=["GET"])
async def sync_stream():
    """SSE 端点：实时推送同步进度事件"""
    queue: asyncio.Queue = asyncio.Queue(maxsize=256)
    _SYNC_EVENT_QUEUES.append(queue)

    async def event_generator():
        try:
            # 首先推送调度器全量状态（包含所有资源的同步进度 + 最近行数）
            # 展示全部配置资源（不仅仅是调度器中运行的）
            from sync_scheduler import SYNC_INTERVALS
            sched = get_scheduler()
            sched_status = sched.get_all_status()

            resource_row_counts = {}
            try:
                from db import get_engine
                from sqlalchemy import text as sa_text
                engine = get_engine()
                with engine.connect() as conn:
                    rows_result = conn.execute(sa_text(
                        "SELECT resource, row_count FROM t_jst_sync_job "
                        "WHERE status = 'succeeded' AND id IN ("
                        "  SELECT MAX(id) FROM t_jst_sync_job WHERE status = 'succeeded' GROUP BY resource"
                        ")"
                    )).fetchall()
                    for r in rows_result:
                        resource_row_counts[r[0]] = r[1] or 0
            except Exception:
                pass

            resources_state = []
            for res_name in sorted(SYNC_INTERVALS.keys()):
                res_info = sched_status.get(res_name, {}) if sched_status else {}
                resources_state.append({
                    "resource": res_name,
                    "running": res_info.get("running", False),
                    "last_success": res_info.get("last_success"),
                    "last_error": res_info.get("last_error", ""),
                    "total_runs": res_info.get("total_runs", 0),
                    "total_successes": res_info.get("total_successes", 0),
                    "last_row_count": resource_row_counts.get(res_name, 0),
                })
            if resources_state:
                yield f"data: {json.dumps({'type': 'scheduler_init', 'resources': resources_state}, ensure_ascii=False)}\n\n"

            # 推送聚合引导进度
            try:
                from db import get_engine
                from sqlalchemy import text as sa_text
                engine = get_engine()
                with engine.connect() as agg_conn:
                    agg_rows = agg_conn.execute(sa_text(
                        "SELECT resource, status, completed_slices, total_slices, total_rows, error_msg "
                        "FROM t_aggregate_bootstrap_progress"
                    )).fetchall()
                    agg_state = []
                    seen_resources = set()
                    for ar in agg_rows:
                        seen_resources.add(ar[0])
                        agg_state.append({
                            "resource": ar[0], "status": ar[1],
                            "completed_slices": ar[2] or 0, "total_slices": ar[3] or 0,
                            "total_rows": ar[4] or 0, "error_msg": (ar[5] or "")[:120],
                        })
                    # 补充禁用的资源（API 无权限）
                    for name in ['order', 'aftersale']:
                        if name not in seen_resources:
                            agg_state.append({"resource": name, "status": "disabled", "completed_slices": 0, "total_slices": 0, "total_rows": 0, "error_msg": ""})
                    if agg_state:
                        yield f"data: {json.dumps({'type': 'aggregate_init', 'resources': agg_state}, ensure_ascii=False)}\n\n"
            except Exception:
                pass

            # 也推送当前运行中的 batch 状态
            for batch_id, info in BATCH_TASKS.items():
                if info.get("running"):
                    yield f"data: {json.dumps({'type': 'batch_resume', 'batch_id': batch_id, 'mode': info.get('mode'), 'total': info.get('total', 0), 'completed': info.get('completed', 0), 'total_rows': info.get('total_rows', 0), 'current_resource': info.get('current_resource', ''), 'results': info.get('results', [])}, ensure_ascii=False)}\n\n"

            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=10)
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    # 每 10 秒推送聚合进度
                    try:
                        from db import get_engine
                        from sqlalchemy import text as sa_text
                        engine = get_engine()
                        with engine.connect() as agg_conn:
                            agg_rows = agg_conn.execute(sa_text(
                                "SELECT resource, status, completed_slices, total_slices, total_rows, error_msg "
                                "FROM t_aggregate_bootstrap_progress"
                            )).fetchall()
                            if agg_rows:
                                agg_state = []
                                for ar in agg_rows:
                                    agg_state.append({
                                        "resource": ar[0], "status": ar[1],
                                        "completed_slices": ar[2] or 0, "total_slices": ar[3] or 0,
                                        "total_rows": ar[4] or 0, "error_msg": (ar[5] or "")[:120],
                                    })
                                yield f"data: {json.dumps({'type': 'aggregate_update', 'resources': agg_state}, ensure_ascii=False)}\n\n"
                            else:
                                yield ": heartbeat\n\n"
                    except Exception:
                        yield ": heartbeat\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            try:
                _SYNC_EVENT_QUEUES.remove(queue)
            except ValueError:
                pass

    return Response(
        event_generator(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.route("/admin/sync/startup-batch-id", methods=["GET"])
async def startup_batch_id():
    """获取启动时自动触发的批量同步 ID"""
    batch_id = _STARTUP_BATCH_ID
    if batch_id and batch_id in BATCH_TASKS:
        info = BATCH_TASKS[batch_id]
        return {"ok": True, "batch_id": batch_id, "running": info.get("running", False), "completed": info.get("completed", 0), "total": info.get("total", 0)}
    return {"ok": True, "batch_id": None, "message": "No active startup batch"}


@app.route("/admin/sync/drift", methods=["GET"])
async def admin_drift_all():
    """检测所有已配置资源的本地/远端数据漂移"""
    from sync_bootstrap import detect_all_drift
    results = await detect_all_drift()
    return {
        "ok": True,
        "items": results,
        "drift_any": any(r.get("drift_detected") for r in results),
    }


@app.route("/admin/sync/drift/<resource>", methods=["GET"])
async def admin_drift_resource(resource):
    """检测指定资源的漂移，必要时触发全量重同步"""
    from sync_bootstrap import reconcile_resource
    result = await reconcile_resource(resource)
    return {"ok": True, **result}


# ---- 聚合表管理 API（三层数据策略）----

@app.route("/admin/aggregates/progress", methods=["GET"])
async def aggregates_progress():
    """查看各资源聚合引导进度"""
    from aggregate_bootstrap import get_aggregate_progress
    return {"ok": True, "items": get_aggregate_progress()}


@app.route("/admin/aggregates/bootstrap/<resource>", methods=["POST"])
async def aggregates_bootstrap_resource(resource):
    """对指定资源触发聚合引导"""
    payload = await request.get_json(silent=True) or {}
    task_id = uuid.uuid4().hex
    SYNC_TASKS[task_id] = {"status": "aggregate_running", "resource": resource, "started_at": time.time()}

    async def worker():
        try:
            from aggregate_bootstrap import bootstrap_aggregates
            result = await bootstrap_aggregates(
                resource,
                start_date=payload.get("start_date"),
                end_date=payload.get("end_date"),
                force_restart=payload.get("force_restart", False),
            )
            SYNC_TASKS[task_id] = {
                "status": "done", "resource": resource,
                "finished_at": time.time(), "result": result,
            }
        except Exception as e:
            SYNC_TASKS[task_id] = {
                "status": "error", "resource": resource,
                "finished_at": time.time(), "error": str(e),
            }

    asyncio.create_task(worker())
    return {"ok": True, "task_id": task_id, "resource": resource}


@app.route("/admin/aggregates/bootstrap-all", methods=["POST"])
async def aggregates_bootstrap_all():
    """对所有资源触发聚合引导"""
    payload = await request.get_json(silent=True) or {}
    task_id = uuid.uuid4().hex
    SYNC_TASKS[task_id] = {"status": "aggregate_all_running", "resources": list(payload.get("resources") or []), "started_at": time.time()}

    async def worker():
        try:
            from aggregate_bootstrap import bootstrap_all_aggregates
            result = await bootstrap_all_aggregates(
                start_date=payload.get("start_date"),
                end_date=payload.get("end_date"),
                resources=payload.get("resources"),
            )
            SYNC_TASKS[task_id] = {
                "status": "done", "finished_at": time.time(), "result": result,
            }
        except Exception as e:
            SYNC_TASKS[task_id] = {
                "status": "error", "finished_at": time.time(), "error": str(e),
            }

    asyncio.create_task(worker())
    return {"ok": True, "task_id": task_id}


@app.route("/admin/aggregates/daily", methods=["POST"])
async def aggregates_daily_manual():
    """手动触发昨日聚合计算（从热镜像写入聚合表）"""
    from aggregate_bootstrap import compute_daily_aggregate_from_mirror
    target = (request.args.get("date") or "").strip() or None
    resources = ["order", "aftersale", "outbound", "purchase", "inventory"]
    results = {}
    all_ok = True
    for r in resources:
        results[r] = compute_daily_aggregate_from_mirror(r, target)
        if not results[r].get("ok"):
            all_ok = False
    return {"ok": all_ok, "results": results, "date": target or "yesterday"}


@app.route("/admin/aggregates/query/<resource>", methods=["GET"])
async def aggregates_query_resource(resource):
    """查询聚合数据"""
    from aggregate_query_service import (
        query_order_daily_trend, query_order_by_shop, query_order_by_status,
        query_aftersale_daily_trend, query_outbound_daily_trend,
        query_inventory_snapshots, has_aggregate_data,
    )
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    if not date_from or not date_to:
        return {"error": "date_from and date_to required"}, 400

    resource = resource.strip().lower()
    shop_id = request.args.get("shop_id", type=int)
    limit = min(request.args.get("limit", default=500, type=int), 1000)

    if not has_aggregate_data(resource):
        return {"ok": True, "resource": resource, "data": [], "note": "no aggregate data yet, run bootstrap first"}

    if resource == "order":
        view = (request.args.get("view") or "trend").strip()
        if view == "shop":
            data = query_order_by_shop(date_from, date_to, limit=limit)
        elif view == "status":
            data = query_order_by_status(date_from, date_to, limit=limit)
        else:
            data = query_order_daily_trend(date_from, date_to, shop_id=shop_id, limit=limit)
    elif resource == "aftersale":
        data = query_aftersale_daily_trend(date_from, date_to, shop_id=shop_id, limit=limit)
    elif resource == "outbound":
        data = query_outbound_daily_trend(date_from, date_to, shop_id=shop_id, limit=limit)
    elif resource == "inventory":
        data = query_inventory_snapshots(date_from, date_to, wms_co_id=shop_id, limit=limit)
    else:
        return {"error": f"unsupported resource: {resource}"}, 400

    return {"ok": True, "resource": resource, "date_from": date_from, "date_to": date_to, "data": data}


@app.route("/admin/aggregates/compare", methods=["GET"])
async def aggregates_compare():
    """跨期对比：period_a vs period_b"""
    from aggregate_query_service import compare_periods
    resource = (request.args.get("resource") or "order").strip()
    pa_from = (request.args.get("pa_from") or "").strip()
    pa_to = (request.args.get("pa_to") or "").strip()
    pb_from = (request.args.get("pb_from") or "").strip()
    pb_to = (request.args.get("pb_to") or "").strip()
    metric = (request.args.get("metric") or "order_count").strip()

    if not all([pa_from, pa_to, pb_from, pb_to]):
        return {"error": "pa_from, pa_to, pb_from, pb_to required"}, 400

    return compare_periods(
        resource,
        period_a=(pa_from, pa_to),
        period_b=(pb_from, pb_to),
        metric=metric,
    )


@app.route("/admin/hot-window/config", methods=["GET"])
async def hot_window_config():
    """查看当前热窗口和数据分层配置"""
    from config import SYNC_HOT_WINDOW_DAYS, SYNC_AGGREGATE_ENABLED, AGGREGATE_DAILY_HOUR
    from aggregate_query_service import has_aggregate_data
    from datetime import datetime, timedelta as td

    hot_start = (datetime.now() - td(days=SYNC_HOT_WINDOW_DAYS)).strftime("%Y-%m-%d")

    return {
        "hot_window_days": SYNC_HOT_WINDOW_DAYS,
        "hot_window_start": hot_start,
        "aggregate_enabled": SYNC_AGGREGATE_ENABLED,
        "aggregate_daily_hour": AGGREGATE_DAILY_HOUR,
        "aggregate_data_available": {
            resource: has_aggregate_data(resource)
            for resource in ["order", "aftersale", "outbound", "purchase", "inventory"]
        },
    }


# ---- 统计报表 API ----

@app.route("/admin/stats/dashboard", methods=["GET"])
async def stats_dashboard():
    """获取经营看板"""
    from stats_aggregation_service import get_dashboard
    from db import session_scope
    with session_scope() as session:
        return get_dashboard(session)


@app.route("/admin/stats/report/<report_name>", methods=["GET"])
async def stats_report(report_name):
    """运行预置统计报告"""
    from stats_aggregation_service import run_preset_report, REPORTS
    from db import session_scope

    # 解析查询参数
    params: dict[str, Any] = {}
    for key, values in request.args.lists():
        if len(values) == 1:
            v = values[0]
            # 尝试转 int
            try:
                params[key] = int(v)
            except (ValueError, TypeError):
                params[key] = v
        else:
            params[key] = values

    with session_scope() as session:
        return run_preset_report(session, report_name, **params)


@app.route("/admin/stats/reports", methods=["GET"])
async def stats_reports_list():
    """列出所有可用报告"""
    from stats_aggregation_service import REPORTS
    return {"reports": sorted(REPORTS.keys())}


# ---- 本地镜像查询 API ----

@app.route("/admin/query/<domain>", methods=["GET"])
async def admin_query_mirror(domain):
    """本地镜像查询：直接查询本地镜像表"""
    from mirror_query_service import (
        query_inventory, query_orders, query_aftersales, query_outbounds,
        query_purchaseins, query_purchases, query_manufactures, query_skus,
        query_items, query_categories, query_shops, query_wms_partners,
        query_logistics, query_inventory_counts, query_allocates,
        query_otherinouts, query_combine_skus, query_suppliers, query_boms,
        query_produced_batches, query_sync_checkpoints, query_sync_jobs,
        query_operation_logs, search_by_keyword, count_local_rows,
    )
    from db import session_scope

    # 解析查询参数
    params: dict[str, Any] = {}
    for key, values in request.args.lists():
        if len(values) == 1:
            v = values[0]
            try:
                params[key] = int(v)
            except (ValueError, TypeError):
                params[key] = v
        else:
            params[key] = values

    page = params.pop("page", 1)
    page_size = min(params.pop("page_size", 50), 200)

    query_map = {
        "inventory": query_inventory,
        "orders": query_orders,
        "aftersales": query_aftersales,
        "outbounds": query_outbounds,
        "purchaseins": query_purchaseins,
        "purchases": query_purchases,
        "manufactures": query_manufactures,
        "skus": query_skus,
        "items": query_items,
        "categories": query_categories,
        "shops": query_shops,
        "wms_partners": query_wms_partners,
        "logistics": query_logistics,
        "inventory_counts": query_inventory_counts,
        "allocates": query_allocates,
        "otherinouts": query_otherinouts,
        "combine_skus": query_combine_skus,
        "suppliers": query_suppliers,
        "boms": query_boms,
        "produced_batches": query_produced_batches,
        "sync_checkpoints": query_sync_checkpoints,
        "sync_jobs": query_sync_jobs,
        "operation_logs": query_operation_logs,
    }

    func_ = query_map.get(domain)
    if func_ is None:
        return {"error": "unknown domain", "available": sorted(query_map.keys())}, 404

    with session_scope() as session:
        if domain in {"sync_checkpoints", "sync_jobs", "operation_logs"}:
            result = func_(session, **params)
            return {"ok": True, "domain": domain, "data": result}
        rows, total = func_(session, page=page, page_size=page_size, **params)
        return {"ok": True, "domain": domain, "data": rows, "total": total, "page": page, "page_size": page_size}


@app.route("/admin/search", methods=["GET"])
async def admin_search():
    """跨域关键词搜索"""
    from mirror_query_service import search_by_keyword
    from db import session_scope

    keyword = (request.args.get("keyword") or "").strip()
    domain = (request.args.get("domain") or "").strip() or None
    limit = min(int(request.args.get("limit", 20)), 100)

    if not keyword:
        return {"error": "keyword required"}, 400

    with session_scope() as session:
        results = search_by_keyword(session, keyword, domain=domain, limit=limit)
        return {"ok": True, "keyword": keyword, "results": results}


@app.route("/admin/count/<table_name>", methods=["GET"])
async def admin_count_local(table_name):
    """获取本地镜像表行数"""
    from mirror_query_service import count_local_rows
    from db import session_scope
    with session_scope() as session:
        count = count_local_rows(session, table_name)
        return {"ok": True, "table": table_name, "count": count}


@app.route("/admin/health/data", methods=["GET"])
async def admin_health_data():
    """三层数据策略全局健康巡检（聚合层 + 镜像层）"""
    from sync_scheduler import get_data_health_report
    return get_data_health_report()


@app.route("/admin/health/mirrors", methods=["GET"])
async def admin_health_mirrors():
    """镜像表数据新鲜度巡检"""
    from mirror_query_service import get_all_mirrors_health
    return get_all_mirrors_health()


@app.route("/admin/health/mirrors/<resource>", methods=["GET"])
async def admin_health_mirror_resource(resource):
    """单个镜像表新鲜度"""
    from mirror_query_service import get_mirror_freshness, get_mirror_date_range
    freshness = get_mirror_freshness(resource)
    date_range = get_mirror_date_range(resource)
    return {**freshness, "date_range": date_range}


@app.route("/admin/health/aggregates", methods=["GET"])
async def admin_health_aggregates():
    """聚合表数据覆盖巡检"""
    from aggregate_query_service import get_all_aggregates_health
    return get_all_aggregates_health()


@app.route("/admin/health/aggregates/<resource>", methods=["GET"])
async def admin_health_aggregate_resource(resource):
    """单个聚合表覆盖详情（含日期范围 + 缺口）"""
    from aggregate_query_service import (
        get_aggregate_date_range,
        find_aggregate_gaps,
        check_aggregate_coverage,
    )
    date_range = get_aggregate_date_range(resource)
    gaps = find_aggregate_gaps(resource)
    return {
        "resource": resource,
        "date_range": date_range,
        "gaps": gaps.get("gaps", []),
        "total_missing_days": gaps.get("total_missing_days", 0),
    }


@app.route("/admin/health/aggregates/<resource>/coverage", methods=["GET"])
async def admin_health_aggregate_coverage(resource):
    """检查聚合表对指定时段的覆盖完整性"""
    date_from = request.args.get("from", "2020-01-01")
    date_to = request.args.get("to", "2026-06-01")
    from aggregate_query_service import check_aggregate_coverage
    return check_aggregate_coverage(resource, date_from, date_to)


@app.route("/admin/health/aggregates/<resource>/fill-gaps", methods=["POST"])
async def admin_fill_aggregate_gaps(resource):
    """补齐指定聚合表的日期缺口"""
    body = request.get_json(silent=True) or {}
    date_from = body.get("from") or request.args.get("from")
    date_to = body.get("to") or request.args.get("to")
    from aggregate_bootstrap import fill_aggregate_gaps
    return await fill_aggregate_gaps(resource, date_from=date_from, date_to=date_to)


@app.route("/<path:frontend_path>", methods=["GET"])
async def frontend_spa(frontend_path):
    if not FRONTEND_INDEX_FILE.exists():
        return {"error": "frontend dist not found"}, 404
    return await _serve_frontend_dist(frontend_path)


if __name__ == "__main__":
    from config import SERVER_HOST, SERVER_PORT
    app.run(host=SERVER_HOST, port=SERVER_PORT)
