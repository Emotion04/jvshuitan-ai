# -*- coding:utf-8 -*-
"""
分析专用回答器

专门处理结果分析类追问：
- 分析结果特征、规律、趋势
- 判断数据是否正常、有无异常
- 总结重点、概括结论
- 与上一轮结果对比分析

输出原则：结论先行、洞察驱动、避免罗列。
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from statistics import median
from typing import Any

from result_compare_service import build_result_compare_payload


def _normalize(value: Any) -> str:
    return str(value or "").strip()


def _coerce_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    text = str(value).replace(",", "").strip()
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group(0))
    except Exception:
        return None


def _is_empty_cell(value: Any) -> bool:
    if value in (None, "", [], {}):
        return True
    text = str(value).strip()
    return text == "" or text.lower() in {"null", "none", "nan"}


def _parse_datetime_like(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    match = re.search(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?)?", text)
    return match.group(0) if match else ""


def _friendly_bool(value: Any) -> str:
    """布尔值友好展示。"""
    text = _normalize(value).lower()
    if text in ("true", "t", "1", "yes", "y"):
        return "是"
    if text in ("false", "f", "0", "no", "n"):
        return "否"
    return str(value or "")


_SHOP_HINTS = ("店铺", "网店", "渠道", "平台", "shop", "store", "channel")
_STATUS_HINTS = ("状态", "单据状态", "订单状态", "发货状态", "支付状态", "status", "state")
_AMOUNT_HINTS = ("实付", "支付金额", "应付", "金额", "总额", "合计", "货款", "amount", "pay", "paid", "total", "price", "sum")
_SHIPPING_HINTS = ("运费", "快递费", "物流费", "freight", "shipping", "delivery_fee")
_TIME_HINTS = ("下单时间", "订单时间", "创建时间", "支付时间", "时间", "日期", "date", "time", "created", "modified", "order_date", "pay_date")
_LOGISTICS_HINTS = ("物流", "快递", "配送", "承运", "logistics", "express", "carrier", "delivery")
_CONTACT_HINTS = ("收货人", "联系人", "买家", "客户", "receiver", "buyer", "customer", "contact")
_ORDER_HINTS = ("订单号", "外部单号", "线上单号", "单号", "o_id", "so_id", "order_id", "order_no")


def _contains_any(header: str, hints: tuple[str, ...]) -> bool:
    normalized = str(header or "").strip().lower()
    return any(str(hint).lower() in normalized for hint in hints)


def _pick_best_header(headers: list[str], hints: tuple[str, ...]) -> str:
    """选择最匹配提示词的字段，优先名称类字段而非纯 ID 字段。"""
    ranked = []
    for header in headers:
        header_text = str(header or "").strip()
        if not header_text:
            continue
        score = 0
        for hint in hints:
            if hint.lower() in header_text.lower():
                score += len(str(hint))
                if header_text.lower() == hint.lower():
                    score += 10
        if score > 0:
            # 惩罚纯 ID 字段（优先名称/描述类字段）
            penalty = 0
            lower_h = header_text.lower()
            if lower_h.endswith('_id') or lower_h.endswith('id'):
                # 除非 hints 明确要求 ID（如订单号）
                if not any(h.lower() in ('id', '编号') or '_id' in h.lower() for h in hints):
                    penalty = -3
            ranked.append((score + penalty, len(header_text), header_text))
    if not ranked:
        return ""
    ranked.sort(key=lambda item: (-item[0], item[1], item[2]))
    return ranked[0][2]


def _format_number(value: float | int | None, digits: int = 0) -> str:
    if value is None:
        return ""
    if digits <= 0:
        return f"{value:,.0f}"
    return f"{value:,.{digits}f}"


def _format_ratio(numerator: int, denominator: int) -> str:
    if denominator <= 0:
        return "0%"
    return f"{numerator / denominator * 100:.1f}%"


def _pick_percentile(values: list[float], pct: float) -> float | None:
    ordered = sorted(values)
    if not ordered:
        return None
    index = max(0, min(len(ordered) - 1, int(round((len(ordered) - 1) * pct))))
    return ordered[index]


def _top_distribution(rows: list[dict[str, Any]], header: str, limit: int = 5) -> dict[str, Any]:
    if not header:
        return {}
    counter = Counter()
    non_empty = 0
    for row in rows:
        value = _normalize(row.get(header))
        if not value:
            continue
        non_empty += 1
        counter[value] += 1
    if not counter:
        return {}
    top_items = counter.most_common(limit)
    return {
        "field": header,
        "distinct_count": len(counter),
        "non_empty_count": non_empty,
        "top_items": [
            {
                "value": value,
                "count": count,
                "ratio": count / max(non_empty, 1),
            }
            for value, count in top_items
        ],
    }


def _numeric_summary(rows: list[dict[str, Any]], header: str) -> dict[str, Any]:
    if not header:
        return {}
    values = []
    for row in rows:
        numeric = _coerce_float(row.get(header))
        if numeric is not None:
            values.append(numeric)
    if len(values) < 3:
        return {}
    total = sum(values)
    return {
        "field": header,
        "count": len(values),
        "sum": total,
        "avg": total / len(values),
        "median": median(values),
        "min": min(values),
        "max": max(values),
        "p90": _pick_percentile(values, 0.9),
    }


def _time_series_summary(rows: list[dict[str, Any]], header: str) -> dict[str, Any]:
    if not header:
        return {}
    parsed_values = []
    day_counter = Counter()
    hour_counter = Counter()
    for row in rows:
        parsed = _parse_datetime_like(row.get(header))
        if not parsed:
            continue
        parsed_values.append(parsed)
        day_counter[parsed[:10]] += 1
        if len(parsed) >= 13:
            hour_counter[parsed[11:13]] += 1
    if not parsed_values:
        return {}
    ordered_days = sorted(day_counter.items(), key=lambda item: item[0])
    peak_day = max(ordered_days, key=lambda item: item[1])
    low_day = min(ordered_days, key=lambda item: item[1])
    trend = ""
    if len(ordered_days) >= 2:
        first_day_count = ordered_days[0][1]
        last_day_count = ordered_days[-1][1]
        if last_day_count >= first_day_count * 1.2:
            trend = "后段明显走高"
        elif first_day_count >= last_day_count * 1.2:
            trend = "后段明显回落"
        else:
            trend = "整体波动相对平稳"
    peak_hour = max(hour_counter.items(), key=lambda item: item[1]) if hour_counter else None
    return {
        "field": header,
        "range_start": min(parsed_values),
        "range_end": max(parsed_values),
        "day_count": len(day_counter),
        "daily_counts": ordered_days,
        "peak_day": {"day": peak_day[0], "count": peak_day[1]},
        "low_day": {"day": low_day[0], "count": low_day[1]},
        "trend": trend,
        "peak_hour": {"hour": peak_hour[0], "count": peak_hour[1]} if peak_hour else {},
    }


def _empty_field_summary(headers: list[str], rows: list[dict[str, Any]], limit: int = 6) -> list[dict[str, Any]]:
    summary = []
    total_rows = len(rows)
    if total_rows <= 0:
        return summary
    for header in headers:
        empty_count = 0
        for row in rows:
            if _is_empty_cell(row.get(header)):
                empty_count += 1
        if empty_count <= 0:
            continue
        summary.append({
            "field": header,
            "empty_count": empty_count,
            "empty_ratio": empty_count / total_rows,
        })
    summary.sort(key=lambda item: (-item["empty_ratio"], -item["empty_count"], item["field"]))
    return summary[:limit]


def _duplicate_summary(rows: list[dict[str, Any]], header: str) -> dict[str, Any]:
    if not header:
        return {}
    counter = Counter()
    for row in rows:
        value = _normalize(row.get(header))
        if value:
            counter[value] += 1
    duplicate_count = sum(count - 1 for count in counter.values() if count > 1)
    duplicated_keys = sum(1 for count in counter.values() if count > 1)
    if duplicate_count <= 0:
        return {}
    return {
        "field": header,
        "duplicate_rows": duplicate_count,
        "duplicated_keys": duplicated_keys,
    }


def _build_overview_summary(
    headers: list[str],
    rows: list[dict[str, Any]],
    total_rows: int,
    time_summary: dict[str, Any],
    shop_summary: dict[str, Any],
    status_summary: dict[str, Any],
) -> str:
    parts = [f"本次结果共 {total_rows} 条记录，字段数 {len(headers)}"]
    if time_summary:
        parts.append(
            f"时间范围覆盖 {time_summary.get('range_start', '')} 至 {time_summary.get('range_end', '')}"
        )
        if time_summary.get("day_count", 0) >= 2:
            parts.append(f"共跨 {time_summary.get('day_count', 0)} 天")
    if shop_summary:
        parts.append(f"涉及 {shop_summary.get('distinct_count', 0)} 个店铺/渠道")
    if status_summary:
        parts.append(f"包含 {status_summary.get('distinct_count', 0)} 种状态")
    return "，".join([item for item in parts if item]) + "。"


def _build_time_summary_text(time_summary: dict[str, Any], total_rows: int) -> str:
    if not time_summary:
        return ""
    daily_counts = time_summary.get("daily_counts") or []
    if not daily_counts:
        return ""
    avg_daily = sum(count for _, count in daily_counts) / max(len(daily_counts), 1)
    top_days = "，".join([f"{day} {count}条" for day, count in daily_counts[: min(5, len(daily_counts))]])
    peak_day = time_summary.get("peak_day") or {}
    low_day = time_summary.get("low_day") or {}
    peak_hour = time_summary.get("peak_hour") or {}
    parts = [
        f"按天看，日均约 {_format_number(avg_daily)} 条",
        f"峰值出现在 {peak_day.get('day', '')}（{peak_day.get('count', 0)} 条）",
        f"低点为 {low_day.get('day', '')}（{low_day.get('count', 0)} 条）",
    ]
    if time_summary.get("trend"):
        parts.append(f"整体呈现“{time_summary.get('trend')}”")
    if peak_hour.get("hour"):
        parts.append(f"高峰小时集中在 {peak_hour.get('hour')}:00 左右")
    return "；".join([item for item in parts if item]) + f"。最近区间日分布示例：{top_days}。"


def _build_distribution_text(summary: dict[str, Any], title: str = "") -> str:
    if not summary:
        return ""
    top_items = summary.get("top_items") or []
    if not top_items:
        return ""
    top_text = "，".join([
        f"{item.get('value')} {item.get('count')}条（{_format_ratio(item.get('count', 0), summary.get('non_empty_count', 0))}）"
        for item in top_items[:5]
    ])
    field = summary.get("field", "")
    distinct = summary.get("distinct_count", 0)
    prefix = title or field
    return f"{prefix}分布较有代表性，共 {distinct} 类，Top 项为：{top_text}。"


def _build_numeric_text(summary: dict[str, Any], label: str = "") -> str:
    if not summary:
        return ""
    field = label or summary.get("field", "")
    return (
        f"{field}可统计记录 {summary.get('count', 0)} 条，"
        f"合计 {_format_number(summary.get('sum'), 2)}，"
        f"均值 {_format_number(summary.get('avg'), 2)}，"
        f"中位数 {_format_number(summary.get('median'), 2)}，"
        f"区间 {_format_number(summary.get('min'), 2)} ~ {_format_number(summary.get('max'), 2)}"
        + (f"，P90 约 {_format_number(summary.get('p90'), 2)}" if summary.get("p90") is not None else "")
        + "。"
    )


def _row_preview(row: dict[str, Any], headers: list[str], limit: int = 5) -> str:
    """生成样本行预览，跳过空字段和 ID 类字段，优先展示可读字段。"""
    # 跳过纯 ID/编码字段，优先展示名称/状态
    skip_terms = ("编号", "ID", "id", "公司")
    preferred_terms = ("名称", "状态", "类型", "时间", "日期", "备注")

    preferred = []
    normal = []
    for h in headers:
        val = row.get(h)
        if _is_empty_cell(val):
            continue
        display = _friendly_bool(val)
        if any(t in h for t in skip_terms):
            continue
        if any(t in h for t in preferred_terms):
            preferred.append((h, display))
        else:
            normal.append((h, display))

    ordered = preferred + normal
    return "，".join(f"{h}={v}" for h, v in ordered[:limit])


def _pick_insightful_headers(headers: list[str]) -> dict[str, list[str]]:
    """分类字段：哪些适合做分布分析、数值分析等。"""
    name_like = [h for h in headers if any(t in h for t in ("名称", "类型", "状态", "店铺", "供应商", "仓库", "地址", "备注"))]
    numeric_like = [h for h in headers if any(t in h for t in ("数量", "金额", "成本", "价格", "价", "数", "总额", "合计", "库存"))]
    time_like = [h for h in headers if any(t in h for t in ("时间", "日期"))]
    bool_like = [h for h in headers if any(t in h for t in ("是否", "是否为", "允许", "启用", "停用"))]
    return {"name": name_like, "numeric": numeric_like, "time": time_like, "bool": bool_like}


def _synthesize_insights(
    headers: list[str],
    rows: list[dict[str, Any]],
    stats: dict[str, Any],
    total_rows: int,
) -> list[str]:
    """
    合成真正有业务价值的分析洞察。

    原则：
    - 每个洞察必须来自字段交叉计算（不能孤立罗列）
    - 优先回答："这跟业务有什么关系？"
    - 发现异常/规律要给出量化的影响面
    """
    insights: list[str] = []
    if not rows or total_rows < 3:
        return insights

    shop_header = _pick_best_header(headers, _SHOP_HINTS)
    status_header = _pick_best_header(headers, _STATUS_HINTS)
    amount_header = _pick_best_header(headers, _AMOUNT_HINTS)
    shipping_header = _pick_best_header(headers, _SHIPPING_HINTS)
    time_header = _pick_best_header(headers, _TIME_HINTS)
    logistics_header = _pick_best_header(headers, _LOGISTICS_HINTS)

    # ── 1. 交叉分析：状态 × 金额/数量 ──
    if status_header and amount_header:
        status_amount = _cross_group_stats(rows, status_header, amount_header)
        if status_amount and len(status_amount) >= 2:
            amounts = [(s, m["avg"]) for s, m in status_amount.items() if m["count"] >= 3]
            if len(amounts) >= 2:
                amounts.sort(key=lambda x: -x[1])
                top_status, top_avg = amounts[0]
                bottom_status, bottom_avg = amounts[-1]
                ratio = top_avg / max(bottom_avg, 1)
                if ratio > 1.4:
                    insights.append(
                        f"{status_header}×{amount_header}："
                        f"「{top_status}」订单均价 {_format_number(top_avg, 2)}，是「{bottom_status}」"
                        f"（{_format_number(bottom_avg, 2)}）的 {ratio:.1f} 倍。"
                    )
                # 异常状态占比
                total_status_count = sum(m["count"] for m in status_amount.values())
                for s, m in status_amount.items():
                    pct = m["count"] / max(total_status_count, 1)
                    if any(kw in str(s).lower() for kw in ("取消", "关闭", "退款", "异常", "失败", "退货")):
                        if 0.01 < pct < 0.3:
                            insights.append(
                                f"注意：「{s}」状态共 {m['count']} 条（{_format_ratio(m['count'], total_status_count)}），"
                                f"涉及金额 {_format_number(m['sum'], 2)}，建议关注原因。"
                            )
                        break

    # ── 2. 交叉分析：店铺 × 金额/数量 ──
    if shop_header and amount_header:
        shop_amount = _cross_group_stats(rows, shop_header, amount_header)
        if shop_amount and len(shop_amount) >= 2:
            shops_by_count = sorted(shop_amount.items(), key=lambda x: -x[1]["count"])
            top3 = shops_by_count[:3]
            top3_text = "、".join([f"「{s}」{m['count']}条" for s, m in top3])
            insights.append(f"订单量 Top3 店铺：{top3_text}，合计占比 {_format_ratio(sum(m['count'] for _, m in top3), sum(m['count'] for m in shop_amount.values()))}。")

            # 客单价异常店铺
            shops_by_avg = sorted(shop_amount.items(), key=lambda x: -x[1]["avg"]) if all(m["count"] >= 5 for _, m in shop_amount.items() if m["count"] > 0) else []
            if len(shops_by_avg) >= 3:
                overall_avg = sum(m["sum"] for m in shop_amount.values()) / max(sum(m["count"] for m in shop_amount.values()), 1)
                outliers = [(s, m) for s, m in shops_by_avg if m["count"] >= 5 and (m["avg"] > overall_avg * 2 or m["avg"] < overall_avg * 0.5)]
                if outliers:
                    for s, m in outliers[:2]:
                        direction = "高于" if m["avg"] > overall_avg else "低于"
                        insights.append(
                            f"异常店铺：「{s}」均价 {_format_number(m['avg'], 2)}，"
                            f"{direction}整体均价（{_format_number(overall_avg, 2)}），共 {m['count']} 条订单。"
                        )

    # ── 3. 时间规律：趋势 + 异常检测 ──
    if time_header:
        time_summary = _time_series_summary(rows, time_header)
        if time_summary and time_summary.get("daily_counts"):
            daily = time_summary["daily_counts"]
            if len(daily) >= 3:
                counts = [c for _, c in daily]
                avg_daily = sum(counts) / len(counts)
                # 异常日检测（偏离均值 50% 以上）
                anomalies = [(d, c) for d, c in daily if c > avg_daily * 1.5 or (c < avg_daily * 0.5 and len(daily) >= 5)]
                if anomalies:
                    for d, c in anomalies[:2]:
                        direction = "暴增" if c > avg_daily else "骤降"
                        insights.append(f"日期异常：{d} 订单量 {c} 条，{direction}（日均 {_format_number(avg_daily)} 条），偏离 {abs(c - avg_daily) / max(avg_daily, 1) * 100:.0f}%。")

                # 周末 vs 工作日
                if len(daily) >= 5:
                    weekday_counts = []
                    weekend_counts = []
                    for d_str, c in daily:
                        try:
                            dt = _parse_datetime_like(d_str)
                            if dt:
                                wd = datetime.strptime(dt[:10], "%Y-%m-%d").weekday()
                                if wd >= 5:
                                    weekend_counts.append(c)
                                else:
                                    weekday_counts.append(c)
                        except Exception:
                            weekday_counts.append(c)
                    if weekday_counts and weekend_counts:
                        wd_avg = sum(weekday_counts) / len(weekday_counts)
                        we_avg = sum(weekend_counts) / len(weekend_counts)
                        if max(wd_avg, we_avg) / max(min(wd_avg, we_avg), 1) > 1.2:
                            higher = "周末" if we_avg > wd_avg else "工作日"
                            insights.append(f"时间规律：{higher}日均 {_format_number(max(wd_avg, we_avg))} 条，较另一端高 {abs(we_avg - wd_avg) / max(min(wd_avg, we_avg), 1) * 100:.0f}%。")
                    elif weekday_counts:
                        insights.append(f"日均订单 {_format_number(avg_daily)} 条，日间波动 {_format_number(max(counts) - min(counts))} 条。")

    # ── 4. 金额结构：头部集中度 + 大单 ──
    if amount_header:
        amount_values = []
        for r in rows:
            v = _coerce_float(r.get(amount_header))
            if v is not None and v > 0:
                amount_values.append((_normalize(r.get(_pick_best_header(headers, _ORDER_HINTS)) or ""), v))
        if amount_values:
            amount_values.sort(key=lambda x: -x[1])
            total_amount = sum(v for _, v in amount_values)
            top10_sum = sum(v for _, v in amount_values[:max(1, len(amount_values) // 20)])
            concentration = top10_sum / max(total_amount, 1)
            if concentration > 0.5 and len(amount_values) >= 20:
                insights.append(
                    f"金额集中度：前 {_format_ratio(len(amount_values[:max(1, len(amount_values) // 20)]), len(amount_values))} 的订单贡献了 {_format_ratio(top10_sum, total_amount)} 的金额，"
                    f"最大单笔 {_format_number(amount_values[0][1], 2)}。"
                )
            elif amount_values:
                insights.append(
                    f"金额概览：合计 {_format_number(total_amount, 2)}，"
                    f"最高单笔 {_format_number(amount_values[0][1], 2)}，"
                    f"最低 {_format_number(amount_values[-1][1], 2)}。"
                )

    # ── 5. 物流覆盖 ──
    if logistics_header:
        logistics_dist = _top_distribution(rows, logistics_header)
        if logistics_dist:
            top_items = logistics_dist.get("top_items") or []
            if top_items:
                top3 = top_items[:3]
                top3_text = "、".join([f"「{i['value']}」{_format_ratio(i['count'], logistics_dist.get('non_empty_count', 1))}" for i in top3])
                insights.append(f"物流渠道：{top3_text}，共 {logistics_dist.get('distinct_count', 1)} 家承运商。")

    # ── 6. 运费分析：免邮/到付占比 ──
    if shipping_header:
        shipping_vals = []
        for r in rows:
            v = _coerce_float(r.get(shipping_header))
            if v is not None:
                shipping_vals.append(v)
        if shipping_vals:
            zero_count = sum(1 for v in shipping_vals if v == 0)
            non_zero = [v for v in shipping_vals if v > 0]
            if zero_count > len(shipping_vals) * 0.5:
                insights.append(f"运费：{_format_ratio(zero_count, len(shipping_vals))} 的订单免运费。")
            if non_zero:
                insights.append(
                    f"有运费订单 {len(non_zero)} 笔，均价 {_format_number(sum(non_zero) / len(non_zero), 2)}，"
                    f"最高 {_format_number(max(non_zero), 2)}。"
                )

    # ── 如果以上交叉分析都没产出，给一个精简概述 ──
    if not insights:
        insights.append(f"共 {total_rows} 条记录、{len(headers)} 个字段。数据整体均匀，暂未发现显著异常或集中趋势。")

    return insights


# ── 新的交叉分组统计工具 ──

def _cross_group_stats(rows: list[dict[str, Any]], group_by: str, value_field: str) -> dict[str, dict[str, Any]]:
    """按某字段分组，计算另一数值字段的 count/sum/avg/min/max。"""
    if not group_by or not value_field:
        return {}
    groups: dict[str, list[float]] = {}
    for r in rows:
        key = _normalize(r.get(group_by))
        val = _coerce_float(r.get(value_field))
        if not key or val is None:
            continue
        groups.setdefault(key, []).append(val)
    result = {}
    for key, vals in groups.items():
        if not vals:
            continue
        result[key] = {
            "count": len(vals),
            "sum": sum(vals),
            "avg": sum(vals) / len(vals),
            "min": min(vals),
            "max": max(vals),
        }
    return result


def _is_genuine_comparison(compare_payload: dict[str, Any], total_rows: int) -> bool:
    """判断对比结果是否真实有效，排除自比/空比。"""
    if not compare_payload:
        return False
    added = compare_payload.get("added") or []
    removed = compare_payload.get("removed") or []
    changed = compare_payload.get("changed") or []
    unchanged = compare_payload.get("unchanged") or compare_payload.get("matched") or []

    # 全部是新增且等于总数 → 说明对比基线为空或就是自己跟自己比
    if len(added) == total_rows and not removed and not changed and not unchanged:
        return False
    # 没有任何差异
    if not added and not removed and not changed:
        return False
    return True


def build_analysis_context(
    user_input: str,
    recent_result: dict[str, Any] | None = None,
    comparison_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构建分析上下文。"""
    if not isinstance(recent_result, dict):
        return {}

    table_data = recent_result.get("table_data") if isinstance(recent_result.get("table_data"), dict) else {}
    raw_headers = [str(h).strip() for h in (table_data.get("headers") or []) if str(h).strip()]
    raw_rows = [r for r in (table_data.get("rows") or []) if isinstance(r, dict)]
    total_rows = recent_result.get("total_rows") if isinstance(recent_result.get("total_rows"), int) else len(raw_rows)

    # ── 关键修复：如果 rows 是英文 key 但 headers 是中文，需要做 key 映射 ──
    column_keys = table_data.get("column_keys")
    if column_keys and raw_rows and raw_headers:
        # 检查第一行 key 是否与 header 一致
        first_row_keys = set(raw_rows[0].keys()) if raw_rows else set()
        # 如果 header 中的词不在 row keys 中，说明需要映射
        if first_row_keys and raw_headers[0] not in first_row_keys:
            key_map = dict(zip(raw_headers, column_keys))
            # 重建 rows：key 从英文 → 中文
            rows = []
            for row in raw_rows:
                mapped = {}
                for cn_key, en_key in key_map.items():
                    if en_key in row:
                        mapped[cn_key] = row[en_key]
                mapped["__raw_row"] = row  # 保留原始 row 以防需要
                rows.append(mapped)
            headers = raw_headers
        else:
            rows = raw_rows
            headers = raw_headers
    else:
        rows = raw_rows
        headers = raw_headers

    if not rows:
        return {}

    stats = build_stats_from_result(headers, rows)
    insights = _synthesize_insights(headers, rows, stats, total_rows)

    shop_header = _pick_best_header(headers, _SHOP_HINTS)
    status_header = _pick_best_header(headers, _STATUS_HINTS)
    amount_header = _pick_best_header(headers, _AMOUNT_HINTS)
    shipping_header = _pick_best_header(headers, _SHIPPING_HINTS)
    time_header = _pick_best_header(headers, _TIME_HINTS)
    logistics_header = _pick_best_header(headers, _LOGISTICS_HINTS)

    time_summary = _time_series_summary(rows, time_header)
    shop_summary = _top_distribution(rows, shop_header)
    status_summary = _top_distribution(rows, status_header)
    logistics_summary = _top_distribution(rows, logistics_header)
    amount_summary = _numeric_summary(rows, amount_header)
    shipping_summary = _numeric_summary(rows, shipping_header)
    empty_summaries = _empty_field_summary(headers, rows, limit=5)
    duplicate_summary = _duplicate_summary(rows, _pick_best_header(headers, _ORDER_HINTS))

    context = {
        "user_input": user_input,
        "api_url": recent_result.get("api_url", ""),
        "total_rows": total_rows,
        "header_count": len(headers),
        "headers": headers,
        "insights": insights,
        "stats": stats,
        "overview": _build_overview_summary(headers, rows, total_rows, time_summary, shop_summary, status_summary),
        "time_summary": time_summary,
        "shop_summary": shop_summary,
        "status_summary": status_summary,
        "logistics_summary": logistics_summary,
        "amount_summary": amount_summary,
        "shipping_summary": shipping_summary,
        "empty_summaries": empty_summaries,
        "duplicate_summary": duplicate_summary,
        "sample_rows": [dict(list(r.items())[:6]) for r in rows[:2]],
    }

    # 对比数据（仅真实对比）
    compare_payload = None
    if isinstance(comparison_result, dict) and comparison_result:
        compare_payload = build_result_compare_payload(recent_result, comparison_result)
    if not compare_payload and isinstance(recent_result.get("comparison_result"), dict):
        candidate = recent_result["comparison_result"]
        # 安全提取 rows 数量
        candidate_rows = 0
        if isinstance(candidate.get("table_data"), dict):
            candidate_rows = len(candidate["table_data"].get("rows") or [])
        if candidate_rows > 0 and candidate_rows != total_rows:
            candidate_compare = build_result_compare_payload(recent_result, candidate)
            if _is_genuine_comparison(candidate_compare or {}, total_rows):
                compare_payload = candidate_compare
    if compare_payload and not _is_genuine_comparison(compare_payload, total_rows):
        compare_payload = None
    if compare_payload:
        context["compare"] = compare_payload

    return context


