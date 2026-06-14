from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime
from typing import Any

from db import session_scope
from db_models import ChatSession, MemoryItem
from embedding_service import cosine_similarity, embed_text_sync


_DEFAULT_TYPE_QUOTAS = {
    "topic": 3,
    "preference": 2,
    "api": 2,
    "result_summary": 3,
    "business_fact": 3,
    "note": 2,
}

_TYPE_LABELS = {
    "topic": "会话短期记忆",
    "preference": "用户长期偏好",
    "api": "相关接口",
    "result_summary": "历史结果摘要",
    "business_fact": "业务事实",
    "note": "近期提示",
}


def _safe_json_loads(value: str, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except Exception:
        return default


def _load_vector(value: str) -> list[float]:
    parsed = _safe_json_loads(value, [])
    if not isinstance(parsed, list):
        return []
    vector = []
    for item in parsed:
        try:
            vector.append(float(item))
        except Exception:
            continue
    return vector


def _tokenize(text: Any) -> list[str]:
    raw_tokens = re.findall(r"[\u4e00-\u9fff]{1,8}|[A-Za-z0-9_]+", str(text or ""))
    deduped = []
    seen = set()
    for token in raw_tokens:
        lowered = token.lower()
        if lowered in seen:
            continue
        if len(lowered) <= 1 and not re.fullmatch(r"[\u4e00-\u9fff]", lowered):
            continue
        seen.add(lowered)
        deduped.append(lowered)
    return deduped


def _normalize_text(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def _render_memory_item(item: MemoryItem) -> str:
    memory_type = str(item.memory_type or "").strip()
    memory_key = str(item.memory_key or "").strip()
    value = str(item.memory_value or "").strip()
    if not value:
        return ""
    if memory_type == "topic":
        return f"{memory_key} = {value}"
    if memory_type == "preference":
        return value
    if memory_type == "result_summary":
        parsed = _safe_json_loads(value, {})
        if isinstance(parsed, dict) and parsed:
            api_url = parsed.get("api_url", "")
            row_count = parsed.get("row_count", 0)
            headers = parsed.get("headers", []) or []
            return f"接口 {api_url}，共 {row_count} 条，字段 { '、'.join([str(header) for header in headers[:8]]) }"
    if memory_type == "business_fact":
        return f"{memory_key} = {value}"
    return value


def _score_memory_item(item: MemoryItem, query_tokens: list[str]) -> int:
    score = int(item.score or 0)
    haystack = _normalize_text(f"{item.memory_type} {item.memory_key} {item.memory_value}")
    if item.memory_type == "preference":
        score += 14
    elif item.memory_type == "business_fact":
        score += 12
    elif item.memory_type == "result_summary":
        score += 10
    elif item.memory_type == "topic":
        score += 8
    elif item.memory_type == "note":
        score += 4
    if not query_tokens:
        return score + _decay_bonus(item)
    overlap_count = 0
    for token in query_tokens:
        if token and token in haystack:
            score += 12 if len(token) >= 2 else 6
            overlap_count += 1
    if overlap_count >= 2:
        score += 8
    if item.memory_type in ("result_summary", "business_fact") and any(token in haystack for token in query_tokens):
        score += 6
    return score + _decay_bonus(item)


def _decay_bonus(item: MemoryItem) -> int:
    updated_at = getattr(item, "updated_at", None)
    if not isinstance(updated_at, datetime):
        return 0
    age_seconds = max(0.0, (datetime.now() - updated_at).total_seconds())
    age_hours = age_seconds / 3600.0
    if age_hours <= 12:
        return 18
    if age_hours <= 72:
        return 10
    if age_hours <= 24 * 14:
        return 4
    return -6


def _pick_conflict_key(item: MemoryItem) -> str:
    memory_type = str(item.memory_type or "").strip()
    memory_key = str(item.memory_key or "").strip()
    if memory_type in {"preference", "business_fact", "api", "topic"}:
        return f"{memory_type}:{memory_key}"
    return f"{memory_type}:{item.id}"


def recall_memory_items(session_id: str, user_input: str = "", total_limit: int = 16) -> list[MemoryItem]:
    if not session_id:
        return []
    query_tokens = _tokenize(user_input)
    query_vector, _ = embed_text_sync(user_input) if user_input.strip() else ([], "empty")
    with session_scope() as db:
        session_row = db.query(ChatSession).filter(ChatSession.session_id == session_id).one_or_none()
        if not session_row:
            return []
        session_items = (
            db.query(MemoryItem)
            .filter(MemoryItem.session_id == session_row.id)
            .order_by(MemoryItem.updated_at.desc(), MemoryItem.id.desc())
            .limit(max(total_limit, 1) * 6)
            .all()
        )
        global_items = (
            db.query(MemoryItem)
            .join(ChatSession, ChatSession.id == MemoryItem.session_id)
            .filter(
                ChatSession.session_id != session_id,
                MemoryItem.memory_type.in_(("preference", "business_fact", "result_summary")),
            )
            .order_by(MemoryItem.updated_at.desc(), MemoryItem.id.desc())
            .limit(max(total_limit, 1) * 4)
            .all()
        )

    scored_items = []
    for item in session_items:
        score = _score_memory_item(item, query_tokens) + 18
        vector = _load_vector(getattr(item, "embedding_vector_json", "") or "")
        if query_vector and vector:
            score += int(max(0.0, cosine_similarity(query_vector, vector)) * 50)
        scored_items.append((score, item))
    for item in global_items:
        score = _score_memory_item(item, query_tokens)
        vector = _load_vector(getattr(item, "embedding_vector_json", "") or "")
        if query_vector and vector:
            score += int(max(0.0, cosine_similarity(query_vector, vector)) * 50)
        scored_items.append((score, item))
    scored_items.sort(key=lambda pair: (pair[0], int(pair[1].score or 0), pair[1].id), reverse=True)

    selected = []
    selected_ids = set()
    selected_conflicts = set()
    type_counts: dict[str, int] = defaultdict(int)
    for _, item in scored_items:
        quota = _DEFAULT_TYPE_QUOTAS.get(str(item.memory_type or ""), 1)
        if type_counts[item.memory_type] >= quota:
            continue
        conflict_key = _pick_conflict_key(item)
        if conflict_key in selected_conflicts:
            continue
        selected.append(item)
        selected_ids.add(item.id)
        selected_conflicts.add(conflict_key)
        type_counts[item.memory_type] += 1
        if len(selected) >= total_limit:
            return selected

    for _, item in scored_items:
        if item.id in selected_ids:
            continue
        conflict_key = _pick_conflict_key(item)
        if conflict_key in selected_conflicts:
            continue
        selected.append(item)
        selected_conflicts.add(conflict_key)
        if len(selected) >= total_limit:
            break
    return selected


def build_memory_prompt_notes(session_id: str, session_state: dict[str, Any] | None = None, user_input: str = "") -> list[str]:
    session_state = session_state if isinstance(session_state, dict) else {}
    prompt_notes: list[str] = []

    topic_memory = session_state.get("topic_memory") if isinstance(session_state.get("topic_memory"), dict) else {}
    if topic_memory:
        subject = str(topic_memory.get("subject", "") or "").strip()
        goal = str(topic_memory.get("last_user_goal", "") or "").strip()
        api_url = str(topic_memory.get("api_url", "") or "").strip()
        parts = [item for item in [subject and f"主题={subject}", goal and f"目标={goal}", api_url and f"接口={api_url}"] if item]
        if parts:
            prompt_notes.append("[当前主题] " + "；".join(parts))

    local_notes = [str(item).strip() for item in (session_state.get("memory_notes") or []) if str(item).strip()]
    for note in local_notes[-4:]:
        prompt_notes.append("[近期提示] " + note)

    recalled = recall_memory_items(session_id, user_input=user_input, total_limit=16)
    grouped: dict[str, list[str]] = defaultdict(list)
    for item in recalled:
        rendered = _render_memory_item(item)
        if not rendered:
            continue
        label = _TYPE_LABELS.get(str(item.memory_type or ""), "其他记忆")
        line = f"[{label}] {rendered}"
        if line not in grouped[label]:
            grouped[label].append(line)

    for memory_type in ("topic", "preference", "business_fact", "result_summary", "api", "note"):
        label = _TYPE_LABELS.get(memory_type, "其他记忆")
        prompt_notes.extend(grouped.get(label, []))

    deduped = []
    seen = set()
    for note in prompt_notes:
        if note in seen:
            continue
        seen.add(note)
        deduped.append(note)
    return deduped[:20]
