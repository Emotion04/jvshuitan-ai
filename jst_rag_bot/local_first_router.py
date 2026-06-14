# -*- coding:utf-8 -*-
"""
本地优先路由层（架构核心：读请求优先本地镜像，写请求直接透传 API）

职责：
1. 判断 API 是"读"还是"写"
2. 读请求 → 尝试从本地 MySQL 镜像回答
3. 本地无数据 / 返回空 → 回源 JST API
4. 返回统一的 data_source 标识（"local_mirror" / "jst_api"）

使用方式：
    from local_first_router import try_local_first
    hit, result_dict, source = await try_local_first(api_path, params)
"""

from __future__ import annotations

import logging
from typing import Any

from db import session_scope

logger = logging.getLogger(__name__)

# ——— JST API path → (mirror_query_func, item_list_key, param_name_map) ———
# item_list_key: JST API response data 中列表字段名
# param_name_map: JST 参数名 → mirror query 参数名

_ROUTER_TABLE: dict[str, dict[str, Any]] = {
    # ========== 库存域 ==========
    "/open/inventory/query": {
        "func": "query_inventory",
        "item_key": "inventorys",
        "param_map": {
            "sku_id": "sku_id",
            "sku_ids": "sku_ids",
            "wms_co_id": "wms_co_id",
            "i_id": "i_id",
            "name": "name_keyword",
            "modified_begin": "date_from",
            "modified_end": "date_to",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/webapi/wmsapi/pack/pagequerypackanditems": {
        "func": "query_pack_inventory",
        "item_key": "datas",
        "param_map": {
            "sku_id": "sku_id",
            "wms_co_id": "wms_co_id",
            "bin": "bin_code",
            "pack_type": "pack_type",
            "page_index": "page",
            "page_size": "page_size",
        },
    },

    # ========== 订单域 ==========
    "/open/orders/single/query": {
        "func": "query_orders",
        "item_key": "orders",
        "param_map": {
            "o_id": "o_id",
            "so_id": "so_id",
            "shop_id": "shop_id",
            "status": "status",
            "wms_co_id": "wms_co_id",
            "modified_begin": "date_from",
            "modified_end": "date_to",
            "page_index": "page",
            "page_size": "page_size",
            "merge_so_id": "merge_so_id",
            "l_id": "l_id",
            "keyword": "keyword",
        },
    },
    "/open/webapi/orders/actionlog/query": {
        "func": "query_order_action_logs",
        "item_key": "items",
        "param_map": {
            "o_id": "o_id",
            "action_name": "action_name",
            "modified_begin": "date_from",
            "modified_end": "date_to",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/logistic/query": {
        "func": "query_logistics",
        "item_key": "items",
        "param_map": {
            "o_id": "o_id",
            "so_id": "so_id",
            "l_id": "l_id",
            "shop_id": "shop_id",
            "modified_begin": "date_from",
            "modified_end": "date_to",
            "page_index": "page",
            "page_size": "page_size",
        },
    },

    # ========== 售后域 ==========
    "/open/refund/single/query": {
        "func": "query_aftersales",
        "item_key": "items",
        "param_map": {
            "as_id": "as_id",
            "so_id": "so_id",
            "o_id": "o_id",
            "shop_id": "shop_id",
            "status": "status",
            "wms_co_id": "wms_co_id",
            "l_id": "l_id",
            "modified_begin": "date_from",
            "modified_end": "date_to",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/refund/received/query": {
        "func": "query_aftersale_received",
        "item_key": "items",
        "param_map": {
            "io_id": "io_id",
            "so_id": "so_id",
            "as_id": "as_id",
            "shop_id": "shop_id",
            "wms_co_id": "wms_co_id",
            "l_id": "l_id",
            "modified_begin": "date_from",
            "modified_end": "date_to",
            "page_index": "page",
            "page_size": "page_size",
        },
    },

    # ========== 出库域 ==========
    "/open/orders/out/simple/query": {
        "func": "query_outbounds",
        "item_key": "items",
        "param_map": {
            "io_id": "io_id",
            "so_id": "so_id",
            "o_id": "o_id",
            "shop_id": "shop_id",
            "status": "status",
            "wms_co_id": "wms_co_id",
            "l_id": "l_id",
            "modified_begin": "date_from",
            "modified_end": "date_to",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/purchaseout/query": {
        "func": "query_purchaseouts",
        "item_key": "items",
        "param_map": {
            "io_id": "io_id",
            "so_id": "so_id",
            "status": "status",
            "modified_begin": "date_from",
            "modified_end": "date_to",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/allocate/query": {
        "func": "query_allocates",
        "item_key": "items",
        "param_map": {
            "io_id": "io_id",
            "so_id": "so_id",
            "status": "status",
            "type": "type_",
            "wms_co_id": "wms_co_id",
            "modified_begin": "date_from",
            "modified_end": "date_to",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/otherinout/query": {
        "func": "query_otherinouts",
        "item_key": "items",
        "param_map": {
            "io_id": "io_id",
            "so_id": "so_id",
            "status": "status",
            "type": "type_",
            "wms_co_id": "wms_co_id",
            "modified_begin": "date_from",
            "modified_end": "date_to",
            "page_index": "page",
            "page_size": "page_size",
        },
    },

    # ========== 入库域 ==========
    "/open/webapi/wmsapi/purchasein/purchaseinquery": {
        "func": "query_purchaseins",
        "item_key": "items",
        "param_map": {
            "io_id": "io_id",
            "po_id": "po_id",
            "wms_co_id": "wms_co_id",
            "modified_begin": "date_from",
            "modified_end": "date_to",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/purchase/purchase/query": {
        "func": "query_purchases",
        "item_key": "items",
        "param_map": {
            "po_id": "po_id",
            "so_id": "so_id",
            "supplier_id": "supplier_id",
            "status": "status",
            "modified_begin": "date_from",
            "modified_end": "date_to",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/webapi/wmsapi/manufacture/querymanufacture": {
        "func": "query_manufactures",
        "item_key": "items",
        "param_map": {
            "po_id": "po_id",
            "status": "status",
            "wms_co_id": "wms_co_id",
            "modified_begin": "date_from",
            "modified_end": "date_to",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/webapi/wmsapi/purchasebooking/querypurchasebooking": {
        "func": "query_purchase_bookings",
        "item_key": "items",
        "param_map": {
            "po_id": "po_id",
            "external_id": "external_id",
            "status": "status",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/webapi/wmsapi/producedbatch/queryproducedbatch": {
        "func": "query_produced_batches",
        "item_key": "items",
        "param_map": {
            "sku_id": "sku_id",
            "batch_id": "batch_id",
            "source_io_id": "source_io_id",
            "page_index": "page",
            "page_size": "page_size",
        },
    },

    # ========== 基础数据域 ==========
    "/open/shops/query": {
        "func": "query_shops",
        "item_key": "shops",
        "param_map": {
            "shop_id": "shop_id",
            "co_id": "co_id",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/sku/query": {
        "func": "query_skus",
        "item_key": "skus",
        "param_map": {
            "sku_id": "sku_id",
            "i_id": "i_id",
            "sku_code": "sku_code",
            "name": "name_keyword",
            "brand": "brand",
            "enabled": "enabled",
            "modified_begin": "modified_since",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/item/query": {
        "func": "query_items",
        "item_key": "items",
        "param_map": {
            "i_id": "i_id",
            "name": "name_keyword",
            "brand": "brand",
            "c_id": "c_id",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/category/query": {
        "func": "query_categories",
        "item_key": "items",
        "param_map": {
            "c_id": "c_id",
            "parent_c_id": "parent_c_id",
            "enable": "enable",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/combinesku/query": {
        "func": "query_combine_skus",
        "item_key": "items",
        "param_map": {
            "sku_id": "sku_id",
            "name": "name_keyword",
            "enabled": "enabled",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/skumap/query": {
        "func": "query_skumaps",
        "item_key": "items",
        "param_map": {
            "sku_id": "sku_id",
            "shop_id": "shop_id",
            "shop_sku_id": "shop_sku_id",
            "channel": "channel",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/supplier/query": {
        "func": "query_suppliers",
        "item_key": "items",
        "param_map": {
            "supplier_id": "supplier_id",
            "supplier_code": "supplier_code",
            "name": "name_keyword",
            "enabled": "enabled",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/wms/partner/query": {
        "func": "query_wms_partners",
        "item_key": "items",
        "param_map": {
            "wms_co_id": "wms_co_id",
            "co_id": "co_id",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
    "/open/bom/query": {
        "func": "query_boms",
        "item_key": "items",
        "param_map": {
            "sku_id": "sku_id",
            "page_index": "page",
            "page_size": "page_size",
        },
    },
}

# ——— Write API paths: never route to local mirror ———
_WRITE_API_PATTERNS = [
    "cancel", "upload", "confirm", "delete", "modify", "update",
    "create", "add", "insert", "set", "merge", "split", "change",
    "register", "audit", "sync", "push", "import", "export",
    "merge_order", "split_order", "cancel_order",
]


def _is_write_api(api_path: str) -> bool:
    """判断 API 是否为写操作"""
    lower = api_path.lower()
    for pattern in _WRITE_API_PATTERNS:
        if pattern in lower:
            return True
    return False


def _translate_params(api_path: str, params: dict[str, Any]) -> dict[str, Any]:
    """将 JST API 参数转换为 mirror query 参数"""
    route = _ROUTER_TABLE.get(api_path)
    if route is None:
        return {}
    param_map = route["param_map"]
    translated: dict[str, Any] = {}
    for jst_key, value in (params or {}).items():
        if value is None or value == "" or value == []:
            continue
        mirror_key = param_map.get(jst_key)
        if mirror_key is None:
            continue
        translated[mirror_key] = value
    # 如果 JST 参数中没有 page_size，给一个默认值，避免返回过多行
    if "page_size" not in translated and "page_size" not in params:
        translated["page_size"] = params.get("page_size", 50)
    # int 转换 page/page_size
    for pk in ("page", "page_size"):
        if pk in translated and not isinstance(translated[pk], int):
            try:
                translated[pk] = int(translated[pk])
            except (ValueError, TypeError):
                pass
    return translated


async def try_local_first(api_path: str, params: dict[str, Any]) -> tuple[bool, dict[str, Any] | None, str]:
    """
    尝试从本地镜像回答查询。

    返回 (hit, result_dict, source):
    - hit: True 表示本地有数据且返回了结果
    - result_dict: 格式与 JST API 响应一致，可直接用于下游。命中时附带 _mirror_meta 字段。
    - source: "local_mirror" | "local_miss" | "write_api"

    result_dict["_mirror_meta"] 结构:
        {
            "data_source": "local_mirror",
            "mirror_table": "t_jst_order",
            "mirror_row_count": 12345,
            "mirror_newest_modified": "2026-05-31 18:00:00",
            "mirror_freshness": "healthy" | "stale" | "empty",
        }

    调用方逻辑：
    - hit==True → 直接用 result_dict，标记 data_source="local_mirror"
    - hit==False → 调用方自行调用 jst_api_call，标记 data_source="jst_api"
    """
    # 1) 写操作直接跳过
    if _is_write_api(api_path):
        return False, None, "write_api"

    # 2) 检查路由表
    route = _ROUTER_TABLE.get(api_path)
    if route is None:
        return False, None, "no_route"

    # 3) 翻译参数
    mirror_params = _translate_params(api_path, params)
    func_name = route["func"]
    item_key = route["item_key"]

    try:
        from mirror_query_service import (
            query_inventory,
            query_pack_inventory,
            query_orders,
            query_order_action_logs,
            query_logistics,
            query_aftersales,
            query_aftersale_received,
            query_outbounds,
            query_purchaseouts,
            query_allocates,
            query_otherinouts,
            query_purchaseins,
            query_purchases,
            query_manufactures,
            query_purchase_bookings,
            query_produced_batches,
            query_shops,
            query_skus,
            query_items,
            query_categories,
            query_combine_skus,
            query_skumaps,
            query_suppliers,
            query_wms_partners,
            query_boms,
        )

        func_map = {
            "query_inventory": query_inventory,
            "query_pack_inventory": query_pack_inventory,
            "query_orders": query_orders,
            "query_order_action_logs": query_order_action_logs,
            "query_logistics": query_logistics,
            "query_aftersales": query_aftersales,
            "query_aftersale_received": query_aftersale_received,
            "query_outbounds": query_outbounds,
            "query_purchaseouts": query_purchaseouts,
            "query_allocates": query_allocates,
            "query_otherinouts": query_otherinouts,
            "query_purchaseins": query_purchaseins,
            "query_purchases": query_purchases,
            "query_manufactures": query_manufactures,
            "query_purchase_bookings": query_purchase_bookings,
            "query_produced_batches": query_produced_batches,
            "query_shops": query_shops,
            "query_skus": query_skus,
            "query_items": query_items,
            "query_categories": query_categories,
            "query_combine_skus": query_combine_skus,
            "query_skumaps": query_skumaps,
            "query_suppliers": query_suppliers,
            "query_wms_partners": query_wms_partners,
            "query_boms": query_boms,
        }

        query_fn = func_map.get(func_name)
        if query_fn is None:
            return False, None, "no_func"

        with session_scope() as session:
            rows, total = query_fn(session, **mirror_params)

        if rows is None:
            rows = []

        # 计算分页信息
        page = int(mirror_params.get("page", 1))
        page_size = int(mirror_params.get("page_size", 50))
        has_next = (page * page_size) < total

        # 组装为 JST API 响应格式
        result = {
            "code": 0,
            "msg": "ok (local mirror)",
            "data": {
                item_key: rows,
                "has_next": has_next,
                "page_index": page,
                "page_size": page_size,
                "data_total": total,
            },
            "request_id": "local_mirror",
        }

        # ── 注入镜像元信息 ──
        _inject_mirror_meta(result, api_path)

        if rows:
            logger.info(
                "Local mirror hit: %s → %d rows (total=%d)",
                api_path, len(rows), total,
            )
            return True, result, "local_mirror"
        else:
            logger.info("Local mirror miss: %s → 0 rows", api_path)
            return False, None, "local_miss"

    except Exception as e:
        logger.warning("Local mirror error for %s: %s, falling back to JST API", api_path, e)
        return False, None, "local_error"


def get_routable_apis() -> list[str]:
    """返回所有可本地路由的 API 路径列表"""
    return sorted(_ROUTER_TABLE.keys())


def is_routable(api_path: str) -> bool:
    """判断 API 路径是否在本地路由表中"""
    return api_path in _ROUTER_TABLE and not _is_write_api(api_path)


# ── 镜像元信息注入 ──

# API path → fresh 资源名映射（可选，用于注入新鲜度信息）
_API_TO_MIRROR_RESOURCE: dict[str, str] = {
    "/open/inventory/query": "inventory",
    "/open/orders/single/query": "order",
    "/open/refund/single/query": "aftersale",
    "/open/orders/out/simple/query": "outbound",
    "/open/purchase/purchase/query": "purchase",
    "/open/webapi/wmsapi/purchasein/purchaseinquery": "purchasein",
    "/open/sku/query": "sku",
    "/open/item/query": "item",
    "/open/shops/query": "shop",
    "/open/supplier/query": "supplier",
    "/open/allocate/query": "allocate",
    "/open/otherinout/query": "otherinout",
}


def _inject_mirror_meta(result: dict, api_path: str) -> None:
    """向 result 注入本地镜像元信息（轻量，单次 SQL 查询）"""
    resource = _API_TO_MIRROR_RESOURCE.get(api_path)
    if not resource:
        return

    try:
        from mirror_query_service import get_mirror_freshness
        freshness = get_mirror_freshness(resource)
        result["_mirror_meta"] = {
            "data_source": "local_mirror",
            "mirror_table": freshness.get("table_name", ""),
            "mirror_row_count": freshness.get("row_count", 0),
            "mirror_newest_modified": freshness.get("newest_modified"),
            "mirror_freshness": freshness.get("freshness_status", "unknown"),
        }
    except Exception:
        # 注入失败不影响主流程
        pass
