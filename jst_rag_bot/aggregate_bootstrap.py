# -*- coding:utf-8 -*-
"""
历史聚合引导模块（三层数据策略 - 冷聚合层构建）

从 JST API 拉取历史数据 → 内存聚合 → 写入统计表 → 丢弃明细。

支持：
- 增量续传：记录每个资源的引导进度，中断后可续传
- 资源独立：每个资源独立引导，互不阻塞
- 进度可观测：通过 AggregateBootstrapProgress 表查询进度

使用方式：
    from aggregate_bootstrap import bootstrap_aggregates, get_aggregate_progress
    result = await bootstrap_aggregates("order")
    progress = get_aggregate_progress()
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from db import session_scope
from jst_api import jst_api_call, jst_api_call_with_page_retry
from jst_sync_utils import parse_datetime, to_int

logger = logging.getLogger(__name__)

# 时间分片大小（天），API 限制 modified_begin/end ≤ 7 天
SLICE_DAYS = 6

# 切片/分页间休眠
INTER_PAGE_SLEEP = 0.0
INTER_SLICE_SLEEP = 0.01

# ==================== 聚合引导配置 ====================

# 各资源的聚合引导参数
AGGREGATE_RESOURCES: dict[str, dict] = {
    "order": {
        "api_path": "/open/orders/single/query",
        "item_key": "orders",
        "date_field": "modified",  # API入参时间字段名
        "page_size": 5000,
        "max_pages_per_slice": 50000,
    },
    "aftersale": {
        "api_path": "/open/refund/single/query",
        "item_key": "items",
        "date_field": "modified",
        "page_size": 5000,
        "max_pages_per_slice": 50000,
    },
    "outbound": {
        "api_path": "/open/orders/out/simple/query",
        "item_key": "items",
        "date_field": "modified",
        "page_size": 5000,
        "max_pages_per_slice": 50000,
    },
    "purchase": {
        "api_path": "/open/purchase/purchase/query",
        "item_key": "items",
        "date_field": "modified",
        "page_size": 500,
        "max_pages_per_slice": 50000,
    },
    "inventory": {
        "api_path": "/open/inventory/query",
        "item_key": "inventorys",
        "date_field": "modified",
        "page_size": 5000,
        "max_pages_per_slice": 5000,
    },
}


# ==================== 进度管理 ====================

def _get_progress(session, resource: str):
    from db_models import AggregateBootstrapProgress
    return (
        session.query(AggregateBootstrapProgress)
        .filter(AggregateBootstrapProgress.resource == resource)
        .one_or_none()
    )


def _upsert_progress(session, resource: str, **kwargs):
    from db_models import AggregateBootstrapProgress
    prog = _get_progress(session, resource)
    if prog is None:
        prog = AggregateBootstrapProgress(resource=resource, **kwargs)
        session.add(prog)
    else:
        for k, v in kwargs.items():
            setattr(prog, k, v)
    session.flush()
    return prog


def get_aggregate_progress() -> list[dict]:
    """查询所有资源的聚合引导进度"""
    from db_models import AggregateBootstrapProgress
    with session_scope() as session:
        items = session.query(AggregateBootstrapProgress).all()
        return [
            {
                "resource": i.resource,
                "status": i.status,
                "last_slice_date": i.last_slice_date.strftime("%Y-%m-%d") if i.last_slice_date else None,
                "total_slices": i.total_slices,
                "completed_slices": i.completed_slices,
                "total_rows": i.total_rows,
                "error_msg": i.error_msg,
                "updated_at": i.updated_at.strftime("%Y-%m-%d %H:%M:%S") if i.updated_at else None,
            }
            for i in items
        ]


# ==================== 聚合写入函数 ====================

def _extract_date(item: dict, field: str = "modified") -> str | None:
    """从 item 中提取日期"""
    raw = item.get(field)
    if not raw:
        return None
    dt = parse_datetime(raw)
    if dt:
        return dt.strftime("%Y-%m-%d")
    # 尝试从字符串直接截取
    raw_str = str(raw)
    if len(raw_str) >= 10:
        return raw_str[:10]
    return None


def _safe_float(val):
    try:
        if val is None:
            return 0.0
        return float(val)
    except (ValueError, TypeError):
        return 0.0


def _safe_int(val):
    try:
        if val is None:
            return 0
        return int(val)
    except (ValueError, TypeError):
        return 0


def _upsert_order_daily_stats(session, aggregated: dict):
    """写入订单日统计"""
    from sqlalchemy import text as sa_text
    from config import MYSQL_TABLE_PREFIX
    table = f"{MYSQL_TABLE_PREFIX}order_daily_stats"
    for (stat_date, shop_id, shop_name, order_status), metrics in aggregated.items():
        session.execute(
            sa_text(
                f"INSERT INTO `{table}` "
                "(stat_date, shop_id, shop_name, order_status, order_count, total_amount, "
                "paid_amount, refund_count, refund_amount, cod_count, source_json) "
                "VALUES (:d, :sid, :sn, :st, :cnt, :ta, :pa, :rc, :ra, :cod, :src) "
                "ON DUPLICATE KEY UPDATE "
                "order_count=VALUES(order_count), total_amount=VALUES(total_amount), "
                "paid_amount=VALUES(paid_amount), refund_count=VALUES(refund_count), "
                "refund_amount=VALUES(refund_amount), cod_count=VALUES(cod_count), "
                "source_json=VALUES(source_json)"
            ),
            {
                "d": stat_date, "sid": shop_id, "sn": shop_name, "st": order_status,
                "cnt": metrics["order_count"], "ta": metrics["total_amount"],
                "pa": metrics["paid_amount"], "rc": metrics["refund_count"],
                "ra": metrics["refund_amount"], "cod": metrics["cod_count"],
                "src": "{}",
            },
        )


def _upsert_aftersale_daily_stats(session, aggregated: dict):
    from sqlalchemy import text as sa_text
    from config import MYSQL_TABLE_PREFIX
    table = f"{MYSQL_TABLE_PREFIX}aftersale_daily_stats"
    for (stat_date, shop_id, shop_name, refund_status), metrics in aggregated.items():
        session.execute(
            sa_text(
                f"INSERT INTO `{table}` "
                "(stat_date, shop_id, shop_name, refund_status, as_count, refund_amount, item_quantity, source_json) "
                "VALUES (:d, :sid, :sn, :st, :cnt, :ra, :iq, :src) "
                "ON DUPLICATE KEY UPDATE "
                "as_count=VALUES(as_count), refund_amount=VALUES(refund_amount), "
                "item_quantity=VALUES(item_quantity), source_json=VALUES(source_json)"
            ),
            {
                "d": stat_date, "sid": shop_id, "sn": shop_name, "st": refund_status,
                "cnt": metrics["as_count"], "ra": metrics["refund_amount"],
                "iq": metrics["item_quantity"], "src": "{}",
            },
        )


def _upsert_outbound_daily_stats(session, aggregated: dict):
    from sqlalchemy import text as sa_text
    from config import MYSQL_TABLE_PREFIX
    table = f"{MYSQL_TABLE_PREFIX}outbound_daily_stats"
    for (stat_date, shop_id, shop_name, outbound_status), metrics in aggregated.items():
        session.execute(
            sa_text(
                f"INSERT INTO `{table}` "
                "(stat_date, shop_id, shop_name, outbound_status, outbound_count, total_amount, sku_quantity, source_json) "
                "VALUES (:d, :sid, :sn, :st, :cnt, :ta, :sq, :src) "
                "ON DUPLICATE KEY UPDATE "
                "outbound_count=VALUES(outbound_count), total_amount=VALUES(total_amount), "
                "sku_quantity=VALUES(sku_quantity), source_json=VALUES(source_json)"
            ),
            {
                "d": stat_date, "sid": shop_id, "sn": shop_name, "st": outbound_status,
                "cnt": metrics["outbound_count"], "ta": metrics["total_amount"],
                "sq": metrics["sku_quantity"], "src": "{}",
            },
        )


def _upsert_purchase_daily_stats(session, aggregated: dict):
    from sqlalchemy import text as sa_text
    from config import MYSQL_TABLE_PREFIX
    table = f"{MYSQL_TABLE_PREFIX}purchase_daily_stats"
    for (stat_date, supplier_id, supplier_name, purchase_status), metrics in aggregated.items():
        session.execute(
            sa_text(
                f"INSERT INTO `{table}` "
                "(stat_date, supplier_id, supplier_name, purchase_status, purchase_count, total_amount, item_quantity, source_json) "
                "VALUES (:d, :sid, :sn, :st, :cnt, :ta, :iq, :src) "
                "ON DUPLICATE KEY UPDATE "
                "purchase_count=VALUES(purchase_count), total_amount=VALUES(total_amount), "
                "item_quantity=VALUES(item_quantity), source_json=VALUES(source_json)"
            ),
            {
                "d": stat_date, "sid": supplier_id, "sn": supplier_name, "st": purchase_status,
                "cnt": metrics["purchase_count"], "ta": metrics["total_amount"],
                "iq": metrics["item_quantity"], "src": "{}",
            },
        )


def _upsert_inventory_daily_snapshot(session, aggregated: dict):
    from sqlalchemy import text as sa_text
    from config import MYSQL_TABLE_PREFIX
    table = f"{MYSQL_TABLE_PREFIX}inventory_daily_snapshot"
    for (stat_date, wms_co_id), metrics in aggregated.items():
        session.execute(
            sa_text(
                f"INSERT INTO `{table}` "
                "(stat_date, wms_co_id, sku_count, total_qty, total_lock_qty, total_defective_qty, total_virtual_qty, source_json) "
                "VALUES (:d, :wid, :sc, :tq, :tlq, :tdq, :tvq, :src) "
                "ON DUPLICATE KEY UPDATE "
                "sku_count=VALUES(sku_count), total_qty=VALUES(total_qty), "
                "total_lock_qty=VALUES(total_lock_qty), total_defective_qty=VALUES(total_defective_qty), "
                "total_virtual_qty=VALUES(total_virtual_qty), source_json=VALUES(source_json)"
            ),
            {
                "d": stat_date, "wid": wms_co_id,
                "sc": metrics["sku_count"], "tq": metrics["total_qty"],
                "tlq": metrics["total_lock_qty"], "tdq": metrics["total_defective_qty"],
                "tvq": metrics["total_virtual_qty"], "src": "{}",
            },
        )


# ==================== 聚合函数（按资源） ====================

def _aggregate_order_items(items: list[dict]) -> dict:
    """将订单明细行聚合为 (date, shop, status) → metrics"""
    groups: dict[tuple, dict] = {}
    for item in items:
        date = _extract_date(item) or "unknown"
        shop_id = _safe_int(item.get("shop_id"))
        shop_name = str(item.get("shop_name") or "")
        status = str(item.get("order_status") or item.get("status") or "")
        key = (date, shop_id, shop_name, status)
        if key not in groups:
            groups[key] = {
                "order_count": 0, "total_amount": 0.0, "paid_amount": 0.0,
                "refund_count": 0, "refund_amount": 0.0, "cod_count": 0,
            }
        g = groups[key]
        g["order_count"] += 1
        g["total_amount"] += _safe_float(item.get("pay_amount"))
        g["paid_amount"] += _safe_float(item.get("paid"))
        # 退款相关
        refund = _safe_int(item.get("refund_status") or 0)
        if refund:
            g["refund_count"] += 1
            g["refund_amount"] += _safe_float(item.get("refund"))
        if str(item.get("is_cod") or "").lower() in ("true", "1", "yes"):
            g["cod_count"] += 1
    return groups


def _aggregate_aftersale_items(items: list[dict]) -> dict:
    groups: dict[tuple, dict] = {}
    for item in items:
        date = _extract_date(item) or "unknown"
        shop_id = _safe_int(item.get("shop_id"))
        shop_name = str(item.get("shop_name") or "")
        status = str(item.get("refund_status") or item.get("as_status") or "")
        key = (date, shop_id, shop_name, status)
        if key not in groups:
            groups[key] = {"as_count": 0, "refund_amount": 0.0, "item_quantity": 0}
        g = groups[key]
        g["as_count"] += 1
        g["refund_amount"] += _safe_float(item.get("amount") or item.get("refund"))
        g["item_quantity"] += _safe_int(item.get("qty") or item.get("item_qty"))
    return groups


def _aggregate_outbound_items(items: list[dict]) -> dict:
    groups: dict[tuple, dict] = {}
    for item in items:
        date = _extract_date(item) or "unknown"
        shop_id = _safe_int(item.get("shop_id"))
        shop_name = str(item.get("shop_name") or "")
        status = str(item.get("outbound_status") or item.get("status") or "")
        key = (date, shop_id, shop_name, status)
        if key not in groups:
            groups[key] = {"outbound_count": 0, "total_amount": 0.0, "sku_quantity": 0}
        g = groups[key]
        g["outbound_count"] += 1
        g["total_amount"] += _safe_float(item.get("paid") or item.get("pay_amount"))
        g["sku_quantity"] += _safe_int(item.get("items_qty") or item.get("qty"))
    return groups


def _aggregate_purchase_items(items: list[dict]) -> dict:
    groups: dict[tuple, dict] = {}
    for item in items:
        date = _extract_date(item) or "unknown"
        supplier_id = _safe_int(item.get("supplier_id"))
        supplier_name = str(item.get("supplier_name") or "")
        status = str(item.get("purchase_status") or item.get("status") or "")
        key = (date, supplier_id, supplier_name, status)
        if key not in groups:
            groups[key] = {"purchase_count": 0, "total_amount": 0.0, "item_quantity": 0}
        g = groups[key]
        g["purchase_count"] += 1
        g["total_amount"] += _safe_float(item.get("total") or item.get("amount"))
        g["item_quantity"] += _safe_int(item.get("qty") or item.get("item_qty"))
    return groups


def _aggregate_inventory_snapshot(items: list[dict]) -> dict:
    """库存快照聚合：按 wms_co_id 汇总各项库存指标"""
    groups: dict[tuple, dict] = {}
    for item in items:
        date = _extract_date(item) or "unknown"
        wms_co_id = _safe_int(item.get("wms_co_id"))
        key = (date, wms_co_id)
        if key not in groups:
            groups[key] = {
                "sku_count": 0, "total_qty": 0, "total_lock_qty": 0,
                "total_defective_qty": 0, "total_virtual_qty": 0,
            }
        g = groups[key]
        g["sku_count"] += 1
        g["total_qty"] += _safe_int(item.get("qty"))
        g["total_lock_qty"] += _safe_int(item.get("lock_qty"))
        g["total_defective_qty"] += _safe_int(item.get("defective_qty") or item.get("order_lock"))
        g["total_virtual_qty"] += _safe_int(item.get("virtual_qty"))
    return groups


# 聚合函数注册表
_AGGREGATORS = {
    "order": (_aggregate_order_items, _upsert_order_daily_stats),
    "aftersale": (_aggregate_aftersale_items, _upsert_aftersale_daily_stats),
    "outbound": (_aggregate_outbound_items, _upsert_outbound_daily_stats),
    "purchase": (_aggregate_purchase_items, _upsert_purchase_daily_stats),
    "inventory": (_aggregate_inventory_snapshot, _upsert_inventory_daily_snapshot),
}


# ==================== 核心引导逻辑 ====================

async def bootstrap_aggregates(
    resource: str,
    start_date: str | None = None,
    end_date: str | None = None,
    max_pages_per_slice: int | None = None,
    force_restart: bool = False,
) -> dict[str, Any]:
    """
    对指定资源执行历史聚合引导。

    拉取 start_date → end_date 的全量明细，逐切片聚合写入统计表。

    参数:
        resource: 资源名 (order/aftersale/outbound/purchase/inventory)
        start_date: 起始日期 YYYY-MM-DD，默认取配置项
        end_date: 结束日期 YYYY-MM-DD，默认热窗口起点
        max_pages_per_slice: 每个时间切片最大翻页数
        force_restart: 是否废弃已有进度从头开始
    """
    from config import (
        AGGREGATE_BOOTSTRAP_START_DATE,
        AGGREGATE_BOOTSTRAP_MAX_PAGES_PER_SLICE,
        SYNC_HOT_WINDOW_DAYS,
    )

    resource = resource.strip().lower()
    cfg = AGGREGATE_RESOURCES.get(resource)
    if not cfg:
        return {"ok": False, "resource": resource, "error": f"unsupported resource: {resource}"}

    aggregator, upsert_func = _AGGREGATORS.get(resource, (None, None))
    if not aggregator or not upsert_func:
        return {"ok": False, "resource": resource, "error": f"no aggregator for: {resource}"}

    # 确定时间范围
    hot_window_start = (datetime.now() - timedelta(days=SYNC_HOT_WINDOW_DAYS)).strftime("%Y-%m-%d")
    hot_start_dt = datetime.strptime(hot_window_start, "%Y-%m-%d")
    default_cold_end = hot_window_start

    start = datetime.strptime(start_date or AGGREGATE_BOOTSTRAP_START_DATE, "%Y-%m-%d")
    user_specified_end = end_date
    end = datetime.strptime(end_date or default_cold_end, "%Y-%m-%d")

    # ── 优化：热窗口数据从本地镜像聚合，不调 API ──
    hot_mirror_end = None
    if not user_specified_end and hot_start_dt < datetime.now():
        # 默认行为：冷数据走 API，热数据走镜像
        # 如果 end > hot_start，说明 boot 范围覆盖了热窗口
        if end > hot_start_dt:
            hot_mirror_end = end
            end = hot_start_dt  # API 只拉到热窗口起点
            logger.info(
                "Split: cold %s~%s (API) + hot %s~%s (mirror)",
                start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"),
                hot_start_dt.strftime("%Y-%m-%d"), hot_mirror_end.strftime("%Y-%m-%d"),
            )
        elif hot_start_dt < datetime.now():
            # 即使 end 没超过热窗口，仍然可能有热窗口数据需要补齐（如果之前只跑了冷部分）
            hot_mirror_end = datetime.now()
            logger.info(
                "Will also fill hot mirror period %s~%s from local data",
                hot_start_dt.strftime("%Y-%m-%d"), hot_mirror_end.strftime("%Y-%m-%d"),
            )

    if start >= end and hot_mirror_end is None:
        return {"ok": False, "resource": resource, "error": f"start {start:%Y-%m-%d} >= end {end:%Y-%m-%d}"}

    max_pages = max_pages_per_slice or cfg["max_pages_per_slice"]

    # 读取或创建进度
    with session_scope() as session:
        prog = _get_progress(session, resource)
        if force_restart and prog:
            prog.status = "pending"
            prog.last_slice_date = None
            prog.completed_slices = 0
            prog.total_rows = 0
            prog.error_msg = ""
            session.flush()
        elif prog and prog.status in ("running", "completed") and not force_restart:
            if prog.status == "completed":
                return {
                    "ok": True, "resource": resource, "status": "already_completed",
                    "total_slices": prog.total_slices, "total_rows": prog.total_rows,
                }
            if prog.last_slice_date:
                resume_date = prog.last_slice_date
                if resume_date > start:
                    start = resume_date
                    logger.info("Resuming %s aggregate bootstrap from %s", resource, start.strftime("%Y-%m-%d"))

        if not prog:
            prog = _upsert_progress(session, resource, status="running", total_slices=0, completed_slices=0, total_rows=0)

    # ── Phase 1: 冷数据 → JST API 逐切片拉取聚合 ──
    total_upsert = 0
    total_api_calls = 0
    slice_count = 0
    last_error = None
    ok = True

    current = start
    while current < end:
        if not ok:
            break
        slice_end = min(current + timedelta(days=SLICE_DAYS), end)
        slice_count += 1

        page_index = 1
        slice_items = []
        last_api_data = None

        while page_index <= max_pages:
            params: dict[str, Any] = {
                "page_index": page_index,
                "page_size": int(cfg["page_size"]),
                f"{cfg['date_field']}_begin": current.strftime("%Y-%m-%d"),
                f"{cfg['date_field']}_end": slice_end.strftime("%Y-%m-%d"),
            }

            try:
                payload = await jst_api_call_with_page_retry(cfg["api_path"], params)
                total_api_calls += 1
                last_api_data = payload

                if payload.get("code") != 0:
                    ok = False
                    last_error = f"slice {current:%Y-%m-%d}~{slice_end:%Y-%m-%d} page {page_index}: code={payload.get('code')} msg={payload.get('msg')}"
                    break

                data = payload.get("data") or {}
                items = data.get(cfg["item_key"]) or []
                if not items:
                    break

                slice_items.extend(items)
                has_next = bool(data.get("has_next"))
                if not has_next:
                    break
                page_index += 1
                await asyncio.sleep(INTER_PAGE_SLEEP)

            except Exception as e:
                ok = False
                last_error = f"slice {current:%Y-%m-%d}~{slice_end:%Y-%m-%d}: {e}"
                break

        # 聚合并写入
        if slice_items:
            try:
                aggregated = aggregator(slice_items)
                with session_scope() as session:
                    upsert_func(session, aggregated)
                    aggregated_rows = len(aggregated)
                    total_upsert += aggregated_rows

                    # 更新进度
                    _upsert_progress(
                        session, resource,
                        status="running",
                        last_slice_date=slice_end,
                        total_slices=slice_count,
                        completed_slices=slice_count,
                        total_rows=total_upsert,
                    )
            except Exception as e:
                ok = False
                last_error = f"aggregate write error at {current:%Y-%m-%d}~{slice_end:%Y-%m-%d}: {e}"
                break

        logger.info(
            "Aggregate bootstrap [%s] %s ~ %s: %d items → %d aggregate rows (page %d)",
            resource, current.strftime("%Y-%m-%d"), slice_end.strftime("%Y-%m-%d"),
            len(slice_items), len(aggregated) if slice_items else 0, page_index,
        )
        current = slice_end
        await asyncio.sleep(INTER_SLICE_SLEEP)

    # ── Phase 2: 热窗口数据 → 从本地镜像直接聚合（零 API 调用）──
    hot_mirror_rows = 0
    if ok and hot_mirror_end:
        try:
            hot_result = _bootstrap_from_mirror_range(resource, hot_start_dt, hot_mirror_end)
            hot_mirror_rows = hot_result.get("total_upsert", 0)
            total_upsert += hot_mirror_rows
            slice_count += hot_result.get("days_processed", 0)
            logger.info(
                "Hot mirror phase: %s %s~%s → %d aggregate rows (0 API calls)",
                resource, hot_start_dt.strftime("%Y-%m-%d"), hot_mirror_end.strftime("%Y-%m-%d"),
                hot_mirror_rows,
            )
        except Exception as e:
            logger.exception("Hot mirror phase failed for %s: %s", resource, e)
            # 不中断：镜像聚合失败不影响冷数据结果

    # 最终更新进度
    final_date = current if ok else start
    if hot_mirror_end and ok:
        final_date = hot_mirror_end  # 进度追踪到热窗口末端
    final_status = "completed" if ok else "failed"
    with session_scope() as session:
        _upsert_progress(
            session, resource,
            status=final_status,
            last_slice_date=final_date,
            total_slices=slice_count,
            completed_slices=slice_count if ok else slice_count - 1,
            total_rows=total_upsert,
            error_msg=last_error or "",
        )

    # 日志汇总
    if hot_mirror_rows > 0:
        logger.info(
            "Bootstrap complete [%s]: cold(API) %d calls + %d agg rows | hot(mirror) 0 calls + %d agg rows",
            resource, total_api_calls, total_upsert - hot_mirror_rows, hot_mirror_rows,
        )

    return {
        "ok": ok,
        "resource": resource,
        "status": final_status,
        "slice_count": slice_count,
        "api_call_count": total_api_calls,
        "aggregate_row_count": total_upsert,
        "hot_mirror_rows": hot_mirror_rows,
        "date_range": f"{start.strftime('%Y-%m-%d')} ~ {final_date.strftime('%Y-%m-%d')}",
        "last_error": last_error,
        "data_sources": {
            "cold": "jst_api" if total_api_calls > 0 else "none",
            "hot": "local_mirror" if hot_mirror_rows > 0 else "none",
        },
    }


def _bootstrap_from_mirror_range(resource: str, date_from: datetime, date_to: datetime) -> dict[str, Any]:
    """
    从本地镜像表直接聚合一个日期范围的数据，零 API 调用。

    复用已有的 compute_daily_aggregate_from_mirror，逐日执行。
    """
    current = date_from
    total_upsert = 0
    days_processed = 0
    errors: list[str] = []

    while current < date_to:
        day_str = current.strftime("%Y-%m-%d")
        try:
            result = compute_daily_aggregate_from_mirror(resource, day_str)
            if result.get("ok"):
                total_upsert += result.get("rows_affected", 0)
                days_processed += 1
            else:
                # 某天没数据是正常的（比如休息日无订单）
                days_processed += 1
        except Exception as e:
            errors.append(f"{day_str}: {e}")

        current += timedelta(days=1)

    return {
        "total_upsert": total_upsert,
        "days_processed": days_processed,
        "errors": errors,
    }


async def bootstrap_all_aggregates(
    start_date: str | None = None,
    end_date: str | None = None,
    resources: list[str] | None = None,
) -> dict[str, Any]:
    """
    对多个资源依次执行聚合引导。

    参数:
        resources: 资源名列表，默认所有已配置的资源
    """
    targets = resources or list(AGGREGATE_RESOURCES.keys())
    results = {}
    all_ok = True
    for resource in targets:
        logger.info("Starting aggregate bootstrap for: %s", resource)
        results[resource] = await bootstrap_aggregates(resource, start_date=start_date, end_date=end_date)
        if not results[resource].get("ok"):
            all_ok = False
        await asyncio.sleep(0.01)  # 资源间间隔
    return {"ok": all_ok, "results": results}


# ==================== 每日增量聚合（从热镜像计算昨日统计） ====================

def compute_daily_aggregate_from_mirror(resource: str, target_date: str | None = None):
    """
    从本地热镜像计算单日聚合，写入统计表。

    用于每日凌晨定时任务：从热镜像 GROUP BY 昨日数据，补充聚合表的最新一天。
    """
    from config import MYSQL_TABLE_PREFIX

    if target_date is None:
        target_date = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

    date_dt = datetime.strptime(target_date, "%Y-%m-%d")

    resource = resource.strip().lower()

    if resource == "order":
        return _compute_order_daily_agg(date_dt)
    elif resource == "aftersale":
        return _compute_aftersale_daily_agg(date_dt)
    elif resource == "outbound":
        return _compute_outbound_daily_agg(date_dt)
    elif resource == "purchase":
        return _compute_purchase_daily_agg(date_dt)
    elif resource == "inventory":
        return _compute_inventory_daily_snap(date_dt)
    else:
        return {"ok": False, "resource": resource, "error": f"unsupported resource: {resource}"}


def _compute_order_daily_agg(date_dt):
    from sqlalchemy import text as sa_text
    next_day = (date_dt + timedelta(days=1)).strftime("%Y-%m-%d")
    date_str = date_dt.strftime("%Y-%m-%d")
    try:
        with session_scope() as session:
            result = session.execute(
                sa_text("""
                    INSERT INTO t_jst_order_daily_stats
                      (stat_date, shop_id, shop_name, order_status,
                       order_count, total_amount, paid_amount, refund_count, refund_amount, cod_count, source_json)
                    SELECT
                      DATE(modified) AS stat_date,
                      COALESCE(shop_id, 0),
                      COALESCE(shop_name, ''),
                      COALESCE(order_status, ''),
                      COUNT(*),
                      COALESCE(SUM(pay_amount), 0),
                      COALESCE(SUM(paid), 0),
                      COALESCE(SUM(CASE WHEN refund_status > 0 THEN 1 ELSE 0 END), 0),
                      COALESCE(SUM(CASE WHEN refund_status > 0 THEN refund ELSE 0 END), 0),
                      COALESCE(SUM(CASE WHEN is_cod IN ('true','1','yes') THEN 1 ELSE 0 END), 0),
                      '{}'
                    FROM t_jst_order
                    WHERE modified >= :d1 AND modified < :d2
                      AND DATE(modified) = :d
                    GROUP BY DATE(modified), shop_id, shop_status
                    ON DUPLICATE KEY UPDATE
                      order_count=VALUES(order_count), total_amount=VALUES(total_amount),
                      paid_amount=VALUES(paid_amount), refund_count=VALUES(refund_count),
                      refund_amount=VALUES(refund_amount), cod_count=VALUES(cod_count)
                """),
                {"d1": date_str, "d2": next_day, "d": date_str},
            )
            return {"ok": True, "resource": "order", "date": date_str, "rows_affected": result.rowcount}
    except Exception as e:
        return {"ok": False, "resource": "order", "date": date_str, "error": str(e)}


def _compute_aftersale_daily_agg(date_dt):
    from sqlalchemy import text as sa_text
    next_day = (date_dt + timedelta(days=1)).strftime("%Y-%m-%d")
    date_str = date_dt.strftime("%Y-%m-%d")
    try:
        with session_scope() as session:
            result = session.execute(
                sa_text("""
                    INSERT INTO t_jst_aftersale_daily_stats
                      (stat_date, shop_id, shop_name, refund_status, as_count, refund_amount, item_quantity, source_json)
                    SELECT
                      DATE(modified) AS stat_date,
                      COALESCE(shop_id, 0),
                      COALESCE(shop_name, ''),
                      COALESCE(refund_status, ''),
                      COUNT(*),
                      COALESCE(SUM(amount), 0),
                      COALESCE(SUM(qty), 0),
                      '{}'
                    FROM t_jst_aftersale
                    WHERE modified >= :d1 AND modified < :d2
                      AND DATE(modified) = :d
                    GROUP BY DATE(modified), shop_id, refund_status
                    ON DUPLICATE KEY UPDATE
                      as_count=VALUES(as_count), refund_amount=VALUES(refund_amount),
                      item_quantity=VALUES(item_quantity)
                """),
                {"d1": date_str, "d2": next_day, "d": date_str},
            )
            return {"ok": True, "resource": "aftersale", "date": date_str, "rows_affected": result.rowcount}
    except Exception as e:
        return {"ok": False, "resource": "aftersale", "date": date_str, "error": str(e)}


def _compute_outbound_daily_agg(date_dt):
    from sqlalchemy import text as sa_text
    next_day = (date_dt + timedelta(days=1)).strftime("%Y-%m-%d")
    date_str = date_dt.strftime("%Y-%m-%d")
    try:
        with session_scope() as session:
            result = session.execute(
                sa_text("""
                    INSERT INTO t_jst_outbound_daily_stats
                      (stat_date, shop_id, shop_name, outbound_status, outbound_count, total_amount, sku_quantity, source_json)
                    SELECT
                      DATE(modified) AS stat_date,
                      COALESCE(shop_id, 0),
                      COALESCE(shop_name, ''),
                      COALESCE(outbound_status, ''),
                      COUNT(*),
                      COALESCE(SUM(paid), 0),
                      COALESCE(SUM(items_qty), 0),
                      '{}'
                    FROM t_jst_outbound
                    WHERE modified >= :d1 AND modified < :d2
                      AND DATE(modified) = :d
                    GROUP BY DATE(modified), shop_id, outbound_status
                    ON DUPLICATE KEY UPDATE
                      outbound_count=VALUES(outbound_count), total_amount=VALUES(total_amount),
                      sku_quantity=VALUES(sku_quantity)
                """),
                {"d1": date_str, "d2": next_day, "d": date_str},
            )
            return {"ok": True, "resource": "outbound", "date": date_str, "rows_affected": result.rowcount}
    except Exception as e:
        return {"ok": False, "resource": "outbound", "date": date_str, "error": str(e)}


def _compute_purchase_daily_agg(date_dt):
    from sqlalchemy import text as sa_text
    next_day = (date_dt + timedelta(days=1)).strftime("%Y-%m-%d")
    date_str = date_dt.strftime("%Y-%m-%d")
    try:
        with session_scope() as session:
            result = session.execute(
                sa_text("""
                    INSERT INTO t_jst_purchase_daily_stats
                      (stat_date, supplier_id, supplier_name, purchase_status, purchase_count, total_amount, item_quantity, source_json)
                    SELECT
                      DATE(modified) AS stat_date,
                      COALESCE(supplier_id, 0),
                      COALESCE(supplier_name, ''),
                      COALESCE(purchase_status, ''),
                      COUNT(*),
                      COALESCE(SUM(total), 0),
                      COALESCE(SUM(qty), 0),
                      '{}'
                    FROM t_jst_purchase
                    WHERE modified >= :d1 AND modified < :d2
                      AND DATE(modified) = :d
                    GROUP BY DATE(modified), supplier_id, purchase_status
                    ON DUPLICATE KEY UPDATE
                      purchase_count=VALUES(purchase_count), total_amount=VALUES(total_amount),
                      item_quantity=VALUES(item_quantity)
                """),
                {"d1": date_str, "d2": next_day, "d": date_str},
            )
            return {"ok": True, "resource": "purchase", "date": date_str, "rows_affected": result.rowcount}
    except Exception as e:
        return {"ok": False, "resource": "purchase", "date": date_str, "error": str(e)}


# ==================== 聚合缺口检测与补齐 ====================

async def fill_aggregate_gaps(
    resource: str,
    date_from: str | None = None,
    date_to: str | None = None,
    max_pages_per_slice: int | None = None,
) -> dict[str, Any]:
    """
    检测聚合表中的日期缺口并尝试补齐。

    如果未指定 date_from/date_to，则自动检测缺口范围。

    返回:
        {
            "ok": bool,
            "resource": str,
            "gaps_found": int,
            "gaps_filled": int,
            "gaps_failed": int,
            "total_rows_added": int,
            "details": [...],
        }
    """
    resource = resource.strip().lower()
    cfg = AGGREGATE_RESOURCES.get(resource)
    if not cfg:
        return {"ok": False, "resource": resource, "error": f"unsupported resource: {resource}"}

    aggregator, upsert_func = _AGGREGATORS.get(resource, (None, None))
    if not aggregator or not upsert_func:
        return {"ok": False, "resource": resource, "error": f"no aggregator for: {resource}"}

    # 自动检测缺口
    if date_from is None or date_to is None:
        from aggregate_query_service import find_aggregate_gaps
        gaps_info = find_aggregate_gaps(resource, min_span_days=1)
        raw_gaps = gaps_info.get("gaps", [])
        if not raw_gaps:
            # 也检查两端：起点之前和终点之后
            range_info = gaps_info
            min_d = range_info.get("min_date")
            max_d = range_info.get("max_date")
            from config import AGGREGATE_BOOTSTRAP_START_DATE, SYNC_HOT_WINDOW_DAYS
            expected_start = AGGREGATE_BOOTSTRAP_START_DATE
            expected_end = (datetime.now() - timedelta(days=SYNC_HOT_WINDOW_DAYS)).strftime("%Y-%m-%d")

            if min_d and min_d > expected_start:
                raw_gaps.append({"from": expected_start, "to": min_d, "missing_days": 1})
            if max_d and max_d < expected_end:
                raw_gaps.append({"from": max_d, "to": expected_end, "missing_days": 1})

        if not raw_gaps:
            return {"ok": True, "resource": resource, "gaps_found": 0, "gaps_filled": 0,
                    "gaps_failed": 0, "total_rows_added": 0, "details": [], "message": "no gaps detected"}
    else:
        raw_gaps = [{"from": date_from[:10], "to": date_to[:10], "missing_days": 1}]

    max_pages = max_pages_per_slice or cfg["max_pages_per_slice"]
    total_rows_added = 0
    gaps_filled = 0
    gaps_failed = 0
    details: list[dict] = []

    for gap in raw_gaps:
        gap_start = gap["from"][:10]
        gap_end = gap["to"][:10]
        try:
            gap_start_dt = datetime.strptime(gap_start, "%Y-%m-%d")
            gap_end_dt = datetime.strptime(gap_end, "%Y-%m-%d")
        except ValueError:
            gaps_failed += 1
            details.append({"gap": f"{gap_start}~{gap_end}", "status": "failed", "error": "invalid date"})
            continue

        gap_slices = 0
        gap_rows = 0
        gap_ok = True
        gap_error = None
        current = gap_start_dt

        while current < gap_end_dt:
            if not gap_ok:
                break
            slice_end = min(current + timedelta(days=SLICE_DAYS), gap_end_dt)
            page_index = 1
            slice_items: list[dict] = []

            while page_index <= max_pages:
                params: dict[str, Any] = {
                    "page_index": page_index,
                    "page_size": int(cfg["page_size"]),
                    f"{cfg['date_field']}_begin": current.strftime("%Y-%m-%d"),
                    f"{cfg['date_field']}_end": slice_end.strftime("%Y-%m-%d"),
                }
                try:
                    payload = await jst_api_call_with_page_retry(cfg["api_path"], params)
                    if payload.get("code") != 0:
                        gap_ok = False
                        gap_error = f"API error: code={payload.get('code')} msg={payload.get('msg')}"
                        break
                    data = payload.get("data") or {}
                    items = data.get(cfg["item_key"]) or []
                    if not items:
                        break
                    slice_items.extend(items)
                    if not data.get("has_next"):
                        break
                    page_index += 1
                    await asyncio.sleep(INTER_PAGE_SLEEP)
                except Exception as e:
                    gap_ok = False
                    gap_error = str(e)
                    break

            if slice_items and gap_ok:
                try:
                    aggregated = aggregator(slice_items)
                    with session_scope() as session:
                        upsert_func(session, aggregated)
                        gap_rows += len(aggregated)
                except Exception as e:
                    gap_ok = False
                    gap_error = f"write error: {e}"
                    break

            current = slice_end
            gap_slices += 1
            await asyncio.sleep(INTER_SLICE_SLEEP)

        if gap_ok:
            gaps_filled += 1
            total_rows_added += gap_rows
            details.append({"gap": f"{gap_start}~{gap_end}", "status": "filled",
                           "slices": gap_slices, "rows_added": gap_rows})
            logger.info("Gap filled: %s %s~%s rows=%d", resource, gap_start, gap_end, gap_rows)
        else:
            gaps_failed += 1
            details.append({"gap": f"{gap_start}~{gap_end}", "status": "failed", "error": gap_error})

        await asyncio.sleep(INTER_SLICE_SLEEP)

    return {
        "ok": gaps_failed == 0,
        "resource": resource,
        "gaps_found": len(raw_gaps),
        "gaps_filled": gaps_filled,
        "gaps_failed": gaps_failed,
        "total_rows_added": total_rows_added,
        "details": details,
    }


async def fill_all_aggregate_gaps(resources: list[str] | None = None) -> dict[str, Any]:
    """对所有聚合表执行缺口检测与补齐"""
    targets = resources or list(AGGREGATE_RESOURCES.keys())
    results = {}
    all_ok = True
    for resource in targets:
        logger.info("Checking/filling aggregate gaps for: %s", resource)
        results[resource] = await fill_aggregate_gaps(resource)
        if not results[resource].get("ok", True):
            all_ok = False
        await asyncio.sleep(0.01)
    return {"ok": all_ok, "results": results}


# ==================== 每日增量聚合（从热镜像计算昨日统计） ====================


def _compute_inventory_daily_snap(date_dt):
    from sqlalchemy import text as sa_text
    date_str = date_dt.strftime("%Y-%m-%d")
    try:
        with session_scope() as session:
            result = session.execute(
                sa_text("""
                    INSERT INTO t_jst_inventory_daily_snapshot
                      (stat_date, wms_co_id, sku_count, total_qty, total_lock_qty, total_defective_qty, total_virtual_qty, source_json)
                    SELECT
                      :d AS stat_date,
                      COALESCE(wms_co_id, 0),
                      COUNT(DISTINCT sku_id),
                      COALESCE(SUM(qty), 0),
                      COALESCE(SUM(lock_qty), 0),
                      COALESCE(SUM(defective_qty), 0),
                      COALESCE(SUM(virtual_qty), 0),
                      '{}'
                    FROM t_jst_inventory
                    GROUP BY wms_co_id
                    ON DUPLICATE KEY UPDATE
                      sku_count=VALUES(sku_count), total_qty=VALUES(total_qty),
                      total_lock_qty=VALUES(total_lock_qty), total_defective_qty=VALUES(total_defective_qty),
                      total_virtual_qty=VALUES(total_virtual_qty)
                """),
                {"d": date_str},
            )
            return {"ok": True, "resource": "inventory", "date": date_str, "rows_affected": result.rowcount}
    except Exception as e:
        return {"ok": False, "resource": "inventory", "date": date_str, "error": str(e)}
