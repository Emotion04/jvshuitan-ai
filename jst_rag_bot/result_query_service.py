from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from typing import Any

from result_compare_service import build_result_compare_payload

def _normalize_match_text(text: Any) -> str:
    return re.sub(r"[\s\-_:/：,.，。!?！？、()（）\[\]【】\"'`]", "", str(text or "")).lower()


def _tokenize(text: Any) -> list[str]:
    return re.findall(r"[\u4e00-\u9fff]{1,8}|[A-Za-z0-9_]+", str(text or ""))


def _coerce_chinese_number(value: str) -> int | None:
    if value is None:
        return None
    if str(value).isdigit():
        return int(value)
    mapping = {
        "零": 0,
        "〇": 0,
        "一": 1,
        "二": 2,
        "两": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
        "十": 10,
    }
    text = str(value).strip()
    if not text:
        return None
    if text == "十":
        return 10
    if "十" in text:
        parts = text.split("十")
        if len(parts) == 2:
            left = mapping.get(parts[0], 1 if parts[0] == "" else None)
            right = mapping.get(parts[1], 0 if parts[1] == "" else None)
            if left is not None and right is not None:
                return left * 10 + right
    total = 0
    for char in text:
        if char not in mapping:
            return None
        total = total * 10 + mapping[char]
    return total


def _coerce_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", str(value).replace(",", ""))
    if not match:
        return None
    try:
        return float(match.group(0))
    except Exception:
        return None


def _extract_recent_result_row_index(text: str, rows: list[dict[str, Any]]) -> int | None:
    if any(term in text for term in ("第一个", "第一条")):
        return 0
    if any(term in text for term in ("第二个", "第二条")):
        return 1
    compact = re.sub(r"\s+", "", str(text or ""))
    if rows:
        if any(term in text for term in ("最后一个", "最后一条", "最后那个", "最后那条", "最后一行", "最后呢", "那最后")):
            return len(rows) - 1
        if re.search(r"最后(?:的)?(?:(?:一)?个|(?:一)?条|那(?:个|条)|一行)?(?:呢|吗|嘛|？|\?)?$", compact):
            return len(rows) - 1
    match = re.search(r"第\s*([0-9]+|[一二三四五六七八九十两零〇]+)\s*(?:条|个|行)", text)
    if not match:
        return None
    value = _coerce_chinese_number(match.group(1))
    if isinstance(value, int) and value > 0:
        return value - 1
    return None


def _pick_recent_result_header(text: str, headers: list[str]) -> str:
    normalized_text = _normalize_match_text(text)
    text_tokens = set(_tokenize(text))
    best_header = ""
    best_score = 0
    for header in headers or []:
        header_text = str(header or "").strip()
        if not header_text:
            continue
        normalized_header = _normalize_match_text(header_text)
        score = 0
        if normalized_header and normalized_header in normalized_text:
            score += 20 + len(normalized_header)
        if normalized_text and normalized_text in normalized_header:
            score += 12
        overlap = text_tokens & set(_tokenize(header_text))
        if overlap:
            score += len(overlap) * 4
        if score > best_score:
            best_score = score
            best_header = header_text
    return best_header if best_score >= 6 else ""


def _pick_header_by_keyword_hint(text: str, headers: list[str]) -> str:
    hint_keywords = ("供应商", "店铺", "仓库", "订单", "商品", "货品", "物流", "平台")
    normalized_headers = [str(header).strip() for header in headers or [] if str(header).strip()]
    for keyword in hint_keywords:
        if keyword not in text:
            continue
        candidates = [header for header in normalized_headers if keyword in header]
        if not candidates:
            continue
        for preferred_keyword in ("名称", "名字", "编号", "编码", "ID", "id"):
            for header in candidates:
                if preferred_keyword in header:
                    return header
        return candidates[0]
    return ""


def _format_recent_result_values(values: list[Any], limit: int = 12) -> str:
    items = [str(value).strip() for value in values if str(value).strip()]
    unique_values = list(dict.fromkeys(items))
    if not unique_values:
        return ""
    suffix = " 等" if len(unique_values) > limit else ""
    return "、".join(unique_values[:limit]) + suffix


