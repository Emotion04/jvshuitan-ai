from __future__ import annotations

import asyncio
import json
import sys
from collections import defaultdict
from typing import Any

import llm_service
import result_query_service
from evaluation_samples import load_minimal_samples


# ---------- fixtures ----------

def _build_recent_result_fixture() -> dict[str, Any]:
    rows = [
        {
            "商品编码": "SP001-黑",
            "款式编码": "K001",
            "供应商名称": "华北供应商",
            "供应商ID": "4761453",
            "成本价": 12.5,
        },
        {
            "商品编码": "SP001-白",
            "款式编码": "K001",
            "供应商名称": "华北供应商",
            "供应商ID": "4761453",
            "成本价": 13.2,
        },
        {
            "商品编码": "SP002-蓝",
            "款式编码": "K002",
            "供应商名称": "华东供应商",
            "供应商ID": "8888",
            "成本价": 18.8,
        },
    ]
    return {
        "api_url": "/open/webapi/itemapi/suppliersku/getsupplierskulist",
        "tool_name": "open_webapi_itemapi_suppliersku_getsupplierskulist",
        "analysis": "已查询商品的多个供应商。",
        "total_rows": len(rows),
        "table_data": {
            "headers": ["商品编码", "款式编码", "供应商名称", "供应商ID", "成本价"],
            "rows": rows,
        },
        "result_reference": {
            "active_result_id": 1001,
            "root_result_id": 1001,
            "reference_mode": "latest",
        },
        "sample_rows": rows[:3],
    }


# ---------- helpers ----------

def _is_non_empty(value: Any) -> bool:
    return value not in (None, "", [], {})


def _compare_expected(expected: Any, actual: Any) -> bool:
    if expected == "non_null":
        return _is_non_empty(actual)
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False
        for key, value in expected.items():
            if key not in actual or not _compare_expected(value, actual.get(key)):
                return False
        return True
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) < len(expected):
            return False
        for index, value in enumerate(expected):
            if not _compare_expected(value, actual[index]):
                return False
        return True
    return actual == expected


def _get_expected_api_path(sample: dict[str, Any]) -> str:
    return str(((sample.get("expected_api") or {}).get("api_path")) or "").strip()


def _resolve_sample_api_meta(sample: dict[str, Any]):
    expected_api_path = _get_expected_api_path(sample)
    if expected_api_path:
        return llm_service._find_api_meta(api_path=expected_api_path)
    recalled, _ = llm_service._lightweight_recall_api_candidates(sample.get("user_input", ""), limit=1)
    if recalled:
        return recalled[0][1]
    return None


def _build_route_context(sample: dict[str, Any]) -> dict[str, Any] | None:
    """根据样本的 route_context 字段构建评估用的最小上下文。"""
    route_context = sample.get("route_context")
    if not isinstance(route_context, dict):
        return None

    ctx: dict[str, Any] = {}

    recent_result_mode = route_context.get("recent_result")
    if recent_result_mode:
        ctx["recent_result"] = _build_recent_result_fixture()

    conversation = route_context.get("conversation")
    if isinstance(conversation, list):
        ctx["conversation_context"] = conversation

    selected_api_path = route_context.get("selected_api_path")
    if selected_api_path:
        api_meta = llm_service._find_api_meta(api_path=str(selected_api_path))
        if api_meta:
            ctx["selected_api"] = api_meta

    return ctx if ctx else None


# 已知的 followup 模式：已在评估器中实现对应校验逻辑
_SUPPORTED_FOLLOWUP_MODES = {
    "summary", "row_lookup", "filter", "field",
    "aggregate", "rank_lookup",
}


# ---------- evaluators ----------

def _evaluate_api(sample: dict[str, Any]) -> tuple[bool, str]:
    expected_api_path = _get_expected_api_path(sample)
    if not expected_api_path:
        return True, "skip"
    recalled, _ = llm_service._lightweight_recall_api_candidates(sample.get("user_input", ""), limit=8)
    actual_paths = [item[1]["api_path"] for item in recalled]
    max_rank = int(sample.get("max_rank") or 1)
    passed = expected_api_path in actual_paths[:max_rank]
    return passed, f"expected={expected_api_path}, actual_top={actual_paths[:max_rank] or []}"


def _evaluate_args(sample: dict[str, Any]) -> tuple[bool, str]:
    expected_args = sample.get("expected_args") or {}
    if not expected_args:
        return True, "skip"
    api_meta = _resolve_sample_api_meta(sample)
    if not api_meta:
        return False, "api_meta not found"
    actual_args = llm_service._extract_args_from_text(sample.get("user_input", ""), api_meta)
    passed = _compare_expected(expected_args, actual_args)
    return passed, f"expected={json.dumps(expected_args, ensure_ascii=False)}, actual={json.dumps(actual_args, ensure_ascii=False)}"


