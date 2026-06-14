# -*- coding:utf-8 -*-
"""
意图链路追踪日志

为每次请求记录完整的意图理解链路：
  路由决策 → API召回详情 → LLM重排序 → 参数抽取 → 校验 → 最终执行

日志写入文件，按大小轮转（单文件最大 INTENT_TRACE_MAX_FILE_SIZE_BYTES，
超出后写入新文件），按天数清理旧文件。
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from config import (
    INTENT_TRACE_DIR,
    INTENT_TRACE_ENABLED,
    INTENT_TRACE_MAX_FILE_SIZE_BYTES,
    INTENT_TRACE_RETENTION_DAYS,
)

logger = logging.getLogger(__name__)

_TRACE_FILE_LOCK = None


def _get_lock():
    global _TRACE_FILE_LOCK
    if _TRACE_FILE_LOCK is None:
        import threading
        _TRACE_FILE_LOCK = threading.Lock()
    return _TRACE_FILE_LOCK


def _ensure_trace_dir() -> Path:
    trace_dir = Path(INTENT_TRACE_DIR)
    trace_dir.mkdir(parents=True, exist_ok=True)
    return trace_dir


def _rotate_file(file_path: Path, max_bytes: int) -> Path:
    """如果文件超过 max_bytes，返回一个新的文件路径（带序号后缀）。"""
    if not file_path.exists():
        return file_path
    try:
        size = file_path.stat().st_size
    except OSError:
        return file_path
    if size < max_bytes:
        return file_path
    base = str(file_path)
    index = 1
    while True:
        candidate = Path(f"{base}.{index}")
        if not candidate.exists():
            return candidate
        try:
            if candidate.stat().st_size < max_bytes:
                return candidate
        except OSError:
            return candidate
        index += 1


def _cleanup_old_traces(trace_dir: Path, retention_days: int):
    """删除超过保留天数的 trace 文件。"""
    if retention_days <= 0:
        return
    cutoff = datetime.now() - timedelta(days=retention_days)
    try:
        for entry in trace_dir.iterdir():
            if not entry.is_file():
                continue
            if not entry.name.endswith(".jsonl"):
                continue
            try:
                mtime = datetime.fromtimestamp(entry.stat().st_mtime)
                if mtime < cutoff:
                    entry.unlink()
                    logger.info("Intent trace cleanup: removed %s", entry.name)
            except OSError:
                continue
    except OSError:
        pass


class IntentTracer:
    """收集单次请求的意图链路事件，最后写入文件。"""

    def __init__(self, request_id: str = "", session_id: str = ""):
        self.request_id = request_id or uuid.uuid4().hex[:12]
        self.session_id = session_id or ""
        self.events: list[dict[str, Any]] = []
        self._started_at = time.monotonic()
        self._start_ts = datetime.now().isoformat()

    def _add_event(self, stage: str, **payload: Any):
        self.events.append({
            "ts": datetime.now().isoformat(),
            "stage": stage,
            **payload,
        })

    def start(self, user_input: str, chat_mode: str = "auto", force_api_selection: bool = False):
        self._add_event("start", user_input=user_input, chat_mode=chat_mode,
                        force_api_selection=force_api_selection)

    def log_route(self, route_type: str, reason: str, source: str = "",
                  has_result_context: bool = False):
        self._add_event("route", route_type=route_type, reason=reason,
                        source=source, has_result_context=has_result_context)

    def log_intent_classify(self, intent_type: str, confidence: float,
                            scores: dict[str, float] | None = None, reason: str = ""):
        self._add_event("intent_classify", intent_type=intent_type,
                        confidence=round(confidence, 3),
                        scores={k: round(v, 2) for k, v in (scores or {}).items()},
                        reason=reason)

    def log_api_recall(self, candidates: list[dict[str, Any]], method: str = "",
                       user_embedding_dim: int = 0):
        self._add_event("api_recall", candidate_count=len(candidates), method=method,
                        user_embedding_dim=user_embedding_dim,
                        candidates=candidates)

    def log_rerank(self, selected_api_path: str, confidence: str = "",
                   ordered_paths: list[str] | None = None, reason: str = "",
                   requires_selection: bool = False):
        self._add_event("rerank", selected_api_path=selected_api_path,
                        confidence=confidence, ordered_paths=ordered_paths or [],
                        reason=reason, requires_selection=requires_selection)

    def log_param_extraction(self, api_path: str = "", llm_args: dict[str, Any] | None = None,
                             regex_args: dict[str, Any] | None = None,
                             merged_args: dict[str, Any] | None = None):
        self._add_event("param_extraction", api_path=api_path,
                        llm_args=llm_args or {}, regex_args=regex_args or {},
                        merged_args=merged_args or {})

    def log_param_validation(self, issues: list[dict[str, Any]] | None = None,
                             missing_required: list[dict[str, Any]] | None = None):
        self._add_event("param_validation", validation_issues=issues or [],
                        missing_required=missing_required or [])

    def log_execution(self, api_path: str = "", status_code: int | None = None,
                      success: bool = False, row_count: int = 0,
                      pagination_info: dict[str, Any] | None = None):
        self._add_event("execution", api_path=api_path, status_code=status_code,
                        success=success, row_count=row_count,
                        pagination_info=pagination_info or {})

    def log_followup(self, followup_type: str = "", sub_intent: str = ""):
        self._add_event("followup", followup_type=followup_type, sub_intent=sub_intent)

    def log_no_match(self):
        self._add_event("no_match")

    def log_end(self, final_route_type: str = ""):
        duration_ms = int((time.monotonic() - self._started_at) * 1000)
        self._add_event("end", duration_ms=duration_ms,
                        final_route_type=final_route_type)

    def flush(self):
        """将所有事件写入 NDJSON 文件。"""
        if not INTENT_TRACE_ENABLED:
            return
        if not self.events:
            return

        trace_dir = _ensure_trace_dir()
        today = datetime.now().strftime("%Y%m%d")
        # 每个 request 写入一行完整的 JSON，便于 grep / jq 分析
        trace_record = {
            "request_id": self.request_id,
            "session_id": self.session_id,
            "started_at": self._start_ts,
            "events": self.events,
        }
        line = json.dumps(trace_record, ensure_ascii=False) + "\n"
        line_bytes = line.encode("utf-8")

        lock = _get_lock()
        with lock:
            base_path = trace_dir / f"intent_trace_{today}.jsonl"
            file_path = _rotate_file(base_path, INTENT_TRACE_MAX_FILE_SIZE_BYTES)
            try:
                with open(file_path, "a", encoding="utf-8") as f:
                    f.write(line)
            except OSError:
                logger.warning("Failed to write intent trace to %s", file_path, exc_info=True)

            # 每次写入后尝试清理旧文件（概率 1/32，避免频繁 stat）
            if hash(self.request_id) % 32 == 0:
                _cleanup_old_traces(trace_dir, INTENT_TRACE_RETENTION_DAYS)


def create_tracer(request_id: str = "", session_id: str = "") -> IntentTracer | None:
    """创建 tracer，如果追踪未启用则返回 None。"""
    if not INTENT_TRACE_ENABLED:
        return None
    return IntentTracer(request_id=request_id, session_id=session_id)
