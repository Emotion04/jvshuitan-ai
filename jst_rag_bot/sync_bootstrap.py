# -*- coding:utf-8 -*-
"""
全量同步引导与校准模块（架构核心：全量初始化 + 时间分片 + 漂移检测）

实现架构文档定义的同步策略：
- 全量初始化（bootstrap full sync）：
  - 优先用"自增游标接口"（如 pack_item_id_begin）
  - 没有自增游标的资源，用"时间分片"跑完（按天/6小时分片），跑完后切换到增量
- 夜间校准（reconciliation）：
  - 对比本地行数与远程 totals，检测数据漂移
  - 对漂移超阈值的资源触发重全量同步

使用方式：
    from sync_bootstrap import bootstrap_resource, reconcile_resource
    result = await bootstrap_resource("sku")
    drift_report = await reconcile_resource("order")
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

from config import SYNC_HOT_WINDOW_DAYS
from db import session_scope
from jst_api import jst_api_call
from jst_sync_utils import parse_datetime, to_int

logger = logging.getLogger(__name__)

# 时间分片默认起始时间：优先使用热窗口配置，避免全量拉取历史明细
DEFAULT_BOOTSTRAP_START_DATE = (datetime.now() - timedelta(days=SYNC_HOT_WINDOW_DAYS)).strftime("%Y-%m-%d")

# 时间分片大小（天），API 限制 modified_begin/end ≤ 7 天
SLICE_DAYS = 6  # 留 1 天安全余量

# 漂移检测阈值：本地行数 vs 远端 totals 差异超过此比例视为漂移
DRIFT_RATIO_THRESHOLD = 0.05  # 5%

# 分页间短暂休眠（秒），避免触发限流
INTER_PAGE_SLEEP = 0.2

# 切片间短暂休眠（秒）
INTER_SLICE_SLEEP = 1.0


# ==================== 全量引导同步 ====================

async def bootstrap_inventory(wms_co_id: int = 0, page_size: int = 100, max_pages: int = 5000, window_days: int = 7, start_datetime: str | None = None) -> dict[str, Any]:
    """
    库存全量同步：委托 sync_inventory 用时间分片从头拉取
    API 要求 modified_begin/end 不能与 sku_ids 同时为空
    """
    from jst_sync_service import sync_inventory
    return await sync_inventory(
        wms_co_id=wms_co_id,
        page_size=page_size,
        max_pages=max_pages,
        window_days=window_days,
        start_datetime=start_datetime or DEFAULT_BOOTSTRAP_START_DATE,
    )


async def bootstrap_by_time_slices(
    resource: str,
    api_path: str,
    sync_func,
    start_date: str | None = None,
    end_date: str | None = None,
    modified_param_name: str = "modified",
    item_list_key: str = "items",
    dimension: dict[str, Any] | None = None,
    page_size: int = 50,
    max_pages_per_slice: int = 5000,
    extra_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    按时间分片全量同步的通用模板。

    参数：
    - resource: 资源名
    - api_path: JST API 路径
    - sync_func: 本地写入函数 session, rows -> int
    - start_date: YYYY-MM-DD，默认 2020-01-01
    - end_date: YYYY-MM-DD，默认今天
    - modified_param_name: API 入参的修改时间字段名（通常为 "modified"）
    - item_list_key: API 返回 data 中的列表字段名
    - dimension: 维度字典（如 shop_id, wms_co_id）
    - page_size: 每页行数
    - max_pages_per_slice: 每个时间片的最大翻页数
    - extra_params: 额外固定入参
    """
    import json

    start = datetime.strptime(start_date or DEFAULT_BOOTSTRAP_START_DATE, "%Y-%m-%d")
    end = datetime.strptime(end_date or datetime.now().strftime("%Y-%m-%d"), "%Y-%m-%d")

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
        slice_start_str = current.strftime("%Y-%m-%d")
        slice_end_str = slice_end.strftime("%Y-%m-%d")

        page_index = 1
        slice_upsert = 0
        while page_index <= max_pages_per_slice:
            params: dict[str, Any] = {
                "page_index": page_index,
                "page_size": int(page_size),
                f"{modified_param_name}_begin": slice_start_str,
                f"{modified_param_name}_end": slice_end_str,
            }
            if dimension:
                for k, v in dimension.items():
                    if v is not None:
                        params[k] = v
            if extra_params:
                params.update(extra_params)

            try:
                payload = await jst_api_call(api_path, params)
                total_api_calls += 1

                if payload.get("code") != 0:
                    ok = False
                    last_error = f"slice {slice_start_str}~{slice_end_str} page {page_index}: code={payload.get('code')} msg={payload.get('msg')}"
                    break

                data = payload.get("data") or {}
                items = data.get(item_list_key) or []
                if not items:
                    break

                rows = []
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    row = dict(item)
                    row["raw_json"] = json.dumps(item, ensure_ascii=False)
                    rows.append(row)

                with session_scope() as session:
                    written = sync_func(session, rows)
                    slice_upsert += written

                has_next = bool(data.get("has_next"))
                if not has_next:
                    break
                page_index += 1
                await asyncio.sleep(INTER_PAGE_SLEEP)

            except Exception as e:
                ok = False
                last_error = f"slice {slice_start_str}~{slice_end_str}: {e}"
                break

        total_upsert += slice_upsert
        logger.info(
            "Bootstrap slice [%s] %s ~ %s: %d pages, %d rows",
            resource, slice_start_str, slice_end_str, page_index, slice_upsert,
        )
        current = slice_end
        await asyncio.sleep(INTER_SLICE_SLEEP)

    return {
        "ok": ok,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": total_api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "date_range": f"{start.strftime('%Y-%m-%d')} ~ {end.strftime('%Y-%m-%d')}",
    }