def _looks_like_question_placeholder(value: str) -> bool:
    text = str(value or "").strip()
    if not text:
        return True
    question_terms = ("什么", "多少", "几", "哪", "哪个", "哪一个", "吗", "呢", "嘛")
    return any(text == term or text.startswith(term) for term in question_terms)


def _extract_filter_conditions(text: str, headers: list[str]) -> list[dict[str, str]]:
    conditions = []
    patterns = [
        r"(?:按|按照)\s*(?P<field>[\u4e00-\u9fffA-Za-z0-9_\-]+?)\s*(?:为|是|=|:|：)\s*(?P<value>[\u4e00-\u9fffA-Za-z0-9_\-.]+)",
        r"(?:只看|仅看|筛选|过滤)\s*(?P<field>[\u4e00-\u9fffA-Za-z0-9_\-]+?)\s*(?:为|是|=|:|：)\s*(?P<value>[\u4e00-\u9fffA-Za-z0-9_\-.]+)",
        r"(?P<field>[\u4e00-\u9fffA-Za-z0-9_\-]+?)\s*[\"“](?P<value>[^\"”]+)[\"”]",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, text):
            field_name = _pick_recent_result_header(match.group("field") or "", headers) or _pick_header_by_keyword_hint(match.group("field") or "", headers)
            value = str(match.groupdict().get("value") or "").strip().strip("的")
            if field_name and value:
                if _looks_like_question_placeholder(value):
                    continue
                conditions.append({"field": field_name, "value": value, "operator": "contains"})
    if conditions:
        return conditions
    for header in headers or []:
        header_text = str(header or "").strip()
        aliases = {header_text}
        for suffix in ("名称", "名字", "编号", "编码", "ID", "id"):
            aliases.add(header_text.replace(suffix, "").strip())
        for alias in [item for item in aliases if item]:
            match = re.search(
                rf"{re.escape(alias)}\s*[\"“]?(?P<value>[\u4e00-\u9fffA-Za-z0-9_\-.]+?)[\"”]?(?=(哪|哪个|哪一|什么|多少|几|最|有没|是否|列表|有哪些|都有哪些|$))",
                text,
            )
            if not match:
                continue
            value = str(match.group("value") or "").strip().strip("的")
            if value and not _looks_like_question_placeholder(value):
                return [{"field": header_text, "value": value, "operator": "contains"}]
    normalized_text = _normalize_match_text(text)
    for header in headers or []:
        header_text = str(header or "").strip()
        if not header_text:
            continue
        normalized_header = _normalize_match_text(header_text)
        if not normalized_header or normalized_header not in normalized_text:
            continue
        match = re.search(
            rf"{re.escape(header_text)}\s*(?:为|是|=|:|：)\s*([\u4e00-\u9fffA-Za-z0-9_\-.]+)",
            text,
        )
        if match:
            value = str(match.group(1) or "").strip().strip("的")
            if value and not _looks_like_question_placeholder(value):
                return [{"field": header_text, "value": value, "operator": "contains"}]
    if any(term in text for term in ("只看", "筛选", "过滤")):
        cleaned = re.sub(r"^(只看|仅看|只要|仅要|只显示|仅显示|筛选|过滤)", "", text).strip(" ：:，,。")
        if cleaned:
            return [{"keyword": cleaned, "operator": "keyword"}]
    return []


def _extract_sort_instruction(text: str, headers: list[str]) -> dict[str, Any]:
    match = re.search(r"(?:按|按照)\s*([\u4e00-\u9fffA-Za-z0-9_\-]+)\s*(升序|降序|从小到大|从大到小|倒序|正序)", text)
    if not match:
        return {}
    field = _pick_recent_result_header(match.group(1), headers)
    direction = match.group(2)
    if not field:
        return {}
    descending = direction in {"降序", "从大到小", "倒序"}
    return {"field": field, "descending": descending}


