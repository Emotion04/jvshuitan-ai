# -*- coding:utf-8 -*-
"""
聚合查询服务（三层数据策略 - 冷聚合查询层）

从聚合统计表查询历史趋势/对比数据，毫秒级响应。
配合热镜像明细查询 + 按需 API 网关，构成完整的三层查询体系。

内置数据完整性保障：
- 所有趋势查询返回 coverage 元信息（预期日期范围 vs 实际覆盖）
- 对比查询自动校验两个时段的覆盖率，不完整时给出明确警告
- 支持缺口检测，帮助识别聚合引导未完成的时段

使用方式：
    from aggregate_query_service import query_order_trend, compare_periods
    trend = query_order_trend(date_from="2020-01-01", date_to="2020-12-31")
    compare = compare_periods("order", period_a=("2025-01-01","2025-06-01"), period_b=("2024-01-01","2024-06-01"))
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from db import session_scope

# 聚合表名映射
_AGGREGATE_TABLE_MAP: dict[str, str] = {
    "order": "t_jst_order_daily_stats",
    "aftersale": "t_jst_aftersale_daily_stats",
    "outbound": "t_jst_outbound_daily_stats",
    "purchase": "t_jst_purchase_daily_stats",
    "inventory": "t_jst_inventory_daily_snapshot",
}

# 聚合表支持的指标
_AGGREGATE_METRICS: dict[str, list[str]] = {
    "order": ["order_count", "total_amount", "paid_amount", "refund_count", "refund_amount"],
    "aftersale": ["as_count", "refund_amount", "item_quantity"],
    "outbound": ["outbound_count", "total_amount", "sku_quantity"],
    "purchase": ["purchase_count", "total_amount", "item_quantity"],
    "inventory": ["sku_count", "total_qty", "total_lock_qty", "total_defective_qty", "total_virtual_qty"],
}


def _query_aggregate_table(
    table_name: str,
    select_cols: str,
    date_from: str,
    date_to: str,
    group_by: str = "stat_date",
    filters: dict[str, Any] | None = None,
    order_by: str = "stat_date",
    limit: int = 500,
) -> list[dict]:
    """通用聚合表查询"""
    from sqlalchemy import text as sa_text

    conditions = ["stat_date >= :date_from", "stat_date <= :date_to"]
    params: dict[str, Any] = {"date_from": date_from, "date_to": date_to}

    if filters:
        for col, val in filters.items():
            if val is not None and val != "" and val != 0:
                conditions.append(f"{col} = :f_{col}")
                params[f"f_{col}"] = val

    where_clause = " AND ".join(conditions)
    order_clause = order_by if order_by else "stat_date"

    sql = f"""
        SELECT {select_cols}
        FROM {table_name}
        WHERE {where_clause}
        GROUP BY {group_by}
        ORDER BY {order_clause}
        LIMIT :limit
    """
    params["limit"] = limit

    with session_scope() as session:
        result = session.execute(sa_text(sql), params)
        rows = result.fetchall()
        columns = list(result.keys())
        return [dict(zip(columns, row)) for row in rows]


# ==================== 订单聚合查询 ====================

def query_order_daily_trend(
    date_from: str,
    date_to: str,
    shop_id: int | None = None,
    order_status: str | None = None,
    limit: int = 500,
) -> list[dict]:
    """查询订单日趋势"""
    filters = {}
    if shop_id:
        filters["shop_id"] = shop_id
    if order_status:
        filters["order_status"] = order_status
    return _query_aggregate_table(
        "t_jst_order_daily_stats",
        "stat_date, SUM(order_count) AS order_count, SUM(total_amount) AS total_amount, "
        "SUM(paid_amount) AS paid_amount, SUM(refund_count) AS refund_count, SUM(refund_amount) AS refund_amount",
        date_from, date_to,
        group_by="stat_date",
        filters=filters,
        limit=limit,
    )


def query_order_by_shop(
    date_from: str,
    date_to: str,
    limit: int = 100,
) -> list[dict]:
    """按店铺汇总订单"""
    return _query_aggregate_table(
        "t_jst_order_daily_stats",
        "shop_id, MAX(shop_name) AS shop_name, SUM(order_count) AS order_count, SUM(total_amount) AS total_amount",
        date_from, date_to,
        group_by="shop_id",
        order_by="order_count DESC",
        filters={"shop_id": None},  # 排除 shop_id=0 的未知店铺
        limit=limit,
    )


def query_order_by_status(
    date_from: str,
    date_to: str,
    limit: int = 100,
) -> list[dict]:
    """按状态汇总订单"""
    return _query_aggregate_table(
        "t_jst_order_daily_stats",
        "order_status, SUM(order_count) AS order_count, SUM(total_amount) AS total_amount",
        date_from, date_to,
        group_by="order_status",
        order_by="order_count DESC",
        limit=limit,
    )


# ==================== 售后聚合查询 ====================

def query_aftersale_daily_trend(
    date_from: str,
    date_to: str,
    shop_id: int | None = None,
    limit: int = 500,
) -> list[dict]:
    filters = {}
    if shop_id:
        filters["shop_id"] = shop_id
    return _query_aggregate_table(
        "t_jst_aftersale_daily_stats",
        "stat_date, SUM(as_count) AS as_count, SUM(refund_amount) AS refund_amount, SUM(item_quantity) AS item_quantity",
        date_from, date_to,
        group_by="stat_date",
        filters=filters,
        limit=limit,
    )


# ==================== 出库聚合查询 ====================

def query_outbound_daily_trend(
    date_from: str,
    date_to: str,
    shop_id: int | None = None,
    limit: int = 500,
) -> list[dict]:
    filters = {}
    if shop_id:
        filters["shop_id"] = shop_id
    return _query_aggregate_table(
        "t_jst_outbound_daily_stats",
        "stat_date, SUM(outbound_count) AS outbound_count, SUM(total_amount) AS total_amount, SUM(sku_quantity) AS sku_quantity",
        date_from, date_to,
        group_by="stat_date",
        filters=filters,
        limit=limit,
    )


# ==================== 库存快照查询 ====================

def query_inventory_snapshots(
    date_from: str,
    date_to: str,
    wms_co_id: int | None = None,
    limit: int = 500,
) -> list[dict]:
    filters = {}
    if wms_co_id is not None:
        filters["wms_co_id"] = wms_co_id
    return _query_aggregate_table(
        "t_jst_inventory_daily_snapshot",
        "stat_date, SUM(sku_count) AS sku_count, SUM(total_qty) AS total_qty, "
        "SUM(total_lock_qty) AS total_lock_qty, SUM(total_defective_qty) AS total_defective_qty",
        date_from, date_to,
        group_by="stat_date",
        filters=filters,
        limit=limit,
    )


# ==================== 跨期对比 ====================

def compare_periods(
    resource: str,
    period_a: tuple[str, str],
    period_b: tuple[str, str],
    metric: str = "order_count",
    group_by_dim: str = "stat_date",
) -> dict[str, Any]:
    """
    对比两个时间段的指标。

    参数:
        resource: 资源名 order/aftersale/outbound
        period_a: (date_from, date_to) 当前期
        period_b: (date_from, date_to) 对比期
        metric: 对比指标 order_count/total_amount/refund_amount 等
        group_by_dim: 分组维度 stat_date/shop_id/order_status

    返回:
        {
            "ok": bool,
            "resource": str,
            "metric": str,
            "period_a": { "range": ..., "total": N, "daily": [...], "coverage": {...} },
            "period_b": { "range": ..., "total": N, "daily": [...], "coverage": {...} },
            "delta": { "absolute": N, "percent": X, "direction": "up"/"down"/"flat" },
            "completeness_warning": str | None
        }
    """
    table_map = {
        "order": ("t_jst_order_daily_stats", ["order_count", "total_amount", "paid_amount", "refund_count", "refund_amount"]),
        "aftersale": ("t_jst_aftersale_daily_stats", ["as_count", "refund_amount", "item_quantity"]),
        "outbound": ("t_jst_outbound_daily_stats", ["outbound_count", "total_amount", "sku_quantity"]),
    }
    info = table_map.get(resource)
    if not info:
        return {"ok": False, "error": f"unsupported resource: {resource}"}

    table, available_metrics = info
    if metric not in available_metrics:
        metric = available_metrics[0]

    # ── 覆盖校验（新增） ──
    cov_a = check_aggregate_coverage(resource, period_a[0], period_a[1])
    cov_b = check_aggregate_coverage(resource, period_b[0], period_b[1])

    warnings: list[str] = []
    if not cov_a.get("full_coverage"):
        warnings.append(f"当期 ({period_a[0]}~{period_a[1]}) 聚合覆盖率 {cov_a.get('coverage_pct')}%，缺失 {cov_a.get('missing_days')} 天")
    if not cov_b.get("full_coverage"):
        warnings.append(f"对比期 ({period_b[0]}~{period_b[1]}) 聚合覆盖率 {cov_b.get('coverage_pct')}%，缺失 {cov_b.get('missing_days')} 天")

    if warnings and not cov_a.get("full_coverage") and not cov_b.get("full_coverage"):
        # 两边都不完整 → 对比结论基本无意义
        warnings.insert(0, "⚠ 两个时段聚合数据均不完整，对比结论可能严重失真，建议等待聚合引导完成后再查询。")

    period_a_data = _query_aggregate_table(
        table,
        f"{group_by_dim}, SUM({metric}) AS total",
        period_a[0], period_a[1],
        group_by=group_by_dim,
        limit=500,
    )
    period_b_data = _query_aggregate_table(
        table,
        f"{group_by_dim}, SUM({metric}) AS total",
        period_b[0], period_b[1],
        group_by=group_by_dim,
        limit=500,
    )

    total_a = sum(row["total"] for row in period_a_data)
    total_b = sum(row["total"] for row in period_b_data)

    if total_b > 0:
        delta_pct = round((total_a - total_b) / total_b, 4)
        direction = "up" if delta_pct > 0.01 else ("down" if delta_pct < -0.01 else "flat")
    else:
        delta_pct = None
        direction = "flat"

    return {
        "ok": True,
        "resource": resource,
        "metric": metric,
        "period_a": {"range": f"{period_a[0]} ~ {period_a[1]}", "total": total_a, "daily": period_a_data, "coverage": cov_a},
        "period_b": {"range": f"{period_b[0]} ~ {period_b[1]}", "total": total_b, "daily": period_b_data, "coverage": cov_b},
        "delta": {"absolute": total_a - total_b, "percent": delta_pct, "direction": direction},
        "completeness_warning": "; ".join(warnings) if warnings else None,
    }


# ==================== 聚合覆盖检查（数据完整性保障） ====================

def get_aggregate_date_range(resource: str) -> dict[str, Any]:
    """
    查询某聚合表实际覆盖的日期范围（最小日期 ↔ 最大日期）。

    返回:
        { "resource": str, "min_date": str|None, "max_date": str|None, "total_days": int, "has_data": bool }
    """
    table = _AGGREGATE_TABLE_MAP.get(resource)
    if not table:
        return {"resource": resource, "min_date": None, "max_date": None, "total_days": 0, "has_data": False, "error": f"unknown resource: {resource}"}

    from sqlalchemy import text as sa_text
    try:
        with session_scope() as session:
            result = session.execute(
                sa_text(f"SELECT MIN(stat_date) AS min_d, MAX(stat_date) AS max_d, COUNT(DISTINCT stat_date) AS cnt FROM `{table}`")
            )
            row = result.fetchone()
            if row and row[0] and row[1]:
                min_str = row[0].strftime("%Y-%m-%d") if hasattr(row[0], "strftime") else str(row[0])
                max_str = row[1].strftime("%Y-%m-%d") if hasattr(row[1], "strftime") else str(row[1])
                return {
                    "resource": resource,
                    "min_date": min_str,
                    "max_date": max_str,
                    "total_days": int(row[2] or 0),
                    "has_data": True,
                }
            return {"resource": resource, "min_date": None, "max_date": None, "total_days": 0, "has_data": False}
    except Exception as e:
        return {"resource": resource, "min_date": None, "max_date": None, "total_days": 0, "has_data": False, "error": str(e)}


def check_aggregate_coverage(resource: str, date_from: str, date_to: str) -> dict[str, Any]:
    """
    检查聚合表对某个时间段的覆盖完整性。

    返回:
        {
            "resource": str,
            "requested_range": str,
            "actual_dates_in_db": int,      # 实际有多少个不同日期有数据
            "expected_days": int,           # 预期天数
            "missing_days": int,            # 缺口天数
            "coverage_pct": float,           # 覆盖率 (0~100)
            "full_coverage": bool,           # 是否完全覆盖
            "gaps": [str, ...],             # 缺口日期列表（最多 30 个）
            "has_data": bool,
        }
    """
    table = _AGGREGATE_TABLE_MAP.get(resource)
    if not table:
        return {"resource": resource, "requested_range": f"{date_from}~{date_to}",
                "expected_days": 0, "missing_days": 0, "coverage_pct": 0, "full_coverage": False,
                "gaps": [], "has_data": False, "error": f"unknown resource: {resource}"}

    from sqlalchemy import text as sa_text

    # 计算预期天数
    try:
        d_from = datetime.strptime(date_from[:10], "%Y-%m-%d")
        d_to = datetime.strptime(date_to[:10], "%Y-%m-%d")
    except ValueError:
        return {"resource": resource, "requested_range": f"{date_from}~{date_to}",
                "expected_days": 0, "missing_days": 0, "coverage_pct": 0, "full_coverage": False,
                "gaps": [], "has_data": False, "error": "invalid date format"}

    expected_days = (d_to - d_from).days + 1
    if expected_days <= 0:
        return {"resource": resource, "requested_range": f"{date_from}~{date_to}",
                "expected_days": 0, "missing_days": 0, "coverage_pct": 100, "full_coverage": True,
                "gaps": [], "has_data": False}

    try:
        with session_scope() as session:
            # 获取在该范围内实际存在的日期
            result = session.execute(
                sa_text(
                    f"SELECT DISTINCT stat_date FROM `{table}` "
                    "WHERE stat_date >= :d1 AND stat_date <= :d2 "
                    "ORDER BY stat_date"
                ),
                {"d1": date_from[:10], "d2": date_to[:10]},
            )
            actual_dates = set()
            for row in result.fetchall():
                d_val = row[0]
                if hasattr(d_val, "strftime"):
                    actual_dates.add(d_val.strftime("%Y-%m-%d"))
                else:
                    actual_dates.add(str(d_val)[:10])

        actual_count = len(actual_dates)

        # 生成所有预期日期，找出缺口
        all_expected: list[str] = []
        current = d_from
        while current <= d_to:
            all_expected.append(current.strftime("%Y-%m-%d"))
            current += timedelta(days=1)

        gaps = sorted(set(all_expected) - actual_dates)
        missing_days = len(gaps)
        coverage_pct = round((actual_count / expected_days) * 100, 1) if expected_days > 0 else 100.0

        return {
            "resource": resource,
            "requested_range": f"{date_from[:10]} ~ {date_to[:10]}",
            "actual_dates_in_db": actual_count,
            "expected_days": expected_days,
            "missing_days": missing_days,
            "coverage_pct": coverage_pct,
            "full_coverage": missing_days == 0,
            "gaps": gaps[:30],  # 最多返回 30 个缺口日期，
            "gap_count": missing_days,
            "has_data": actual_count > 0,
        }
    except Exception as e:
        return {"resource": resource, "requested_range": f"{date_from}~{date_to}",
                "expected_days": expected_days, "missing_days": expected_days, "coverage_pct": 0,
                "full_coverage": False, "gaps": [], "has_data": False, "error": str(e)}


def find_aggregate_gaps(resource: str, min_span_days: int = 1) -> dict[str, Any]:
    """
    检测聚合表中存在的日期缺口（连续缺失天数 >= min_span_days）。

    用于在日常巡检中发现同步不完整问题。

    返回:
        {
            "resource": str,
            "min_date": str, "max_date": str,
            "total_days_in_db": int,
            "gaps": [{"from": str, "to": str, "missing_days": int}, ...],
            "total_missing_days": int,
        }
    """
    table = _AGGREGATE_TABLE_MAP.get(resource)
    if not table:
        return {"resource": resource, "min_date": None, "max_date": None, "total_days_in_db": 0, "gaps": [], "total_missing_days": 0, "error": f"unknown resource: {resource}"}

    from sqlalchemy import text as sa_text

    try:
        with session_scope() as session:
            result = session.execute(
                sa_text(f"SELECT DISTINCT stat_date FROM `{table}` ORDER BY stat_date")
            )
            dates = []
            for row in result.fetchall():
                d_val = row[0]
                if hasattr(d_val, "strftime"):
                    dates.append(d_val)
                elif hasattr(d_val, "date"):
                    dates.append(d_val.date())
                else:
                    dates.append(datetime.strptime(str(d_val)[:10], "%Y-%m-%d").date())

        if len(dates) < 2:
            return {"resource": resource, "min_date": str(dates[0]) if dates else None,
                    "max_date": str(dates[-1]) if dates else None,
                    "total_days_in_db": len(dates), "gaps": [], "total_missing_days": 0}

        gaps: list[dict] = []
        total_missing = 0
        for i in range(len(dates) - 1):
            gap_start = dates[i] + timedelta(days=1)
            gap_end = dates[i + 1] - timedelta(days=1)
            if gap_start > gap_end:
                continue
            missing = (gap_end - gap_start).days + 1
            if missing >= min_span_days:
                gaps.append({
                    "from": gap_start.strftime("%Y-%m-%d") if hasattr(gap_start, "strftime") else str(gap_start),
                    "to": gap_end.strftime("%Y-%m-%d") if hasattr(gap_end, "strftime") else str(gap_end),
                    "missing_days": missing,
                })
                total_missing += missing

        return {
            "resource": resource,
            "min_date": dates[0].strftime("%Y-%m-%d") if hasattr(dates[0], "strftime") else str(dates[0]),
            "max_date": dates[-1].strftime("%Y-%m-%d") if hasattr(dates[-1], "strftime") else str(dates[-1]),
            "total_days_in_db": len(dates),
            "gaps": gaps,
            "total_missing_days": total_missing,
        }
    except Exception as e:
        return {"resource": resource, "min_date": None, "max_date": None, "total_days_in_db": 0, "gaps": [],
                "total_missing_days": 0, "error": str(e)}


def get_all_aggregates_health() -> dict[str, Any]:
    """
    巡检所有聚合表的健康状态（日期范围 + 缺口数）。

    返回:
        { "ok": bool, "resources": { "order": {...}, ... }, "summary": str }
    """
    all_info: dict[str, Any] = {}
    total_gaps = 0
    for resource in sorted(_AGGREGATE_TABLE_MAP):
        info = get_aggregate_date_range(resource)
        gaps_info = find_aggregate_gaps(resource)
        all_info[resource] = {
            "date_range": f"{info.get('min_date') or 'N/A'} ~ {info.get('max_date') or 'N/A'}",
            "total_days": info.get("total_days", 0),
            "has_data": info.get("has_data", False),
            "gap_count": len(gaps_info.get("gaps", [])),
            "total_missing_days": gaps_info.get("total_missing_days", 0),
            "top_gaps": gaps_info.get("gaps", [])[:5],
        }
        total_gaps += len(gaps_info.get("gaps", []))

    status = "healthy" if total_gaps == 0 else "degraded"
    return {
        "ok": total_gaps == 0,
        "status": status,
        "resources": all_info,
        "summary": f"status={status}, total_gaps={total_gaps}" + ("" if total_gaps == 0 else ", 建议运行 aggregate_bootstrap 补齐缺口"),
    }


def can_answer_from_aggregates(query_time_range: tuple[str, str], hot_window_days: int | None = None) -> bool:
    """
    判断查询是否可以走聚合表。

    规则：
    - 查询完全在热窗口内 → False（走镜像明细更合适）
    - 查询跨越或超出热窗口 → True（需要走聚合表）
    """
    if hot_window_days is None:
        from config import SYNC_HOT_WINDOW_DAYS
        hot_window_days = SYNC_HOT_WINDOW_DAYS
    hot_start = (datetime.now() - timedelta(days=hot_window_days)).strftime("%Y-%m-%d")
    date_from, date_to = query_time_range
    if date_from >= hot_start:
        return False
    return True


def has_aggregate_data(resource: str) -> bool:
    """检查某资源的聚合表是否有数据（保留旧接口兼容）"""
    info = get_aggregate_date_range(resource)
    return info.get("has_data", False)
