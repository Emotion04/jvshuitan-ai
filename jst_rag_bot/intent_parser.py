import re


_SUBJECT_SYNONYMS = (
    ("店铺", ("店铺", "门店", "网店")),
    ("商品", ("商品", "货品", "sku", "SKU")),
    ("订单", ("订单", "销售单", "出库单")),
    ("仓库", ("仓库", "仓")),
    ("物流", ("物流", "快递", "运单")),
    ("供应商", ("供应商", "供货商")),
    ("分销商", ("分销商", "渠道商")),
    ("用户", ("用户", "账号", "人员")),
    ("库存", ("库存", "可用数", "在库")),
)

_AMBIGUOUS_BATCH_PATTERNS = (
    r"(?:先看|先查|先返回|先给我看|先给我|先来|先拿|先取|先拉|先展示|先显示|先看下|先看看|先查下|先查一下|给我看|给我来|给我返回|给我查|查前|看前|返回前|给我先看|给我先来|前)\s*([0-9零〇一二三四五六七八九十百千两]+)\s*(?:条|條|个|件|笔|筆|条数据|条记录)",
)

_EXPLICIT_PAGE_PATTERNS = (
    r"第\s*[0-9零〇一二三四五六七八九十百千两]+\s*页",
    r"(?:每页|一页|每一页|每頁|一頁)\s*[0-9零〇一二三四五六七八九十百千两]+",
    r"[0-9零〇一二三四五六七八九十百千两]+\s*(?:条|條|个|件|笔|筆)\s*(?:一页|每页|每一页|每頁|一頁)",
)


def _infer_subject(text, api_meta):
    combined = " ".join([
        str(text or ""),
        str((api_meta or {}).get("description") or ""),
        str((api_meta or {}).get("api_path") or ""),
    ])
    lowered = combined.lower()
    for label, aliases in _SUBJECT_SYNONYMS:
        if any(str(alias).lower() in lowered for alias in aliases):
            return label
    return ""


def _infer_operation(text, args):
    compact = str(text or "").strip()
    if any(token in compact for token in ("汇总", "总结", "统计", "分析", "对比")):
        return "summary"
    if any(token in compact for token in ("详情", "明细")):
        return "detail"
    if any(token in compact for token in ("列表", "全部", "所有", "有哪些")):
        return "list"
    if isinstance(args, dict) and any(_is_identifier_key(key) for key in args):
        return "detail"
    return "query"


def _infer_intent(operation, action_family):
    if action_family == "delete":
        return "delete"
    if action_family == "write":
        return "update"
    if operation == "list":
        return "query_list"
    if operation == "detail":
        return "query_detail"
    if operation == "summary":
        return "query_summary"
    return "api_call"


def _is_identifier_key(name):
    lowered = str(name or "").lower()
    return lowered == "id" or lowered.endswith("_id") or (lowered.endswith("id") and len(lowered) <= 30)


def _infer_time_range_from_args(args):
    begin_candidates = []
    end_candidates = []
    for key in args or {}:
        lowered = str(key).lower()
        if any(token in lowered for token in ("begin", "start", "from")):
            begin_candidates.append(key)
        if any(token in lowered for token in ("end", "to")):
            end_candidates.append(key)

    def base_key(name):
        lowered = str(name).lower()
        lowered = re.sub(r"(begin|start|from)", "", lowered)
        lowered = re.sub(r"(end|to)", "", lowered)
        return re.sub(r"[_\-\s]+", "", lowered).strip()

    for begin_name in begin_candidates:
        begin_base = base_key(begin_name)
        if not begin_base:
            continue
        for end_name in end_candidates:
            if begin_base == base_key(end_name):
                begin_value = args.get(begin_name)
                end_value = args.get(end_name)
                if begin_value not in (None, "") and end_value not in (None, ""):
                    return {
                        "begin_param": begin_name,
                        "end_param": end_name,
                        "begin": begin_value,
                        "end": end_value,
                    }
    return None


def _build_filters(args, page_keys, time_range, identifier):
    filters = []
    skipped = set(page_keys or [])
    if time_range:
        skipped.add(time_range.get("begin_param"))
        skipped.add(time_range.get("end_param"))
    if isinstance(identifier, dict):
        skipped.update(identifier.keys())

    for key, value in (args or {}).items():
        if key in skipped or value in (None, "", [], {}):
            continue
        lowered = str(key or "").lower()
        if "sort" in lowered or "order" in lowered:
            continue
        filters.append({
            "field": key,
            "operator": "eq",
            "value": value,
        })
    return filters


