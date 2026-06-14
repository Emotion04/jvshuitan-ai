# -*- coding:utf-8 -*-
"""
本地镜像查询层（架构核心：本地优先，回源为辅）

实现架构文档定义的"读链路"：
- 明细类问题：SQL 精确检索（按 sku_id/o_id/so_id/as_id/io_id 等）→ 返回少量行
- 列表类问题：分页查询 + 过滤排序
- 所有查询优先本地镜像（毫秒级），必要时回源校验

使用方式：
    from mirror_query_service import query_inventory, query_orders, ...
    with session_scope() as session:
        result = query_orders(session, shop_id=123, status="WaitSend", limit=20)
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import and_, desc, func, or_, text
from sqlalchemy.orm import Query

from db import session_scope
from jst_models.aftersale import (
    JstAfterSale,
    JstAfterSaleItem,
    JstAfterSaleReceived,
    JstAfterSaleReceivedItem,
    JstAsExpressRegister,
)
from jst_models.inbound import (
    JstManufacture,
    JstManufactureItem,
    JstProducedBatch,
    JstPurchase,
    JstPurchaseBooking,
    JstPurchaseBookingItem,
    JstPurchaseIn,
    JstPurchaseInItem,
    JstPurchaseItem,
)
from jst_models.inventory import JstInventory, JstInventoryCount, JstInventoryCountItem, JstPackInventory
from jst_models.masterdata import (
    JstBomHeader,
    JstBomItem,
    JstCategory,
    JstCombineSku,
    JstCombineSkuItem,
    JstCompanyUser,
    JstDrpPartner,
    JstItem,
    JstItemInvoiceBase,
    JstItemSku,
    JstItemUp,
    JstLogisticsCompany,
    JstShop,
    JstSku,
    JstSkuHistoryCostPrice,
    JstSkuMap,
    JstSupplier,
    JstSupplierSku,
    JstWmsPartner,
)
from jst_models.order import (
    JstAllocateFee,
    JstCbChannel,
    JstCbItemDeclare,
    JstCbOrder,
    JstCbOrderItem,
    JstCbPackageInfo,
    JstCbRefund,
    JstCbRefundItem,
    JstLogistic,
    JstLogisticItem,
    JstOrder,
    JstOrderActionLog,
    JstOrderItem,
    JstOrderPay,
)
from jst_models.outbound import (
    JstAllocate,
    JstAllocateItem,
    JstOtherInOut,
    JstOtherInOutItem,
    JstOutbound,
    JstOutboundItem,
    JstPurchaseOut,
    JstPurchaseOutItem,
)
from jst_models.sync import JstSyncCheckpoint, JstSyncJob, JstOperationLog


def _rows_to_dicts(rows: list[Any]) -> list[dict[str, Any]]:
    """将 ORM 对象列表转为字典列表"""
    result = []
    for row in rows:
        d = {}
        for col in row.__table__.columns:
            v = getattr(row, col.name)
            if isinstance(v, datetime):
                v = v.strftime("%Y-%m-%d %H:%M:%S")
            elif v is None:
                v = None
            d[col.name] = v
        result.append(d)
    return result


def _paginate(query: Query, page: int = 1, page_size: int = 50) -> tuple[list[Any], int]:
    """分页并返回 (rows, total_count)"""
    total = query.count()
    rows = query.offset((page - 1) * page_size).limit(page_size).all()
    return rows, total


# ==================== 库存域查询 ====================

def query_inventory(
    session,
    *,
    sku_id: str | None = None,
    wms_co_id: int | None = None,
    i_id: str | None = None,
    name_keyword: str | None = None,
    low_stock_threshold: int | None = None,
    sku_ids: list[str] | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """
    查询库存镜像。
    - low_stock_threshold: 筛选可用库存(qty - order_lock)低于此值的SKU
    """
    q = session.query(JstInventory)
    if sku_id:
        q = q.filter(JstInventory.sku_id == sku_id)
    if sku_ids:
        q = q.filter(JstInventory.sku_id.in_(sku_ids))
    if wms_co_id is not None:
        q = q.filter(JstInventory.wms_co_id == wms_co_id)
    if i_id:
        q = q.filter(JstInventory.i_id == i_id)
    if name_keyword:
        q = q.filter(JstInventory.name.contains(name_keyword))
    if low_stock_threshold is not None:
        q = q.filter((JstInventory.qty - JstInventory.order_lock) < low_stock_threshold)
    q = q.order_by(JstInventory.sku_id)
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_pack_inventory(
    session,
    *,
    sku_id: str | None = None,
    wms_co_id: int | None = None,
    bin_code: str | None = None,
    pack_type: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询箱及仓位库存"""
    q = session.query(JstPackInventory)
    if sku_id:
        q = q.filter(JstPackInventory.sku_id == sku_id)
    if wms_co_id is not None:
        q = q.filter(JstPackInventory.wms_co_id == wms_co_id)
    if bin_code:
        q = q.filter(JstPackInventory.bin == bin_code)
    if pack_type:
        q = q.filter(JstPackInventory.pack_type == pack_type)
    q = q.order_by(JstPackInventory.pack_item_id)
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_inventory_counts(
    session,
    *,
    io_id: int | None = None,
    status: str | None = None,
    wms_co_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询盘点单"""
    q = session.query(JstInventoryCount)
    if io_id:
        q = q.filter(JstInventoryCount.io_id == io_id)
    if status:
        q = q.filter(JstInventoryCount.status == status)
    if wms_co_id is not None:
        q = q.filter(JstInventoryCount.wms_co_id == wms_co_id)
    if date_from:
        q = q.filter(JstInventoryCount.modified >= date_from)
    if date_to:
        q = q.filter(JstInventoryCount.modified <= date_to)
    q = q.order_by(desc(JstInventoryCount.modified))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


# ==================== 订单域查询 ====================

def query_orders(
    session,
    *,
    o_id: int | None = None,
    so_id: str | None = None,
    shop_id: int | None = None,
    status: str | None = None,
    wms_co_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    keyword: str | None = None,
    merge_so_id: str | None = None,
    l_id: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询订单。支持按单号、店铺、状态、时间范围、运单号等过滤"""
    q = session.query(JstOrder)
    if o_id:
        q = q.filter(JstOrder.o_id == o_id)
    if so_id:
        q = q.filter(JstOrder.so_id == so_id)
    if shop_id is not None:
        q = q.filter(JstOrder.shop_id == shop_id)
    if status:
        q = q.filter(JstOrder.status == status)
    if wms_co_id is not None:
        q = q.filter(JstOrder.wms_co_id == wms_co_id)
    if date_from:
        q = q.filter(JstOrder.order_date >= date_from)
    if date_to:
        q = q.filter(JstOrder.order_date <= date_to)
    if merge_so_id:
        q = q.filter(JstOrder.merge_so_id == merge_so_id)
    if l_id:
        q = q.filter(JstOrder.l_id == l_id)
    if keyword:
        q = q.filter(
            or_(
                JstOrder.receiver_name.contains(keyword),
                JstOrder.receiver_mobile.contains(keyword),
                JstOrder.so_id.contains(keyword),
            )
        )
    q = q.order_by(desc(JstOrder.order_date))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_order_items(
    session,
    *,
    o_id: int | None = None,
    sku_id: str | None = None,
    outer_oi_id: str | None = None,
    raw_so_id: str | None = None,
    page: int = 1,
    page_size: int = 100,
) -> tuple[list[dict[str, Any]], int]:
    """查询订单明细"""
    q = session.query(JstOrderItem)
    if o_id:
        q = q.filter(JstOrderItem.o_id == o_id)
    if sku_id:
        q = q.filter(JstOrderItem.sku_id == sku_id)
    if outer_oi_id:
        q = q.filter(JstOrderItem.outer_oi_id == outer_oi_id)
    if raw_so_id:
        q = q.filter(JstOrderItem.raw_so_id == raw_so_id)
    q = q.order_by(JstOrderItem.o_id)
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_order_action_logs(
    session,
    *,
    o_id: int | None = None,
    action_name: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询订单操作日志"""
    q = session.query(JstOrderActionLog)
    if o_id:
        q = q.filter(JstOrderActionLog.o_id == o_id)
    if action_name:
        q = q.filter(JstOrderActionLog.name == action_name)
    if date_from:
        q = q.filter(JstOrderActionLog.created >= date_from)
    if date_to:
        q = q.filter(JstOrderActionLog.created <= date_to)
    q = q.order_by(desc(JstOrderActionLog.created))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


# ==================== 售后域查询 ====================

def query_aftersales(
    session,
    *,
    as_id: int | None = None,
    so_id: str | None = None,
    shop_id: int | None = None,
    status: str | None = None,
    wms_co_id: int | None = None,
    o_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    l_id: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询售后单"""
    q = session.query(JstAfterSale)
    if as_id:
        q = q.filter(JstAfterSale.as_id == as_id)
    if so_id:
        q = q.filter(JstAfterSale.so_id == so_id)
    if o_id:
        q = q.filter(JstAfterSale.o_id == o_id)
    if shop_id is not None:
        q = q.filter(JstAfterSale.shop_id == shop_id)
    if status:
        q = q.filter(JstAfterSale.status == status)
    if wms_co_id is not None:
        q = q.filter(JstAfterSale.wms_co_id == wms_co_id)
    if date_from:
        q = q.filter(JstAfterSale.as_date >= date_from)
    if date_to:
        q = q.filter(JstAfterSale.as_date <= date_to)
    if l_id:
        q = q.filter(JstAfterSale.l_id == l_id)
    q = q.order_by(desc(JstAfterSale.modified))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_aftersale_received(
    session,
    *,
    io_id: int | None = None,
    so_id: str | None = None,
    shop_id: int | None = None,
    wms_co_id: int | None = None,
    as_id: int | None = None,
    l_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询售后收货"""
    q = session.query(JstAfterSaleReceived)
    if io_id:
        q = q.filter(JstAfterSaleReceived.io_id == io_id)
    if so_id:
        q = q.filter(JstAfterSaleReceived.so_id == so_id)
    if as_id:
        q = q.filter(JstAfterSaleReceived.as_id == as_id)
    if shop_id is not None:
        q = q.filter(JstAfterSaleReceived.shop_id == shop_id)
    if wms_co_id is not None:
        q = q.filter(JstAfterSaleReceived.wms_co_id == wms_co_id)
    if l_id:
        q = q.filter(JstAfterSaleReceived.l_id == l_id)
    if date_from:
        q = q.filter(JstAfterSaleReceived.modified >= date_from)
    if date_to:
        q = q.filter(JstAfterSaleReceived.modified <= date_to)
    q = q.order_by(desc(JstAfterSaleReceived.modified))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_aftersale_items(
    session,
    *,
    as_id: int | None = None,
    sku_id: str | None = None,
    outer_oi_id: str | None = None,
    page: int = 1,
    page_size: int = 100,
) -> tuple[list[dict[str, Any]], int]:
    """查询售后明细"""
    q = session.query(JstAfterSaleItem)
    if as_id:
        q = q.filter(JstAfterSaleItem.as_id == as_id)
    if sku_id:
        q = q.filter(JstAfterSaleItem.sku_id == sku_id)
    if outer_oi_id:
        q = q.filter(JstAfterSaleItem.outer_oi_id == outer_oi_id)
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


# ==================== 出库域查询 ====================

def query_outbounds(
    session,
    *,
    io_id: int | None = None,
    so_id: str | None = None,
    o_id: int | None = None,
    shop_id: int | None = None,
    status: str | None = None,
    wms_co_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    l_id: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询销售出库单"""
    q = session.query(JstOutbound)
    if io_id:
        q = q.filter(JstOutbound.io_id == io_id)
    if so_id:
        q = q.filter(JstOutbound.so_id == so_id)
    if o_id:
        q = q.filter(JstOutbound.o_id == o_id)
    if shop_id is not None:
        q = q.filter(JstOutbound.shop_id == shop_id)
    if status:
        q = q.filter(JstOutbound.status == status)
    if wms_co_id is not None:
        q = q.filter(JstOutbound.wms_co_id == wms_co_id)
    if date_from:
        q = q.filter(JstOutbound.io_date >= date_from)
    if date_to:
        q = q.filter(JstOutbound.io_date <= date_to)
    if l_id:
        q = q.filter(JstOutbound.l_id == l_id)
    q = q.order_by(desc(JstOutbound.modified))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_purchaseouts(
    session,
    *,
    io_id: int | None = None,
    so_id: str | None = None,
    status: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询采购退货单"""
    q = session.query(JstPurchaseOut)
    if io_id:
        q = q.filter(JstPurchaseOut.io_id == io_id)
    if so_id:
        q = q.filter(JstPurchaseOut.so_id == so_id)
    if status:
        q = q.filter(JstPurchaseOut.status == status)
    if date_from:
        q = q.filter(JstPurchaseOut.modified >= date_from)
    if date_to:
        q = q.filter(JstPurchaseOut.modified <= date_to)
    q = q.order_by(desc(JstPurchaseOut.modified))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_allocates(
    session,
    *,
    io_id: int | None = None,
    so_id: str | None = None,
    status: str | None = None,
    type_: str | None = None,
    wms_co_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询调拨单"""
    q = session.query(JstAllocate)
    if io_id:
        q = q.filter(JstAllocate.io_id == io_id)
    if so_id:
        q = q.filter(JstAllocate.so_id == so_id)
    if status:
        q = q.filter(JstAllocate.status == status)
    if type_:
        q = q.filter(JstAllocate.type == type_)
    if wms_co_id is not None:
        q = q.filter(JstAllocate.wms_co_id == wms_co_id)
    if date_from:
        q = q.filter(JstAllocate.modified >= date_from)
    if date_to:
        q = q.filter(JstAllocate.modified <= date_to)
    q = q.order_by(desc(JstAllocate.modified))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_otherinouts(
    session,
    *,
    io_id: int | None = None,
    so_id: str | None = None,
    status: str | None = None,
    type_: str | None = None,
    wms_co_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询其它出入库单"""
    q = session.query(JstOtherInOut)
    if io_id:
        q = q.filter(JstOtherInOut.io_id == io_id)
    if so_id:
        q = q.filter(JstOtherInOut.so_id == so_id)
    if status:
        q = q.filter(JstOtherInOut.status == status)
    if type_:
        q = q.filter(JstOtherInOut.type == type_)
    if wms_co_id is not None:
        q = q.filter(JstOtherInOut.wms_co_id == wms_co_id)
    if date_from:
        q = q.filter(JstOtherInOut.modified >= date_from)
    if date_to:
        q = q.filter(JstOtherInOut.modified <= date_to)
    q = q.order_by(desc(JstOtherInOut.modified))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


# ==================== 入库域查询 ====================

def query_purchaseins(
    session,
    *,
    io_id: int | None = None,
    po_id: int | None = None,
    wms_co_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询采购入库单"""
    q = session.query(JstPurchaseIn)
    if io_id:
        q = q.filter(JstPurchaseIn.io_id == io_id)
    if po_id:
        q = q.filter(JstPurchaseIn.po_id == po_id)
    if wms_co_id is not None:
        q = q.filter(JstPurchaseIn.wms_co_id == wms_co_id)
    if date_from:
        q = q.filter(JstPurchaseIn.modified >= date_from)
    if date_to:
        q = q.filter(JstPurchaseIn.modified <= date_to)
    q = q.order_by(desc(JstPurchaseIn.modified))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_purchases(
    session,
    *,
    po_id: int | None = None,
    so_id: str | None = None,
    supplier_id: int | None = None,
    status: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询采购单"""
    q = session.query(JstPurchase)
    if po_id:
        q = q.filter(JstPurchase.po_id == po_id)
    if so_id:
        q = q.filter(JstPurchase.so_id == so_id)
    if supplier_id is not None:
        q = q.filter(JstPurchase.supplier_id == supplier_id)
    if status:
        q = q.filter(JstPurchase.status == status)
    if date_from:
        q = q.filter(JstPurchase.modified >= date_from)
    if date_to:
        q = q.filter(JstPurchase.modified <= date_to)
    q = q.order_by(desc(JstPurchase.modified))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_manufactures(
    session,
    *,
    po_id: int | None = None,
    status: str | None = None,
    wms_co_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询加工单"""
    q = session.query(JstManufacture)
    if po_id:
        q = q.filter(JstManufacture.po_id == po_id)
    if status:
        q = q.filter(JstManufacture.status == status)
    if wms_co_id is not None:
        q = q.filter(JstManufacture.wms_co_id == wms_co_id)
    if date_from:
        q = q.filter(JstManufacture.modified >= date_from)
    if date_to:
        q = q.filter(JstManufacture.modified <= date_to)
    q = q.order_by(desc(JstManufacture.modified))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_purchase_bookings(
    session,
    *,
    po_id: int | None = None,
    external_id: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询预约入库"""
    q = session.query(JstPurchaseBooking)
    if po_id:
        q = q.filter(JstPurchaseBooking.po_id == po_id)
    if external_id:
        q = q.filter(JstPurchaseBooking.external_id == external_id)
    if status:
        q = q.filter(JstPurchaseBooking.status == status)
    q = q.order_by(desc(JstPurchaseBooking.modified))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_produced_batches(
    session,
    *,
    sku_id: str | None = None,
    batch_id: str | None = None,
    source_io_id: int | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询生产批次"""
    q = session.query(JstProducedBatch)
    if sku_id:
        q = q.filter(JstProducedBatch.sku_id == sku_id)
    if batch_id:
        q = q.filter(JstProducedBatch.batch_id == batch_id)
    if source_io_id:
        q = q.filter(JstProducedBatch.source_io_id == source_io_id)
    q = q.order_by(desc(JstProducedBatch.created))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


# ==================== 商品域查询 ====================

def query_skus(
    session,
    *,
    sku_id: str | None = None,
    i_id: str | None = None,
    name_keyword: str | None = None,
    brand: str | None = None,
    sku_code: str | None = None,
    enabled: int | None = 1,
    modified_since: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询商品SKU"""
    q = session.query(JstSku)
    if sku_id:
        q = q.filter(JstSku.sku_id == sku_id)
    if i_id:
        q = q.filter(JstSku.i_id == i_id)
    if name_keyword:
        q = q.filter(or_(JstSku.name.contains(name_keyword), JstSku.short_name.contains(name_keyword)))
    if brand:
        q = q.filter(JstSku.brand == brand)
    if sku_code:
        q = q.filter(JstSku.sku_code == sku_code)
    if enabled is not None:
        q = q.filter(JstSku.enabled == enabled)
    if modified_since:
        q = q.filter(JstSku.modified >= modified_since)
    q = q.order_by(JstSku.sku_id)
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_items(
    session,
    *,
    i_id: str | None = None,
    name_keyword: str | None = None,
    brand: str | None = None,
    c_id: int | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询款式"""
    q = session.query(JstItem)
    if i_id:
        q = q.filter(JstItem.i_id == i_id)
    if name_keyword:
        q = q.filter(JstItem.name.contains(name_keyword))
    if brand:
        q = q.filter(JstItem.brand == brand)
    if c_id is not None:
        q = q.filter(JstItem.c_id == c_id)
    q = q.order_by(JstItem.i_id)
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_categories(
    session,
    *,
    c_id: int | None = None,
    parent_c_id: int | None = None,
    enable: bool | None = None,
    page: int = 1,
    page_size: int = 100,
) -> tuple[list[dict[str, Any]], int]:
    """查询类目"""
    q = session.query(JstCategory)
    if c_id is not None:
        q = q.filter(JstCategory.c_id == c_id)
    if parent_c_id is not None:
        q = q.filter(JstCategory.parent_c_id == parent_c_id)
    if enable is not None:
        q = q.filter(JstCategory.enable == enable)
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_combine_skus(
    session,
    *,
    sku_id: str | None = None,
    name_keyword: str | None = None,
    enabled: int | None = 1,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询组合装"""
    q = session.query(JstCombineSku)
    if sku_id:
        q = q.filter(JstCombineSku.sku_id == sku_id)
    if name_keyword:
        q = q.filter(JstCombineSku.name.contains(name_keyword))
    if enabled is not None:
        q = q.filter(JstCombineSku.enabled == enabled)
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_skumaps(
    session,
    *,
    sku_id: str | None = None,
    shop_id: int | None = None,
    shop_sku_id: str | None = None,
    channel: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询SKU对应关系"""
    q = session.query(JstSkuMap)
    if sku_id:
        q = q.filter(JstSkuMap.sku_id == sku_id)
    if shop_id is not None:
        q = q.filter(JstSkuMap.shop_id == shop_id)
    if shop_sku_id:
        q = q.filter(JstSkuMap.shop_sku_id == shop_sku_id)
    if channel:
        q = q.filter(JstSkuMap.channel == channel)
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_suppliers(
    session,
    *,
    supplier_id: int | None = None,
    supplier_code: str | None = None,
    name_keyword: str | None = None,
    enabled: bool | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询供应商"""
    q = session.query(JstSupplier)
    if supplier_id is not None:
        q = q.filter(JstSupplier.supplier_id == supplier_id)
    if supplier_code:
        q = q.filter(JstSupplier.supplier_code == supplier_code)
    if name_keyword:
        q = q.filter(JstSupplier.name.contains(name_keyword))
    if enabled is not None:
        q = q.filter(JstSupplier.enabled == enabled)
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_boms(
    session,
    *,
    sku_id: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询BOM"""
    q = session.query(JstBomHeader)
    if sku_id:
        q = q.filter(JstBomHeader.sku_id == sku_id)
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


# ==================== 基础域查询 ====================

def query_shops(
    session,
    *,
    shop_id: int | None = None,
    co_id: int | None = None,
    session_status: int | None = None,
    page: int = 1,
    page_size: int = 100,
) -> tuple[list[dict[str, Any]], int]:
    """查询店铺"""
    q = session.query(JstShop)
    if shop_id is not None:
        q = q.filter(JstShop.shop_id == shop_id)
    if co_id is not None:
        q = q.filter(JstShop.co_id == co_id)
    if session_status is not None:
        q = q.filter(JstShop.session_status == session_status)
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


def query_wms_partners(
    session,
    *,
    wms_co_id: int | None = None,
    co_id: int | None = None,
    page: int = 1,
    page_size: int = 100,
) -> tuple[list[dict[str, Any]], int]:
    """查询WMS合作伙伴"""
    q = session.query(JstWmsPartner)
    if wms_co_id is not None:
        q = q.filter(JstWmsPartner.wms_co_id == wms_co_id)
    if co_id is not None:
        q = q.filter(JstWmsPartner.co_id == co_id)
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


# ==================== 物流域查询 ====================

def query_logistics(
    session,
    *,
    o_id: int | None = None,
    so_id: str | None = None,
    l_id: str | None = None,
    shop_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """查询发货信息"""
    q = session.query(JstLogistic)
    if o_id:
        q = q.filter(JstLogistic.o_id == o_id)
    if so_id:
        q = q.filter(JstLogistic.so_id == so_id)
    if l_id:
        q = q.filter(JstLogistic.l_id == l_id)
    if shop_id is not None:
        q = q.filter(JstLogistic.shop_id == shop_id)
    if date_from:
        q = q.filter(JstLogistic.send_date >= date_from)
    if date_to:
        q = q.filter(JstLogistic.send_date <= date_to)
    q = q.order_by(desc(JstLogistic.send_date))
    rows, total = _paginate(q, page, page_size)
    return _rows_to_dicts(rows), total


# ==================== 跨域搜索 ====================

def search_by_keyword(
    session,
    keyword: str,
    *,
    domain: str | None = None,
    limit: int = 20,
) -> dict[str, list[dict[str, Any]]]:
    """
    跨域关键词搜索。
    按关键词在多个域中并行搜索，返回匹配结果。
    domain: 可指定 "order"/"aftersale"/"outbound"/"sku"/"inventory"
    """
    keyword = keyword.strip()
    if not keyword:
        return {}

    results: dict[str, list[dict[str, Any]]] = {}

    if not domain or domain == "order":
        orders, _ = query_orders(session, keyword=keyword, page_size=limit)
        if orders:
            results["order"] = orders
        else:
            orders2, _ = query_orders(session, so_id=keyword, page_size=limit)
            if orders2:
                results["order"] = orders2

    if not domain or domain == "aftersale":
        afters, _ = query_aftersales(session, so_id=keyword, page_size=limit)
        if afters:
            results["aftersale"] = afters

    if not domain or domain == "outbound":
        outs, _ = query_outbounds(session, so_id=keyword, page_size=limit)
        if outs:
            results["outbound"] = outs

    if not domain or domain == "sku":
        skus, _ = query_skus(session, sku_id=keyword, page_size=limit)
        if not skus:
            skus, _ = query_skus(session, sku_code=keyword, page_size=limit)
        if not skus:
            skus, _ = query_skus(session, name_keyword=keyword, page_size=limit)
        if skus:
            results["sku"] = skus

    if not domain or domain == "inventory":
        inv, _ = query_inventory(session, sku_id=keyword, name_keyword=keyword, page_size=limit)
        if inv:
            results["inventory"] = inv

    return results


# ==================== 同步状态查询 ====================

def query_sync_checkpoints(
    session,
    *,
    resource: str | None = None,
) -> list[dict[str, Any]]:
    """查询同步游标状态"""
    q = session.query(JstSyncCheckpoint)
    if resource:
        q = q.filter(JstSyncCheckpoint.resource == resource)
    q = q.order_by(JstSyncCheckpoint.resource, JstSyncCheckpoint.updated_at)
    return _rows_to_dicts(q.all())


def query_sync_jobs(
    session,
    *,
    resource: str | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """查询同步任务记录"""
    q = session.query(JstSyncJob)
    if resource:
        q = q.filter(JstSyncJob.resource == resource)
    if status:
        q = q.filter(JstSyncJob.status == status)
    q = q.order_by(desc(JstSyncJob.created_at)).limit(limit)
    return _rows_to_dicts(q.all())


def query_operation_logs(
    session,
    *,
    api_path: str | None = None,
    success: bool | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """查询操作日志"""
    q = session.query(JstOperationLog)
    if api_path:
        q = q.filter(JstOperationLog.api_path == api_path)
    if success is not None:
        q = q.filter(JstOperationLog.success == success)
    if date_from:
        q = q.filter(JstOperationLog.created_at >= date_from)
    if date_to:
        q = q.filter(JstOperationLog.created_at <= date_to)
    q = q.order_by(desc(JstOperationLog.created_at)).limit(limit)
    return _rows_to_dicts(q.all())


def count_local_rows(session, model_or_table_name: str) -> int:
    """统计本地镜像行数"""
    from jst_models import aftersale as _a
    from jst_models import inbound as _ib
    from jst_models import inventory as _inv
    from jst_models import masterdata as _md
    from jst_models import order as _ord
    from jst_models import outbound as _ob

    model_map = {}
    for mod in (_md, _inv, _ord, _ob, _ib, _a):
        for attr in dir(mod):
            val = getattr(mod, attr)
            if hasattr(val, "__tablename__"):
                model_map[val.__tablename__] = val

    key = model_or_table_name if model_or_table_name.startswith("t_") else f"t_{model_or_table_name}"
    model = model_map.get(key)
    if model is None:
        for v in model_map.values():
            if v.__name__.lower() == model_or_table_name.lower():
                model = v
                break
    if model is None:
        return 0
    return session.query(func.count()).select_from(model).scalar() or 0


# ==================== 镜像数据新鲜度检查 ====================

# 资源名 → (镜像表, modified_column, 模型类)
_MIRROR_FRESHNESS_CONFIG: dict[str, tuple[str, str, Any]] = {
    # 核心业务
    "inventory":       ("t_jst_inventory",        "modified",    JstInventory),
    "order":           ("t_jst_order",            "modified",    JstOrder),
    "order_item":      ("t_jst_order_item",       "modified",    JstOrderItem),
    "order_pay":       ("t_jst_order_pay",        "created_at",  JstOrderPay),
    "aftersale":       ("t_jst_aftersale",        "modified",    JstAfterSale),
    "aftersale_item":  ("t_jst_aftersale_item",   "modified",    JstAfterSaleItem),
    "outbound":        ("t_jst_outbound",         "modified",    JstOutbound),
    "outbound_item":   ("t_jst_outbound_item",    "modified",    JstOutboundItem),
    "purchase":        ("t_jst_purchase",         "modified",    JstPurchase),
    "purchasein":      ("t_jst_purchasein",       "modified",    JstPurchaseIn),
    "allocate":        ("t_jst_allocate",         "modified",    JstAllocate),
    "otherinout":      ("t_jst_otherinout",       "modified",    JstOtherInOut),
    "logistic":        ("t_jst_logistic",         "updated_at",  JstLogistic),
    # 商品/基础
    "sku":             ("t_jst_sku",              "modified",    JstSku),
    "item":            ("t_jst_item",             "modified",    JstItem),
    "supplier":        ("t_jst_supplier",         "modified",    JstSupplier),
    "shop":            ("t_jst_shop",             "updated_at",  JstShop),
    "skumap":          ("t_jst_skumap",           "modified",    JstSkuMap),
    "combine_sku":     ("t_jst_combine_sku",      "modified",    JstCombineSku),
    "category":        ("t_jst_category",         "modified",    JstCategory),
    "bom":             ("t_jst_bom_header",       "modified",    JstBomHeader),
    "logistics_company":("t_jst_logistics_company","modified",   JstLogisticsCompany),
    "wms_partner":     ("t_jst_wms_partner",      "created_at",  JstWmsPartner),
    "company_user":    ("t_jst_company_user",     "modified",    JstCompanyUser),
    "drp_partner":     ("t_jst_drp_partner",      "created_at",  JstDrpPartner),
    "supplier_sku":    ("t_jst_supplier_sku",     "created_at",  JstSupplierSku),
    # 出库/入库子表
    "purchaseout":     ("t_jst_purchaseout",      "modified",    JstPurchaseOut),
    "purchase_booking":("t_jst_purchase_booking", "modified",    JstPurchaseBooking),
    "manufacture":     ("t_jst_manufacture",      "modified",    JstManufacture),
    "produced_batch":  ("t_jst_produced_batch",   "created",     JstProducedBatch),
    "inventory_count": ("t_jst_inventory_count",  "modified",    JstInventoryCount),
    "pack_inventory":  ("t_jst_pack_inventory",   "created_at",  JstPackInventory),
    "aftersale_received":("t_jst_aftersale_received","modified", JstAfterSaleReceived),
    "order_action_log":("t_jst_order_action_log", "created",     JstOrderActionLog),
    "as_express_register":("t_jst_as_express_register","created",JstAsExpressRegister),
    # 跨境
    "cb_order":        ("t_jst_cb_order",         "modified",    JstCbOrder),
    "cb_refund":       ("t_jst_cb_refund",        "modified",    JstCbRefund),
    "cb_channel":      ("t_jst_cb_channel",       "created_at",  JstCbChannel),
    "cb_item_declare": ("t_jst_cb_item_declare",  "modified",    JstCbItemDeclare),
    "cb_package":      ("t_jst_cb_package_info",  "created_at",  JstCbPackageInfo),
    # 其他
    "allocate_fee":    ("t_jst_allocate_fee",     "created_at",  JstAllocateFee),
    "sku_history_cost_price":("t_jst_sku_history_cost_price","created_at",JstSkuHistoryCostPrice),
    "item_sku_up":     ("t_jst_item_up",          "created_at",  JstItemUp),
    "item_invoice":    ("t_jst_item_invoice_base","created_at",  JstItemInvoiceBase),
    "operation_log":   ("t_jst_operation_log",    "created_at",  JstOperationLog),
}


def get_mirror_freshness(resource: str) -> dict[str, Any]:
    """
    检查指定资源镜像表的数据新鲜度。

    返回:
        {
            "resource": str,
            "table_name": str,
            "row_count": int,
            "oldest_modified": str | None,    # 最早记录的修改时间
            "newest_modified": str | None,    # 最新记录的修改时间
            "has_data": bool,
            "freshness_status": "healthy" | "stale" | "empty" | "unknown",
        }
    """
    cfg = _MIRROR_FRESHNESS_CONFIG.get(resource)
    if not cfg:
        return {"resource": resource, "freshness_status": "unknown", "error": f"resource not configured: {resource}"}

    table_name, mod_col, model = cfg
    try:
        with session_scope() as session:
            from sqlalchemy import text as sa_text

            # 行数
            row_count = session.query(func.count()).select_from(model).scalar() or 0

            if row_count == 0:
                return {
                    "resource": resource,
                    "table_name": table_name,
                    "row_count": 0,
                    "oldest_modified": None,
                    "newest_modified": None,
                    "has_data": False,
                    "freshness_status": "empty",
                }

            # 最早/最新修改时间
            result = session.execute(
                sa_text(f"SELECT MIN(`{mod_col}`), MAX(`{mod_col}`) FROM `{table_name}`")
            )
            row = result.fetchone()
            oldest = row[0].strftime("%Y-%m-%d %H:%M:%S") if row[0] and hasattr(row[0], "strftime") else (str(row[0]) if row[0] else None)
            newest = row[1].strftime("%Y-%m-%d %H:%M:%S") if row[1] and hasattr(row[1], "strftime") else (str(row[1]) if row[1] else None)

            # 判断新鲜度
            from datetime import datetime as dt, timedelta
            now = dt.now()
            status = "healthy"
            if newest:
                try:
                    newest_dt = dt.strptime(newest[:19], "%Y-%m-%d %H:%M:%S")
                    hours_behind = (now - newest_dt).total_seconds() / 3600
                    if hours_behind > 48:
                        status = "stale"
                except Exception:
                    pass

            return {
                "resource": resource,
                "table_name": table_name,
                "row_count": row_count,
                "oldest_modified": oldest,
                "newest_modified": newest,
                "has_data": True,
                "freshness_status": status,
            }
    except Exception as e:
        return {"resource": resource, "table_name": _MIRROR_FRESHNESS_CONFIG.get(resource, ("?", "?", None))[0],
                "row_count": 0, "oldest_modified": None, "newest_modified": None,
                "has_data": False, "freshness_status": "unknown", "error": str(e)}


def get_all_mirrors_health() -> dict[str, Any]:
    """
    巡检所有镜像表的数据新鲜度。

    返回:
        { "mirrors": { "order": {...}, ... },
          "stale_resources": [...],
          "empty_resources": [...],
          "summary": str }
    """
    mirrors = {}
    stale = []
    empty = []
    for resource in sorted(_MIRROR_FRESHNESS_CONFIG):
        info = get_mirror_freshness(resource)
        mirrors[resource] = info
        status = info.get("freshness_status", "unknown")
        if status == "stale":
            stale.append(resource)
        elif status == "empty":
            empty.append(resource)

    all_statuses = set(m.get("freshness_status") for m in mirrors.values())
    if "empty" in all_statuses:
        summary = f"warning: {len(empty)} empty table(s), sync may be in progress"
    elif "stale" in all_statuses:
        summary = f"degraded: {len(stale)} stale mirror(s)"
    elif "unknown" in all_statuses:
        summary = f"degraded: some mirrors have errors"
    else:
        summary = "healthy: all mirrors fresh"

    return {
        "mirrors": mirrors,
        "stale_resources": stale,
        "empty_resources": empty,
        "summary": summary,
    }


def get_mirror_date_range(resource: str) -> dict[str, Any]:
    """
    获取镜像表实际覆盖的日期范围（按 modified 字段）。

    用于与聚合表覆盖对比，判断两层的衔接情况。
    """
    cfg = _MIRROR_FRESHNESS_CONFIG.get(resource)
    if not cfg:
        return {"resource": resource, "date_from": None, "date_to": None, "row_count": 0, "error": f"resource not configured: {resource}"}

    table_name, mod_col, model = cfg
    try:
        with session_scope() as session:
            from sqlalchemy import text as sa_text
            result = session.execute(
                sa_text(f"SELECT MIN(DATE(`{mod_col}`)), MAX(DATE(`{mod_col}`)), COUNT(*) FROM `{table_name}`")
            )
            row = result.fetchone()
            date_from = str(row[0]) if row[0] else None
            date_to = str(row[1]) if row[1] else None
            count = int(row[2] or 0)
            return {"resource": resource, "table_name": table_name, "date_from": date_from,
                    "date_to": date_to, "row_count": count}
    except Exception as e:
        return {"resource": resource, "date_from": None, "date_to": None, "row_count": 0, "error": str(e)}