async def bootstrap_pack_inventory(page_size: int = 100, max_pages: int = 100000) -> dict[str, Any]:
    """
    箱及仓位库存全量同步：使用 pack_item_id_begin 自增游标全量拉取。
    文档注明此接口不支持时间条件，只能通过自增 ID 遍历。
    """
    import json
    from jst_mirror_repo import upsert_pack_inventory

    resource = "pack_inventory"
    page_index = 1
    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    last_pack_item_id = 0

    try:
        while page_index <= max_pages:
            params: dict[str, Any] = {
                "page_index": int(page_index),
                "page_size": int(page_size),
            }
            if last_pack_item_id > 0:
                params["pack_item_id_begin"] = last_pack_item_id

            payload = await jst_api_call("/open/webapi/wmsapi/pack/pagequerypackanditems", params)
            api_calls += 1

            if payload.get("code") != 0:
                ok = False
                last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                break

            data = payload.get("data") or {}
            items = data.get("datas") or []
            if not items:
                break

            rows = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                rows.append({
                    "pack_item_id": item.get("pack_item_id"),
                    "pack_id": str(item.get("pack_id") or ""),
                    "wh_id": to_int(item.get("wh_id")),
                    "pack_type": str(item.get("pack_type") or ""),
                    "bin": str(item.get("bin") or ""),
                    "bin_group": str(item.get("bin_group") or ""),
                    "sku_id": str(item.get("sku_id") or ""),
                    "qty": item.get("qty"),
                    "batch_id": str(item.get("batch_id") or ""),
                    "supplier_id": to_int(item.get("supplier_id")),
                    "produced_date": parse_datetime(item.get("produced_date")),
                    "expiration_date": parse_datetime(item.get("expiration_date")),
                    "wms_co_id": to_int(item.get("wms_co_id")),
                    "msg": str(item.get("msg") or ""),
                    "request_id": str(item.get("request_id") or ""),
                    "raw_json": json.dumps(item, ensure_ascii=False),
                })
                # 更新最大 pack_item_id
                pid = to_int(item.get("pack_item_id"))
                if pid and pid > last_pack_item_id:
                    last_pack_item_id = pid

            with session_scope() as session:
                total_upsert += upsert_pack_inventory(session, rows)

            has_next = bool(data.get("has_next"))
            if not has_next:
                break
            page_index += 1
            await asyncio.sleep(INTER_PAGE_SLEEP)

    except Exception as e:
        ok = False
        last_error = str(e)

    return {
        "ok": ok,
        "resource": resource,
        "page_count": page_index,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "last_pack_item_id": last_pack_item_id,
    }


# ==================== 漂移检测与校准 ====================

async def _get_remote_total_count(api_path: str, params: dict[str, Any], item_list_key: str = "items") -> tuple[int | None, str | None]:
    """
    调用 JST API 获取远端 total 数。
    只请求 page_index=1, page_size=1，从 data_total 或 has_next 推算。
    返回 (total_count, error)
    """
    try:
        payload = await jst_api_call(api_path, {**params, "page_index": 1, "page_size": 1})
        if payload.get("code") != 0:
            return None, f"code={payload.get('code')} msg={payload.get('msg')}"
        data = payload.get("data") or {}
        items = data.get(item_list_key) or []
        data_total = data.get("data_total")
        if data_total is not None:
            return int(data_total), None
        # 备选：通过 has_next 估算
        has_next = bool(data.get("has_next"))
        if not has_next:
            return len(items), None
        return None, "data_total not available, has_next=True"
    except Exception as e:
        return None, str(e)


def _count_local_rows(table_name: str) -> int:
    """统计本地镜像表行数"""
    from sqlalchemy import func, text as sa_text
    with session_scope() as session:
        try:
            result = session.execute(sa_text(f"SELECT COUNT(*) FROM {table_name}"))
            return result.scalar() or 0
        except Exception:
            return -1