def build_stats_from_result(
    headers: list[str],
    rows: list[dict[str, Any]],
    sample_limit: int = 2000,
) -> dict[str, Any]:
    """从结果中构建结构化统计摘要（供后续分析使用，非直接展示）。"""
    if not rows:
        return {}
    scanned = rows[:sample_limit]
    return {
        "total_rows": len(rows),
        "scanned_rows": len(scanned),
        "header_count": len(headers),
        "headers_sample": headers[:12],
        "shop_header": _pick_best_header(headers, _SHOP_HINTS),
        "status_header": _pick_best_header(headers, _STATUS_HINTS),
        "time_header": _pick_best_header(headers, _TIME_HINTS),
        "amount_header": _pick_best_header(headers, _AMOUNT_HINTS),
    }


def build_analysis_text(context: dict[str, Any], include_insights: bool = True) -> str:
    """
    生成分析文本。结论先行，洞察驱动。
    """
    if not context:
        return ""

    lines: list[str] = []
    total_rows = context.get("total_rows", 0)
    insights = context.get("insights") or []
    compare = context.get("compare") or {}
    time_summary = context.get("time_summary") or {}

    # ── 头部概览 ──
    overview_parts = [f"共 **{total_rows}** 条记录"]
    if time_summary and time_summary.get("range_start"):
        overview_parts.append(f"时间 {time_summary['range_start'][:10]} 至 {time_summary['range_end'][:10]}")
    lines.append("，".join(overview_parts) + "。")

    # ── 洞察（核心变动：只有交叉分析结果，没有孤立罗列）──
    if include_insights and insights:
        lines.append("")
        for insight in insights:
            lines.append(f"- {insight}")
    elif include_insights:
        lines.append("\n数据量较小，暂无足够信息做深度分析。")

    # ── 对比 ──
    if compare:
        lines.append("")
        lines.append("**与上一轮对比：**")
        changed = compare.get("changed") or []
        added = compare.get("added") or []
        removed = compare.get("removed") or []
        if not changed and not added and not removed:
            lines.append("两轮数据无明显变化。")
        else:
            if changed:
                lines.append(f"- 变化记录：{len(changed)} 条")
            if added:
                lines.append(f"- 新增：{len(added)} 条")
            if removed:
                lines.append(f"- 减少：{len(removed)} 条")

    # ── 行动建议 ──
    lines.append("")
    lines.append("**你可以继续：**")
    suggestions: list[str] = []

    headers_list = context.get("headers") or []
    status_header = _pick_best_header(headers_list, _STATUS_HINTS)
    shop_header = _pick_best_header(headers_list, _SHOP_HINTS)
    time_header = _pick_best_header(headers_list, _TIME_HINTS)

    if status_header:
        suggestions.append(f"只看「待处理」或异常状态的记录")
    if shop_header:
        suggestions.append("对比不同店铺的表现")
    if time_header:
        suggestions.append("把时间范围拉长，看周/月趋势")
    suggestions.append("和上一轮结果做对比")
    suggestions.append("导出数据做进一步处理")
    lines.append("、".join(suggestions[:4]) + "。")

    return "\n".join(lines)