def _extract_aggregate_instruction(text: str, headers: list[str]) -> dict[str, Any]:
    patterns = [
        r"(?:按|按照)\s*([\u4e00-\u9fffA-Za-z0-9_\-]+)\s*(?:统计|聚合|分组|看分布|看占比|分布|占比)",
        r"([\u4e00-\u9fffA-Za-z0-9_\-]+)\s*(?:分布|占比|统计|聚合)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        field = _pick_recent_result_header(match.group(1), headers) or _pick_header_by_keyword_hint(match.group(1), headers)
        if field:
            top_n_match = re.search(r"(?:top|前)\s*([0-9]+)", text, re.I)
            top_n = int(top_n_match.group(1)) if top_n_match else 10
            return {"field": field, "top_n": max(1, min(top_n, 50))}
    if _looks_like_count_request(text) and any(term in text for term in ("每个", "各个", "各自", "分别", "每家", "各家")):
        field = _pick_recent_result_header(text, headers) or _pick_header_by_keyword_hint(text, headers)
        if field:
            top_n_match = re.search(r"(?:top|前)\s*([0-9]+)", text, re.I)
            top_n = int(top_n_match.group(1)) if top_n_match else 20
            return {"field": field, "top_n": max(1, min(top_n, 100))}
    return {}


def _extract_extreme_instruction(text: str, headers: list[str]) -> dict[str, Any]:
    normalized_text = str(text or "").strip()
    if not normalized_text:
        return {}
    if not any(term in normalized_text for term in ("最多", "最少", "最高", "最低", "最好", "最差")):
        return {}
    field = _pick_recent_result_header(normalized_text, headers) or _pick_header_by_keyword_hint(normalized_text, headers)
    if not field:
        return {}
    if any(term in normalized_text for term in ("最多", "最高", "最好")):
        return {"field": field, "mode": "max"}
    return {"field": field, "mode": "min"}


def _extract_range_instruction(text: str) -> dict[str, int]:
    range_match = re.search(r"([0-9]+)\s*(?:到|-|~)\s*([0-9]+)\s*(?:条|行|个)?", text)
    if range_match:
        start = max(1, int(range_match.group(1)))
        end = max(start, int(range_match.group(2)))
        return {"start": start, "end": end}
    page_match = re.search(r"第\s*([0-9]+)\s*页", text)
    size_match = re.search(r"每页\s*([0-9]+)\s*(?:条|行|个)", text)
    if page_match:
        page = max(1, int(page_match.group(1)))
        page_size = max(1, int(size_match.group(1))) if size_match else 10
        start = (page - 1) * page_size + 1
        return {"start": start, "end": start + page_size - 1}
    return {}


def _looks_like_count_request(text: str) -> bool:
    terms = ("几条", "多少条", "多少行", "总数", "多少个", "多少件", "数量", "有多少")
    return any(term in text for term in terms)


def _looks_like_summary_request(text: str) -> bool:
    terms = ("总结", "概括", "汇总", "解释", "说明", "归纳")
    return any(term in text for term in terms)


def _looks_like_analysis_request(text: str) -> bool:
    terms = (
        "分析", "规律", "特征", "异常", "洞察", "分布", "趋势", "占比",
        "表里的数据", "表中数据", "表数据", "这表", "这张表", "这个表", "表里的内容", "表里的记录",
    )
    return any(term in text for term in terms)


def _looks_like_compare_request(text: str) -> bool:
    return any(term in text for term in ("对比", "比较", "相比", "和上一个", "跟上一个", "和刚才", "跟刚才"))


def _row_matches(row: dict[str, Any], condition: dict[str, str]) -> bool:
    if condition.get("field") and condition.get("value"):
        field_value = str(row.get(condition["field"], "") or "")
        return _normalize_match_text(condition["value"]) in _normalize_match_text(field_value)
    if condition.get("keyword"):
        row_text = " ".join([str(item) for item in row.values() if item not in (None, "", [], {})])
        return _normalize_match_text(condition["keyword"]) in _normalize_match_text(row_text)
    return False


def _row_preview(row: dict[str, Any], headers: list[str], limit: int = 5) -> str:
    show_headers = headers[:limit] or list(row.keys())[:limit]
    return "，".join([f"{header}={row.get(header, '')}" for header in show_headers])


def _build_query_intent(user_input: str, recent_result: dict[str, Any]) -> dict[str, Any]:
    text = (user_input or "").strip()
    table_data = recent_result.get("table_data") if isinstance(recent_result.get("table_data"), dict) else {}
    headers = [str(item) for item in (table_data.get("headers") or []) if str(item).strip()]
    rows = [row for row in (table_data.get("rows") or []) if isinstance(row, dict)]
    return {
        "summary": _looks_like_summary_request(text),
        "analysis": _looks_like_analysis_request(text),
        "compare": _looks_like_compare_request(text),
        "show_headers": any(term in text for term in ("表头", "字段", "哪一列", "这一列")),
        "count": _looks_like_count_request(text),
        "row_index": _extract_recent_result_row_index(text, rows),
        "field": _pick_recent_result_header(text, headers) or _pick_header_by_keyword_hint(text, headers),
        "filters": _extract_filter_conditions(text, headers),
        "sort": _extract_sort_instruction(text, headers),
        "aggregate": _extract_aggregate_instruction(text, headers),
        "extreme": _extract_extreme_instruction(text, headers),
        "range": _extract_range_instruction(text),
        "list_values": any(term in text for term in ("有哪些", "有什么", "都有哪些", "都有什么", "列表", "名字", "名称", "编号")),
    }


def build_result_query_trace(user_input: str, recent_result: dict[str, Any] | None = None) -> dict[str, Any]:
    text = (user_input or "").strip()
    if not text or not isinstance(recent_result, dict):
        return {}

    table_data = recent_result.get("table_data") if isinstance(recent_result.get("table_data"), dict) else {}
    headers = [str(item) for item in (table_data.get("headers") or []) if str(item).strip()]
    rows = [row for row in (table_data.get("rows") or []) if isinstance(row, dict)]
    total_rows = recent_result.get("total_rows") if isinstance(recent_result.get("total_rows"), int) else len(rows)
    intent = _build_query_intent(text, recent_result)
    filtered_rows = _apply_filters(rows, intent["filters"])
    sorted_rows = _apply_sort(filtered_rows, intent["sort"]) if intent["sort"] else list(filtered_rows)

    operation = "lookup"
    if intent["compare"]:
        operation = "compare"
    elif intent["analysis"]:
        operation = "analysis"
    elif intent["extreme"]:
        operation = "rank_lookup"
    elif intent["aggregate"]:
        operation = "aggregate"
    elif intent["summary"]:
        operation = "summary"
    elif intent["filters"]:
        operation = "filter"
    elif intent["sort"]:
        operation = "sort"
    elif intent["range"]:
        operation = "range"
    elif intent["row_index"] is not None:
        operation = "row_lookup"
    elif intent["show_headers"] or intent["field"]:
        operation = "field_lookup"
    elif intent["count"]:
        operation = "count"

    preview_range = {}
    if intent["range"]:
        preview_range = {
            "start": max(1, int(intent["range"]["start"])),
            "end": max(1, int(intent["range"]["end"])),
        }

    reference = recent_result.get("result_reference") if isinstance(recent_result.get("result_reference"), dict) else {}
    return {
        "query": text,
        "operation": operation,
        "api_path": str(recent_result.get("api_url", "") or ""),
        "tool_name": str(recent_result.get("tool_name", "") or ""),
        "active_result_id": recent_result.get("api_result_id") or reference.get("active_result_id"),
        "reference_mode": reference.get("reference_mode") or "latest",
        "total_rows": total_rows,
        "header_count": len(headers),
        "matched_field": intent["field"] or "",
        "requested_row_index": intent["row_index"] + 1 if isinstance(intent["row_index"], int) else None,
        "filters": intent["filters"] or [],
        "filtered_rows": len(filtered_rows),
        "sort": intent["sort"] or {},
        "aggregate": intent["aggregate"] or {},
        "range": preview_range,
        "range_preview_count": len(sorted_rows[preview_range["start"] - 1:preview_range["end"]]) if preview_range else 0,
        "show_headers": bool(intent["show_headers"]),
        "count_requested": bool(intent["count"]),
        "list_values_requested": bool(intent["list_values"]),
        "available_headers_sample": headers[:12],
    }


def _build_recent_result_summary_answer(recent_result: dict[str, Any], headers: list[str], rows: list[dict[str, Any]], total_rows: int) -> str:
    lines = []
    api_url = str(recent_result.get("api_url", "") or "")
    reference = recent_result.get("result_reference", {}) if isinstance(recent_result.get("result_reference"), dict) else {}
    if api_url:
        lines.append(f"当前追问结果来自 `{api_url}`。")
    if reference.get("reference_mode") == "explicit_result":
        lines.append(f"这次是基于你显式引用的结果继续追问。")
    lines.append(f"当前归档里共有 {total_rows} 条结果。")
    if headers:
        lines.append("字段包括：" + "、".join(headers[:12]) + "。")
    if rows:
        lines.append("示例记录：")
        for index, row in enumerate(rows[:3], 1):
            lines.append(f"{index}. {_row_preview(row, headers, limit=4)}")
    lines.append("如果需要，我可以继续按字段筛选、排序、聚合、分页查看，或者和上一个结果做对比。")
    return "\n".join(lines)


def _build_recent_result_analysis_answer(
    recent_result: dict[str, Any],
    headers: list[str],
    rows: list[dict[str, Any]],
    total_rows: int,
) -> str:
    lines = []
    api_url = str(recent_result.get("api_url", "") or "")
    reference = recent_result.get("result_reference", {}) if isinstance(recent_result.get("result_reference"), dict) else {}
    result_stats = recent_result.get("result_stats") if isinstance(recent_result.get("result_stats"), dict) else {}
    compare_payload = recent_result.get("comparison_result") if isinstance(recent_result.get("comparison_result"), dict) else None

    if api_url:
        lines.append(f"当前分析结果来自 `{api_url}`。")
    if reference.get("reference_mode") == "explicit_result":
        lines.append("这次是基于你显式引用的历史结果继续分析。")
    lines.append(f"当前归档里共有 {total_rows} 条结果。")
    if headers:
        lines.append(f"结果包含 {len(headers)} 个字段，主要字段有：{'、'.join(headers[:12])}。")

    if result_stats:
        categorical = result_stats.get("categorical_summaries") or []
        numeric = result_stats.get("numeric_summaries") or []
        times = result_stats.get("time_summaries") or []
        empties = result_stats.get("empty_value_summaries") or []

        findings = []
        for item in categorical[:3]:
            field = item.get("field")
            top_values = item.get("top_values") or []
            parts = [
                f"{entry.get('value')}×{entry.get('count')}"
                for entry in top_values[:4]
                if entry.get("value") not in (None, "")
            ]
            if field and parts:
                findings.append(f"{field}分布较集中：{'，'.join(parts)}")
        for item in numeric[:2]:
            field = item.get("field")
            if field:
                findings.append(f"{field}范围在 {item.get('min')} ~ {item.get('max')}")
        for item in times[:2]:
            field = item.get("field")
            if field:
                findings.append(f"{field}时间范围为 {item.get('min')} ~ {item.get('max')}")
        for item in empties[:3]:
            field = item.get("field")
            empty_count = item.get("empty_count")
            if field and isinstance(empty_count, int) and empty_count > 0:
                findings.append(f"{field}存在 {empty_count} 条空值")
        if findings:
            lines.append("结构化发现：")
            for index, finding in enumerate(findings[:8], 1):
                lines.append(f"{index}. {finding}。")

    if compare_payload:
        compare_summary = build_result_compare_payload(recent_result, compare_payload)
        if compare_summary and compare_summary.get("summary"):
            lines.append(f"和对比基线相比：{compare_summary['summary']}")

    if rows:
        lines.append("样本观察：")
        for index, row in enumerate(rows[:2], 1):
            lines.append(f"{index}. {_row_preview(row, headers, limit=5)}")

    if len(lines) <= 3:
        return _build_recent_result_summary_answer(recent_result, headers, rows, total_rows)
    lines.append("如果你要，我可以继续按某个字段做聚合、筛选异常值，或者和另一份结果继续对比。")
    return "\n".join(lines)


def _guess_metric_field(text: str, headers: list[str], group_field: str = "") -> str:
    normalized_headers = [str(header).strip() for header in headers or [] if str(header).strip()]
    if not normalized_headers:
        return ""

    candidate_groups = []
    if "商品" in text:
        candidate_groups.append(("商品编码", "商品款式编码", "商品编号", "货品编码", "货品编号", "SKU编码", "SKU编号", "商品ID", "款式编码"))
    if "订单" in text:
        candidate_groups.append(("订单号", "单号", "出库单号"))
    if "店铺" in text:
        candidate_groups.append(("店铺名称", "店铺编号", "shop_id"))

    for group in candidate_groups:
        for keyword in group:
            for header in normalized_headers:
                if header == group_field:
                    continue
                if keyword in header:
                    return header

    fallback_keywords = ("编码", "编号", "ID", "id")
    for keyword in fallback_keywords:
        for header in normalized_headers:
            if header == group_field:
                continue
            if keyword in header:
                return header
    return ""


def _describe_metric_unit(text: str, metric_field: str) -> str:
    field_text = str(metric_field or "")
    if "商品" in text or "商品" in field_text or "SKU" in field_text.upper() or "货品" in field_text:
        return "个商品"
    if "订单" in text or "订单" in field_text or "单号" in field_text:
        return "笔订单"
    if "店铺" in text or "店铺" in field_text:
        return "个店铺"
    return "条记录"


def _build_aggregate_answer(
    text: str,
    rows: list[dict[str, Any]],
    aggregate_field: str,
    top_n: int,
) -> str:
    counter = Counter()
    distinct_values: dict[str, set[str]] = defaultdict(set)
    empty_count = 0
    metric_field = _guess_metric_field(text, list(rows[0].keys()) if rows else [], group_field=aggregate_field)

    for row in rows:
        value = str(row.get(aggregate_field, "") or "").strip()
        if not value:
            empty_count += 1
            continue
        counter[value] += 1
        if metric_field:
            metric_value = str(row.get(metric_field, "") or "").strip()
            if metric_value:
                distinct_values[value].add(metric_value)

    if not counter:
        return ""

    group_unit = "个值"
    if "名称" in aggregate_field:
        group_unit = "个名称"
    if "供应商" in aggregate_field:
        group_unit = "个供应商"
    elif "店铺" in aggregate_field:
        group_unit = "个店铺"

    lines = [f"按“{aggregate_field}”汇总后，共识别到 {len(counter)} {group_unit}："]
    metric_unit = _describe_metric_unit(text, metric_field)
    total = sum(counter.values()) + empty_count
    for index, (value, count) in enumerate(counter.most_common(top_n), 1):
        if metric_field and distinct_values.get(value):
            metric_count = len(distinct_values[value])
            if metric_count == count:
                lines.append(f"{index}. {value}：{metric_count} {metric_unit}")
            else:
                lines.append(f"{index}. {value}：{metric_count} {metric_unit}，对应 {count} 条记录")
            continue
        percent = (count / total * 100) if total else 0
        lines.append(f"{index}. {value}：{count} 条，占比 {percent:.1f}%")
    if empty_count:
        lines.append(f"另外“{aggregate_field}”为空的记录有 {empty_count} 条。")
    return "\n".join(lines)


def _collect_group_metrics(text: str, rows: list[dict[str, Any]], group_field: str) -> tuple[list[tuple[str, int, int]], str]:
    counter = Counter()
    distinct_values: dict[str, set[str]] = defaultdict(set)
    metric_field = _guess_metric_field(text, list(rows[0].keys()) if rows else [], group_field=group_field)

    for row in rows:
        value = str(row.get(group_field, "") or "").strip()
        if not value:
            continue
        counter[value] += 1
        if metric_field:
            metric_value = str(row.get(metric_field, "") or "").strip()
            if metric_value:
                distinct_values[value].add(metric_value)

    items = []
    for value, count in counter.items():
        metric_count = len(distinct_values[value]) if metric_field and distinct_values.get(value) else count
        items.append((value, metric_count, count))
    items.sort(key=lambda item: (-item[1], -item[2], item[0]))
    return items, metric_field


def _build_extreme_answer(text: str, rows: list[dict[str, Any]], extreme_instruction: dict[str, Any]) -> str:
    field = extreme_instruction.get("field")
    mode = extreme_instruction.get("mode")
    if not field or mode not in {"max", "min"} or not rows:
        return ""

    items, metric_field = _collect_group_metrics(text, rows, field)
    if not items:
        return ""
    if mode == "min":
        items = sorted(items, key=lambda item: (item[1], item[2], item[0]))
    target_value, metric_count, row_count = items[0]
    metric_unit = _describe_metric_unit(text, metric_field)
    if metric_count == row_count:
        count_text = f"{metric_count} {metric_unit}"
    else:
        count_text = f"{metric_count} {metric_unit}，对应 {row_count} 条记录"
    if mode == "max":
        return f"最多的是“{target_value}”，共有 {count_text}。"
    return f"最少的是“{target_value}”，共有 {count_text}。"


def _apply_filters(rows: list[dict[str, Any]], conditions: list[dict[str, str]]) -> list[dict[str, Any]]:
    if not conditions:
        return list(rows)
    filtered = []
    for row in rows:
        if all(_row_matches(row, condition) for condition in conditions):
            filtered.append(row)
    return filtered


def _apply_sort(rows: list[dict[str, Any]], sort_instruction: dict[str, Any]) -> list[dict[str, Any]]:
    field = sort_instruction.get("field")
    if not field:
        return list(rows)
    descending = bool(sort_instruction.get("descending"))
    return sorted(
        rows,
        key=lambda row: (
            _coerce_float(row.get(field)) is None,
            _coerce_float(row.get(field)) if _coerce_float(row.get(field)) is not None else str(row.get(field, "")),
        ),
        reverse=descending,
    )


def _build_compare_answer(recent_result: dict[str, Any], comparison_result: dict[str, Any]) -> str:
    compare_payload = build_result_compare_payload(recent_result, comparison_result)
    if not compare_payload:
        return "这两份结果暂时没有足够的数据做对比。"
    lines = [compare_payload.get("summary", "已完成结果对比。")]
    if compare_payload.get("key_field"):
        lines.append(f"本次按业务主键“{compare_payload['key_field']}”进行比对。")
    if compare_payload.get("changed"):
        first_changed = compare_payload["changed"][0]
        change_preview = []
        for item in first_changed.get("changes", [])[:4]:
            change_preview.append(f"{item['field']}: {item['previous']} -> {item['current']}")
        if change_preview:
            lines.append(f"例如 {compare_payload['key_field']}={first_changed.get('key')} 这条记录有变化：" + "；".join(change_preview) + "。")
    if compare_payload.get("added"):
        lines.append("新增示例：" + "、".join([str(item.get("key")) for item in compare_payload["added"][:5]]) + "。")
    if compare_payload.get("removed"):
        lines.append("减少示例：" + "、".join([str(item.get("key")) for item in compare_payload["removed"][:5]]) + "。")
    return "\n".join(lines)


def answer_recent_result_query(user_input: str, recent_result: dict[str, Any] | None = None) -> str:
    text = (user_input or "").strip()
    if not text or not isinstance(recent_result, dict):
        return ""
    table_data = recent_result.get("table_data") if isinstance(recent_result.get("table_data"), dict) else {}
    headers = [str(item) for item in (table_data.get("headers") or []) if str(item).strip()]
    rows = [row for row in (table_data.get("rows") or []) if isinstance(row, dict)]
    total_rows = recent_result.get("total_rows") if isinstance(recent_result.get("total_rows"), int) else len(rows)
    if not headers and not rows and not total_rows:
        return ""

    intent = _build_query_intent(text, recent_result)
    comparison_result = recent_result.get("comparison_result") if isinstance(recent_result.get("comparison_result"), dict) else None

    if intent["compare"] and comparison_result:
        return _build_compare_answer(recent_result, comparison_result)

    if intent["aggregate"] and rows:
        aggregate_field = intent["aggregate"].get("field")
        if aggregate_field:
            aggregate_answer = _build_aggregate_answer(
                text,
                _apply_filters(rows, intent["filters"]),
                aggregate_field,
                intent["aggregate"].get("top_n", 10),
            )
            if aggregate_answer:
                return aggregate_answer

    working_rows = _apply_filters(rows, intent["filters"])
    if intent["filters"] and not working_rows:
        return "当前引用结果里没有找到符合条件的记录，你可以换个字段或值再试试。"
    if intent["sort"]:
        working_rows = _apply_sort(working_rows, intent["sort"])

    if intent["extreme"] and working_rows:
        extreme_answer = _build_extreme_answer(text, working_rows, intent["extreme"])
        if extreme_answer:
            return extreme_answer

    if intent["analysis"]:
        return _build_recent_result_analysis_answer(recent_result, headers, working_rows or rows, total_rows)

    if intent["summary"]:
        return _build_recent_result_summary_answer(recent_result, headers, working_rows or rows, total_rows)

    if intent["show_headers"] and headers:
        return "当前追问结果里的字段有：" + "、".join(headers) + "。"

    if intent["count"] and total_rows:
        return f"当前追问目标结果一共有 {total_rows} 条。"
    if intent["range"]:
        start = max(1, intent["range"]["start"])
        end = max(start, intent["range"]["end"])
        sliced_rows = working_rows[start - 1:end]
        if not sliced_rows:
            return f"当前结果里没有第 {start} 到第 {end} 条记录。"
        lines = [f"按当前结果的第 {start} 到第 {min(end, len(working_rows))} 条展示："]
        for idx, row in enumerate(sliced_rows[:10], start):
            lines.append(f"{idx}. {_row_preview(row, headers, limit=5)}")
        return "\n".join(lines)

    row_index = intent["row_index"]
    matched_header = intent["field"]
    if matched_header and working_rows:
        if row_index is not None:
            if 0 <= row_index < len(working_rows):
                value = working_rows[row_index].get(matched_header, "")
                if value not in ("", None):
                    return f"当前结果的第 {row_index + 1} 条里，“{matched_header}”是：{value}。"
                return f"当前结果的第 {row_index + 1} 条里，没有记录到“{matched_header}”这个字段值。"
            return f"当前结果里没有第 {row_index + 1} 条记录。"
        if intent["list_values"]:
            values = _format_recent_result_values([row.get(matched_header, "") for row in working_rows])
            if values:
                return f"按当前结果看，“{matched_header}”有：{values}。"

    if row_index is not None:
        if 0 <= row_index < len(working_rows):
            return f"当前结果的第 {row_index + 1} 条是：\n" + json.dumps(working_rows[row_index], ensure_ascii=False, indent=2)
        return f"当前结果里没有第 {row_index + 1} 条记录。"

    if intent["filters"] and working_rows:
        label_parts = []
        for condition in intent["filters"]:
            if condition.get("field") and condition.get("value"):
                label_parts.append(f"{condition['field']}={condition['value']}")
            elif condition.get("keyword"):
                label_parts.append(condition["keyword"])
        lines = [f"按“{' 且 '.join(label_parts)}”筛到 {len(working_rows)} 条："]
        for idx, row in enumerate(working_rows[:5], 1):
            lines.append(f"{idx}. {_row_preview(row, headers, limit=5)}")
        if len(working_rows) > 5:
            lines.append(f"还有 {len(working_rows) - 5} 条未展示。")
        return "\n".join(lines)

    if intent["sort"] and working_rows:
        field = intent["sort"]["field"]
        order_text = "降序" if intent["sort"]["descending"] else "升序"
        lines = [f"已按“{field}”{order_text}整理当前结果，前 5 条如下："]
        for idx, row in enumerate(working_rows[:5], 1):
            lines.append(f"{idx}. {_row_preview(row, headers, limit=5)}")
        return "\n".join(lines)

    return ""


def build_result_followup_hint(user_input: str, recent_result: dict[str, Any] | None = None) -> dict[str, str] | None:
    text = (user_input or "").strip()
    if not text or not isinstance(recent_result, dict):
        return None
    intent = _build_query_intent(text, recent_result)
    if intent["compare"] and isinstance(recent_result.get("comparison_result"), dict):
        return {"content": "我先把当前结果和上一个可对比结果做对比。", "route_reason": "识别为结果对比追问"}
    if intent["analysis"]:
        return {"content": "我先基于当前引用结果做结构化分析。", "route_reason": "识别为结果分析追问"}
    if intent["summary"]:
        return {"content": "我先基于当前引用结果给你做总结。", "route_reason": "识别为结果总结追问"}
    if intent["aggregate"].get("field"):
        return {"content": f"我先按“{intent['aggregate']['field']}”对当前结果做聚合统计。", "route_reason": "识别为结果聚合追问"}
    if intent["filters"]:
        return {"content": "我先把你的问题理解为对当前结果的筛选追问。", "route_reason": "识别为结果筛选追问"}
    if intent["sort"].get("field"):
        return {"content": f"我先按“{intent['sort']['field']}”给当前结果重新排序。", "route_reason": "识别为结果排序追问"}
    if intent["range"]:
        return {"content": "我先按你指定的范围回看当前结果。", "route_reason": "识别为结果分页/范围追问"}
    if intent["row_index"] is not None:
        return {"content": "我先直接回查当前结果里的指定记录。", "route_reason": "识别为结果明细追问"}
    if intent["show_headers"] or intent["field"]:
        return {"content": "我先按当前结果里的字段来回答你。", "route_reason": "识别为结果字段追问"}
    return None
