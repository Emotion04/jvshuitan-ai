# -*- coding:utf-8 -*-
"""
预置聚合统计层（架构核心：SQL聚合 → 几十行统计 → 模型生成报告）

实现架构文档定义的"分析/总结类问题"处理模式：
- TopN：按数量/金额排名
- 分组汇总：按状态/店铺/仓/品牌/供应商等维度分组统计
- 趋势：按天/周/月聚合时间序列
- 异常检测：同比/环比波动超过阈值
- 分桶分析：大数据量SKU按品牌/类目/仓分桶后 Map-Reduce

使用方式：
    from stats_aggregation_service import aggregate_orders_by_status, run_preset_report
    with session_scope() as session:
        result = aggregate_orders_by_status(session, "2025-01-01", "2025-01-31")
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import case, desc, func, text

from db import session_scope
from jst_models.aftersale import JstAfterSale, JstAfterSaleItem
from jst_models.inbound import JstProducedBatch, JstPurchase, JstPurchaseIn, JstPurchaseInItem, JstPurchaseItem
from jst_models.inventory import JstInventory, JstInventoryCount
from jst_models.masterdata import JstItem, JstShop, JstSku, JstSupplier, JstWmsPartner
from jst_models.order import JstOrder, JstOrderItem
from jst_models.outbound import JstOutbound, JstOutboundItem, JstPurchaseOut, JstAllocate, JstOtherInOut


def _fmt_date(d):
    if isinstance(d, datetime):
        return d.strftime("%Y-%m-%d")
    if isinstance(d, str):
        return d[:10]
    return str(d) if d else ""


def _dict_rows(rows, column_names=None):
    """将SQLAlchemy result rows转为dict列表"""
    results = []
    for row in rows:
        if hasattr(row, "_mapping"):
            d = dict(row._mapping)
        elif hasattr(row, "_asdict"):
            d = row._asdict()
        else:
            d = dict(row)
        for k, v in d.items():
            if isinstance(v, datetime):
                d[k] = v.strftime("%Y-%m-%d %H:%M:%S")
            elif isinstance(v, float):
                d[k] = round(v, 2)
        results.append(d)
    return results


# ==================== 库存聚合 ====================

def aggregate_inventory_by_warehouse(session, *, wms_co_id=None, low_stock_threshold=None):
    """
    库存分仓汇总：每个仓的SKU数、总库存量、可用库存
    返回适合LLM消费的统计表（几十行）
    """
    q = session.query(
        JstInventory.wms_co_id,
        func.count(JstInventory.sku_id).label("sku_count"),
        func.coalesce(func.sum(JstInventory.qty), 0).label("total_qty"),
        func.coalesce(func.sum(JstInventory.qty - JstInventory.order_lock), 0).label("available_qty"),
        func.coalesce(func.sum(JstInventory.order_lock), 0).label("locked_qty"),
        func.coalesce(func.sum(JstInventory.defective_qty), 0).label("defective_qty"),
    )
    if wms_co_id is not None:
        q = q.filter(JstInventory.wms_co_id == wms_co_id)
    if low_stock_threshold is not None:
        q = q.having(func.sum(JstInventory.qty - JstInventory.order_lock) < low_stock_threshold)
    q = q.group_by(JstInventory.wms_co_id).order_by(desc(func.sum(JstInventory.qty)))
    rows = q.all()
    return {
        "title": "库存分仓汇总",
        "data": _dict_rows(rows),
        "summary": f"共 {len(rows)} 个仓库有库存记录",
    }


def aggregate_inventory_top_skus(session, *, wms_co_id=None, limit=20):
    """库存TopN：按库存量排名"""
    q = session.query(
        JstInventory.sku_id,
        JstInventory.name,
        JstInventory.i_id,
        JstInventory.wms_co_id,
        JstInventory.qty,
        (JstInventory.qty - JstInventory.order_lock).label("available_qty"),
        JstInventory.modified,
    )
    if wms_co_id is not None:
        q = q.filter(JstInventory.wms_co_id == wms_co_id)
    q = q.order_by(desc(JstInventory.qty)).limit(limit)
    rows = q.all()
    return {
        "title": f"库存量 Top{limit}",
        "data": _dict_rows(rows),
        "summary": f"库存量最大的 {len(rows)} 个SKU",
    }


def aggregate_inventory_low_stock(session, *, wms_co_id=None, threshold=10, limit=50):
    """低库存预警：可用库存低于阈值的SKU"""
    q = session.query(
        JstInventory.sku_id,
        JstInventory.name,
        JstInventory.i_id,
        JstInventory.wms_co_id,
        JstInventory.qty,
        JstInventory.order_lock,
        (JstInventory.qty - JstInventory.order_lock).label("available_qty"),
        JstInventory.min_qty,
        JstInventory.max_qty,
    ).filter((JstInventory.qty - JstInventory.order_lock) < threshold)
    if wms_co_id is not None:
        q = q.filter(JstInventory.wms_co_id == wms_co_id)
    q = q.order_by((JstInventory.qty - JstInventory.order_lock)).limit(limit)
    rows = q.all()
    return {
        "title": f"低库存预警（可用库存<{threshold}）",
        "data": _dict_rows(rows),
        "summary": f"可用库存低于 {threshold} 的SKU共 {len(rows)} 个",
    }


def aggregate_inventory_by_brand(session, *, wms_co_id=None, limit=20):
    """库存按品牌汇总：JOIN sku表获取品牌"""
    # 子查询：按sku_id汇总库存
    q = session.query(
        JstSku.brand,
        func.count(func.distinct(JstInventory.sku_id)).label("sku_count"),
        func.coalesce(func.sum(JstInventory.qty), 0).label("total_qty"),
        func.coalesce(func.sum(JstInventory.qty - JstInventory.order_lock), 0).label("available_qty"),
    ).join(JstSku, JstInventory.sku_id == JstSku.sku_id)
    if wms_co_id is not None:
        q = q.filter(JstInventory.wms_co_id == wms_co_id)
    q = q.group_by(JstSku.brand).order_by(desc(func.sum(JstInventory.qty))).limit(limit)
    rows = q.all()
    return {
        "title": f"库存按品牌汇总 Top{limit}",
        "data": _dict_rows(rows),
        "summary": f"按品牌分组的库存统计，共 {len(rows)} 个品牌",
    }


# ==================== 订单聚合 ====================

def aggregate_orders_by_status(session, *, date_from=None, date_to=None, shop_id=None, wms_co_id=None):
    """订单按状态汇总：各状态下的订单数、金额"""
    q = session.query(
        JstOrder.status,
        func.count(JstOrder.o_id).label("order_count"),
        func.coalesce(func.sum(JstOrder.pay_amount), 0).label("total_amount"),
        func.coalesce(func.sum(JstOrder.paid_amount), 0).label("total_paid"),
        func.coalesce(func.sum(JstOrder.freight), 0).label("total_freight"),
    )
    if date_from:
        q = q.filter(JstOrder.order_date >= date_from)
    if date_to:
        q = q.filter(JstOrder.order_date <= date_to)
    if shop_id is not None:
        q = q.filter(JstOrder.shop_id == shop_id)
    if wms_co_id is not None:
        q = q.filter(JstOrder.wms_co_id == wms_co_id)
    q = q.group_by(JstOrder.status).order_by(desc(func.count(JstOrder.o_id)))
    rows = q.all()
    return {
        "title": "订单按状态汇总",
        "data": _dict_rows(rows),
        "summary": f"共 {len(rows)} 种订单状态",
        "filters": {"date_from": date_from, "date_to": date_to, "shop_id": shop_id},
    }


def aggregate_orders_by_shop(session, *, date_from=None, date_to=None, limit=20):
    """订单按店铺汇总：店铺销售额排名"""
    q = session.query(
        JstOrder.shop_id,
        JstOrder.shop_name,
        func.count(JstOrder.o_id).label("order_count"),
        func.coalesce(func.sum(JstOrder.pay_amount), 0).label("total_amount"),
        func.coalesce(func.sum(JstOrder.paid_amount), 0).label("total_paid"),
        func.coalesce(func.sum(JstOrder.freight), 0).label("total_freight"),
    )
    if date_from:
        q = q.filter(JstOrder.order_date >= date_from)
    if date_to:
        q = q.filter(JstOrder.order_date <= date_to)
    q = q.group_by(JstOrder.shop_id, JstOrder.shop_name).order_by(desc(func.sum(JstOrder.pay_amount))).limit(limit)
    rows = q.all()
    return {
        "title": f"店铺销售额排名 Top{limit}",
        "data": _dict_rows(rows),
        "summary": f"按订单金额排名的店铺 TOP {len(rows)}",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


def aggregate_orders_trend(session, *, date_from=None, date_to=None, granularity="day"):
    """
    订单趋势：按天/周/月聚合新订单数和金额
    granularity: day / week / month
    """
    if granularity == "month":
        date_col = func.date_format(JstOrder.order_date, "%Y-%m")
    elif granularity == "week":
        date_col = func.date_format(
            func.date_sub(JstOrder.order_date, text("INTERVAL WEEKDAY(order_date) DAY")),
            "%Y-%m-%d",
        )
    else:
        date_col = func.date_format(JstOrder.order_date, "%Y-%m-%d")

    q = session.query(
        date_col.label("period"),
        func.count(JstOrder.o_id).label("order_count"),
        func.coalesce(func.sum(JstOrder.pay_amount), 0).label("total_amount"),
    )
    if date_from:
        q = q.filter(JstOrder.order_date >= date_from)
    if date_to:
        q = q.filter(JstOrder.order_date <= date_to)
    q = q.group_by(date_col).order_by(date_col)
    rows = q.all()
    return {
        "title": f"订单趋势（{granularity}）",
        "data": _dict_rows(rows),
        "summary": f"按{granularity}聚合的订单趋势，共 {len(rows)} 个时间段",
        "filters": {"date_from": date_from, "date_to": date_to, "granularity": granularity},
    }


def aggregate_orders_top_skus(session, *, date_from=None, date_to=None, limit=20):
    """订单商品TopN：销量最大的SKU（按件数排名）"""
    q = session.query(
        JstOrderItem.sku_id,
        JstOrderItem.name,
        func.count(func.distinct(JstOrderItem.o_id)).label("order_count"),
        func.coalesce(func.sum(JstOrderItem.qty), 0).label("total_qty"),
        func.coalesce(func.sum(JstOrderItem.amount), 0).label("total_amount"),
    ).join(JstOrder, JstOrderItem.o_id == JstOrder.o_id)
    if date_from:
        q = q.filter(JstOrder.order_date >= date_from)
    if date_to:
        q = q.filter(JstOrder.order_date <= date_to)
    q = q.group_by(JstOrderItem.sku_id, JstOrderItem.name).order_by(desc(func.sum(JstOrderItem.qty))).limit(limit)
    rows = q.all()
    return {
        "title": f"热销商品 Top{limit}",
        "data": _dict_rows(rows),
        "summary": f"按销量排名的商品 TOP {len(rows)}",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


def aggregate_orders_summary(session, *, date_from=None, date_to=None):
    """订单概览：一行汇总"""
    q = session.query(
        func.count(JstOrder.o_id).label("total_orders"),
        func.coalesce(func.sum(JstOrder.pay_amount), 0).label("total_amount"),
        func.coalesce(func.sum(JstOrder.paid_amount), 0).label("total_paid"),
        func.coalesce(func.sum(JstOrder.freight), 0).label("total_freight"),
        func.avg(JstOrder.pay_amount).label("avg_amount"),
    )
    if date_from:
        q = q.filter(JstOrder.order_date >= date_from)
    if date_to:
        q = q.filter(JstOrder.order_date <= date_to)
    row = q.first()
    return {
        "title": "订单概览",
        "data": _dict_rows([row]) if row else [],
        "summary": "整体订单核心指标",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


# ==================== 售后聚合 ====================

def aggregate_aftersales_by_status(session, *, date_from=None, date_to=None, shop_id=None):
    """售后按状态汇总"""
    q = session.query(
        JstAfterSale.status,
        func.count(JstAfterSale.as_id).label("as_count"),
        func.coalesce(func.sum(JstAfterSale.refund), 0).label("total_refund"),
        func.coalesce(func.sum(JstAfterSale.payment), 0).label("total_payment"),
    )
    if date_from:
        q = q.filter(JstAfterSale.as_date >= date_from)
    if date_to:
        q = q.filter(JstAfterSale.as_date <= date_to)
    if shop_id is not None:
        q = q.filter(JstAfterSale.shop_id == shop_id)
    q = q.group_by(JstAfterSale.status).order_by(desc(func.count(JstAfterSale.as_id)))
    rows = q.all()
    return {
        "title": "售后单按状态汇总",
        "data": _dict_rows(rows),
        "summary": f"共 {len(rows)} 种售后状态",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


def aggregate_aftersales_by_shop(session, *, date_from=None, date_to=None, limit=20):
    """售后按店铺汇总"""
    q = session.query(
        JstAfterSale.shop_id,
        func.count(JstAfterSale.as_id).label("as_count"),
        func.coalesce(func.sum(JstAfterSale.refund), 0).label("total_refund"),
        func.coalesce(func.sum(JstAfterSale.payment), 0).label("total_payment"),
    )
    if date_from:
        q = q.filter(JstAfterSale.as_date >= date_from)
    if date_to:
        q = q.filter(JstAfterSale.as_date <= date_to)
    q = q.group_by(JstAfterSale.shop_id).order_by(desc(func.count(JstAfterSale.as_id))).limit(limit)
    rows = q.all()
    return {
        "title": f"店铺售后量排名 Top{limit}",
        "data": _dict_rows(rows),
        "summary": f"售后单数最多的 {len(rows)} 个店铺",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


def aggregate_aftersales_top_skus(session, *, date_from=None, date_to=None, limit=20):
    """售后TopN SKU：退货/退款最多的商品"""
    q = session.query(
        JstAfterSaleItem.sku_id,
        JstAfterSaleItem.name,
        func.count(func.distinct(JstAfterSaleItem.as_id)).label("as_count"),
        func.coalesce(func.sum(JstAfterSaleItem.qty), 0).label("total_qty"),
        func.coalesce(func.sum(JstAfterSaleItem.amount), 0).label("total_amount"),
    )
    if date_from or date_to:
        q = q.join(JstAfterSale, JstAfterSaleItem.as_id == JstAfterSale.as_id)
    if date_from:
        q = q.filter(JstAfterSale.as_date >= date_from)
    if date_to:
        q = q.filter(JstAfterSale.as_date <= date_to)
    q = q.group_by(JstAfterSaleItem.sku_id, JstAfterSaleItem.name).order_by(desc(func.count(JstAfterSaleItem.as_id))).limit(limit)
    rows = q.all()
    return {
        "title": f"售后高频商品 Top{limit}",
        "data": _dict_rows(rows),
        "summary": f"售后涉及最多的 {len(rows)} 个SKU",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


def aggregate_aftersales_trend(session, *, date_from=None, date_to=None, granularity="day"):
    """售后趋势：按天/周/月聚合"""
    if granularity == "month":
        date_col = func.date_format(JstAfterSale.as_date, "%Y-%m")
    else:
        date_col = func.date_format(JstAfterSale.as_date, "%Y-%m-%d")

    q = session.query(
        date_col.label("period"),
        func.count(JstAfterSale.as_id).label("as_count"),
        func.coalesce(func.sum(JstAfterSale.refund), 0).label("total_refund"),
    )
    if date_from:
        q = q.filter(JstAfterSale.as_date >= date_from)
    if date_to:
        q = q.filter(JstAfterSale.as_date <= date_to)
    q = q.group_by(date_col).order_by(date_col)
    rows = q.all()
    return {
        "title": f"售后趋势（{granularity}）",
        "data": _dict_rows(rows),
        "summary": f"按{granularity}聚合的售后趋势",
        "filters": {"date_from": date_from, "date_to": date_to, "granularity": granularity},
    }


# ==================== 出库聚合 ====================

def aggregate_outbound_by_status(session, *, date_from=None, date_to=None, shop_id=None, wms_co_id=None):
    """出库按状态汇总"""
    q = session.query(
        JstOutbound.status,
        func.count(JstOutbound.io_id).label("io_count"),
        func.coalesce(func.sum(JstOutbound.pay_amount), 0).label("total_amount"),
        func.coalesce(func.sum(JstOutbound.freight), 0).label("total_freight"),
    )
    if date_from:
        q = q.filter(JstOutbound.io_date >= date_from)
    if date_to:
        q = q.filter(JstOutbound.io_date <= date_to)
    if shop_id is not None:
        q = q.filter(JstOutbound.shop_id == shop_id)
    if wms_co_id is not None:
        q = q.filter(JstOutbound.wms_co_id == wms_co_id)
    q = q.group_by(JstOutbound.status).order_by(desc(func.count(JstOutbound.io_id)))
    rows = q.all()
    return {
        "title": "出库单按状态汇总",
        "data": _dict_rows(rows),
        "summary": f"共 {len(rows)} 种出库状态",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


def aggregate_outbound_by_shop(session, *, date_from=None, date_to=None, limit=20):
    """出库按店铺汇总"""
    q = session.query(
        JstOutbound.shop_id,
        func.count(JstOutbound.io_id).label("io_count"),
        func.coalesce(func.sum(JstOutbound.pay_amount), 0).label("total_amount"),
        func.coalesce(func.sum(JstOutbound.freight), 0).label("total_freight"),
        func.coalesce(func.sum(JstOutbound.weight), 0).label("total_weight"),
    )
    if date_from:
        q = q.filter(JstOutbound.io_date >= date_from)
    if date_to:
        q = q.filter(JstOutbound.io_date <= date_to)
    q = q.group_by(JstOutbound.shop_id).order_by(desc(func.count(JstOutbound.io_id))).limit(limit)
    rows = q.all()
    return {
        "title": f"店铺出库量排名 Top{limit}",
        "data": _dict_rows(rows),
        "summary": f"出库量最大的 {len(rows)} 个店铺",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


def aggregate_outbound_trend(session, *, date_from=None, date_to=None, granularity="day"):
    """出库趋势"""
    if granularity == "month":
        date_col = func.date_format(JstOutbound.io_date, "%Y-%m")
    else:
        date_col = func.date_format(JstOutbound.io_date, "%Y-%m-%d")

    q = session.query(
        date_col.label("period"),
        func.count(JstOutbound.io_id).label("io_count"),
        func.coalesce(func.sum(JstOutbound.pay_amount), 0).label("total_amount"),
    )
    if date_from:
        q = q.filter(JstOutbound.io_date >= date_from)
    if date_to:
        q = q.filter(JstOutbound.io_date <= date_to)
    q = q.group_by(date_col).order_by(date_col)
    rows = q.all()
    return {
        "title": f"出库趋势（{granularity}）",
        "data": _dict_rows(rows),
        "summary": f"按{granularity}的出库趋势",
        "filters": {"date_from": date_from, "date_to": date_to, "granularity": granularity},
    }


def aggregate_outbound_top_skus(session, *, date_from=None, date_to=None, limit=20):
    """出库商品TopN"""
    q = session.query(
        JstOutboundItem.sku_id,
        JstOutboundItem.name,
        func.coalesce(func.sum(JstOutboundItem.qty), 0).label("total_qty"),
        func.coalesce(func.sum(JstOutboundItem.sale_amount), 0).label("total_amount"),
    ).join(JstOutbound, JstOutboundItem.io_id == JstOutbound.io_id)
    if date_from:
        q = q.filter(JstOutbound.io_date >= date_from)
    if date_to:
        q = q.filter(JstOutbound.io_date <= date_to)
    q = q.group_by(JstOutboundItem.sku_id, JstOutboundItem.name).order_by(desc(func.sum(JstOutboundItem.qty))).limit(limit)
    rows = q.all()
    return {
        "title": f"出库商品 Top{limit}",
        "data": _dict_rows(rows),
        "summary": f"出库量最大的 {len(rows)} 个SKU",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


# ==================== 入库/采购聚合 ====================

def aggregate_purchase_summary(session, *, date_from=None, date_to=None):
    """采购概览"""
    q = session.query(
        func.count(JstPurchase.po_id).label("total_pos"),
        func.count(func.distinct(JstPurchase.supplier_id)).label("supplier_count"),
        func.coalesce(func.sum(JstPurchase.freight), 0).label("total_freight"),
    )
    if date_from:
        q = q.filter(JstPurchase.po_date >= date_from)
    if date_to:
        q = q.filter(JstPurchase.po_date <= date_to)
    row = q.first()

    q2 = session.query(
        func.coalesce(func.sum(JstPurchaseInItem.qty), 0).label("total_in_qty"),
        func.coalesce(func.sum(JstPurchaseInItem.cost_amount), 0).label("total_cost"),
    ).join(JstPurchaseIn, JstPurchaseInItem.io_id == JstPurchaseIn.io_id)
    if date_from:
        q2 = q2.filter(JstPurchaseIn.io_date >= date_from)
    if date_to:
        q2 = q2.filter(JstPurchaseIn.io_date <= date_to)
    row2 = q2.first()

    result = _dict_rows([row]) if row else []
    if row2:
        result[0].update(_dict_rows([row2])[0])

    return {
        "title": "采购概览",
        "data": result,
        "summary": "采购单与入库汇总",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


def aggregate_purchase_by_supplier(session, *, date_from=None, date_to=None, limit=20):
    """采购按供应商汇总"""
    q = session.query(
        JstPurchase.supplier_id,
        func.count(JstPurchase.po_id).label("po_count"),
        func.coalesce(func.sum(JstPurchase.freight), 0).label("total_freight"),
    )
    if date_from:
        q = q.filter(JstPurchase.po_date >= date_from)
    if date_to:
        q = q.filter(JstPurchase.po_date <= date_to)
    q = q.group_by(JstPurchase.supplier_id).order_by(desc(func.count(JstPurchase.po_id))).limit(limit)
    rows = q.all()
    return {
        "title": f"采购按供应商排名 Top{limit}",
        "data": _dict_rows(rows),
        "summary": f"采购单量最多的 {len(rows)} 个供应商",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


def aggregate_purchase_trend(session, *, date_from=None, date_to=None, granularity="month"):
    """采购/入库趋势"""
    if granularity == "month":
        date_col = func.date_format(JstPurchaseIn.io_date, "%Y-%m")
    else:
        date_col = func.date_format(JstPurchaseIn.io_date, "%Y-%m-%d")

    q = session.query(
        date_col.label("period"),
        func.count(func.distinct(JstPurchaseIn.io_id)).label("in_count"),
        func.coalesce(func.sum(JstPurchaseInItem.qty), 0).label("total_qty"),
        func.coalesce(func.sum(JstPurchaseInItem.cost_amount), 0).label("total_cost"),
    ).join(JstPurchaseInItem, JstPurchaseIn.io_id == JstPurchaseInItem.io_id)
    if date_from:
        q = q.filter(JstPurchaseIn.io_date >= date_from)
    if date_to:
        q = q.filter(JstPurchaseIn.io_date <= date_to)
    q = q.group_by(date_col).order_by(date_col)
    rows = q.all()
    return {
        "title": f"入库趋势（{granularity}）",
        "data": _dict_rows(rows),
        "summary": f"按{granularity}的入库量与金额趋势",
        "filters": {"date_from": date_from, "date_to": date_to, "granularity": granularity},
    }


# ==================== 调拨聚合 ====================

def aggregate_allocate_summary(session, *, date_from=None, date_to=None):
    """调拨汇总：按状态分组"""
    q = session.query(
        JstAllocate.status,
        JstAllocate.type,
        func.count(JstAllocate.io_id).label("io_count"),
    )
    if date_from:
        q = q.filter(JstAllocate.modified >= date_from)
    if date_to:
        q = q.filter(JstAllocate.modified <= date_to)
    q = q.group_by(JstAllocate.status, JstAllocate.type).order_by(desc(func.count(JstAllocate.io_id)))
    rows = q.all()
    return {
        "title": "调拨单汇总",
        "data": _dict_rows(rows),
        "summary": f"共 {len(rows)} 种调拨状态/类型组合",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


# ==================== 盘点聚合 ====================

def aggregate_inventory_count_summary(session, *, date_from=None, date_to=None):
    """盘点汇总"""
    q = session.query(
        JstInventoryCount.status,
        func.count(JstInventoryCount.io_id).label("count_total"),
        func.count(func.distinct(JstInventoryCount.wms_co_id)).label("warehouse_count"),
    )
    if date_from:
        q = q.filter(JstInventoryCount.modified >= date_from)
    if date_to:
        q = q.filter(JstInventoryCount.modified <= date_to)
    q = q.group_by(JstInventoryCount.status).order_by(desc(func.count(JstInventoryCount.io_id)))
    rows = q.all()
    return {
        "title": "盘点单汇总",
        "data": _dict_rows(rows),
        "summary": f"共 {len(rows)} 种盘点状态",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


# ==================== 异常检测 ====================

def detect_order_anomalies(session, *, date_from=None, date_to=None, refund_rate_threshold=0.3):
    """
    订单异常检测：对比订单与售后，计算退款率
    返回退款率超过阈值的店铺/SKU
    """
    # 按店铺计算退款率
    q = session.query(
        JstOrder.shop_id,
        JstOrder.shop_name,
        func.count(func.distinct(JstOrder.o_id)).label("order_count"),
        func.count(func.distinct(JstAfterSale.as_id)).label("as_count"),
        (func.count(func.distinct(JstAfterSale.as_id)) * 1.0 / func.nullif(func.count(func.distinct(JstOrder.o_id)), 0)).label("refund_rate"),
    ).outerjoin(
        JstAfterSale, JstOrder.o_id == JstAfterSale.o_id
    )
    if date_from:
        q = q.filter(JstOrder.order_date >= date_from)
    if date_to:
        q = q.filter(JstOrder.order_date <= date_to)
    q = q.group_by(JstOrder.shop_id, JstOrder.shop_name)
    q = q.having(
        func.count(func.distinct(JstAfterSale.as_id)) * 1.0
        / func.nullif(func.count(func.distinct(JstOrder.o_id)), 0)
        > refund_rate_threshold
    )
    q = q.order_by(desc("refund_rate"))
    rows = q.all()
    return {
        "title": f"订单异常检测（退款率>{refund_rate_threshold*100:.0f}%）",
        "data": _dict_rows(rows),
        "summary": f"退款率超过 {refund_rate_threshold*100:.0f}% 的店铺共 {len(rows)} 个",
        "filters": {"date_from": date_from, "date_to": date_to},
    }


def detect_low_stock_anomalies(session, *, days_of_sales=7):
    """
    低库存异常：结合近期出库量预测缺货风险
    days_of_sales: 用多少天的日均出库量来预估可售天数
    """
    cutoff = datetime.now() - timedelta(days=days_of_sales)

    # 子查询：近期日均出库量（按sku_id + wms_co_id）
    daily_sales = session.query(
        JstOutboundItem.sku_id,
        JstOutbound.wms_co_id,
        (func.coalesce(func.sum(JstOutboundItem.qty), 0) / days_of_sales).label("daily_avg_qty"),
    ).join(JstOutbound, JstOutboundItem.io_id == JstOutbound.io_id).filter(
        JstOutbound.io_date >= cutoff
    ).group_by(JstOutboundItem.sku_id, JstOutbound.wms_co_id).subquery()

    q = session.query(
        JstInventory.sku_id,
        JstInventory.name,
        JstInventory.wms_co_id,
        JstInventory.qty,
        JstInventory.order_lock,
        (JstInventory.qty - JstInventory.order_lock).label("available_qty"),
        func.coalesce(daily_sales.c.daily_avg_qty, 0).label("daily_avg_qty"),
        func.round(
            (JstInventory.qty - JstInventory.order_lock)
            / func.nullif(func.coalesce(daily_sales.c.daily_avg_qty, 0), 0),
            1,
        ).label("stock_days"),
    ).outerjoin(daily_sales, JstInventory.sku_id == daily_sales.c.sku_id).filter(
        JstInventory.qty - JstInventory.order_lock > 0,
        func.coalesce(daily_sales.c.daily_avg_qty, 0) > 0,
    ).order_by("stock_days").limit(50)
    rows = q.all()
    return {
        "title": "库存可售天数分析（低库存预警）",
        "data": _dict_rows(rows),
        "summary": f"基于近 {days_of_sales} 天出库数据，预测可售天数最短的 {len(rows)} 个SKU",
    }


# ==================== 分桶分析（大规模SKU Map-Reduce） ====================

def bucket_analysis_by_brand(session, *, wms_co_id=None, top_n_per_bucket=5):
    """
    按品牌分桶分析：每个品牌下库存Top-N SKU
    避免一次返回所有SKU导致LLM上下文溢出
    """
    q = session.query(
        JstInventory.sku_id,
        JstInventory.name,
        JstInventory.qty,
        JstSku.brand,
    ).join(JstSku, JstInventory.sku_id == JstSku.sku_id)
    if wms_co_id is not None:
        q = q.filter(JstInventory.wms_co_id == wms_co_id)
    q = q.filter(JstSku.brand != "", JstSku.brand.isnot(None))
    q = q.order_by(JstSku.brand, desc(JstInventory.qty))

    all_rows = q.all()
    buckets: dict[str, list] = {}
    for row in all_rows:
        brand = row.brand or "未分类"
        if brand not in buckets:
            buckets[brand] = []
        if len(buckets[brand]) < top_n_per_bucket:
            buckets[brand].append(row)

    summary_lines = []
    for brand, items in sorted(buckets.items(), key=lambda x: len(x[1]), reverse=True):
        total_qty = sum(r.qty for r in items)
        summary_lines.append(f"品牌[{brand}]：{len(items)} 个Top SKU，合计库存 {total_qty}")

    return {
        "title": f"按品牌分桶分析（每桶Top{top_n_per_bucket}）",
        "data": [
            {
                "bucket": brand,
                "sku_count": len(items),
                "total_qty": sum(r.qty for r in items),
                "top_skus": [{"sku_id": r.sku_id, "name": r.name, "qty": r.qty} for r in items],
            }
            for brand, items in sorted(buckets.items(), key=lambda x: sum(r.qty for r in x[1]), reverse=True)
        ],
        "summary": "; ".join(summary_lines[:10]) + ("..." if len(summary_lines) > 10 else ""),
    }


# ==================== 综合看板 ====================

def get_dashboard(session):
    """
    综合看板：一次返回多个维度的关键指标
    适合LLM快速了解整体业务状况
    """
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    month_start = now.strftime("%Y-%m-01")
    recent_30d = (now - timedelta(days=30)).strftime("%Y-%m-%d")

    panels = {}

    # 库存总览
    inv = session.query(
        func.count(func.distinct(JstInventory.sku_id)).label("total_skus"),
        func.coalesce(func.sum(JstInventory.qty), 0).label("total_qty"),
        func.coalesce(func.sum(JstInventory.qty - JstInventory.order_lock), 0).label("available_qty"),
    ).first()
    panels["inventory"] = _dict_rows([inv])[0] if inv else {}

    # 本月订单
    orders_month = aggregate_orders_summary(session, date_from=month_start, date_to=today)
    panels["orders_month"] = orders_month["data"][0] if orders_month["data"] else {}

    # 本月出库
    ob_summary = session.query(
        func.count(JstOutbound.io_id).label("total_outbounds"),
        func.coalesce(func.sum(JstOutbound.pay_amount), 0).label("total_amount"),
    ).filter(JstOutbound.io_date >= month_start).first()
    panels["outbound_month"] = _dict_rows([ob_summary])[0] if ob_summary else {}

    # 本月售后
    as_summary = session.query(
        func.count(JstAfterSale.as_id).label("total_aftersales"),
        func.coalesce(func.sum(JstAfterSale.refund), 0).label("total_refund"),
    ).filter(JstAfterSale.as_date >= month_start).first()
    panels["aftersale_month"] = _dict_rows([as_summary])[0] if as_summary else {}

    # 近30天订单趋势
    trend = aggregate_orders_trend(session, date_from=recent_30d, date_to=today, granularity="day")
    panels["order_trend_30d"] = trend["data"]

    # 低库存预警
    low = aggregate_inventory_low_stock(session, threshold=10, limit=10)
    panels["low_stock_alert"] = low["data"]

    return {
        "title": "经营看板",
        "panels": panels,
        "summary": "本月经Key指标概览",
        "generated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
    }


# ==================== 报告入口 ====================

REPORTS = {
    "dashboard": get_dashboard,
    "inventory_by_warehouse": aggregate_inventory_by_warehouse,
    "inventory_by_brand": aggregate_inventory_by_brand,
    "inventory_top": aggregate_inventory_top_skus,
    "inventory_low_stock": aggregate_inventory_low_stock,
    "orders_by_status": aggregate_orders_by_status,
    "orders_by_shop": aggregate_orders_by_shop,
    "orders_trend": aggregate_orders_trend,
    "orders_top_skus": aggregate_orders_top_skus,
    "orders_summary": aggregate_orders_summary,
    "aftersales_by_status": aggregate_aftersales_by_status,
    "aftersales_by_shop": aggregate_aftersales_by_shop,
    "aftersales_top_skus": aggregate_aftersales_top_skus,
    "aftersales_trend": aggregate_aftersales_trend,
    "outbound_by_status": aggregate_outbound_by_status,
    "outbound_by_shop": aggregate_outbound_by_shop,
    "outbound_trend": aggregate_outbound_trend,
    "outbound_top_skus": aggregate_outbound_top_skus,
    "purchase_summary": aggregate_purchase_summary,
    "purchase_by_supplier": aggregate_purchase_by_supplier,
    "purchase_trend": aggregate_purchase_trend,
    "allocate_summary": aggregate_allocate_summary,
    "inventory_count_summary": aggregate_inventory_count_summary,
    "order_anomalies": detect_order_anomalies,
    "stock_anomalies": detect_low_stock_anomalies,
    "bucket_by_brand": bucket_analysis_by_brand,
}


def run_preset_report(session, report_name: str, **params) -> dict:
    """
    预置报告入口。
    report_name: 报告名称，如 "dashboard", "orders_by_status", "inventory_by_warehouse" 等
    参数透传给对应的聚合函数。
    """
    func_ = REPORTS.get(report_name)
    if func_ is None:
        available = ", ".join(sorted(REPORTS.keys()))
        return {"error": f"未知报告: {report_name}", "available_reports": available}
    return func_(session, **params)