def analyze(
    user_input: str,
    recent_result: dict[str, Any] | None = None,
    comparison_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """分析专用回答器主入口。"""
    context = build_analysis_context(user_input, recent_result, comparison_result)
    if not context:
        return {
            "analysis_text": "当前没有足够的数据来进行分析。请先进行一次查询，再让我帮您分析结果。",
            "analysis_context": {},
            "stats": {},
            "has_compare": False,
        }

    summary_text = build_analysis_text(context, include_insights=False)
    analysis_text = build_analysis_text(context, include_insights=True)

    # ── 拆分结构化输出，供前端渲染 ──
    time_summary = context.get("time_summary") or {}
    amount_summary = context.get("amount_summary") or {}

    overview = {
        "total_rows": context.get("total_rows", 0),
        "header_count": context.get("header_count", 0),
        "time_range": f"{time_summary.get('range_start', '')[:10]} ~ {time_summary.get('range_end', '')[:10]}" if time_summary.get("range_start") else None,
    }

    # 提取金额概览（如有）
    amount_overview = None
    if amount_summary:
        amount_overview = {
            "total": _format_number(amount_summary.get("sum"), 2),
            "avg": _format_number(amount_summary.get("avg"), 2),
            "max": _format_number(amount_summary.get("max"), 2),
        }

    suggestions = _build_suggestions(context)

    return {
        "analysis_text": analysis_text,
        "summary_text": summary_text,
        "analysis_insights": context.get("insights", []),
        "analysis_overview": overview,
        "analysis_amount": amount_overview,
        "analysis_suggestions": suggestions,
        "analysis_context": context,
        "stats": context.get("stats", {}),
        "has_compare": bool(context.get("compare")),
        "compare": context.get("compare"),
    }


def _build_suggestions(context: dict[str, Any]) -> list[dict[str, str]]:
    """生成可操作的建议列表，每个建议带 label 和 prompt（可直接发送给后端）。"""
    suggestions: list[dict[str, str]] = []
    headers_list = context.get("headers") or []
    status_header = _pick_best_header(headers_list, _STATUS_HINTS)
    shop_header = _pick_best_header(headers_list, _SHOP_HINTS)
    time_header = _pick_best_header(headers_list, _TIME_HINTS)

    if status_header:
        suggestions.append({"label": "只看异常状态", "prompt": f"筛选{status_header}为异常或待处理的记录"})
    if shop_header:
        suggestions.append({"label": "对比店铺表现", "prompt": f"按{shop_header}对比订单量和金额"})
    if time_header:
        suggestions.append({"label": "查看日趋势", "prompt": "按天展示每日订单量和金额走势"})
    suggestions.append({"label": "与分析上轮对比", "prompt": "和上一轮结果做对比"})
    suggestions.append({"label": "导出数据", "prompt": ""})
    return suggestions[:5]