def _build_sort(args):
    sort = []
    for key, value in (args or {}).items():
        lowered = str(key or "").lower()
        if ("sort" not in lowered and "order" not in lowered) or value in (None, "", [], {}):
            continue
        direction = str(value).strip().lower()
        if direction not in {"asc", "desc"}:
            direction = "custom"
        sort.append({
            "field": key,
            "direction": direction,
            "value": value,
        })
    return sort


def _detect_ambiguity(text):
    compact = str(text or "").strip()
    if not compact:
        return ""
    has_explicit_page = any(re.search(pattern, compact, re.I) for pattern in _EXPLICIT_PAGE_PATTERNS)
    if has_explicit_page:
        return ""
    for pattern in _AMBIGUOUS_BATCH_PATTERNS:
        if re.search(pattern, compact, re.I):
            return "用户表达可能是“前 N 条”或“每页 N 条”，分页语义仍不够明确"
    return ""


def build_clarification_message(semantic):
    semantic = semantic or {}
    reason = (semantic.get("ambiguity_reason") or "").strip()
    if "前 N 条" in reason or "每页 N 条" in reason:
        size = None
        pagination = semantic.get("pagination") or {}
        if isinstance(pagination, dict):
            size = pagination.get("page_size")
        if size:
            return f"我先确认一下，你是想看第一页 {size} 条，还是想把每页设置成 {size} 条？"
        return "我先确认一下，你说的是“前几条”，还是“每页几条”？"
    return "我这边还需要你补一句更明确的说明，再继续执行。"


def build_semantic_snapshot(
    user_input,
    api_meta,
    args,
    action_family="unknown",
    page_index_param_names=None,
    page_size_param_names=None,
    positive_int_coercer=None,
):
    text = (user_input or "").strip()
    args = args if isinstance(args, dict) else {}
    page_index_param_names = tuple(page_index_param_names or ())
    page_size_param_names = tuple(page_size_param_names or ())
    positive_int_coercer = positive_int_coercer or (lambda value: value if isinstance(value, int) and value > 0 else None)

    subject = _infer_subject(text, api_meta)
    operation = _infer_operation(text, args)
    intent = _infer_intent(operation, action_family)
    pagination = {}

    page_key = next((name for name in page_index_param_names if name in args), "")
    page_size_key = next((name for name in page_size_param_names if name in args), "")
    page_value = positive_int_coercer(args.get(page_key)) if page_key else None
    page_size_value = positive_int_coercer(args.get(page_size_key)) if page_size_key else None
    if page_value is not None:
        pagination["page"] = page_value
        pagination["page_param"] = page_key
    if page_size_value is not None:
        pagination["page_size"] = page_size_value
        pagination["page_size_param"] = page_size_key

    identifier = {}
    for key, value in args.items():
        if _is_identifier_key(key) and value not in (None, "", [], {}):
            identifier[key] = value

    time_range = _infer_time_range_from_args(args)
    filters = _build_filters(args, [page_key, page_size_key], time_range, identifier)
    sort = _build_sort(args)
    ambiguity_reason = _detect_ambiguity(text)

    confidence = 0.55
    if subject:
        confidence += 0.08
    if operation and operation != "query":
        confidence += 0.05
    if (api_meta or {}).get("api_path"):
        confidence += 0.06
    if pagination:
        confidence += 0.08
    if time_range:
        confidence += 0.1
    if identifier:
        confidence += 0.08
    if filters:
        confidence += min(len(filters), 3) * 0.03
    if sort:
        confidence += 0.03
    if ambiguity_reason:
        confidence -= 0.25

    confidence = float(min(max(confidence, 0.15), 0.98))

    return {
        "intent": intent,
        "subject": subject,
        "operation": operation,
        "action_family": action_family or "unknown",
        "api_path": (api_meta or {}).get("api_path", ""),
        "pagination": pagination or None,
        "filters": filters,
        "sort": sort,
        "time_range": time_range,
        "identifier": identifier or None,
        "confidence": confidence,
        "needs_clarification": bool(ambiguity_reason),
        "ambiguity_reason": ambiguity_reason,
    }
