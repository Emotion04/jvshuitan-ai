# -*- coding:utf-8 -*-
"""
精确查询专用回答器

专门处理结果内的精确查找：
- 第几条是什么
- 某字段的值
- 过滤、排序、翻页
- 计数、范围查询
- 聚合统计

以规则查询和结构化检索为主，不输出分析型长文。
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from typing import Any


def _normalize_match_text(value: Any) -> str:
    return re.sub(r"[\s\-_:/：,.，。!?！？、()（）\[\]【】\"'`]", "", str(value or "")).lower()


def _tokenize(value: Any) -> list[str]:
    return re.findall(r"[一-鿿]{1,8}|[A-Za-z0-9_]+", str(value or ""))


def _coerce_chinese_number(value: str) -> int | None:
    if value is None:
        return None
    if str(value).isdigit():
        return int(value)
    mapping = {
        "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
        "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
    }
    text = str(value).strip()
    if not text:
        return None
    if text == "十":
        return 10
    if "十" in text:
        parts = text.split("十")
        left = mapping.get(parts[0], 1 if parts[0] == "" else None)
        right = mapping.get(parts[1], 0 if parts[1] == "" else None)
        if left is not None and right is not None:
            return left * 10 + right
    return None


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


def _is_empty(value: Any) -> bool:
    if value in (None, "", [], {}):
        return True
    return str(value).strip().lower() in {"null", "none", "nan"}


def _row_preview(row: dict[str, Any], headers: list[str], limit: int = 5) -> str:
    show = headers[:limit] or list(row.keys())[:limit]
    return "，".join([f"{h}={row.get(h, '')}" for h in show])


def _extract_row_index(text: str, max_rows: int) -> int | None:
    """提取行索引（从0开始）。"""
    if not max_rows:
        return None
    if any(t in text for t in ("第一个", "第一条")):
        return 0
    if any(t in text for t in ("第二个", "第二条")):
        return 1
    if any(t in text for t in ("最后一个", "最后一条", "最后一行")):
        return max_rows - 1
    m = re.search(r"第\s*(\d+|[一二三四五六七八九十两零〇]+)\s*(?:条|个|行)", text)
    if not m:
        return None
    value = _coerce_chinese_number(m.group(1))
    if isinstance(value, int) and value > 0:
        return value - 1
    return None


def _pick_header(text: str, headers: list[str]) -> str:
    """从文本中匹配最可能的字段名。"""
    normalized = _normalize_match_text(text)
    text_tokens = set(_tokenize(text))
    best, best_score = "", 0
    for h in headers or []:
        ht = str(h or "").strip()
        if not ht:
            continue
        nh = _normalize_match_text(ht)
        score = 0
        if nh and nh in normalized:
            score += 20 + len(nh)
        if normalized and normalized in nh:
            score += 12
        overlap = text_tokens & set(_tokenize(ht))
        if overlap:
            score += len(overlap) * 4
        if score > best_score:
            best_score, best = score, ht
    return best if best_score >= 6 else ""


# 语义同义词映射：用户自然语言词 → 可能的列名关键词
_SEMANTIC_SYNONYMS: dict[str, list[str]] = {
    "站点": ["platform", "site", "shop_site", "站点", "平台", "渠道"],
    "平台": ["platform", "site", "shop_site", "站点", "渠道"],
    "渠道": ["platform", "site", "channel", "shop_site", "渠道", "站点"],
    "店铺名": ["shop_name", "name", "店铺名称", "名称"],
    "店名": ["shop_name", "name", "店铺名称", "名称"],
    "商家": ["shop_name", "name", "店铺名称", "seller", "merchant"],
    "金额": ["amount", "price", "total", "pay", "金额", "总价", "合计"],
    "时间": ["time", "date", "created", "modified", "时间", "日期"],
    "日期": ["time", "date", "created", "modified", "时间", "日期"],
    "状态": ["status", "state", "状态"],
    "数量": ["qty", "quantity", "count", "num", "数量"],
    "编码": ["code", "id", "no", "编码", "编号"],
    "编号": ["code", "id", "no", "编码", "编号"],
    "仓库": ["wms", "warehouse", "wh", "仓库"],
    "地址": ["address", "addr", "地址", "所在地"],
    "联系人": ["contact", "linkman", "phone", "mobile", "联系人"],
    "电话": ["phone", "mobile", "tel", "contact", "电话"],
    "类型": ["type", "item_type", "kind", "category", "类型", "种类"],
    "种类": ["type", "item_type", "kind", "category", "类型", "种类"],
    "类目": ["category", "cate", "type", "类目", "分类"],
    "分类": ["category", "cate", "type", "类目", "分类"],
    "名称": ["name", "title", "名称", "名字"],
    "地区": ["region", "area", "district", "地区", "区域", "所在地"],
    "区域": ["region", "area", "district", "地区", "区域", "所在地"],
    "城市": ["city", "address", "城市"],
    "省份": ["province", "state", "省份", "省"],
}


def _semantic_match_header(user_word: str, headers: list[str]) -> str | None:
    """通过语义同义词映射查找列名。返回匹配到的列名或 None。"""
    synonyms = _SEMANTIC_SYNONYMS.get(user_word)
    if not synonyms:
        return None
    for syn in synonyms:
        syn_lower = syn.lower()
        for h in headers:
            h_lower = str(h).lower()
            if syn_lower == h_lower:
                return str(h)
    for syn in synonyms:
        syn_lower = syn.lower()
        for h in headers:
            h_lower = str(h).lower()
            if syn_lower in h_lower or h_lower in syn_lower:
                return str(h)
    return None


def _pick_header_by_hint(text: str, headers: list[str]) -> str:
    """根据业务关键词匹配字段。先查同义词映射，再回退到关键词匹配。"""
    # 先尝试语义同义词映射
    for user_word, _synonyms in _SEMANTIC_SYNONYMS.items():
        if user_word in text:
            matched = _semantic_match_header(user_word, headers)
            if matched:
                return matched

    hints = ("供应商", "店铺", "仓库", "订单", "商品", "物流", "平台")
    for keyword in hints:
        if keyword not in text:
            continue
        candidates = [h for h in headers if h and keyword in h]
        if not candidates:
            continue
        for pref in ("名称", "编号", "编码", "ID"):
            for h in candidates:
                if pref in h:
                    return h
        return candidates[0]
    return ""


def _extract_filter_conditions(text: str, headers: list[str]) -> list[dict[str, str]]:
    """提取过滤条件。"""
    conditions = []
    patterns = [
        r"(?:按|按照)\s*(?P<field>[一-鿿A-Za-z0-9_\-]+?)\s*(?:为|是|=|:|：)\s*(?P<value>[一-鿿A-Za-z0-9_\-.]+)",
        r"(?:只看|仅看|筛选|过滤)\s*(?P<field>[一-鿿A-Za-z0-9_\-]+?)\s*(?:为|是|=|:|：)\s*(?P<value>[一-鿿A-Za-z0-9_\-.]+)",
        r"(?P<field>[一-鿿A-Za-z0-9_\-]+?)\s*[\"“](?P<value>[^\"”]+)[\"”]",
    ]
    for pat in patterns:
        for m in re.finditer(pat, text):
            field = _pick_header(m.group("field") or "", headers) or _pick_header_by_hint(m.group("field") or "", headers)
            value = (m.groupdict().get("value") or "").strip().strip("的")
            if field and value and not any(value == t or value.startswith(t) for t in ("什么", "多少", "几", "哪", "吗", "呢")):
                conditions.append({"field": field, "value": value, "operator": "contains"})
    if conditions:
        return conditions
    for header in headers:
        header_text = str(header or "").strip()
        aliases = {header_text}
        for suffix in ("名称", "名字", "编号", "编码", "ID", "id"):
            aliases.add(header_text.replace(suffix, "").strip())
        for alias in [item for item in aliases if item]:
            match = re.search(
                rf"{re.escape(alias)}\s*[\"“]?(?P<value>[一-鿿A-Za-z0-9_\-.]+?)[\"”]?(?=(哪|哪个|哪一|什么|多少|几|最|有没|是否|列表|有哪些|都有哪些|$))",
                text,
            )
            if not match:
                continue
            value = str(match.group("value") or "").strip().strip("的")
            if value and not any(value == t or value.startswith(t) for t in ("什么", "多少", "几", "哪", "吗", "呢")):
                return [{"field": header_text, "value": value, "operator": "contains"}]
    # 关键词搜索
    if any(t in text for t in ("只看", "筛选", "过滤")):
        cleaned = re.sub(r"^(只看|仅看|只要|筛选|过滤)", "", text).strip(" ：:，,")
        if cleaned:
            return [{"keyword": cleaned, "operator": "keyword"}]
    return []


def _extract_sort(text: str, headers: list[str]) -> dict[str, Any]:
    """提取排序指令。"""
    m = re.search(r"(?:按|按照)\s*([一-鿿A-Za-z0-9_\-]+)\s*(升序|降序|从小到大|从大到小|倒序|正序)", text)
    if not m:
        return {}
    field = _pick_header(m.group(1), headers)
    if not field:
        return {}
    return {"field": field, "descending": m.group(2) in ("降序", "从大到小", "倒序")}


def _extract_aggregate(text: str, headers: list[str]) -> dict[str, Any]:
    """提取聚合指令。"""
    pats = [
        r"(?:按|按照)\s*([一-鿿A-Za-z0-9_\-]+)\s*(?:统计|聚合|分组|看分布|占比)",
        r"([一-鿿A-Za-z0-9_\-]+)\s*(?:分布|占比|统计|聚合)",
    ]
    for pat in pats:
        m = re.search(pat, text)
        if not m:
            continue
        field = _pick_header(m.group(1), headers) or _pick_header_by_hint(m.group(1), headers)
        if field:
            top_n = int(re.search(r"(?:top|前)\s*(\d+)", text, re.I).group(1)) if re.search(r"(?:top|前)\s*(\d+)", text, re.I) else 10
            return {"field": field, "top_n": max(1, min(top_n, 50))}
    return {}


def _extract_extreme(text: str, headers: list[str]) -> dict[str, Any]:
    normalized = str(text or "").strip()
    if not normalized:
        return {}
    if not any(term in normalized for term in ("最多", "最少", "最高", "最低", "最好", "最差")):
        return {}
    field = _pick_header(normalized, headers) or _pick_header_by_hint(normalized, headers)
    if not field:
        return {}
    if any(term in normalized for term in ("最多", "最高", "最好")):
        return {"field": field, "mode": "max"}
    return {"field": field, "mode": "min"}


def _extract_range(text: str) -> dict[str, int]:
    """提取范围指令。"""
    m = re.search(r"(\d+)\s*(?:到|-|~)\s*(\d+)\s*(?:条|行|个)?", text)
    if m:
        start = max(1, int(m.group(1)))
        return {"start": start, "end": max(start, int(m.group(2)))}
    page = re.search(r"第\s*(\d+)\s*页", text)
    size = re.search(r"每页\s*(\d+)\s*(?:条|行|个)?", text)
    if page:
        pg = max(1, int(page.group(1)))
        ps = max(1, int(size.group(1))) if size else 10
        return {"start": (pg - 1) * ps + 1, "end": (pg - 1) * ps + ps}
    return {}


def _row_matches(row: dict[str, Any], cond: dict[str, str]) -> bool:
    if cond.get("field") and cond.get("value"):
        return _normalize_match_text(cond["value"]) in _normalize_match_text(str(row.get(cond["field"], "") or ""))
    if cond.get("keyword"):
        row_text = " ".join([str(v) for v in row.values() if not _is_empty(v)])
        return _normalize_match_text(cond["keyword"]) in _normalize_match_text(row_text)
    return False


def _apply_filters(rows: list[dict[str, Any]], conditions: list[dict[str, str]]) -> list[dict[str, Any]]:
    if not conditions:
        return list(rows)
    return [r for r in rows if all(_row_matches(r, c) for c in conditions)]


def _apply_sort(rows: list[dict[str, Any]], sort_inst: dict[str, Any]) -> list[dict[str, Any]]:
    field = sort_inst.get("field")
    if not field:
        return list(rows)
    return sorted(
        rows,
        key=lambda r: (
            _coerce_float(r.get(field)) is None,
            _coerce_float(r.get(field)) if _coerce_float(r.get(field)) is not None else str(r.get(field, "")),
        ),
        reverse=bool(sort_inst.get("descending")),
    )


def _build_count_answer(text: str, total: int, filtered: int | None = None) -> str:
    if filtered is not None and filtered != total:
        return f"筛选后共 {filtered} 条记录（全部 {total} 条）。"
    return f"当前结果共 {total} 条记录。"


def _build_row_lookup_answer(index: int, rows: list[dict[str, Any]], headers: list[str]) -> str:
    if 0 <= index < len(rows):
        return f"第 {index + 1} 条：\n```json\n{json.dumps(rows[index], ensure_ascii=False, indent=2)}\n```"
    return f"当前结果中没有第 {index + 1} 条记录（共 {len(rows)} 条）。"


def _build_field_lookup_answer(text: str, rows: list[dict[str, Any]], headers: list[str], field: str) -> str:
    if not field:
        return ""
    if any(t in text for t in ("有哪些", "有什么", "列表", "列出")):
        values = list(dict.fromkeys([
            str(r.get(field, "")).strip()
            for r in rows if str(r.get(field, "")).strip()
        ]))
        if not values:
            return f"当前结果中「{field}」字段暂无可展示的值。"
        return f"「{field}」共有以下值（{len(values)} 个）：\n" + "\n".join(f"- {v}" for v in values[:20]) + ("\n..." if len(values) > 20 else "")
    # 默认显示字段值分布
    counter = Counter()
    for r in rows:
        v = str(r.get(field, "") or "").strip()
        if v:
            counter[v] += 1
    if not counter:
        return f"当前结果中「{field}」字段暂无可展示的值。"
    lines = [f"「{field}」分布（共 {sum(counter.values())} 条）："]
    for v, c in counter.most_common(10):
        lines.append(f"- {v}：{c} 条")
    return "\n".join(lines)


def _build_filter_answer(conditions: list[dict[str, str]], rows: list[dict[str, Any]], headers: list[str]) -> str:
    label_parts = []
    for c in conditions:
        if c.get("field") and c.get("value"):
            label_parts.append(f"{c['field']}={c['value']}")
        elif c.get("keyword"):
            label_parts.append(c["keyword"])
    lines = [f"按「{' 且 '.join(label_parts)}」筛选，共 {len(rows)} 条："]
    for i, r in enumerate(rows[:8], 1):
        lines.append(f"{i}. {_row_preview(r, headers)}")
    if len(rows) > 8:
        lines.append(f"...还有 {len(rows) - 8} 条未展示。")
    return "\n".join(lines)


def _build_sort_answer(sort_inst: dict[str, Any], rows: list[dict[str, Any]], headers: list[str]) -> str:
    field = sort_inst.get("field", "")
    order = "降序" if sort_inst.get("descending") else "升序"
    lines = [f"按「{field}」{order}排列，前 5 条："]
    for i, r in enumerate(rows[:5], 1):
        lines.append(f"{i}. {_row_preview(r, headers)}")
    return "\n".join(lines)


def _build_aggregate_answer(text: str, rows: list[dict[str, Any]], field: str, top_n: int) -> str:
    counter = Counter()
    for r in rows:
        v = str(r.get(field, "") or "").strip()
        if v:
            counter[v] += 1
    if not counter:
        return f"「{field}」字段没有可统计的值。"
    total = sum(counter.values())
    lines = [f"按「{field}」聚合统计（共 {len(counter)} 个不同值，{total} 条记录）："]
    for i, (v, c) in enumerate(counter.most_common(top_n), 1):
        pct = c / total * 100 if total else 0
        lines.append(f"{i}. {v}：{c} 条（{pct:.1f}%）")
    if len(counter) > top_n:
        lines.append(f"...还有 {len(counter) - top_n} 个值未展示。")
    return "\n".join(lines)


def _pick_label_field(headers: list[str]) -> str:
    for keyword in ("商品名称", "商品", "货品名称", "货品", "款式", "sku名称", "sku", "SKU"):
        for header in headers:
            if keyword.lower() in str(header).lower():
                return str(header)
    return headers[0] if headers else ""


def _build_extreme_answer(rows: list[dict[str, Any]], headers: list[str], field: str, mode: str) -> str:
    candidates = []
    for row in rows:
        value = _coerce_float(row.get(field))
        if value is None:
            continue
        candidates.append((value, row))
    if not candidates:
        return ""
    value, row = max(candidates, key=lambda item: item[0]) if mode == "max" else min(candidates, key=lambda item: item[0])
    label_field = _pick_label_field(headers)
    label_value = str(row.get(label_field, "")).strip() if label_field else ""
    subject = f"「{label_value}」" if label_value else "这条记录"
    return f"{subject}的「{field}」{'最高' if mode == 'max' else '最低'}，值为 {value:g}。\n{_row_preview(row, headers)}"


def _build_range_answer(range_inst: dict[str, int], rows: list[dict[str, Any]], headers: list[str]) -> str:
    start = max(1, range_inst["start"])
    end = max(start, range_inst["end"])
    sliced = rows[start - 1:end]
    if not sliced:
        return f"当前结果中没有第 {start} 到第 {end} 条记录（共 {len(rows)} 条）。"
    lines = [f"第 {start} ~ {min(end, len(rows))} 条："]
    for i, r in enumerate(sliced[:15], start):
        lines.append(f"{i}. {_row_preview(r, headers)}")
    return "\n".join(lines)


def _extract_group_count(text: str, headers: list[str]) -> dict[str, Any]:
    """
    识别 '哪个X的Y最多/最少' 类 GROUP BY + COUNT 模式。
    例如：'哪个站点的店铺最多' → group_by='站点'列, agg='count'
    返回空 dict 表示未匹配。
    """
    # 匹配模式：哪个/哪一种 + X(的) + Y + 最多/最少/最大/最小
    # 使用非贪婪匹配 + "的" 作为分隔
    pattern = r"(?:哪个|哪种|哪一种|哪类|哪款|哪家|什么|啥)\s*(.+?)(?:的|里|里面|中)\s*(.+?)\s*(最多|最少|最高|最低|最大|最小|最多|最少)"
    m = re.search(pattern, text)
    # 备用模式：没有目标词的情况，如 "哪个站点最多"
    if not m:
        pattern2 = r"(?:哪个|哪种|哪一种|哪类|哪款|哪家|什么|啥)\s*(.+?)\s*(最多|最少|最高|最低|最大|最小|最多|最少)"
        m = re.search(pattern2, text)
        if not m:
            return {}

    group_word = (m.group(1) or "").strip()
    if len(m.groups()) >= 3 and m.group(2):
        target_word = (m.group(2) or "").strip()
        extreme_word = m.group(3)
    else:
        target_word = ""
        extreme_word = m.group(2)

    # 清理从正则中提取的词（去掉可能粘上的额外字符）

    # 尝试映射 group_by 字段: 先用语义映射，再用 _pick_header
    group_field = _semantic_match_header(group_word, headers) or _pick_header(group_word, headers)
    if not group_field:
        return {}

    target_field = ""
    if target_word:
        target_field = _semantic_match_header(target_word, headers) or _pick_header(target_word, headers)

    ascending = extreme_word in ("最少", "最低", "最小")

    return {
        "group_field": group_field,
        "target_field": target_field,
        "ascending": ascending,
        "mode": "group_count",
        "group_word": group_word,
    }


def build_lookup_context_for_llm(headers: list[str], rows: list[dict[str, Any]], max_sample: int = 10) -> str:
    """构建供 LLM 分析使用的上下文文本。"""
    lines = [f"列名（共{len(headers)}列）: {', '.join(headers)}"]
    if rows:
        lines.append(f"\n前{min(len(rows), max_sample)}行样本数据:")
        for i, row in enumerate(rows[:max_sample], 1):
            preview = {h: row.get(h, "") for h in headers[:12]}
            lines.append(f"  [{i}] {json.dumps(preview, ensure_ascii=False)}")
    return "\n".join(lines)


def lookup(
    user_input: str,
    recent_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    精确查询专用回答器主入口。

    返回：
    {
        "answer": str,            # 精确查询答案
        "lookup_type": str,       # count/row/field/filter/sort/aggregate/range
        "matched_field": str,     # 匹配到的字段名
        "filtered_rows": int,     # 筛选后行数
    }
    """
    text = (user_input or "").strip()
    if not text or not isinstance(recent_result, dict):
        return {"answer": "", "lookup_type": "", "matched_field": "", "filtered_rows": 0}

    table_data = recent_result.get("table_data") if isinstance(recent_result.get("table_data"), dict) else {}
    headers = [str(h).strip() for h in (table_data.get("headers") or []) if str(h).strip()]
    rows = [r for r in (table_data.get("rows") or []) if isinstance(r, dict)]
    total = recent_result.get("total_rows") if isinstance(recent_result.get("total_rows"), int) else len(rows)

    if not rows and not total:
        return {"answer": "", "lookup_type": "", "matched_field": "", "filtered_rows": 0}

    # GROUP BY + COUNT: "哪个X的Y最多/最少"
    group_count = _extract_group_count(text, headers)
    if group_count and group_count.get("group_field"):
        gc_rows = _apply_filters(rows, _extract_filter_conditions(text, headers))
        counter = Counter()
        for r in gc_rows:
            v = str(r.get(group_count["group_field"], "") or "").strip()
            if v:
                counter[v] += 1
        if counter:
            top_n = 10
            most_common = counter.most_common(top_n)
            if group_count.get("ascending"):
                most_common = list(reversed(most_common))
            total_count = sum(counter.values())
            lines = [f"按「{group_count['group_field']}」分组统计（共 {len(counter)} 个不同值，{total_count} 条记录）："]
            for i, (v, c) in enumerate(most_common, 1):
                pct = c / total_count * 100 if total_count else 0
                lines.append(f"{i}. {v}：{c} 条（{pct:.1f}%）")
            return {
                "answer": "\n".join(lines),
                "lookup_type": "group_count",
                "matched_field": group_count["group_field"],
                "filtered_rows": len(gc_rows),
            }

    # 计数请求
    if any(t in text for t in ("几条", "多少条", "多少行", "总数", "多少个", "多少件", "数量", "有多少")):
        return {
            "answer": _build_count_answer(text, total),
            "lookup_type": "count",
            "matched_field": "",
            "filtered_rows": total,
        }

    # 聚合请求
    agg = _extract_aggregate(text, headers)
    if agg and agg.get("field"):
        filtered = _apply_filters(rows, _extract_filter_conditions(text, headers))
        return {
            "answer": _build_aggregate_answer(text, filtered, agg["field"], agg.get("top_n", 10)),
            "lookup_type": "aggregate",
            "matched_field": agg["field"],
            "filtered_rows": len(filtered),
        }

    extreme = _extract_extreme(text, headers)

    # 过滤条件
    conditions = _extract_filter_conditions(text, headers)
    working_rows = _apply_filters(rows, conditions)
    if conditions and not working_rows:
        return {
            "answer": "当前结果中没有找到符合条件的记录，换个字段或值再试试。",
            "lookup_type": "filter",
            "matched_field": "",
            "filtered_rows": 0,
        }

    if extreme and extreme.get("field"):
        answer = _build_extreme_answer(working_rows, headers, extreme["field"], extreme.get("mode", "max"))
        if answer:
            return {
                "answer": answer,
                "lookup_type": "extreme",
                "matched_field": extreme["field"],
                "filtered_rows": len(working_rows),
            }

    # 排序
    sort_inst = _extract_sort(text, headers)
    if sort_inst:
        working_rows = _apply_sort(working_rows, sort_inst)

    # 范围查询
    range_inst = _extract_range(text)
    if range_inst:
        return {
            "answer": _build_range_answer(range_inst, working_rows, headers),
            "lookup_type": "range",
            "matched_field": "",
            "filtered_rows": len(working_rows),
        }

    # 行索引查询
    row_index = _extract_row_index(text, len(working_rows))
    matched_field = _pick_header(text, headers) or _pick_header_by_hint(text, headers)

    if matched_field and working_rows:
        if row_index is not None:
            if 0 <= row_index < len(working_rows):
                value = working_rows[row_index].get(matched_field, "")
                return {
                    "answer": f"第 {row_index + 1} 条的「{matched_field}」为：{value}",
                    "lookup_type": "field_value",
                    "matched_field": matched_field,
                    "filtered_rows": len(working_rows),
                }
            return {
                "answer": f"当前结果中没有第 {row_index + 1} 条记录。",
                "lookup_type": "row",
                "matched_field": matched_field,
                "filtered_rows": len(working_rows),
            }
        return {
            "answer": _build_field_lookup_answer(text, working_rows, headers, matched_field),
            "lookup_type": "field",
            "matched_field": matched_field,
            "filtered_rows": len(working_rows),
        }

    if row_index is not None:
        return {
            "answer": _build_row_lookup_answer(row_index, working_rows, headers),
            "lookup_type": "row",
            "matched_field": "",
            "filtered_rows": len(working_rows),
        }

    if conditions and working_rows:
        return {
            "answer": _build_filter_answer(conditions, working_rows, headers),
            "lookup_type": "filter",
            "matched_field": "",
            "filtered_rows": len(working_rows),
        }

    if sort_inst:
        return {
            "answer": _build_sort_answer(sort_inst, working_rows, headers),
            "lookup_type": "sort",
            "matched_field": sort_inst.get("field", ""),
            "filtered_rows": len(working_rows),
        }

    # 表头请求
    if any(t in text for t in ("表头", "字段", "哪一列", "哪些列", "有哪些字段")):
        return {
            "answer": f"当前结果包含 {len(headers)} 个字段：\n" + "\n".join(f"- {h}" for h in headers),
            "lookup_type": "headers",
            "matched_field": "",
            "filtered_rows": len(rows),
        }

    return {
        "answer": "",
        "lookup_type": "",
        "matched_field": "",
        "filtered_rows": len(rows),
        "needs_llm_fallback": True,
        "_headers": headers,
        "_rows": rows,
    }
