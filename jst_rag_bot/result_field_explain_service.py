# -*- coding:utf-8 -*-
"""
字段解释专用回答器

专门处理字段/参数含义类问题：
- 这个字段代表什么
- 这个状态值怎么理解
- 这个编号有什么含义
- 返回里的某一列是什么语义

优先使用：字段定义、表头、文档描述、当前结果上下文。
"""

from __future__ import annotations

import re
from typing import Any


def _normalize(value: Any) -> str:
    return str(value or "").strip()


def _extract_field_name(text: str) -> str:
    """从用户输入中提取需要解释的字段名。"""
    patterns = [
        r"['\"「『]([^'\"」』]+)['\"」』]",
        r"`([^`]+)`",
        r"(?:这个|那个|字段|参数|列)?['\"]?([一-鿿A-Za-z0-9_\-]{2,40})['\"]?(?:什么|怎么|如何|是啥|是).{0,4}(?:意思|含义|理解|用|看)",
        r"(?:什么叫|什么是)\s*['\"]?([一-鿿A-Za-z0-9_\-]{2,40})['\"]?",
        r"(?:解释|说明).{0,4}['\"]?([一-鿿A-Za-z0-9_\-]{2,40})['\"]?",
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            candidate = m.group(1).strip()
            if len(candidate) >= 1 and not all(c in "的了吗呢啊哈嘛呀" for c in candidate):
                return candidate
    # 尝试从常见字段关键词中匹配
    field_keywords = (
        "授权过期时间", "分组id", "主账号", "店铺编码", "店铺名称",
        "商品编码", "商品名称", "SKU编码", "订单号", "状态",
        "创建时间", "修改时间", "供应商编码", "供应商名称",
        "仓库编码", "仓库名称", "物流公司", "快递单号",
        "数量", "金额", "成本", "价格", "库存数", "可用数",
    )
    for kw in field_keywords:
        if kw in text:
            return kw
    return ""


def _match_header(text: str, headers: list[str]) -> str | None:
    """从表头中匹配最接近的字段名。"""
    if not headers:
        return None
    normalized_text = re.sub(r"\s+", "", text).lower()
    for header in headers:
        h = _normalize(header)
        if not h:
            continue
        if h == text or h in text or text in h:
            return h
        if re.sub(r"\s+", "", h).lower() == normalized_text:
            return h
    # 模糊匹配
    text_chars = set(text)
    best, best_score = None, 0
    for header in headers:
        h = _normalize(header)
        if not h:
            continue
        overlap = len(text_chars & set(h))
        if overlap > best_score:
            best_score = overlap
            best = h
    return best if best_score >= 2 and best_score >= len(text) * 0.5 else None


def _get_field_sample_values(field_name: str, headers: list[str], rows: list[dict[str, Any]], limit: int = 5) -> list[str]:
    """获取字段的样本值。"""
    matched = _match_header(field_name, headers)
    if not matched:
        return []
    values = []
    for row in rows:
        if isinstance(row, dict):
            v = row.get(matched)
            if v not in (None, "", [], {}):
                vs = _normalize(v)
                if vs and vs.lower() not in {"null", "none", "nan"}:
                    if vs not in values:
                        values.append(vs)
        if len(values) >= limit:
            break
    return values


def _get_field_doc_description(field_name: str, api_meta: dict[str, Any] | None = None) -> str:
    """从 API 文档中获取字段描述。"""
    if not isinstance(api_meta, dict):
        return ""
    params = api_meta.get("params") or []
    if not isinstance(params, list):
        return ""
    for param in params:
        if not isinstance(param, dict):
            continue
        name = _normalize(param.get("name"))
        if not name:
            continue
        if name == field_name or field_name in name or name in field_name:
            desc = _normalize(param.get("description") or param.get("desc") or "")
            if desc:
                return f"（来自 API 文档）{desc}"
    return ""


def _build_field_meaning_guess(field_name: str, sample_values: list[str]) -> str:
    """根据字段名和样本值猜测业务含义。"""
    if not field_name:
        return ""

    guesses = []

    # 时间类字段
    if any(t in field_name for t in ("时间", "日期", "date", "time")):
        guesses.append("这是一个时间字段")
        if sample_values:
            guesses.append(f"示例值如 {sample_values[0]}")
        return "。".join(guesses) + "。"

    # 编码/ID 类字段
    if any(t in field_name for t in ("编码", "编号", "ID", "id", "code", "Code")):
        guesses.append("这是一个编码/标识字段，用于唯一标识一条记录")
        if "店铺" in field_name:
            guesses.append("对应具体店铺的编码标识")
        elif "商品" in field_name or "SKU" in field_name.upper():
            guesses.append("对应具体商品或 SKU 的编码标识")
        elif "订单" in field_name:
            guesses.append("对应具体订单的编码标识")
        elif "供应商" in field_name:
            guesses.append("对应具体供应商的编码标识")
        elif "仓库" in field_name:
            guesses.append("对应具体仓库的编码标识")
        return "。".join(guesses) + "。"

    # 名称类字段
    if any(t in field_name for t in ("名称", "name", "Name")):
        guesses.append("这是一个名称字段，显示该记录的名称信息")
        return "。".join(guesses) + "。"

    # 状态类字段
    if any(t in field_name for t in ("状态", "status", "Status")):
        guesses.append("这是一个状态字段，表示该记录当前所处的状态")
        if sample_values:
            guesses.append(f"当前结果中看到的状态值包括：{'、'.join(sample_values[:5])}")
        return "。".join(guesses) + "。"

    # 数量/金额类字段
    if any(t in field_name for t in ("数量", "金额", "成本", "价格", "价", "数", "amount", "price", "cost", "qty")):
        guesses.append("这是一个数值字段，表示数量或金额信息")
        return "。".join(guesses) + "。"

    # 联系方式
    if any(t in field_name for t in ("手机", "电话", "邮箱", "地址", "phone", "email", "address")):
        guesses.append("这是一个联系方式字段")
        return "。".join(guesses) + "。"

    # 默认
    if sample_values:
        guesses.append(f"当前结果中该字段的示例值为：{'、'.join(sample_values[:3])}")
    return "。".join(guesses) + "。" if guesses else ""


def explain(
    user_input: str,
    recent_result: dict[str, Any] | None = None,
    api_meta: dict[str, Any] | None = None,
    headers: list[str] | None = None,
    rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    字段解释专用回答器主入口。

    返回：
    {
        "field_name": str,           # 匹配到的字段名
        "matched_header": str | None,  # 匹配到的表头
        "sample_values": list[str],  # 样本值
        "doc_description": str,      # 文档描述
        "explanation": str,          # 解释文本
        "source": str,              # 信息来源：doc/header/sample/guess
    }
    """
    text = _normalize(user_input)
    field_name = _extract_field_name(text)

    if not field_name:
        return {
            "field_name": "",
            "matched_header": None,
            "sample_values": [],
            "doc_description": "",
            "explanation": "我没能从你的问题中识别出具体想了解的字段名。你可以告诉我字段名（例如'授权过期时间'），我来帮你解释。",
            "source": "none",
        }

    # 获取表头和行数据
    if headers is None and isinstance(recent_result, dict):
        table_data = recent_result.get("table_data") if isinstance(recent_result.get("table_data"), dict) else {}
        headers = [str(h).strip() for h in (table_data.get("headers") or []) if str(h).strip()]
    headers = headers or []

    if rows is None and isinstance(recent_result, dict):
        table_data = recent_result.get("table_data") if isinstance(recent_result.get("table_data"), dict) else {}
        rows = [r for r in (table_data.get("rows") or []) if isinstance(r, dict)]
    rows = rows or []

    matched_header = _match_header(field_name, headers)
    if matched_header:
        field_name = matched_header

    sample_values = _get_field_sample_values(field_name, headers, rows)
    doc_desc = _get_field_doc_description(field_name, api_meta)

    # 构建解释
    lines = [f"**{field_name}**"]

    if doc_desc:
        lines.append(doc_desc)
        source = "doc"
    elif matched_header:
        lines.append(f"这是当前结果中的一个字段")
        meaning = _build_field_meaning_guess(field_name, sample_values)
        if meaning:
            lines.append(meaning)
        source = "header"
    else:
        meaning = _build_field_meaning_guess(field_name, sample_values)
        if meaning:
            lines.append(meaning)
        source = "guess"

    if sample_values:
        lines.append(f"\n当前结果中的示例值：{'、'.join(sample_values[:5])}")

    # 补充建议
    if not doc_desc:
        lines.append("\n> 注：以上解释基于字段名和当前结果的样本值推断。如需更精确的官方定义，建议查看聚水潭 API 文档中对应接口的字段说明。")

    return {
        "field_name": field_name,
        "matched_header": matched_header,
        "sample_values": sample_values,
        "doc_description": doc_desc,
        "explanation": "\n".join(lines),
        "source": source,
    }