DRIFT_CHECKS: dict[str, dict] = {
    "inventory": {
        "api_path": "/open/inventory/query",
        "table": "t_jst_inventory",
        "params": {"wms_co_id": 0, "page_size": 1},
        "item_key": "inventorys",
    },
    "order": {
        "api_path": "/open/orders/single/query",
        "table": "t_jst_order",
        "params": {"page_size": 1, "start_ts": 0},
        "item_key": "orders",
    },
    "aftersale": {
        "api_path": "/open/refund/single/query",
        "table": "t_jst_aftersale",
        "params": {"page_size": 1, "start_ts": 0},
        "item_key": "items",
    },
    "outbound": {
        "api_path": "/open/orders/out/simple/query",
        "table": "t_jst_outbound",
        "params": {"page_size": 1, "start_ts": 0},
        "item_key": "items",
    },
    "purchasein": {
        "api_path": "/open/webapi/wmsapi/purchasein/purchaseinquery",
        "table": "t_jst_purchasein",
        "params": {"page_size": 1, "start_ts": 0},
        "item_key": "items",
    },
    "purchase": {
        "api_path": "/open/purchase/purchase/query",
        "table": "t_jst_purchase",
        "params": {"page_size": 1, "start_ts": 0},
        "item_key": "items",
    },
    "shop": {
        "api_path": "/open/shops/query",
        "table": "t_jst_shop",
        "params": {"page_size": 1},
        "item_key": "shops",
    },
    "sku": {
        "api_path": "/open/sku/query",
        "table": "t_jst_sku",
        "params": {"page_size": 1, "start_ts": 0},
        "item_key": "skus",
    },
}


async def detect_drift(resource: str) -> dict[str, Any]:
    """
    检测单个资源的本地/远端数据漂移。
    返回漂移报告。
    """
    check_cfg = DRIFT_CHECKS.get(resource)
    if check_cfg is None:
        return {
            "resource": resource,
            "drift_detected": None,
            "error": f"Resource '{resource}' not configured for drift detection",
        }

    local_count = _count_local_rows(check_cfg["table"])
    remote_total, remote_error = await _get_remote_total_count(
        check_cfg["api_path"],
        check_cfg["params"],
        check_cfg["item_key"],
    )

    result: dict[str, Any] = {
        "resource": resource,
        "table": check_cfg["table"],
        "local_count": local_count,
        "remote_total": remote_total,
        "remote_error": remote_error,
        "drift_detected": None,
        "drift_ratio": None,
        "needs_full_sync": False,
    }

    if remote_error:
        result["error"] = remote_error
        return result

    if remote_total is not None and local_count >= 0:
        if remote_total == 0 and local_count == 0:
            result["drift_detected"] = False
            result["drift_ratio"] = 0.0
        elif remote_total == 0:
            result["drift_detected"] = True
            result["drift_ratio"] = 1.0
            result["needs_full_sync"] = True
        else:
            ratio = abs(local_count - remote_total) / remote_total
            result["drift_ratio"] = round(ratio, 4)
            result["drift_detected"] = ratio > DRIFT_RATIO_THRESHOLD
            result["needs_full_sync"] = ratio > DRIFT_RATIO_THRESHOLD

    return result


async def detect_all_drift() -> list[dict[str, Any]]:
    """检测所有已配置资源的漂移情况"""
    results = []
    for resource in DRIFT_CHECKS:
        result = await detect_drift(resource)
        results.append(result)
        await asyncio.sleep(1)  # 避免请求过快
    return results


# ==================== 统一入口 ====================

BOOTSTRAP_RESOURCES = {
    "inventory": bootstrap_inventory,
    "pack_inventory": bootstrap_pack_inventory,
}


async def bootstrap_resource(resource: str, **params) -> dict[str, Any]:
    """
    全量引导同步入口。

    resource: 资源名
    对已配置专用 bootstrap 函数的资源直接调用，否则回退到时间分片通用模板。

    可用资源：
    - inventory: ts=0 从头拉取
    - pack_inventory: pack_item_id_begin 自增游标全量拉取
    - 其他未配专用函数的资源：使用时间分片方式（需调用 run_sync 或直接传参）
    """
    resource = resource.strip().lower()

    if resource in BOOTSTRAP_RESOURCES:
        return await BOOTSTRAP_RESOURCES[resource](**params)

    # 对其他资源，使用 run_sync 时间分片全量同步（从默认起始日期开始）
    start_dt = params.pop("start_datetime", None) or DEFAULT_BOOTSTRAP_START_DATE
    window_days = params.pop("window_days", 7)
    try:
        from jst_sync_service import run_sync
        return await run_sync(resource, {
            "mode": "full",
            "start_datetime": start_dt,
            "window_days": window_days,
            **params,
        })
    except Exception as e:
        return {"ok": False, "resource": resource, "error": str(e)}


async def reconcile_resource(resource: str) -> dict[str, Any]:
    """
    校准入口：检测漂移，必要时触发全量重同步。
    """
    drift = await detect_drift(resource)

    if drift.get("needs_full_sync") and not drift.get("error"):
        logger.warning("Drift detected for %s (ratio=%s), triggering full sync", resource, drift.get("drift_ratio"))
        bootstrap_result = await bootstrap_resource(resource)
        drift["bootstrap_result"] = bootstrap_result
    elif drift.get("drift_detected") is False:
        logger.info("No drift for %s (local=%s, remote=%s)", resource, drift.get("local_count"), drift.get("remote_total"))

    return drift