def _evaluate_semantic(sample: dict[str, Any]) -> tuple[bool, str]:
    expected_semantic = sample.get("expected_semantic") or {}
    if not expected_semantic:
        return True, "skip"
    api_meta = _resolve_sample_api_meta(sample)
    args = llm_service._extract_args_from_text(sample.get("user_input", ""), api_meta) if api_meta else {}
    actual_semantic = llm_service._build_semantic_snapshot(sample.get("user_input", ""), api_meta, args)
    passed = _compare_expected(expected_semantic, actual_semantic)
    return passed, f"expected={json.dumps(expected_semantic, ensure_ascii=False)}, actual={json.dumps(actual_semantic, ensure_ascii=False)}"


def _evaluate_route(sample: dict[str, Any]) -> tuple[bool, str]:
    expected_route_type = sample.get("expected_route_type")
    if not expected_route_type:
        return True, "skip"

    route_ctx = _build_route_context(sample)
    if route_ctx:
        actual = asyncio.run(llm_service._route_user_intent(
            sample.get("user_input", ""),
            conversation_context=route_ctx.get("conversation_context"),
            recent_result=route_ctx.get("recent_result"),
            selected_api=route_ctx.get("selected_api"),
        ))
    else:
        actual = asyncio.run(llm_service._route_user_intent(sample.get("user_input", "")))

    actual_route_type = (actual or {}).get("route_type")
    passed = actual_route_type == expected_route_type
    return passed, f"expected={expected_route_type}, actual={actual_route_type}"


def _evaluate_followup(sample: dict[str, Any]) -> tuple[bool, str]:
    expected_followup = sample.get("expected_followup") or {}
    if not expected_followup:
        return True, "skip"

    mode = (expected_followup.get("mode") or "").strip()
    # 对尚未实现校验逻辑的模式，跳过评估
    if mode and mode not in _SUPPORTED_FOLLOWUP_MODES:
        return True, "skip"

    answer = result_query_service.answer_recent_result_query(
        sample.get("user_input", ""),
        recent_result=_build_recent_result_fixture(),
    )
    expected_contains = []
    if mode == "summary":
        expected_contains.extend(["当前归档里共有", "字段包括"])
    contains = expected_followup.get("contains")
    if isinstance(contains, str) and contains.strip():
        expected_contains.append(contains.strip())
    passed = bool(answer) and all(token in answer for token in expected_contains)
    return passed, f"expected_contains={expected_contains}, actual={answer}"


# ---------- main ----------

def main() -> int:
    samples = load_minimal_samples()
    if not samples:
        print("未找到可用评测样本。")
        return 1

    checks = {
        "api": _evaluate_api,
        "args": _evaluate_args,
        "semantic": _evaluate_semantic,
        "route": _evaluate_route,
        "followup": _evaluate_followup,
    }
    stats = defaultdict(lambda: {"passed": 0, "total": 0, "skipped": 0})
    failures: list[dict[str, str]] = []

    for sample in samples:
        sample_id = str(sample.get("id") or "unknown")
        skip_dims = set(sample.get("skip_dimensions") or [])

        for label, evaluator in checks.items():
            if label in skip_dims:
                stats[label]["skipped"] += 1
                continue

            passed, detail = evaluator(sample)
            if detail == "skip":
                stats[label]["skipped"] += 1
                continue
            stats[label]["total"] += 1
            if passed:
                stats[label]["passed"] += 1
            else:
                failures.append({
                    "sample_id": sample_id,
                    "category": label,
                    "detail": detail,
                })

    grand_total = sum(item["total"] for item in stats.values())
    grand_passed = sum(item["passed"] for item in stats.values())
    grand_skipped = sum(item["skipped"] for item in stats.values())
    grand_rate = (grand_passed / grand_total * 100.0) if grand_total else 0.0

    print(f"总样本数: {len(samples)}")
    print(f"总检查项: {grand_total}（跳过 {grand_skipped}）")
    print(f"总通过率: {grand_passed}/{grand_total} ({grand_rate:.1f}%)")
    for label in ("api", "args", "semantic", "route", "followup"):
        total = stats[label]["total"]
        passed = stats[label]["passed"]
        skipped = stats[label]["skipped"]
        rate = (passed / total * 100.0) if total else 0.0
        print(f"- {label}: {passed}/{total} ({rate:.1f}%) [跳过 {skipped}]")

    if failures:
        print(f"\n失败样本 ({len(failures)}):")
        for failure in failures:
            print(f"- [{failure['category']}] {failure['sample_id']}: {failure['detail']}")
        return 1

    print("\n所有样本通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
