from __future__ import annotations

from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.mysql import insert as mysql_insert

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
from jst_sync_utils import chunked


def _bulk_upsert(session, model, rows: list[dict[str, Any]], unique_key_columns: list[str] | None = None) -> int:
    if not rows:
        return 0
    table = model.__table__
    total = 0
    batch_size = 50
    import time as _time
    for batch in chunked(rows, batch_size):
        stmt = mysql_insert(table).values(batch)
        exclude = {"created_at"}
        if unique_key_columns:
            exclude.update(unique_key_columns)
        if "id" in table.c:
            exclude.add("id")
        update_cols = {}
        for col in table.c:
            if col.name in exclude:
                continue
            update_cols[col.name] = stmt.inserted[col.name]
        if "updated_at" in table.c:
            update_cols["updated_at"] = func.now()
        stmt = stmt.on_duplicate_key_update(**update_cols)
        for retry in range(3):
            try:
                result = session.execute(stmt)
                try:
                    rowcount = int(result.rowcount or 0)
                except Exception:
                    rowcount = 0
                total += rowcount
                break
            except Exception as e:
                if "Deadlock" in str(e) and retry < 2:
                    session.rollback()
                    _time.sleep(0.3 * (retry + 1))
                    continue
                raise
    return total


def upsert_inventory(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstInventory, rows, unique_key_columns=["sku_id", "wms_co_id"])


def upsert_inventory_counts(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstInventoryCount, rows, unique_key_columns=["io_id"])


def upsert_inventory_count_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstInventoryCountItem, rows, unique_key_columns=["ioi_id"])


def upsert_pack_inventory(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstPackInventory, rows, unique_key_columns=["pack_item_id"])


def upsert_orders(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstOrder, rows, unique_key_columns=["o_id"])


def upsert_order_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstOrderItem, rows, unique_key_columns=["oid"])


def upsert_order_pays(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstOrderPay, rows, unique_key_columns=["o_id", "pay_id"])


def upsert_order_action_logs(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstOrderActionLog, rows, unique_key_columns=["oa_id"])


def upsert_outbounds(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstOutbound, rows, unique_key_columns=["io_id"])


def upsert_outbound_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstOutboundItem, rows, unique_key_columns=["io_i_id"])


def upsert_purchaseouts(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstPurchaseOut, rows, unique_key_columns=["io_id"])


def upsert_purchaseout_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstPurchaseOutItem, rows, unique_key_columns=["ioi_id"])


def upsert_purchaseins(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstPurchaseIn, rows, unique_key_columns=["io_id"])


def upsert_purchasein_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstPurchaseInItem, rows, unique_key_columns=["io_i_id"])

def upsert_shops(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstShop, rows, unique_key_columns=["shop_id"])


def upsert_company_users(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstCompanyUser, rows, unique_key_columns=["u_id"])


def upsert_wms_partners(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstWmsPartner, rows, unique_key_columns=["wms_co_id"])


def upsert_logistics_companies(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstLogisticsCompany, rows, unique_key_columns=["lc_id"])


def upsert_drp_partners(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstDrpPartner, rows, unique_key_columns=["partner_type", "partner_co_id"])


def upsert_categories(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstCategory, rows, unique_key_columns=["c_id"])


def upsert_skus(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstSku, rows, unique_key_columns=["sku_id"])


def upsert_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstItem, rows, unique_key_columns=["i_id"])


def upsert_combine_skus(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstCombineSku, rows, unique_key_columns=["sku_id"])


def upsert_combine_sku_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstCombineSkuItem, rows, unique_key_columns=["combine_sku_id", "src_sku_id"])


def upsert_skumaps(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstSkuMap, rows, unique_key_columns=["shop_id", "shop_sku_id", "channel"])


def upsert_supplier_skus(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstSupplierSku, rows, unique_key_columns=["sku_id", "supplier_id"])


def upsert_bom_headers(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstBomHeader, rows, unique_key_columns=["sku_id"])


def upsert_bom_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstBomItem, rows, unique_key_columns=["sku_id", "item_type", "outer_sku_id", "map_outer_sku_id"])


def upsert_sku_history_cost_prices(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstSkuHistoryCostPrice, rows, unique_key_columns=["sku_id", "wms_co_id", "cost_date"])


def upsert_suppliers(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstSupplier, rows, unique_key_columns=["supplier_id"])


def upsert_aftersales(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstAfterSale, rows, unique_key_columns=["as_id"])


def upsert_aftersale_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstAfterSaleItem, rows, unique_key_columns=["asi_id"])


def upsert_aftersale_received(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstAfterSaleReceived, rows, unique_key_columns=["io_id"])


def upsert_aftersale_received_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstAfterSaleReceivedItem, rows, unique_key_columns=["ioi_id"])


def upsert_as_express_registers(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstAsExpressRegister, rows, unique_key_columns=["l_id", "created"])


def upsert_purchases(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstPurchase, rows, unique_key_columns=["po_id"])


def upsert_purchase_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstPurchaseItem, rows, unique_key_columns=["poi_id"])


def upsert_manufactures(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstManufacture, rows, unique_key_columns=["po_id"])


def upsert_manufacture_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(
        session,
        JstManufactureItem,
        rows,
        unique_key_columns=["po_id", "item_kind", "sku_id", "i_id", "properties_value"],
    )


def upsert_purchase_bookings(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstPurchaseBooking, rows, unique_key_columns=["po_id"])


def upsert_purchase_booking_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstPurchaseBookingItem, rows, unique_key_columns=["poi_id"])


def upsert_allocates(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstAllocate, rows, unique_key_columns=["io_id"])


def upsert_allocate_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstAllocateItem, rows, unique_key_columns=["ioi_id"])


def upsert_otherinouts(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstOtherInOut, rows, unique_key_columns=["io_id"])


def upsert_otherinout_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstOtherInOutItem, rows, unique_key_columns=["ioi_id"])


def upsert_logistics(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstLogistic, rows, unique_key_columns=["o_id"])


def upsert_logistic_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstLogisticItem, rows, unique_key_columns=["o_id", "outer_oi_id", "sku_id"])


def upsert_cb_channels(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstCbChannel, rows, unique_key_columns=["delivery_id"])


def upsert_cb_item_declares(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstCbItemDeclare, rows, unique_key_columns=["sku_id"])


def upsert_cb_orders(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstCbOrder, rows, unique_key_columns=["o_id"])


def upsert_cb_order_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstCbOrderItem, rows, unique_key_columns=["oid"])


def upsert_cb_refunds(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstCbRefund, rows, unique_key_columns=["as_id"])


def upsert_cb_refund_items(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstCbRefundItem, rows, unique_key_columns=["asi_id"])


def upsert_cb_package_infos(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstCbPackageInfo, rows, unique_key_columns=["package_id"])


def upsert_allocate_fees(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstAllocateFee, rows, unique_key_columns=["first_trip_code"])


def upsert_item_skus(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstItemSku, rows, unique_key_columns=["i_id", "sku_id"])


def upsert_item_ups(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstItemUp, rows, unique_key_columns=["i_id", "sku_id", "p_id", "pv_id"])


def upsert_produced_batches(session, rows: list[dict[str, Any]]) -> int:
    return _bulk_upsert(session, JstProducedBatch, rows, unique_key_columns=["sku_id", "batch_id"])
