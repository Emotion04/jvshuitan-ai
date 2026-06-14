from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from datetime import datetime, timedelta

from db import session_scope
from jst_api import jst_api_call, jst_api_call_with_page_retry
from jst_mirror_repo import (
    upsert_aftersale_items,
    upsert_aftersale_received,
    upsert_aftersale_received_items,
    upsert_aftersales,
    upsert_as_express_registers,
    upsert_allocate_fees,
    upsert_allocate_items,
    upsert_allocates,
    upsert_bom_headers,
    upsert_bom_items,
    upsert_cb_channels,
    upsert_cb_item_declares,
    upsert_cb_order_items,
    upsert_cb_orders,
    upsert_cb_package_infos,
    upsert_cb_refund_items,
    upsert_cb_refunds,
    upsert_categories,
    upsert_combine_sku_items,
    upsert_combine_skus,
    upsert_company_users,
    upsert_drp_partners,
    upsert_inventory,
    upsert_inventory_count_items,
    upsert_inventory_counts,
    upsert_item_skus,
    upsert_item_ups,
    upsert_items,
    upsert_logistics_companies,
    upsert_logistic_items,
    upsert_logistics,
    upsert_manufacture_items,
    upsert_manufactures,
    upsert_otherinout_items,
    upsert_otherinouts,
    upsert_outbound_items,
    upsert_outbounds,
    upsert_pack_inventory,
    upsert_produced_batches,
    upsert_purchase_booking_items,
    upsert_purchase_bookings,
    upsert_purchase_items,
    upsert_purchasein_items,
    upsert_purchaseins,
    upsert_purchaseout_items,
    upsert_purchaseouts,
    upsert_purchases,
    upsert_order_action_logs,
    upsert_order_items,
    upsert_order_pays,
    upsert_orders,
    upsert_shops,
    upsert_sku_history_cost_prices,
    upsert_skumaps,
    upsert_skus,
    upsert_supplier_skus,
    upsert_suppliers,
    upsert_wms_partners,
)
from jst_models.sync import JstSyncCheckpoint, JstSyncJob
from jst_sync_utils import hash_dimension, parse_datetime, stable_json_dumps, to_int

INTER_SLICE_SLEEP = 0.0


def _get_or_create_checkpoint(session, resource: str, dimension: dict[str, Any], cursor_type: str) -> JstSyncCheckpoint:
    dimension_hash = hash_dimension(dimension)
    checkpoint = (
        session.query(JstSyncCheckpoint)
        .filter(JstSyncCheckpoint.resource == resource, JstSyncCheckpoint.dimension_hash == dimension_hash)
        .one_or_none()
    )
    if checkpoint:
        if not checkpoint.cursor_type:
            checkpoint.cursor_type = cursor_type
        if not checkpoint.dimension_json:
            checkpoint.dimension_json = stable_json_dumps(dimension)
        return checkpoint
    checkpoint = JstSyncCheckpoint(
        resource=resource,
        dimension_json=stable_json_dumps(dimension),
        dimension_hash=dimension_hash,
        cursor_type=cursor_type,
        cursor_value="",
        cursor_ts=0,
        cursor_datetime=None,
        cursor_extra_json="{}",
    )
    session.add(checkpoint)
    session.flush()
    return checkpoint


def _create_job(session, resource: str, dimension: dict[str, Any], job_type: str) -> JstSyncJob:
    job = JstSyncJob(
        resource=resource,
        dimension_json=stable_json_dumps(dimension),
        job_type=job_type,
        status="running",
        started_at=datetime.now(),
    )
    session.add(job)
    session.flush()
    return job


def _finish_job(session, job_id: int, ok: bool, row_count: int, page_count: int, api_call_count: int, last_error: str | None):
    job = session.query(JstSyncJob).filter(JstSyncJob.id == job_id).one_or_none()
    if not job:
        return
    job.status = "succeeded" if ok else "failed"
    job.finished_at = datetime.now()
    job.row_count = int(row_count or 0)
    job.page_count = int(page_count or 0)
    job.api_call_count = int(api_call_count or 0)
    job.last_error = last_error


async def sync_inventory(wms_co_id: int = 0, page_size: int = 500, max_pages: int = 5000, window_days: int = 7, start_datetime: str | None = None) -> dict[str, Any]:
    resource = "inventory"
    dimension = {"wms_co_id": int(wms_co_id)}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                params: dict[str, Any] = {
                    "wms_co_id": int(wms_co_id),
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                }
                payload = await jst_api_call_with_page_retry("/open/inventory/query", params)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                items = data.get("inventorys") or []
                rows = []
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    rows.append(
                        {
                            "sku_id": str(item.get("sku_id") or ""),
                            "wms_co_id": int(wms_co_id),
                            "ts": to_int(item.get("ts")),
                            "i_id": str(item.get("i_id") or ""),
                            "qty": int(item.get("qty") or 0),
                            "order_lock": int(item.get("order_lock") or 0),
                            "pick_lock": int(item.get("pick_lock") or 0),
                            "virtual_qty": int(item.get("virtual_qty") or 0),
                            "purchase_qty": int(item.get("purchase_qty") or 0),
                            "return_qty": int(item.get("return_qty") or 0),
                            "in_qty": int(item.get("in_qty") or 0),
                            "defective_qty": int(item.get("defective_qty") or 0),
                            "customize_qty_1": int(item.get("customize_qty_1") or 0),
                            "customize_qty_2": int(item.get("customize_qty_2") or 0),
                            "customize_qty_3": int(item.get("customize_qty_3") or 0),
                            "allocate_qty": int(item.get("allocate_qty") or 0),
                            "sale_refund_qty": item.get("sale_refund_qty", None),
                            "min_qty": int(item.get("min_qty") or 0),
                            "max_qty": int(item.get("max_qty") or 0),
                            "lock_qty": int(item.get("lock_qty") or 0),
                            "name": str(item.get("name") or ""),
                            "modified": parse_datetime(item.get("modified")),
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                with session_scope() as session:
                    total_upsert += upsert_inventory(session, rows)
                    ck = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                    ck.last_error = None

                has_next = bool(data.get("has_next"))
                if not has_next:
                    with session_scope() as session:
                        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                        checkpoint.cursor_datetime = end_dt
                        checkpoint.last_success_at = checkpoint.updated_at
                        checkpoint.last_error = None
                    break
                page_index += 1
                await asyncio.sleep(0)

            if not ok:
                break
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(INTER_SLICE_SLEEP)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count * page_index, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        if not ok:
            checkpoint.last_error = last_error
        else:
            checkpoint.last_error = None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "dimension": dimension,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


def _extract_max_ts(obj: Any) -> int | None:
    best = None
    if isinstance(obj, dict):
        candidate = to_int(obj.get("ts"))
        if candidate is not None:
            best = candidate if best is None else max(best, candidate)
        for key in ("orders", "items", "pays", "datas", "data"):
            sub = obj.get(key)
            sub_best = _extract_max_ts(sub)
            if sub_best is not None:
                best = sub_best if best is None else max(best, sub_best)
    elif isinstance(obj, list):
        for item in obj:
            sub_best = _extract_max_ts(item)
            if sub_best is not None:
                best = sub_best if best is None else max(best, sub_best)
    return best


async def sync_orders(shop_id: int | None = None, archive: bool = False, page_size: int = 500, max_pages: int = 5000, window_days: int = 7, start_datetime: str | None = None) -> dict[str, Any]:
    resource = "order"
    dimension = {"shop_id": int(shop_id) if shop_id is not None else None, "archive": bool(archive)}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                params: dict[str, Any] = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "date_type": 1,  # 0=修改时间, 1=订单日期(下单时间)
                    "is_get_total": False,
                    "archive": bool(archive),
                }
                if shop_id is not None:
                    params["shop_id"] = int(shop_id)
                payload = await jst_api_call_with_page_retry("/open/orders/single/query", params)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                orders = data.get("orders") or []
                order_rows = []
                item_rows = []
                pay_rows = []
                for order in orders:
                    if not isinstance(order, dict):
                        continue
                    order_rows.append(
                        {
                            "o_id": int(order.get("o_id") or 0),
                            "so_id": str(order.get("so_id") or ""),
                            "shop_id": to_int(order.get("shop_id")),
                            "shop_name": str(order.get("shop_name") or ""),
                            "co_id": to_int(order.get("co_id")),
                            "wms_co_id": to_int(order.get("wms_co_id")),
                            "status": str(order.get("status") or ""),
                            "shop_status": str(order.get("shop_status") or ""),
                            "type": str(order.get("type") or ""),
                            "order_from": str(order.get("order_from") or ""),
                            "order_date": parse_datetime(order.get("order_date")),
                            "created": parse_datetime(order.get("created")),
                            "modified": parse_datetime(order.get("modified")),
                            "pay_date": parse_datetime(order.get("pay_date")),
                            "send_date": parse_datetime(order.get("send_date")),
                            "end_time": parse_datetime(order.get("end_time")),
                            "pay_amount": order.get("pay_amount", None),
                            "paid_amount": order.get("paid_amount", None),
                            "freight": order.get("freight", None),
                            "first_freight": order.get("first_freight", None),
                            "outerwms_freight": order.get("outerwms_freight", None),
                            "free_amount": order.get("free_amount", None),
                            "remark": str(order.get("remark") or ""),
                            "node": str(order.get("node") or ""),
                            "labels": str(order.get("labels") or ""),
                            "seller_flag": to_int(order.get("seller_flag")),
                            "shop_buyer_id": str(order.get("shop_buyer_id") or ""),
                            "open_id": str(order.get("open_id") or ""),
                            "receiver_country": str(order.get("receiver_country") or ""),
                            "receiver_state": str(order.get("receiver_state") or ""),
                            "receiver_city": str(order.get("receiver_city") or ""),
                            "receiver_district": str(order.get("receiver_district") or ""),
                            "receiver_town": str(order.get("receiver_town") or ""),
                            "receiver_address": str(order.get("receiver_address") or ""),
                            "receiver_name": str(order.get("receiver_name") or ""),
                            "receiver_mobile": str(order.get("receiver_mobile") or ""),
                            "receiver_phone": str(order.get("receiver_phone") or ""),
                            "receiver_email": str(order.get("receiver_email") or ""),
                            "receiver_zip": str(order.get("receiver_zip") or ""),
                            "logistics_company": str(order.get("logistics_company") or ""),
                            "lc_id": str(order.get("lc_id") or ""),
                            "l_id": str(order.get("l_id") or ""),
                            "question_type": str(order.get("question_type") or ""),
                            "question_desc": str(order.get("question_desc") or ""),
                            "outer_pay_id": str(order.get("outer_pay_id") or ""),
                            "invoice_title": str(order.get("invoice_title") or ""),
                            "invoice_type": str(order.get("invoice_type") or ""),
                            "invoice_amount": order.get("invoice_amount", None),
                            "buyer_tax_no": str(order.get("buyer_tax_no") or ""),
                            "currency": str(order.get("currency") or ""),
                            "plan_delivery_date": parse_datetime(order.get("plan_delivery_date")),
                            "shipment": str(order.get("shipment") or ""),
                            "merge_so_id": str(order.get("merge_so_id") or ""),
                            "is_cod": bool(order.get("is_cod") or False),
                            "ts": _extract_max_ts(order),
                            "raw_json": json.dumps(order, ensure_ascii=False),
                        }
                    )
                    for pay in order.get("pays") or []:
                        if not isinstance(pay, dict):
                            continue
                        pay_rows.append(
                            {
                                "o_id": int(order.get("o_id") or 0),
                                "is_order_pay": bool(pay.get("is_order_pay") or False),
                                "buyer_account": str(pay.get("buyer_account") or ""),
                                "amount": pay.get("amount", None),
                                "pay_date": parse_datetime(pay.get("pay_date")),
                                "outer_pay_id": str(pay.get("outer_pay_id") or ""),
                                "pay_id": str(pay.get("pay_id") or ""),
                                "payment": str(pay.get("payment") or ""),
                                "status": str(pay.get("status") or ""),
                                "pay_type": str(pay.get("pay_type") or ""),
                                "raw_json": json.dumps(pay, ensure_ascii=False),
                            }
                        )
                    for item in order.get("items") or []:
                        if not isinstance(item, dict):
                            continue
                        item_rows.append(
                            {
                                "oid": int(item.get("oid") or 0),
                                "o_id": int(order.get("o_id") or 0),
                                "sku_id": str(item.get("sku_id") or ""),
                                "i_id": str(item.get("i_id") or ""),
                                "name": str(item.get("name") or ""),
                                "properties_value": str(item.get("properties_value") or ""),
                                "qty": to_int(item.get("qty")),
                                "amount": item.get("amount", None),
                                "price": item.get("price", None),
                                "base_price": item.get("base_price", None),
                                "refund_qty": to_int(item.get("refund_qty")),
                                "refund_status": str(item.get("refund_status") or ""),
                                "refund_id": str(item.get("refund_id") or ""),
                                "item_status": str(item.get("item_status") or ""),
                                "outer_oi_id": str(item.get("outer_oi_id") or ""),
                                "raw_so_id": str(item.get("raw_so_id") or ""),
                                "shop_sku_id": str(item.get("shop_sku_id") or ""),
                                "show_sku_id": str(item.get("show_sku_id") or ""),
                                "src_combine_sku_id": str(item.get("src_combine_sku_id") or ""),
                                "sku_type": str(item.get("sku_type") or ""),
                                "shop_type": str(item.get("shop_type") or ""),
                                "is_gift": bool(item.get("is_gift") or False),
                                "remark": str(item.get("remark") or ""),
                                "produced_date": parse_datetime(item.get("produced_date")),
                                "batch_id": str(item.get("batch_id") or ""),
                                "expiration_date": parse_datetime(item.get("expiration_date")),
                                "ts": to_int(item.get("ts")),
                                "raw_json": json.dumps(item, ensure_ascii=False),
                            }
                        )
                with session_scope() as session:
                    total_upsert += upsert_orders(session, order_rows)
                    total_upsert += upsert_order_items(session, item_rows)
                    total_upsert += upsert_order_pays(session, pay_rows)
                    ck = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                    ck.last_error = None

                has_next = bool(data.get("has_next"))
                if not has_next:
                    with session_scope() as session:
                        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                        checkpoint.cursor_datetime = end_dt
                        checkpoint.last_success_at = checkpoint.updated_at
                        checkpoint.last_error = None
                    break
                page_index += 1
                await asyncio.sleep(0)

            if not ok:
                break
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(INTER_SLICE_SLEEP)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count * page_index, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        if not ok:
            checkpoint.last_error = last_error
        else:
            checkpoint.last_error = None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "dimension": dimension,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_aftersales(shop_id: int | None = None, archive: bool = False, page_size: int = 500, max_pages: int = 5000, window_days: int = 7, start_datetime: str | None = None) -> dict[str, Any]:
    resource = "aftersale"
    dimension = {"shop_id": int(shop_id) if shop_id is not None else None, "archive": bool(archive)}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                params: dict[str, Any] = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "date_type": 1,  # 0=修改时间, 1=创建时间, 2=确认时间
                    "is_get_total": False,
                    "archive": bool(archive),
                }
                if shop_id is not None:
                    params["shop_id"] = int(shop_id)
                payload = await jst_api_call_with_page_retry("/open/refund/single/query", params)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                sale_rows = []
                item_rows = []
                for sale in datas:
                    if not isinstance(sale, dict):
                        continue
                    sale_rows.append(
                        {
                            "as_id": int(sale.get("as_id") or 0),
                            "outer_as_id": str(sale.get("outer_as_id") or ""),
                            "o_id": to_int(sale.get("o_id")),
                            "so_id": str(sale.get("so_id") or ""),
                            "type": str(sale.get("type") or ""),
                            "created": parse_datetime(sale.get("created")),
                            "modified": parse_datetime(sale.get("modified")),
                            "as_date": parse_datetime(sale.get("as_date")),
                            "status": str(sale.get("status") or ""),
                            "shop_status": str(sale.get("shop_status") or ""),
                            "remark": str(sale.get("remark") or ""),
                            "question_type": str(sale.get("question_type") or ""),
                            "warehouse": str(sale.get("warehouse") or ""),
                            "refund": sale.get("refund", None),
                            "payment": sale.get("payment", None),
                            "free_amount": sale.get("free_amount", None),
                            "good_status": str(sale.get("good_status") or ""),
                            "node": str(sale.get("node") or ""),
                            "order_status": str(sale.get("order_status") or ""),
                            "shop_id": to_int(sale.get("shop_id")),
                            "logistics_company": str(sale.get("logistics_company") or ""),
                            "l_id": str(sale.get("l_id") or ""),
                            "wh_id": to_int(sale.get("wh_id")),
                            "wms_co_id": to_int(sale.get("wms_co_id")),
                            "confirm_date": parse_datetime(sale.get("confirm_date")),
                            "freight": sale.get("freight", None),
                            "drp_co_id_from": to_int(sale.get("drp_co_id_from")),
                            "drp_co_id_to": to_int(sale.get("drp_co_id_to")),
                            "drp_co_name": str(sale.get("drp_co_name") or ""),
                            "receiver_mobile": str(sale.get("receiver_mobile") or ""),
                            "receiver_name": str(sale.get("receiver_name") or ""),
                            "shop_buyer_id": str(sale.get("shop_buyer_id") or ""),
                            "labels": str(sale.get("labels") or ""),
                            "ts": to_int(sale.get("ts")),
                            "raw_json": json.dumps(sale, ensure_ascii=False),
                        }
                    )
                    for item in sale.get("items") or []:
                        if not isinstance(item, dict):
                            continue
                        item_rows.append(
                            {
                                "asi_id": int(item.get("asi_id") or 0),
                                "as_id": int(sale.get("as_id") or 0),
                                "sku_id": str(item.get("sku_id") or ""),
                                "qty": to_int(item.get("qty")),
                                "r_qty": to_int(item.get("r_qty")),
                                "defective_qty": to_int(item.get("defective_qty")),
                                "price": item.get("price", None),
                                "amount": item.get("amount", None),
                                "name": str(item.get("name") or ""),
                                "pic": str(item.get("pic") or ""),
                                "type": str(item.get("type") or ""),
                                "properties_value": str(item.get("properties_value") or ""),
                                "outer_oi_id": str(item.get("outer_oi_id") or ""),
                                "sku_type": str(item.get("sku_type") or ""),
                                "recieve_date": parse_datetime(item.get("recieve_date")),
                                "combine_sku_id": str(item.get("combine_sku_id") or ""),
                                "shop_sku_id": str(item.get("shop_sku_id") or ""),
                                "i_id": str(item.get("i_id") or ""),
                                "remark": str(item.get("remark") or ""),
                                "raw_so_id": str(item.get("raw_so_id") or ""),
                                "raw_json": json.dumps(item, ensure_ascii=False),
                            }
                        )
                with session_scope() as session:
                    total_upsert += upsert_aftersales(session, sale_rows)
                    total_upsert += upsert_aftersale_items(session, item_rows)
                    ck = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                    ck.last_error = None

                has_next = bool(data.get("has_next"))
                if not has_next:
                    with session_scope() as session:
                        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                        checkpoint.cursor_datetime = end_dt
                        checkpoint.last_success_at = checkpoint.updated_at
                        checkpoint.last_error = None
                    break
                page_index += 1
                await asyncio.sleep(0)

            if not ok:
                break
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(INTER_SLICE_SLEEP)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        if not ok:
            checkpoint.last_error = last_error
        else:
            checkpoint.last_error = None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "dimension": dimension,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_order_action_logs(
    action_name: str = "",
    o_id: int | None = None,
    page_size: int = 200,
    max_pages: int = 5000,
) -> dict[str, Any]:
    resource = "order_action_log"
    dimension = {"action_name": str(action_name or ""), "o_id": int(o_id) if o_id is not None else None}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime

    now = datetime.now()
    window = timedelta(hours=23)
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0

    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                params: dict[str, Any] = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "action_name": str(action_name or ""),
                }
                if o_id is not None:
                    params["o_id"] = int(o_id)
                payload = await jst_api_call_with_page_retry("/open/order/action/query", params)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                rows = []
                for item in datas:
                    if not isinstance(item, dict):
                        continue
                    rows.append(
                        {
                            "oa_id": int(item.get("oa_id") or 0),
                            "o_id": int(item.get("o_id") or 0),
                            "name": str(item.get("name") or ""),
                            "remark": str(item.get("remark") or ""),
                            "created": parse_datetime(item.get("created")),
                            "creator_name": str(item.get("creator_name") or ""),
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                with session_scope() as session:
                    total_upsert += upsert_order_action_logs(session, rows)

                has_next = bool(data.get("has_next"))
                if not has_next:
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        if not ok:
            checkpoint.last_error = last_error
        else:
            checkpoint.last_error = None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "dimension": dimension,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_inventory_counts(
    owner_co_id: int | None = None,
    status: str = "",
    page_size: int = 500,
    max_pages: int = 5000,
    window_days: int = 7,
    start_datetime: str | None = None,
) -> dict[str, Any]:
    resource = "inventory_count"
    dimension = {"owner_co_id": int(owner_co_id) if owner_co_id is not None else None, "status": str(status or "")}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime

    now = datetime.now()
    window = timedelta(days=max(1, int(window_days)))
    if start_datetime:
        parsed = parse_datetime(start_datetime)
        if parsed is not None:
            start_dt = parsed
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0

    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                params: dict[str, Any] = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                }
                if owner_co_id is not None:
                    params["owner_co_id"] = int(owner_co_id)
                if status:
                    params["status"] = str(status)
                payload = await jst_api_call_with_page_retry("/open/inventory/count/query", params)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                header_rows = []
                item_rows = []
                for doc in datas:
                    if not isinstance(doc, dict):
                        continue
                    f_status = str(doc.get("f_status") or "")
                    lock_wh_id = to_int(doc.get("lock_wh_id"))
                    lock_wh_name = str(doc.get("lock_wh_name") or "")
                    labels = str(doc.get("labels") or "")
                    items = doc.get("items") or []
                    if items and isinstance(items, list):
                        first_item = items[0] if items else None
                        if isinstance(first_item, dict):
                            f_status = f_status or str(first_item.get("f_status") or "")
                            lock_wh_id = lock_wh_id if lock_wh_id is not None else to_int(first_item.get("lock_wh_id"))
                            lock_wh_name = lock_wh_name or str(first_item.get("lock_wh_name") or "")
                            labels = labels or str(first_item.get("labels") or "")

                    header_rows.append(
                        {
                            "io_id": int(doc.get("io_id") or 0),
                            "type": str(doc.get("type") or ""),
                            "io_date": parse_datetime(doc.get("io_date")),
                            "status": str(doc.get("status") or ""),
                            "warehouse": str(doc.get("warehouse") or ""),
                            "creator_name": str(doc.get("creator_name") or ""),
                            "remark": str(doc.get("remark") or ""),
                            "wh_id": to_int(doc.get("wh_id")),
                            "wms_co_id": to_int(doc.get("wms_co_id")),
                            "modified": parse_datetime(doc.get("modified")),
                            "f_status": f_status,
                            "lock_wh_id": lock_wh_id,
                            "lock_wh_name": lock_wh_name,
                            "labels": labels,
                            "raw_json": json.dumps(doc, ensure_ascii=False),
                        }
                    )
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        item_rows.append(
                            {
                                "ioi_id": int(item.get("ioi_id") or 0),
                                "io_id": int(doc.get("io_id") or 0),
                                "sku_id": str(item.get("sku_id") or ""),
                                "i_id": str(item.get("i_id") or ""),
                                "name": str(item.get("name") or ""),
                                "properties_value": str(item.get("properties_value") or ""),
                                "r_qty": to_int(item.get("r_qty")),
                                "qty": to_int(item.get("qty")),
                                "batch_id": str(item.get("batch_id") or ""),
                                "product_date": parse_datetime(item.get("product_date")),
                                "supplier_id": to_int(item.get("supplier_id")),
                                "expiration_date": parse_datetime(item.get("expiration_date")),
                                "raw_json": json.dumps(item, ensure_ascii=False),
                            }
                        )

                with session_scope() as session:
                    total_upsert += upsert_inventory_counts(session, header_rows)
                    total_upsert += upsert_inventory_count_items(session, item_rows)

                has_next = bool(data.get("has_next"))
                if not has_next:
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        if not ok:
            checkpoint.last_error = last_error
        else:
            checkpoint.last_error = None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "dimension": dimension,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_pack_inventory(
    wms_co_id: int | None = None,
    owner_co_id: int | None = None,
    pack_type: str = "",
    is_load_all_wms: bool = False,
    page_size: int = 500,
    max_pages: int = 5000,
) -> dict[str, Any]:
    resource = "pack_inventory"
    dimension = {
        "wms_co_id": int(wms_co_id) if wms_co_id is not None else None,
        "owner_co_id": int(owner_co_id) if owner_co_id is not None else None,
        "pack_type": str(pack_type or ""),
        "is_load_all_wms": bool(is_load_all_wms),
    }
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="id_cursor")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        last_id = int(checkpoint.cursor_ts or 0)

    page_index = 1
    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    max_seen_id = None
    try:
        while page_index <= max_pages:
            params: dict[str, Any] = {
                "page_index": int(page_index),
                "page_size": int(page_size),
                "is_load_all_wms": bool(is_load_all_wms),
            }
            if wms_co_id is not None:
                params["wms_co_id"] = int(wms_co_id)
            if owner_co_id is not None:
                params["owner_co_id"] = int(owner_co_id)
            if pack_type:
                params["pack_type"] = str(pack_type)
            if last_id > 0:
                params["pack_item_id_begin"] = int(last_id)
            payload = await jst_api_call_with_page_retry("/open/webapi/wmsapi/pack/pagequerypackanditems", params)
            api_calls += 1
            if payload.get("code") != 0:
                ok = False
                last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                break
            data = payload.get("data") or {}
            items = data.get("data") or []
            rows = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                pid = to_int(item.get("pack_item_id"))
                if pid is not None:
                    max_seen_id = pid if max_seen_id is None else max(max_seen_id, pid)
                rows.append(
                    {
                        "pack_item_id": int(pid or 0),
                        "pack_id": str(item.get("pack_id") or ""),
                        "wh_id": to_int(item.get("wh_id")),
                        "pack_type": str(item.get("pack_type") or ""),
                        "bin": str(item.get("bin") or ""),
                        "bin_group": str(item.get("bin_group") or ""),
                        "sku_id": str(item.get("sku_id") or ""),
                        "qty": item.get("qty", None),
                        "batch_id": str(item.get("batch_id") or ""),
                        "supplier_id": to_int(item.get("supplier_id")),
                        "produced_date": parse_datetime(item.get("produced_date")),
                        "expiration_date": parse_datetime(item.get("expiration_date")),
                        "wms_co_id": to_int(item.get("wms_co_id")),
                        "msg": str(item.get("msg") or ""),
                        "request_id": str(item.get("request_id") or ""),
                        "raw_json": json.dumps(item, ensure_ascii=False),
                    }
                )
            with session_scope() as session:
                total_upsert += upsert_pack_inventory(session, rows)
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="id_cursor")
                if max_seen_id is not None and max_seen_id > int(checkpoint.cursor_ts or 0):
                    checkpoint.cursor_ts = int(max_seen_id)
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
                last_id = int(checkpoint.cursor_ts or 0)

            has_next = bool(data.get("has_next"))
            if not has_next:
                break
            page_index += 1
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, page_index, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="id_cursor")
        if not ok:
            checkpoint.last_error = last_error
        else:
            checkpoint.last_error = None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "dimension": dimension,
        "page_count": page_index,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_ts": max_seen_id,
    }


async def sync_outbounds(
    shop_id: int | None = None,
    wms_co_id: int | None = None,
    archive: bool = False,
    page_size: int = 500,
    max_pages: int = 5000,
    window_days: int = 7,
    start_datetime: str | None = None,
) -> dict[str, Any]:
    resource = "outbound"
    dimension = {
        "shop_id": int(shop_id) if shop_id is not None else None,
        "wms_co_id": int(wms_co_id) if wms_co_id is not None else None,
        "archive": bool(archive),
    }
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                params: dict[str, Any] = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "is_get_total": False,
                    "archive": bool(archive),
                    "date_type": 2,  # 0=修改时间, 2=出库时间io_date
                }
                if shop_id is not None:
                    params["shop_id"] = int(shop_id)
                if wms_co_id is not None:
                    params["wms_co_id"] = int(wms_co_id)
                payload = await jst_api_call_with_page_retry("/open/orders/out/simple/query", params)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                header_rows = []
                item_rows = []
                for doc in datas:
                    if not isinstance(doc, dict):
                        continue
                    doc_ts = to_int(doc.get("ts"))
                    header_rows.append(
                        {
                            "io_id": int(doc.get("io_id") or 0),
                            "o_id": to_int(doc.get("o_id")),
                            "so_id": str(doc.get("so_id") or ""),
                            "shop_id": to_int(doc.get("shop_id")),
                            "co_id": to_int(doc.get("co_id")),
                            "created": parse_datetime(doc.get("created")),
                            "modified": parse_datetime(doc.get("modified")),
                            "status": str(doc.get("status") or ""),
                            "order_type": str(doc.get("order_type") or ""),
                            "invoice_title": str(doc.get("invoice_title") or ""),
                            "shop_buyer_id": str(doc.get("shop_buyer_id") or ""),
                            "open_id": str(doc.get("open_id") or ""),
                            "receiver_country": str(doc.get("receiver_country") or ""),
                            "receiver_state": str(doc.get("receiver_state") or ""),
                            "receiver_city": str(doc.get("receiver_city") or ""),
                            "receiver_district": str(doc.get("receiver_district") or ""),
                            "receiver_town": str(doc.get("receiver_town") or ""),
                            "receiver_address": str(doc.get("receiver_address") or ""),
                            "receiver_name": str(doc.get("receiver_name") or ""),
                            "receiver_phone": str(doc.get("receiver_phone") or ""),
                            "receiver_mobile": str(doc.get("receiver_mobile") or ""),
                            "buyer_message": str(doc.get("buyer_message") or ""),
                            "remark": str(doc.get("remark") or ""),
                            "is_cod": bool(doc.get("is_cod") or False),
                            "pay_amount": doc.get("pay_amount", None),
                            "paid_amount": doc.get("paid_amount", None),
                            "free_amount": doc.get("free_amount", None),
                            "freight": doc.get("freight", None),
                            "first_freight": doc.get("first_freight", None),
                            "outerwms_freight": doc.get("outerwms_freight", None),
                            "weight": doc.get("weight", None),
                            "f_weight": doc.get("f_weight", None),
                            "f_volume": str(doc.get("f_volume") or ""),
                            "l_id": str(doc.get("l_id") or ""),
                            "lc_id": str(doc.get("lc_id") or ""),
                            "io_date": parse_datetime(doc.get("io_date")),
                            "stock_enabled": str(doc.get("stock_enabled") or ""),
                            "labels": str(doc.get("labels") or ""),
                            "wms_co_id": to_int(doc.get("wms_co_id")),
                            "owner_oid": str(doc.get("owner_oid") or ""),
                            "business_staff": str(doc.get("business_staff") or ""),
                            "currency": str(doc.get("currency") or ""),
                            "pay_date": parse_datetime(doc.get("pay_date")),
                            "logistics_company": str(doc.get("logistics_company") or ""),
                            "wave_id": to_int(doc.get("wave_id")),
                            "seller_flag": to_int(doc.get("seller_flag")),
                            "merge_so_id": str(doc.get("merge_so_id") or ""),
                            "node": str(doc.get("node") or ""),
                            "ts": doc_ts,
                            "raw_json": json.dumps(doc, ensure_ascii=False),
                        }
                    )
                    for item in doc.get("items") or []:
                        if not isinstance(item, dict):
                            continue
                        item_rows.append(
                            {
                                "io_i_id": int(item.get("ioi_id") or 0),
                                "io_id": int(doc.get("io_id") or 0),
                                "sku_id": str(item.get("sku_id") or ""),
                                "i_id": str(item.get("i_id") or ""),
                                "name": str(item.get("name") or ""),
                                "properties_value": str(item.get("properties_value") or ""),
                                "qty": item.get("qty", None),
                                "sale_price": item.get("sale_price", None),
                                "io_i_price": item.get("io_i_price", None),
                                "sale_amount": item.get("sale_amount", None),
                                "unit": str(item.get("unit") or ""),
                                "sale_base_price": item.get("sale_base_price", None),
                                "combine_sku_id": str(item.get("combine_sku_id") or ""),
                                "is_gift": bool(item.get("is_gift") or False),
                                "outer_io_id": str(item.get("outer_io_id") or ""),
                                "raw_so_id": str(item.get("raw_so_id") or ""),
                                "batch_id": str(item.get("batch_id") or ""),
                                "product_date": parse_datetime(item.get("product_date")),
                                "supplier_id": to_int(item.get("supplier_id")),
                                "supplier_name": str(item.get("supplier_name") or ""),
                                "expiration_date": parse_datetime(item.get("expiration_date")),
                                "raw_json": json.dumps(item, ensure_ascii=False),
                            }
                        )
                with session_scope() as session:
                    total_upsert += upsert_outbounds(session, header_rows)
                    total_upsert += upsert_outbound_items(session, item_rows)
                    ck = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                    ck.last_error = None

                has_next = bool(data.get("has_next"))
                if not has_next:
                    with session_scope() as session:
                        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                        checkpoint.cursor_datetime = end_dt
                        checkpoint.last_success_at = checkpoint.updated_at
                        checkpoint.last_error = None
                    break
                page_index += 1
                await asyncio.sleep(0)

            if not ok:
                break
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(INTER_SLICE_SLEEP)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        if not ok:
            checkpoint.last_error = last_error
        else:
            checkpoint.last_error = None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "dimension": dimension,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_purchaseouts(
    owner_co_id: int | None = None,
    status: str = "",
    page_size: int = 500,
    max_pages: int = 5000,
    window_days: int = 7,
    start_datetime: str | None = None,
) -> dict[str, Any]:
    resource = "purchaseout"
    dimension = {"owner_co_id": int(owner_co_id) if owner_co_id is not None else None, "status": str(status or "")}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime

    now = datetime.now()
    window = timedelta(days=max(1, int(window_days)))
    if start_datetime:
        parsed = parse_datetime(start_datetime)
        if parsed is not None:
            start_dt = parsed
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0

    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                params: dict[str, Any] = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "date_type": 2,  # 0=修改时间, 2=出入库时间
                }
                if owner_co_id is not None:
                    params["owner_co_id"] = int(owner_co_id)
                if status:
                    params["status"] = str(status)
                payload = await jst_api_call_with_page_retry("/open/purchaseout/query", params)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                header_rows = []
                item_rows = []
                for doc in datas:
                    if not isinstance(doc, dict):
                        continue
                    header_rows.append(
                        {
                            "io_id": int(doc.get("io_id") or 0),
                            "io_date": parse_datetime(doc.get("io_date")),
                            "created_po_id": to_int(doc.get("created_po_id")),
                            "status": str(doc.get("status") or ""),
                            "so_id": str(doc.get("so_id") or ""),
                            "f_status": str(doc.get("f_status") or ""),
                            "warehouse": str(doc.get("warehouse") or ""),
                            "receiver_name": str(doc.get("receiver_name") or ""),
                            "receiver_mobile": str(doc.get("receiver_mobile") or ""),
                            "receiver_state": str(doc.get("receiver_state") or ""),
                            "receiver_city": str(doc.get("receiver_city") or ""),
                            "receiver_district": str(doc.get("receiver_district") or ""),
                            "receiver_address": str(doc.get("receiver_address") or ""),
                            "wh_id": to_int(doc.get("wh_id")),
                            "remark": str(doc.get("remark") or ""),
                            "modified": parse_datetime(doc.get("modified")),
                            "po_id": to_int(doc.get("po_id")),
                            "wms_co_id": str(doc.get("wms_co_id") or ""),
                            "seller_id": to_int(doc.get("seller_id")),
                            "seller_name": str(doc.get("seller_name") or ""),
                            "labels": str(doc.get("labels") or ""),
                            "wave_id": to_int(doc.get("wave_id")),
                            "logistics_company": str(doc.get("logistics_company") or ""),
                            "free_amount": doc.get("free_amount", None),
                            "lc_id": str(doc.get("lc_id") or ""),
                            "l_id": str(doc.get("l_id") or ""),
                            "archived": parse_datetime(doc.get("archived")),
                            "creator_name": str(doc.get("creator_name") or ""),
                            "lock_wh_id": to_int(doc.get("lock_wh_id")),
                            "lock_wh_name": str(doc.get("lock_wh_name") or ""),
                            "out_io_id": str(doc.get("out_io_id") or ""),
                            "raw_json": json.dumps(doc, ensure_ascii=False),
                        }
                    )
                    for item in doc.get("items") or []:
                        if not isinstance(item, dict):
                            continue
                        item_rows.append(
                            {
                                "ioi_id": int(item.get("ioi_id") or 0),
                                "io_id": int(doc.get("io_id") or 0),
                                "sku_id": str(item.get("sku_id") or ""),
                                "name": str(item.get("name") or ""),
                                "properties_value": str(item.get("properties_value") or ""),
                                "tax_rate": item.get("tax_rate", None),
                                "qty": item.get("qty", None),
                                "cost_price": item.get("cost_price", None),
                                "cost_amount": item.get("cost_amount", None),
                                "i_id": str(item.get("i_id") or ""),
                                "remark": str(item.get("remark") or ""),
                                "co_id": to_int(item.get("co_id")),
                                "batch_no": str(item.get("batch_no") or ""),
                                "raw_json": json.dumps(item, ensure_ascii=False),
                            }
                        )

                with session_scope() as session:
                    total_upsert += upsert_purchaseouts(session, header_rows)
                    total_upsert += upsert_purchaseout_items(session, item_rows)

                has_next = bool(data.get("has_next"))
                if not has_next:
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        if not ok:
            checkpoint.last_error = last_error
        else:
            checkpoint.last_error = None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "dimension": dimension,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_purchaseins(
    owner_co_id: int | None = None,
    wms_co_id: int | None = None,
    page_size: int = 500,
    max_pages: int = 5000,
    window_days: int = 7,
    start_datetime: str | None = None,
) -> dict[str, Any]:
    resource = "purchasein"
    dimension = {"owner_co_id": int(owner_co_id) if owner_co_id is not None else None, "wms_co_id": int(wms_co_id) if wms_co_id is not None else None}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                params: dict[str, Any] = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "is_get_total": False,
                    "date_type": 2,  # 0=修改时间, 2=入库时间io_date
                }
                if owner_co_id is not None:
                    params["owner_co_id"] = int(owner_co_id)
                if wms_co_id is not None:
                    params["wms_co_id"] = int(wms_co_id)
                payload = await jst_api_call_with_page_retry("/open/webapi/wmsapi/purchasein/purchaseinquery", params)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                header_rows = []
                item_rows = []
                for doc in datas:
                    if not isinstance(doc, dict):
                        continue
                    items = doc.get("items") or []
                    max_modified = None
                    inferred_wms_co_id = None
                    if isinstance(items, list):
                        for it in items:
                            if not isinstance(it, dict):
                                continue
                            m = parse_datetime(it.get("modified"))
                            if m is not None:
                                max_modified = m if max_modified is None else max(max_modified, m)
                            if inferred_wms_co_id is None:
                                inferred_wms_co_id = to_int(it.get("wms_co_id"))

                    header_rows.append(
                        {
                            "io_id": int(doc.get("io_id") or 0),
                            "po_id": to_int(doc.get("po_id")),
                            "io_date": parse_datetime(doc.get("io_date")),
                            "warehouse": str(doc.get("warehouse") or ""),
                            "type": str(doc.get("type") or ""),
                            "tax_rate": doc.get("tax_rate", None),
                            "remark": str(doc.get("remark") or ""),
                            "labels": str(doc.get("labels") or ""),
                            "archived": parse_datetime(doc.get("archived")),
                            "merge_so_id": str(doc.get("merge_so_id") or ""),
                            "wms_co_id": inferred_wms_co_id if inferred_wms_co_id is not None else wms_co_id,
                            "modified": max_modified,
                            "raw_json": json.dumps(doc, ensure_ascii=False),
                        }
                    )
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        item_rows.append(
                            {
                                "io_i_id": int(item.get("ioi_id") or 0),
                                "io_id": int(doc.get("io_id") or 0),
                                "sku_id": str(item.get("sku_id") or ""),
                                "i_id": str(item.get("i_id") or ""),
                                "unit": str(item.get("unit") or ""),
                                "name": str(item.get("name") or ""),
                                "qty": item.get("qty", None),
                                "cost_price": item.get("cost_price", None),
                                "cost_amount": item.get("cost_amount", None),
                                "remark": str(item.get("remark") or ""),
                                "batch_no": str(item.get("batch_no") or ""),
                                "tax_rate": to_int(item.get("tax_rate")),
                                "properties_value": str(item.get("properties_value") or ""),
                                "wms_co_id": to_int(item.get("wms_co_id")),
                                "wh_id": str(item.get("wh_id") or ""),
                                "so_id": str(item.get("so_id") or ""),
                                "modified": parse_datetime(item.get("modified")),
                                "f_status": str(item.get("f_status") or ""),
                                "status": str(item.get("status") or ""),
                                "out_io_id": str(item.get("out_io_id") or ""),
                                "ts": to_int(item.get("ts")),
                                "lock_wh_id": to_int(item.get("lock_wh_id")),
                                "extend_remark": str(item.get("extend_remark") or ""),
                                "l_id": str(item.get("l_id") or ""),
                                "logistics_company": str(item.get("logistics_company") or ""),
                                "raw_json": json.dumps(item, ensure_ascii=False),
                            }
                        )

                with session_scope() as session:
                    total_upsert += upsert_purchaseins(session, header_rows)
                    total_upsert += upsert_purchasein_items(session, item_rows)
                    ck = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                    ck.last_error = None

                has_next = bool(data.get("has_next"))
                if not has_next:
                    with session_scope() as session:
                        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                        checkpoint.cursor_datetime = end_dt
                        checkpoint.last_success_at = checkpoint.updated_at
                        checkpoint.last_error = None
                    break
                page_index += 1
                await asyncio.sleep(0)

            if not ok:
                break
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(INTER_SLICE_SLEEP)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        if not ok:
            checkpoint.last_error = last_error
        else:
            checkpoint.last_error = None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "dimension": dimension,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


def _extract_other_price(item: dict[str, Any], max_n: int) -> str:
    out: dict[str, Any] = {}
    for i in range(1, max_n + 1):
        key = f"other_price_{i}"
        if key in item:
            out[key] = item.get(key)
    return json.dumps(out, ensure_ascii=False)


def _extract_other_attr(item: dict[str, Any], max_n: int) -> str:
    out: dict[str, Any] = {}
    for i in range(1, max_n + 1):
        key = f"other_{i}"
        if key in item:
            out[key] = item.get(key)
    return json.dumps(out, ensure_ascii=False)


async def sync_shops(page_size: int = 500, max_pages: int = 5000) -> dict[str, Any]:
    resource = "shop"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        job = _create_job(session, resource, dimension, job_type="full")
        job_id = int(job.id)

    page_index = 1
    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    try:
        while page_index <= max_pages:
            payload = await jst_api_call_with_page_retry("/open/shops/query", {"page_index": int(page_index), "page_size": int(page_size)})
            api_calls += 1
            if payload.get("code") != 0:
                ok = False
                last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                break
            data = payload.get("data") or {}
            datas = data.get("datas") or []
            rows = []
            for item in datas:
                if not isinstance(item, dict):
                    continue
                rows.append(
                    {
                        "shop_id": int(item.get("shop_id") or 0),
                        "shop_name": str(item.get("shop_name") or ""),
                        "co_id": to_int(item.get("co_id")),
                        "shop_site": str(item.get("shop_site") or ""),
                        "shop_url": str(item.get("shop_url") or ""),
                        "created": parse_datetime(item.get("created")),
                        "nick": str(item.get("nick") or ""),
                        "session_expired": parse_datetime(item.get("session_expired")),
                        "session_uid": str(item.get("session_uid") or ""),
                        "short_name": str(item.get("short_name") or ""),
                        "group_id": to_int(item.get("group_id")),
                        "group_name": str(item.get("group_name") or ""),
                        "session_status": to_int(item.get("session_status")),
                        "raw_json": json.dumps(item, ensure_ascii=False),
                    }
                )
            with session_scope() as session:
                total_upsert += upsert_shops(session, rows)
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
                checkpoint.cursor_datetime = datetime.now()
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            if not bool(data.get("has_next")):
                break
            page_index += 1
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, page_index, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "page_count": page_index,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_company_users(page_size: int = 500, max_pages: int = 2000) -> dict[str, Any]:
    resource = "company_user"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        job = _create_job(session, resource, dimension, job_type="full")
        job_id = int(job.id)

    current_page = 1
    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    try:
        while current_page <= max_pages:
            payload = await jst_api_call_with_page_retry(
                "/open/webapi/userapi/company/getcompanyusers",
                {"current_page": int(current_page), "page_size": int(page_size), "page_action": 0, "version": 2},
            )
            api_calls += 1
            if payload.get("code") not in (0, "0", None):
                ok = False
                last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                break
            data = payload.get("data") or {}
            datas = data.get("datas") or []
            rows = []
            for item in datas:
                if not isinstance(item, dict):
                    continue
                ug_names = item.get("ug_names") or []
                rows.append(
                    {
                        "u_id": int(item.get("u_id") or 0),
                        "name": str(item.get("name") or ""),
                        "enabled": str(item.get("enabled") or ""),
                        "created": parse_datetime(item.get("created")),
                        "modified": parse_datetime(item.get("modified")),
                        "last_login_time": parse_datetime(item.get("last_login_time")),
                        "ug_names_json": json.dumps(ug_names if isinstance(ug_names, list) else [], ensure_ascii=False),
                        "ug_ids": str(item.get("ug_ids") or ""),
                        "roles": str(item.get("roles") or ""),
                        "role_ids": str(item.get("roleIds") or item.get("role_ids") or ""),
                        "pwd_modified": parse_datetime(item.get("pwd_modified")),
                        "remark": str(item.get("remark") or ""),
                        "emp_id": str(item.get("empId") or item.get("emp_id") or ""),
                        "creator": str(item.get("creator") or ""),
                        "modifier": str(item.get("modifier") or ""),
                        "raw_json": json.dumps(item, ensure_ascii=False),
                    }
                )
            with session_scope() as session:
                total_upsert += upsert_company_users(session, rows)
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
                checkpoint.cursor_datetime = datetime.now()
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None

            pages = to_int(data.get("pages")) or 0
            if pages and current_page >= pages:
                break
            if not pages and not datas:
                break
            current_page += 1
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, current_page, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "page_count": current_page,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_wms_partners(page_size: int = 500, max_pages: int = 2000) -> dict[str, Any]:
    resource = "wms_partner"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        job = _create_job(session, resource, dimension, job_type="full")
        job_id = int(job.id)

    page_index = 1
    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    try:
        while page_index <= max_pages:
            payload = await jst_api_call_with_page_retry("/open/wms/partner/query", {"page_index": int(page_index), "page_size": int(page_size)})
            api_calls += 1
            if payload.get("code") != 0:
                ok = False
                last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                break
            data = payload.get("data") or {}
            datas = data.get("datas") or []
            rows = []
            for item in datas:
                if not isinstance(item, dict):
                    continue
                rows.append(
                    {
                        "wms_co_id": int(item.get("wms_co_id") or 0),
                        "name": str(item.get("name") or ""),
                        "co_id": to_int(item.get("co_id")),
                        "is_main": bool(item.get("is_main") or False),
                        "status": str(item.get("status") or ""),
                        "remark1": str(item.get("remark1") or ""),
                        "remark2": str(item.get("remark2") or ""),
                        "raw_json": json.dumps(item, ensure_ascii=False),
                    }
                )
            with session_scope() as session:
                total_upsert += upsert_wms_partners(session, rows)
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
                checkpoint.cursor_datetime = datetime.now()
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            if not bool(data.get("has_next")):
                break
            page_index += 1
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, page_index, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "page_count": page_index,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_logistics_companies(wms_co_id: int | None = None, page_size: int = 500, max_pages: int = 5000) -> dict[str, Any]:
    resource = "logistics_company"
    dimension = {"wms_co_id": int(wms_co_id) if wms_co_id is not None else None}
    job_id = None
    with session_scope() as session:
        _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        job = _create_job(session, resource, dimension, job_type="full")
        job_id = int(job.id)

    page_index = 1
    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    try:
        while page_index <= max_pages:
            params: dict[str, Any] = {
                "page_index": int(page_index),
                "page_size": int(page_size),
            }
            if wms_co_id is not None:
                params["wms_co_id"] = int(wms_co_id)
            payload = await jst_api_call_with_page_retry("/open/logisticscompany/query", params)
            api_calls += 1
            if payload.get("code") != 0:
                ok = False
                last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                break
            data = payload.get("data") or {}
            datas = data.get("datas") or []
            rows = []
            for item in datas:
                if not isinstance(item, dict):
                    continue
                rows.append(
                    {
                        "lc_id": str(item.get("lc_id") or ""),
                        "lc_name": str(item.get("lc_name") or ""),
                        "modified": parse_datetime(item.get("modified")),
                        "wms_co_id": int(wms_co_id) if wms_co_id is not None else None,
                        "raw_json": json.dumps(item, ensure_ascii=False),
                    }
                )
            with session_scope() as session:
                total_upsert += upsert_logistics_companies(session, rows)
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
                checkpoint.cursor_datetime = datetime.now()
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            if not bool(data.get("has_next")):
                break
            page_index += 1
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, page_index, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "dimension": dimension,
        "page_count": page_index,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_drp_partners(partner_type: str, page_size: int = 500, max_pages: int = 2000) -> dict[str, Any]:
    partner_type = (partner_type or "").strip().lower()
    if partner_type not in {"supplier", "channel"}:
        return {"ok": False, "error": f"unsupported partner_type: {partner_type}"}

    resource = f"drp_{partner_type}"
    dimension: dict[str, Any] = {"partner_type": partner_type}
    job_id = None
    with session_scope() as session:
        _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        job = _create_job(session, resource, dimension, job_type="full")
        job_id = int(job.id)

    page_num = 1
    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    endpoint = (
        "/open/api/drp/inneropen/partner/channel/querymysupplier"
        if partner_type == "supplier"
        else "/open/api/drp/inneropen/partner/supplier/querymychannel"
    )
    list_key = "supplier_vos" if partner_type == "supplier" else "channel_vos"
    try:
        while page_num <= max_pages:
            payload = await jst_api_call_with_page_retry(endpoint, {"page_num": int(page_num), "page_size": int(page_size)})
            api_calls += 1
            if payload.get("code") not in (0, "0", None):
                ok = False
                last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                break
            data = payload.get("data") or {}
            total = to_int(data.get("total")) or 0
            items = data.get(list_key) or []
            rows = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                partner_co_id = str(item.get("supplier_co_id") or item.get("channel_co_id") or "")
                rows.append(
                    {
                        "partner_type": partner_type,
                        "status": to_int(item.get("status")),
                        "co_name": str(item.get("co_name") or ""),
                        "partner_co_id": partner_co_id,
                        "apply_time": parse_datetime(item.get("apply_time")),
                        "confirm_time": parse_datetime(item.get("confirm_time")),
                        "bill_name": str(item.get("bill_name") or ""),
                        "contact_name": str(item.get("contact_name") or ""),
                        "contact_phone": str(item.get("contact_phone") or ""),
                        "supplier_remark": str(item.get("supplier_remark") or ""),
                        "supplier_salesman_name": str(item.get("supplier_salesman_name") or ""),
                        "dis_level": to_int(item.get("dis_level")),
                        "updated": parse_datetime(item.get("updated")),
                        "raw_json": json.dumps(item, ensure_ascii=False),
                    }
                )
            with session_scope() as session:
                total_upsert += upsert_drp_partners(session, rows)
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
                checkpoint.cursor_datetime = datetime.now()
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None

            if total and page_num * page_size >= total:
                break
            if not total and not items:
                break
            page_num += 1
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, page_num, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "dimension": dimension,
        "page_count": page_num,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_categories(page_size: int = 500, max_pages: int = 5000) -> dict[str, Any]:
    resource = "category"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        job = _create_job(session, resource, dimension, job_type="full")
        job_id = int(job.id)

    page_index = 1
    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    try:
        while page_index <= max_pages:
            payload = await jst_api_call_with_page_retry(
                "/open/category/query",
                {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                },
            )
            api_calls += 1
            if payload.get("code") != 0:
                ok = False
                last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                break
            data = payload.get("data") or {}
            datas = data.get("datas") or []
            rows = []
            for item in datas:
                if not isinstance(item, dict):
                    continue
                rows.append(
                    {
                        "c_id": int(item.get("c_id") or 0),
                        "parent_c_id": to_int(item.get("parent_c_id")),
                        "name": str(item.get("name") or item.get("c_name") or ""),
                        "sort": to_int(item.get("sort")),
                        "is_pv": bool(item.get("is_pv") or False),
                        "pv_names_json": json.dumps(item.get("pv_names") or [], ensure_ascii=False),
                        "enable": bool(item.get("enable") if item.get("enable") is not None else True),
                        "modified": parse_datetime(item.get("modified")),
                        "raw_json": json.dumps(item, ensure_ascii=False),
                    }
                )
            with session_scope() as session:
                total_upsert += upsert_categories(session, rows)
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
                checkpoint.cursor_datetime = datetime.now()
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            if not bool(data.get("has_next")):
                break
            page_index += 1
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, page_index, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "page_count": page_index,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_skus(page_size: int = 500, max_pages: int = 5000, load_sku_bin: bool = True) -> dict[str, Any]:
    resource = "sku"
    dimension = {"load_sku_bin": bool(load_sku_bin)}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime

    now = datetime.now()
    window = timedelta(days=7)
    if start_dt is None:
        start_dt = datetime(2015, 1, 1)  # 首次同步从 2015 年开始，覆盖全量
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                payload = await jst_api_call_with_page_retry(
                    "/open/sku/query",
                    {
                        "page_index": int(page_index),
                        "page_size": int(page_size),
                        "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "date_field": "modified",
                        "loadSkuBin": bool(load_sku_bin),
                    },
                )
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                rows = []
                for item in datas:
                    if not isinstance(item, dict):
                        continue
                    other_bin = item.get("other_bin")
                    rows.append(
                        {
                            "sku_id": str(item.get("sku_id") or ""),
                            "i_id": str(item.get("i_id") or ""),
                            "name": str(item.get("name") or ""),
                            "short_name": str(item.get("short_name") or ""),
                            "sale_price": item.get("sale_price", None),
                            "cost_price": item.get("cost_price", None),
                            "properties_value": str(item.get("properties_value") or ""),
                            "color": str(item.get("color") or ""),
                            "c_id": to_int(item.get("c_id")),
                            "category": str(item.get("category") or ""),
                            "pic": str(item.get("pic") or ""),
                            "pic_big": str(item.get("pic_big") or ""),
                            "enabled": to_int(item.get("enabled")),
                            "weight": item.get("weight", None),
                            "market_price": item.get("market_price", None),
                            "brand": str(item.get("brand") or ""),
                            "supplier_id": str(item.get("supplier_id") or ""),
                            "supplier_name": str(item.get("supplier_name") or ""),
                            "modified": parse_datetime(item.get("modified")),
                            "sku_code": str(item.get("sku_code") or ""),
                            "supplier_sku_id": str(item.get("supplier_sku_id") or ""),
                            "supplier_i_id": str(item.get("supplier_i_id") or ""),
                            "vc_name": str(item.get("vc_name") or ""),
                            "sku_type": str(item.get("sku_type") or ""),
                            "creator": to_int(item.get("creator")),
                            "created": parse_datetime(item.get("created")),
                            "remark": str(item.get("remark") or ""),
                            "item_type": str(item.get("item_type") or ""),
                            "stock_disabled": to_int(item.get("stock_disabled")),
                            "unit": str(item.get("unit") or ""),
                            "shelf_life": to_int(item.get("shelf_life")),
                            "labels": str(item.get("labels") or ""),
                            "production_licence": str(item.get("production_licence") or ""),
                            "l": item.get("l", None),
                            "w": item.get("w", None),
                            "h": item.get("h", None),
                            "is_series_number": bool(item.get("is_series_number") or False),
                            "batch_enabled": str(item.get("batch_enabled") or ""),
                            "autoid": to_int(item.get("autoid")),
                            "bin": str(item.get("bin") or ""),
                            "other_bin_json": json.dumps(other_bin if isinstance(other_bin, list) else [], ensure_ascii=False),
                            "min_qty": item.get("min_qty", None),
                            "max_qty": item.get("max_qty", None),
                            "overflow_qty": item.get("overflow_qty", None),
                            "pack_qty": item.get("pack_qty", None),
                            "pack_volume": item.get("pack_volume", None),
                            "other_price_json": _extract_other_price(item, 10),
                            "other_attr_json": _extract_other_attr(item, 10),
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                with session_scope() as session:
                    total_upsert += upsert_skus(session, rows)
                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "dimension": dimension,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_items(page_size: int = 500, max_pages: int = 5000) -> dict[str, Any]:
    resource = "item"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime

    now = datetime.now()
    window = timedelta(days=7)
    if start_dt is None:
        start_dt = datetime(2015, 1, 1)  # 首次同步从 2015 年开始，覆盖全量
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                payload = await jst_api_call_with_page_retry(
                    "/open/mall/item/query",
                    {
                        "page_index": int(page_index),
                        "page_size": int(page_size),
                        "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "date_field": "modified",
                        "only_item": True,
                    },
                )
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                rows = []
                for item in datas:
                    if not isinstance(item, dict):
                        continue
                    lwh_json = json.dumps(
                        {"l": item.get("l"), "w": item.get("w"), "h": item.get("h"), "l/w/h": item.get("l/w/h")},
                        ensure_ascii=False,
                    )
                    rows.append(
                        {
                            "i_id": str(item.get("i_id") or ""),
                            "co_id": to_int(item.get("co_id")),
                            "name": str(item.get("name") or ""),
                            "c_id": to_int(item.get("c_id")),
                            "c_name": str(item.get("c_name") or ""),
                            "s_price": item.get("s_price", None),
                            "c_price": item.get("c_price", None),
                            "remark": str(item.get("remark") or ""),
                            "pic": str(item.get("pic") or ""),
                            "created": parse_datetime(item.get("created")),
                            "modified": parse_datetime(item.get("modified")),
                            "brand": str(item.get("brand") or ""),
                            "weight": item.get("weight", None),
                            "market_price": str(item.get("market_price") or ""),
                            "vc_name": str(item.get("vc_name") or ""),
                            "item_type": str(item.get("item_type") or ""),
                            "lwh_json": lwh_json,
                            "shelf_life": to_int(item.get("shelf_life")),
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                with session_scope() as session:
                    total_upsert += upsert_items(session, rows)
                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_combine_skus(page_size: int = 500, max_pages: int = 5000) -> dict[str, Any]:
    resource = "combine_sku"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime

    now = datetime.now()
    window = timedelta(days=7)
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                payload = await jst_api_call_with_page_retry(
                    "/open/combine/sku/query",
                    {
                        "page_index": int(page_index),
                        "page_size": int(page_size),
                        "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    },
                )
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                sku_rows = []
                item_rows = []
                for sku in datas:
                    if not isinstance(sku, dict):
                        continue
                    sku_id = str(sku.get("sku_id") or "")
                    sku_rows.append(
                        {
                            "sku_id": sku_id,
                            "i_id": str(sku.get("i_id") or ""),
                            "name": str(sku.get("name") or ""),
                            "short_name": str(sku.get("short_name") or ""),
                            "vc_name": str(sku.get("vc_name") or ""),
                            "pic": str(sku.get("pic") or ""),
                            "properties_value": str(sku.get("properties_value") or ""),
                            "sale_price": sku.get("sale_price", None),
                            "weight": sku.get("weight", None),
                            "modified": parse_datetime(sku.get("modified")),
                            "created": parse_datetime(sku.get("created")),
                            "enty_sku_id": str(sku.get("enty_sku_id") or ""),
                            "labels": str(sku.get("labels") or ""),
                            "brand": str(sku.get("brand") or ""),
                            "cost_price": sku.get("cost_price", None),
                            "enabled": to_int(sku.get("enabled")),
                            "sku_code": str(sku.get("sku_code") or ""),
                            "other_price_json": _extract_other_price(sku, 5),
                            "other_attr_json": _extract_other_attr(sku, 5),
                            "lwh_volume_json": json.dumps(
                                {"l": sku.get("l"), "w": sku.get("w"), "h": sku.get("h"), "volume": sku.get("volume"), "l/w/h/volume": sku.get("l/w/h/volume")},
                                ensure_ascii=False,
                            ),
                            "item_type": str(sku.get("item_type") or ""),
                            "remark": str(sku.get("remark") or ""),
                            "sku_qty": to_int(sku.get("sku_qty")),
                            "raw_json": json.dumps(sku, ensure_ascii=False),
                        }
                    )
                    for sub in sku.get("items") or []:
                        if not isinstance(sub, dict):
                            continue
                        item_rows.append(
                            {
                                "combine_sku_id": str(sub.get("combine_sku_id") or sku_id),
                                "src_sku_id": str(sub.get("src_sku_id") or ""),
                                "qty": to_int(sub.get("qty")),
                                "sale_price": sub.get("sale_price", None),
                                "modified": parse_datetime(sub.get("modified")),
                                "raw_json": json.dumps(sub, ensure_ascii=False),
                            }
                        )
                with session_scope() as session:
                    total_upsert += upsert_combine_skus(session, sku_rows)
                    total_upsert += upsert_combine_sku_items(session, item_rows)
                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_skumaps(shop_id: int | None = None, page_size: int = 500, max_pages: int = 5000) -> dict[str, Any]:
    resource = "skumap"
    dimension = {"shop_id": int(shop_id) if shop_id is not None else None}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime

    now = datetime.now()
    window = timedelta(days=7)
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                params: dict[str, Any] = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                }
                if shop_id is not None:
                    params["shop_id"] = int(shop_id)
                payload = await jst_api_call_with_page_retry("/open/skumap/query", params)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                rows = []
                for item in datas:
                    if not isinstance(item, dict):
                        continue
                    rows.append(
                        {
                            "co_id": to_int(item.get("co_id")),
                            "shop_id": to_int(item.get("shop_id")),
                            "channel": str(item.get("channel") or ""),
                            "i_id": str(item.get("i_id") or ""),
                            "sku_id": str(item.get("sku_id") or ""),
                            "shop_i_id": str(item.get("shop_i_id") or ""),
                            "shop_sku_id": str(item.get("shop_sku_id") or ""),
                            "modified": parse_datetime(item.get("modified")),
                            "link_modified": parse_datetime(item.get("link_modified")),
                            "enabled": bool(item.get("enabled") or False),
                            "c_id": to_int(item.get("c_id")),
                            "raw_sku_id": str(item.get("raw_sku_id") or ""),
                            "shop_price": str(item.get("shop_price") or ""),
                            "name": str(item.get("name") or ""),
                            "properties_value": str(item.get("properties_value") or ""),
                            "pic": str(item.get("pic") or ""),
                            "created": parse_datetime(item.get("created")),
                            "shop_created": parse_datetime(item.get("shop_created")),
                            "pull_off_time": parse_datetime(item.get("pull_off_time")),
                            "outer_sku_code": str(item.get("outer_sku_code") or ""),
                            "type": to_int(item.get("type")),
                            "shop_qty": item.get("shop_qty", None),
                            "link_sku_id": str(item.get("link_sku_id") or ""),
                            "sale_price_min": item.get("sale_price_min", None) if "sale_price_min" in item else item.get("sale_price_min/max", None),
                            "sale_price_max": item.get("sale_price_max", None),
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                with session_scope() as session:
                    total_upsert += upsert_skumaps(session, rows)
                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "dimension": dimension,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_supplier_skus(page_size: int = 200, max_pages: int = 2000) -> dict[str, Any]:
    resource = "supplier_sku"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime

    now = datetime.now()
    window = timedelta(days=7)
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            current_page = 1
            while current_page <= max_pages:
                payload = await jst_api_call_with_page_retry(
                    "/open/webapi/itemapi/suppliersku/getsupplierskulist",
                    {
                        "current_page": int(current_page),
                        "page_size": int(page_size),
                        "begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    },
                )
                api_calls += 1
                if payload.get("code") not in (0, "0", None):
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                items = data.get("list") or []
                rows = []
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    rows.append(
                        {
                            "i_id": str(item.get("i_id") or ""),
                            "sku_id": str(item.get("sku_id") or ""),
                            "supplier_id": str(item.get("supplier_id") or ""),
                            "supplier_code": str(item.get("supplier_code") or ""),
                            "supplier_name": str(item.get("supplier_name") or ""),
                            "supplier_sku_id": str(item.get("supplier_sku_id") or ""),
                            "supplier_i_id": str(item.get("supplier_i_id") or ""),
                            "cost_price": item.get("cost_price", None),
                            "pack_qty": str(item.get("pack_qty") or ""),
                            "delivery_day": str(item.get("delivery_day") or ""),
                            "purchase_url": str(item.get("purchase_url") or ""),
                            "remark": str(item.get("remark") or ""),
                            "created": parse_datetime(item.get("created")),
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                with session_scope() as session:
                    total_upsert += upsert_supplier_skus(session, rows)

                page = data.get("page") or {}
                pages = to_int(page.get("pages")) or 0
                if pages and current_page >= pages:
                    break
                if not pages and not items:
                    break
                current_page += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_boms(page_size: int = 2000, max_pages: int = 2000) -> dict[str, Any]:
    resource = "bom"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime

    now = datetime.now()
    window = timedelta(days=7)
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            current_page = 1
            while current_page <= max_pages:
                payload = await jst_api_call_with_page_retry(
                    "/open/webapi/itemapi/bom/getskubompagelist",
                    {
                        "modified_start": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "page": {"current_page": int(current_page), "page_size": int(page_size)},
                    },
                )
                api_calls += 1
                if payload.get("code") not in (0, "0", None):
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                items = data.get("list") or []
                header_rows = []
                item_rows = []
                for doc in items:
                    if not isinstance(doc, dict):
                        continue
                    sku_id = str(doc.get("sku_id") or "")
                    best_modified = None
                    for node in (doc.get("boms") or []) + (doc.get("bom_minors") or []):
                        if isinstance(node, dict):
                            m = parse_datetime(node.get("modified"))
                            if m is not None:
                                best_modified = m if best_modified is None else max(best_modified, m)
                    header_rows.append(
                        {
                            "sku_id": sku_id,
                            "i_id": str(doc.get("i_id") or ""),
                            "modified": best_modified,
                            "raw_json": json.dumps(doc, ensure_ascii=False),
                        }
                    )
                    for node in doc.get("boms") or []:
                        if not isinstance(node, dict):
                            continue
                        item_rows.append(
                            {
                                "sku_id": sku_id,
                                "item_type": "major",
                                "outer_sku_id": str(node.get("outer_sku_id") or ""),
                                "map_outer_sku_id": str(node.get("map_outer_sku_id") or ""),
                                "map_sku_id": to_int(node.get("map_sku_id")),
                                "name": str(node.get("name") or ""),
                                "map_name": str(node.get("map_name") or ""),
                                "properties_value": str(node.get("properties_value") or ""),
                                "map_properties_value": str(node.get("map_properties_value") or ""),
                                "rm_qty": node.get("rm_qty", None),
                                "qty": None,
                                "modifier_name": str(node.get("modifier_name") or ""),
                                "modified": parse_datetime(node.get("modified")),
                                "raw_json": json.dumps(node, ensure_ascii=False),
                            }
                        )
                    for node in doc.get("bom_minors") or []:
                        if not isinstance(node, dict):
                            continue
                        item_rows.append(
                            {
                                "sku_id": sku_id,
                                "item_type": "minor",
                                "outer_sku_id": str(node.get("outer_sku_id") or ""),
                                "map_outer_sku_id": "",
                                "map_sku_id": None,
                                "name": str(node.get("name") or ""),
                                "map_name": "",
                                "properties_value": str(node.get("properties_value") or ""),
                                "map_properties_value": "",
                                "rm_qty": None,
                                "qty": node.get("qty", None),
                                "modifier_name": str(node.get("modifier_name") or ""),
                                "modified": parse_datetime(node.get("modified")),
                                "raw_json": json.dumps(node, ensure_ascii=False),
                            }
                        )
                with session_scope() as session:
                    total_upsert += upsert_bom_headers(session, header_rows)
                    total_upsert += upsert_bom_items(session, item_rows)

                page = data.get("page") or {}
                pages = to_int(page.get("pages")) or 0
                if pages and current_page >= pages:
                    break
                if not pages and not items:
                    break
                current_page += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_sku_history_cost_price(sku_ids: list[str], wms_co_ids: list[int] | None = None, get_way: str = "newest") -> dict[str, Any]:
    resource = "sku_history_cost_price"
    dimension = {"get_way": str(get_way or "newest")}
    if not sku_ids:
        return {"ok": False, "error": "sku_ids is required"}
    job_id = None
    with session_scope() as session:
        _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        job = _create_job(session, resource, dimension, job_type="full")
        job_id = int(job.id)

    api_calls = 0
    last_error = None
    ok = True
    total_upsert = 0
    try:
        payload = await jst_api_call_with_page_retry(
            "/open/webapi/itemapi/itemsku/gethistorycostpricev2",
            {
                "sku_ids": list(sku_ids),
                "wms_co_ids": list(wms_co_ids or []),
                "get_way": str(get_way or "newest"),
                "is_use_item_sku_cost_price": True,
            },
        )
        api_calls += 1
        if payload.get("code") not in (0, "0", None):
            ok = False
            last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
        else:
            data = payload.get("data") or {}
            maps = data.get("sku_history_cost_price_maps") or {}
            rows = []
            if isinstance(maps, dict):
                for wms_key, value in maps.items():
                    wms_id = to_int(wms_key)
                    raw = json.dumps(value, ensure_ascii=False)
                    if isinstance(value, dict):
                        for sku_id, history in value.items():
                            newest = None
                            if isinstance(history, list) and history:
                                first = history[0]
                                if isinstance(first, dict):
                                    newest = first.get("cost_price", None)
                            rows.append(
                                {
                                    "sku_id": str(sku_id or ""),
                                    "wms_co_id": wms_id,
                                    "get_way": str(get_way or "newest"),
                                    "newest_cost_price": newest,
                                    "cost_date": None,
                                    "raw_json": raw,
                                }
                            )
                    else:
                        rows.append(
                            {
                                "sku_id": "",
                                "wms_co_id": wms_id,
                                "get_way": str(get_way or "newest"),
                                "newest_cost_price": None,
                                "cost_date": None,
                                "raw_json": raw,
                            }
                        )
            with session_scope() as session:
                total_upsert += upsert_sku_history_cost_prices(session, rows)
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
                checkpoint.cursor_datetime = datetime.now()
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, 1, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_suppliers(page_size: int = 500, max_pages: int = 5000) -> dict[str, Any]:
    resource = "supplier"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        job = _create_job(session, resource, dimension, job_type="full")
        job_id = int(job.id)

    page_index = 1
    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    try:
        while page_index <= max_pages:
            payload = await jst_api_call_with_page_retry(
                "/open/supplier/query",
                {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                },
            )
            api_calls += 1
            if payload.get("code") != 0:
                ok = False
                last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                break
            data = payload.get("data") or {}
            datas = data.get("datas") or []
            rows = []
            for item in datas:
                if not isinstance(item, dict):
                    continue
                rows.append(
                    {
                        "supplier_id": int(item.get("supplier_id") or 0),
                        "supplier_code": str(item.get("supplier_code") or ""),
                        "name": str(item.get("name") or ""),
                        "modified": parse_datetime(item.get("modified")),
                        "remark": str(item.get("remark") or ""),
                        "remark2": str(item.get("remark2") or ""),
                        "remark3": str(item.get("remark3") or ""),
                        "group_name": str(item.get("group") or item.get("group_name") or ""),
                        "enabled": bool(item.get("enabled") if item.get("enabled") is not None else True),
                        "depositbank": str(item.get("depositbank") or ""),
                        "bankaccount": str(item.get("bankaccount") or ""),
                        "acountnumber": str(item.get("acountnumber") or item.get("accountnumber") or ""),
                        "raw_json": json.dumps(item, ensure_ascii=False),
                    }
                )
            with session_scope() as session:
                total_upsert += upsert_suppliers(session, rows)
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
                checkpoint.cursor_datetime = datetime.now()
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            if not bool(data.get("has_next")):
                break
            page_index += 1
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, page_index, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "page_count": page_index,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_purchases(status: str = "", page_size: int = 500, max_pages: int = 5000, window_days: int = 7, start_datetime: str | None = None) -> dict[str, Any]:
    resource = "purchase"
    dimension: dict[str, Any] = {"status": str(status or "")}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                request = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                }
                if status:
                    request["status"] = str(status)
                payload = await jst_api_call_with_page_retry("/open/purchase/query", request)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                purchase_rows = []
                item_rows = []
                for item in datas:
                    if not isinstance(item, dict):
                        continue
                    po_id = to_int(item.get("po_id")) or 0
                    purchase_rows.append(
                        {
                            "po_id": int(po_id),
                            "so_id": str(item.get("so_id") or ""),
                            "po_date": parse_datetime(item.get("po_date")),
                            "remark": str(item.get("remark") or ""),
                            "status": str(item.get("status") or ""),
                            "supplier_id": to_int(item.get("supplier_id")),
                            "seller": str(item.get("seller") or ""),
                            "tax_rate": item.get("tax_rate"),
                            "purchaser_name": str(item.get("purchaser_name") or ""),
                            "send_address": str(item.get("send_address") or ""),
                            "plat_so_id": str(item.get("plat_so_id") or ""),
                            "outer_status": str(item.get("outer_status") or ""),
                            "member_id": str(item.get("member_id") or ""),
                            "member_name_1688": str(item.get("member_name_1688") or ""),
                            "online_purchase_memos": str(item.get("online_purchase_memos") or ""),
                            "term": str(item.get("term") or ""),
                            "item_type": str(item.get("item_type") or ""),
                            "confirm_date": parse_datetime(item.get("confirm_date")),
                            "finish_time": parse_datetime(item.get("finish_time")),
                            "modified": parse_datetime(item.get("modified")),
                            "wms_co_id": to_int(item.get("wms_co_id")),
                            "receive_status": str(item.get("receive_status") or ""),
                            "more_rate": item.get("more_rate"),
                            "freight": item.get("freight"),
                            "lock_lwh_id": to_int(item.get("lock_lwh_id")),
                            "lock_priority_json": json.dumps(item.get("lock_priority_json") or item.get("lock_priority") or [], ensure_ascii=False),
                            "merge_po_id": str(item.get("merge_po_id") or ""),
                            "source_o_id": to_int(item.get("source_o_id")),
                            "payment_method": str(item.get("payment_method") or ""),
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                    for sub in item.get("items") or []:
                        if not isinstance(sub, dict):
                            continue
                        item_rows.append(
                            {
                                "poi_id": int(to_int(sub.get("poi_id")) or 0),
                                "po_id": int(po_id),
                                "sku_id": str(sub.get("sku_id") or ""),
                                "name": str(sub.get("name") or ""),
                                "qty": sub.get("qty"),
                                "plan_arive_qty": sub.get("plan_arive_qty") if sub.get("plan_arive_qty") is not None else sub.get("plan_arrive_qty"),
                                "price": sub.get("price"),
                                "i_id": str(sub.get("i_id") or ""),
                                "delivery_date": parse_datetime(sub.get("delivery_date")),
                                "remark": str(sub.get("remark") or ""),
                                "tax_rate": sub.get("tax_rate"),
                                "qc_qty": sub.get("qc_qty"),
                                "qc_quality_qty": sub.get("qc_quality_qty"),
                                "qc_defective_qty": sub.get("qc_defective_qty"),
                                "in_qty": sub.get("inQty") if sub.get("inQty") is not None else sub.get("in_qty"),
                                "return_qty": sub.get("return_qty"),
                                "is_delivery": to_int(sub.get("is_delivery")),
                                "labels": str(sub.get("labels") or ""),
                                "modified": parse_datetime(sub.get("modified")),
                                "raw_json": json.dumps(sub, ensure_ascii=False),
                            }
                        )

                with session_scope() as session:
                    total_upsert += upsert_purchases(session, purchase_rows)
                    total_upsert += upsert_purchase_items(session, item_rows)

                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_manufactures(
    date_type: int = 0,
    page_size: int = 500,
    max_pages: int = 5000,
    window_days: int = 7,
    start_datetime: str | None = None,
) -> dict[str, Any]:
    resource = "manufacture"
    dimension: dict[str, Any] = {"date_type": int(date_type or 0)}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                payload = await jst_api_call_with_page_retry(
                    "/open/jushuitan/manufacture/query",
                    {
                        "page_index": int(page_index),
                        "page_size": int(page_size),
                        "start_time": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "end_time": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "date_type": int(date_type or 0),
                    },
                )
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                header_rows = []
                item_rows = []
                for item in datas:
                    if not isinstance(item, dict):
                        continue
                    po_id = to_int(item.get("po_id")) or 0
                    header_rows.append(
                        {
                            "po_id": int(po_id),
                            "po_date": parse_datetime(item.get("po_date")),
                            "seller": str(item.get("seller") or ""),
                            "send_address": str(item.get("send_address") or ""),
                            "term": str(item.get("term") or ""),
                            "status": str(item.get("status") or ""),
                            "purchaser_name": str(item.get("purchaser_name") or ""),
                            "labels": str(item.get("labels") or ""),
                            "print_count": to_int(item.get("print_count")),
                            "sub_type": str(item.get("sub_type") or ""),
                            "weight": item.get("weight"),
                            "volume": item.get("volume"),
                            "wms_co_id": to_int(item.get("wms_co_id")),
                            "receipt_wms_co_id": to_int(item.get("receipt_wms_co_id")),
                            "modified": parse_datetime(item.get("modified")),
                            "created": parse_datetime(item.get("created")),
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                    for sub in item.get("items") or []:
                        if not isinstance(sub, dict):
                            continue
                        item_rows.append(
                            {
                                "po_id": int(po_id),
                                "item_kind": "items",
                                "sku_id": str(sub.get("sku_id") or ""),
                                "i_id": str(sub.get("i_id") or ""),
                                "name": str(sub.get("name") or ""),
                                "properties_value": str(sub.get("properties_value") or ""),
                                "qty": sub.get("qty"),
                                "plan_arrive_qty": sub.get("plan_arrive_qty"),
                                "delivery_date": parse_datetime(sub.get("delivery_date")),
                                "price": sub.get("price"),
                                "processing_charges": sub.get("processing_charges"),
                                "amount": sub.get("amount"),
                                "remark": str(sub.get("remark") or ""),
                                "io_qty": sub.get("io_qty"),
                                "raw_json": json.dumps(sub, ensure_ascii=False),
                            }
                        )
                    for sub in item.get("raws") or []:
                        if not isinstance(sub, dict):
                            continue
                        item_rows.append(
                            {
                                "po_id": int(po_id),
                                "item_kind": "raws",
                                "sku_id": str(sub.get("sku_id") or ""),
                                "i_id": "",
                                "name": str(sub.get("name") or ""),
                                "properties_value": str(sub.get("properties_value") or ""),
                                "qty": sub.get("qty"),
                                "plan_arrive_qty": None,
                                "delivery_date": None,
                                "price": None,
                                "processing_charges": None,
                                "amount": None,
                                "remark": str(sub.get("remark") or ""),
                                "io_qty": None,
                                "raw_json": json.dumps(sub, ensure_ascii=False),
                            }
                        )

                with session_scope() as session:
                    total_upsert += upsert_manufactures(session, header_rows)
                    total_upsert += upsert_manufacture_items(session, item_rows)

                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_purchase_bookings(page_size: int = 500, max_pages: int = 5000, window_days: int = 7, start_datetime: str | None = None) -> dict[str, Any]:
    resource = "purchase_booking"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                payload = await jst_api_call_with_page_retry(
                    "/open/jushuitan/purchasebooking/query",
                    {
                        "page_index": int(page_index),
                        "page_size": int(page_size),
                        "start_time": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "end_time": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    },
                )
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                header_rows = []
                item_rows = []
                for item in datas:
                    if not isinstance(item, dict):
                        continue
                    po_id = to_int(item.get("po_id")) or 0
                    header_rows.append(
                        {
                            "po_id": int(po_id),
                            "merge_po_id": str(item.get("merge_po_id") or ""),
                            "seller_id": to_int(item.get("seller_id")),
                            "seller": str(item.get("seller") or ""),
                            "external_id": str(item.get("external_id") or ""),
                            "created": parse_datetime(item.get("created")),
                            "plan_arrive_date": parse_datetime(item.get("plan_arrive_date")),
                            "modified": parse_datetime(item.get("modified")),
                            "status": str(item.get("status") or ""),
                            "remark": str(item.get("remark") or ""),
                            "send_address": str(item.get("send_address") or ""),
                            "creator_name": str(item.get("creator_name") or ""),
                            "wms_co_id": to_int(item.get("wms_co_id")),
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                    for sub in item.get("items") or []:
                        if not isinstance(sub, dict):
                            continue
                        item_rows.append(
                            {
                                "poi_id": int(to_int(sub.get("poi_id")) or 0),
                                "po_id": int(po_id),
                                "sku_id": str(sub.get("sku_id") or ""),
                                "i_id": str(sub.get("i_id") or ""),
                                "name": str(sub.get("name") or ""),
                                "properties_value": str(sub.get("properties_value") or ""),
                                "qty": sub.get("qty"),
                                "plan_qty": sub.get("plan_qty"),
                                "plan_arrive_qty": sub.get("plan_arrive_qty"),
                                "remark": str(sub.get("remark") or ""),
                                "in_qty": sub.get("in_qty"),
                                "raw_json": json.dumps(sub, ensure_ascii=False),
                            }
                        )

                with session_scope() as session:
                    total_upsert += upsert_purchase_bookings(session, header_rows)
                    total_upsert += upsert_purchase_booking_items(session, item_rows)

                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_allocates(
    owner_co_id: int | None = None,
    type: str = "",
    page_size: int = 500,
    max_pages: int = 5000,
    window_days: int = 7,
    start_datetime: str | None = None,
) -> dict[str, Any]:
    resource = "allocate"
    dimension: dict[str, Any] = {"owner_co_id": to_int(owner_co_id) or 0, "type": str(type or "")}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                request = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "date_type": 2,  # 0=修改时间, 2=出入库时间io_date
                }
                if owner_co_id is not None:
                    request["owner_co_id"] = int(owner_co_id)
                if type:
                    request["type"] = str(type)
                payload = await jst_api_call_with_page_retry("/open/allocate/query", request)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                header_rows = []
                item_rows = []
                for item in datas:
                    if not isinstance(item, dict):
                        continue
                    io_id = to_int(item.get("io_id")) or 0
                    header_rows.append(
                        {
                            "io_id": int(io_id),
                            "wms_co_id": to_int(item.get("wms_co_id")),
                            "co_id": to_int(item.get("co_id")),
                            "io_date": parse_datetime(item.get("io_date")),
                            "modified": parse_datetime(item.get("modified")),
                            "status": str(item.get("status") or ""),
                            "warehouse": str(item.get("warehouse") or ""),
                            "link_warehouse": str(item.get("link_warehouse") or ""),
                            "f_status": str(item.get("f_status") or ""),
                            "type": str(item.get("type") or ""),
                            "wh_id": to_int(item.get("wh_id")),
                            "link_wh_id": to_int(item.get("link_wh_id")),
                            "link_wms_co_id": to_int(item.get("link_wms_co_id")),
                            "link_io_id": to_int(item.get("link_io_id")),
                            "so_id": str(item.get("so_id") or ""),
                            "wave_id": to_int(item.get("wave_id")),
                            "remark": str(item.get("remark") or ""),
                            "creator_name": str(item.get("creator_name") or ""),
                            "lock_wh_id": str(item.get("lock_wh_id") or ""),
                            "lock_link_wh_id": str(item.get("lock_link_wh_id") or ""),
                            "out_io_id": str(item.get("out_io_id") or ""),
                            "labels_json": json.dumps(item.get("labels") or [], ensure_ascii=False),
                            "receiver_name_en": str(item.get("receiver_name_en") or ""),
                            "receiver_mobile_en": str(item.get("receiver_mobile_en") or ""),
                            "receiver_state": str(item.get("receiver_state") or ""),
                            "receiver_city": str(item.get("receiver_city") or ""),
                            "receiver_district": str(item.get("receiver_district") or ""),
                            "receiver_address": str(item.get("receiver_address") or ""),
                            "l_id": str(item.get("l_id") or ""),
                            "lc_id": str(item.get("lc_id") or ""),
                            "logistics_company": str(item.get("logistics_company") or ""),
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                    for sub in item.get("items") or []:
                        if not isinstance(sub, dict):
                            continue
                        item_rows.append(
                            {
                                "ioi_id": int(to_int(sub.get("ioi_id")) or 0),
                                "io_id": int(io_id),
                                "sku_id": str(sub.get("sku_id") or ""),
                                "i_id": str(sub.get("i_id") or ""),
                                "qty": sub.get("qty"),
                                "cost_price": sub.get("cost_price"),
                                "cost_amount": sub.get("cost_amount"),
                                "name": str(sub.get("name") or ""),
                                "properties_value": str(sub.get("properties_value") or ""),
                                "r_qty": sub.get("r_qty"),
                                "batch_id": str(sub.get("batch_id") or ""),
                                "product_date": parse_datetime(sub.get("product_date")),
                                "supplier_id": to_int(sub.get("supplier_id")),
                                "expiration_date": parse_datetime(sub.get("expiration_date")),
                                "unit": str(sub.get("unit") or ""),
                                "raw_json": json.dumps(sub, ensure_ascii=False),
                            }
                        )

                with session_scope() as session:
                    total_upsert += upsert_allocates(session, header_rows)
                    total_upsert += upsert_allocate_items(session, item_rows)

                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_otherinouts(
    owner_co_id: int | None = None,
    wms_co_id: int | None = None,
    status: str = "",
    page_size: int = 500,
    max_pages: int = 5000,
    window_days: int = 7,
    start_datetime: str | None = None,
) -> dict[str, Any]:
    resource = "otherinout"
    dimension: dict[str, Any] = {
        "owner_co_id": to_int(owner_co_id) or 0,
        "wms_co_id": to_int(wms_co_id) or 0,
        "status": str(status or ""),
    }
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                request = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "date_type": 2,  # 0=修改时间, 2=出入库时间
                }
                if owner_co_id is not None:
                    request["owner_co_id"] = int(owner_co_id)
                if wms_co_id is not None:
                    request["wms_co_id"] = int(wms_co_id)
                if status:
                    request["status"] = str(status)
                payload = await jst_api_call_with_page_retry("/open/other/inout/query", request)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                header_rows = []
                item_rows = []
                for item in datas:
                    if not isinstance(item, dict):
                        continue
                    io_id = to_int(item.get("io_id")) or 0
                    header_rows.append(
                        {
                            "io_id": int(io_id),
                            "io_date": parse_datetime(item.get("io_date")),
                            "status": str(item.get("status") or ""),
                            "so_id": str(item.get("so_id") or ""),
                            "type": str(item.get("type") or ""),
                            "f_status": str(item.get("f_status") or ""),
                            "warehouse": str(item.get("warehouse") or ""),
                            "receiver_name": str(item.get("receiver_name") or ""),
                            "receiver_mobile": str(item.get("receiver_mobile") or ""),
                            "receiver_state": str(item.get("receiver_state") or ""),
                            "receiver_city": str(item.get("receiver_city") or ""),
                            "receiver_district": str(item.get("receiver_district") or ""),
                            "receiver_address": str(item.get("receiver_address") or ""),
                            "wh_id": to_int(item.get("wh_id")),
                            "remark": str(item.get("remark") or ""),
                            "modified": parse_datetime(item.get("modified")),
                            "created": parse_datetime(item.get("created")),
                            "labels": str(item.get("labels") or ""),
                            "wms_co_id": to_int(item.get("wms_co_id")),
                            "creator_name": str(item.get("creator_name") or ""),
                            "wave_id": to_int(item.get("wave_id")),
                            "drop_co_name": str(item.get("drop_co_name") or ""),
                            "inout_user": str(item.get("inout_user") or ""),
                            "l_id": str(item.get("l_id") or ""),
                            "lc_id": str(item.get("lc_id") or ""),
                            "logistics_company": str(item.get("logistics_company") or ""),
                            "lock_wh_id": to_int(item.get("lock_wh_id")),
                            "lock_wh_name": str(item.get("lock_wh_name") or ""),
                            "ts": None,
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                    for sub in item.get("items") or []:
                        if not isinstance(sub, dict):
                            continue
                        item_rows.append(
                            {
                                "ioi_id": int(to_int(sub.get("ioi_id")) or 0),
                                "io_id": int(io_id),
                                "sku_id": str(sub.get("sku_id") or ""),
                                "name": str(sub.get("name") or ""),
                                "unit": str(sub.get("unit") or ""),
                                "properties_value": str(sub.get("properties_value") or ""),
                                "qty": sub.get("qty"),
                                "cost_price": sub.get("cost_price"),
                                "cost_amount": sub.get("cost_amount"),
                                "i_id": str(sub.get("i_id") or ""),
                                "remark": str(sub.get("remark") or ""),
                                "sale_price": sub.get("sale_price"),
                                "sale_amount": sub.get("sale_amount"),
                                "batch_id": str(sub.get("batch_id") or ""),
                                "product_date": parse_datetime(sub.get("product_date")),
                                "supplier_id": to_int(sub.get("supplier_id")),
                                "expiration_date": parse_datetime(sub.get("expiration_date")),
                                "raw_json": json.dumps(sub, ensure_ascii=False),
                            }
                        )

                with session_scope() as session:
                    total_upsert += upsert_otherinouts(session, header_rows)
                    total_upsert += upsert_otherinout_items(session, item_rows)

                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_logistics(shop_id: int | None = None, date_type: int = 2, is_archive: bool = False, page_size: int = 500, max_pages: int = 5000, window_days: int = 7, start_datetime: str | None = None) -> dict[str, Any]:
    resource = "logistic"
    dimension: dict[str, Any] = {"shop_id": to_int(shop_id) or 0, "date_type": int(date_type or 0), "is_archive": bool(is_archive)}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                request = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "date_type": int(date_type or 0),
                    "is_archive": bool(is_archive),
                }
                if shop_id is not None:
                    request["shop_id"] = int(shop_id)
                payload = await jst_api_call_with_page_retry("/open/logistic/query", request)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                orders = data.get("orders") or []
                header_rows = []
                item_rows = []
                for order in orders:
                    if not isinstance(order, dict):
                        continue
                    o_id = to_int(order.get("o_id")) or 0
                    header_rows.append(
                        {
                            "o_id": int(o_id),
                            "shop_id": to_int(order.get("shop_id")),
                            "so_id": str(order.get("so_id") or ""),
                            "as_id": to_int(order.get("as_id")),
                            "send_date": parse_datetime(order.get("send_date")),
                            "freight": order.get("freight"),
                            "weight": order.get("weight"),
                            "wms_co_id": to_int(order.get("wms_co_id")),
                            "lc_id": str(order.get("lc_id") or ""),
                            "l_id": str(order.get("l_id") or ""),
                            "logistics_company": str(order.get("logistics_company") or ""),
                            "raw_json": json.dumps(order, ensure_ascii=False),
                        }
                    )
                    for sub in order.get("items") or []:
                        if not isinstance(sub, dict):
                            continue
                        item_rows.append(
                            {
                                "o_id": int(o_id),
                                "sku_id": str(sub.get("sku_id") or ""),
                                "qty": to_int(sub.get("qty")),
                                "outer_oi_id": str(sub.get("outer_oi_id") or ""),
                                "raw_so_id": str(sub.get("raw_so_id") or ""),
                                "refund_status": str(sub.get("refund_status") or ""),
                                "cls_type": str(sub.get("cls_type") or ""),
                                "raw_json": json.dumps(sub, ensure_ascii=False),
                            }
                        )

                with session_scope() as session:
                    total_upsert += upsert_logistics(session, header_rows)
                    total_upsert += upsert_logistic_items(session, item_rows)

                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
            # 无论成功还是限流，都存档当前窗口进度
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None if ok else last_error
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
            if not ok:
                break
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_aftersale_received(
    page_size: int = 500,
    max_pages: int = 5000,
    window_days: int = 7,
    start_datetime: str | None = None,
    shop_id: int | None = None,
    wms_co_id: int | None = None,
) -> dict[str, Any]:
    resource = "aftersale_received"
    dimension: dict[str, Any] = {"shop_id": to_int(shop_id) or 0, "wms_co_id": to_int(wms_co_id) or 0}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="start_ts")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        last_ts = int(checkpoint.cursor_ts or 0)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    page_index = 1
    max_seen_ts = None
    try:
        if last_ts > 0 and start_datetime is None:
            while page_index <= max_pages:
                request: dict[str, Any] = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "start_ts": int(last_ts),
                }
                if shop_id is not None:
                    request["shop_id"] = int(shop_id)
                if wms_co_id is not None:
                    request["wms_co_id"] = int(wms_co_id)
                payload = await jst_api_call_with_page_retry("/open/aftersale/received/query", request)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                header_rows = []
                item_rows = []
                for item in datas:
                    if not isinstance(item, dict):
                        continue
                    io_id = to_int(item.get("io_id")) or 0
                    ts_value = to_int(item.get("ts"))
                    if ts_value is not None:
                        max_seen_ts = max(max_seen_ts or 0, int(ts_value))
                    header_rows.append(
                        {
                            "io_id": int(io_id),
                            "o_id": to_int(item.get("o_id")),
                            "so_id": str(item.get("so_id") or ""),
                            "as_id": to_int(item.get("as_id")),
                            "owner_co_id": to_int(item.get("owner_co_id")),
                            "owner_co_name": str(item.get("owner_co_name") or ""),
                            "l_id": str(item.get("l_id") or ""),
                            "logistics_company": str(item.get("logistics_company") or ""),
                            "creator": to_int(item.get("creator")),
                            "creator_name": str(item.get("creator_name") or ""),
                            "io_date": parse_datetime(item.get("io_date")),
                            "warehouse": str(item.get("warehouse") or ""),
                            "modified": parse_datetime(item.get("modified")),
                            "lc_id": str(item.get("lc_id") or ""),
                            "shop_id": to_int(item.get("shop_id")),
                            "aftersale_remark": str(item.get("aftersale_remark") or ""),
                            "ts": ts_value,
                            "status": str(item.get("status") or ""),
                            "wh_id": to_int(item.get("wh_id")),
                            "wms_co_id": to_int(item.get("wms_co_id")),
                            "drp_co_name": str(item.get("drp_co_name") or ""),
                            "drp_co_id_to": to_int(item.get("drp_co_id_to")),
                            "drp_co_id_from": to_int(item.get("drp_co_id_from")),
                            "type": str(item.get("type") or ""),
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                    for sub in item.get("items") or []:
                        if not isinstance(sub, dict):
                            continue
                        item_rows.append(
                            {
                                "ioi_id": int(to_int(sub.get("ioi_id")) or 0),
                                "io_id": int(io_id),
                                "sku_id": str(sub.get("sku_id") or ""),
                                "i_id": str(sub.get("i_id") or ""),
                                "unit": str(sub.get("unit") or ""),
                                "qty": to_int(sub.get("qty")),
                                "name": str(sub.get("name") or ""),
                                "properties_value": str(sub.get("properties_value") or ""),
                                "sale_price": sub.get("sale_price"),
                                "sale_amount": sub.get("sale_amount"),
                                "raw_so_id": str(sub.get("raw_so_id") or ""),
                                "bu_id": to_int(sub.get("bu_id")),
                                "raw_json": json.dumps(sub, ensure_ascii=False),
                            }
                        )

                with session_scope() as session:
                    total_upsert += upsert_aftersale_received(session, header_rows)
                    total_upsert += upsert_aftersale_received_items(session, item_rows)
                    checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="start_ts")
                    if max_seen_ts is not None and max_seen_ts > int(checkpoint.cursor_ts or 0):
                        checkpoint.cursor_ts = int(max_seen_ts)
                    checkpoint.last_success_at = checkpoint.updated_at
                    checkpoint.last_error = None

                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
        else:
            now = datetime.now()
            window = timedelta(days=max(1, min(int(window_days), 7)))
            if start_dt is None:
                start_dt = now - window
            if start_dt > now:
                start_dt = now - window

            slice_count = 0
            while start_dt < now:
                end_dt = min(start_dt + window, now)
                page_index = 1
                while page_index <= max_pages:
                    request = {
                        "page_index": int(page_index),
                        "page_size": int(page_size),
                        "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    }
                    if shop_id is not None:
                        request["shop_id"] = int(shop_id)
                    if wms_co_id is not None:
                        request["wms_co_id"] = int(wms_co_id)
                    payload = await jst_api_call_with_page_retry("/open/aftersale/received/query", request)
                    api_calls += 1
                    if payload.get("code") != 0:
                        ok = False
                        last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                        break
                    data = payload.get("data") or {}
                    datas = data.get("datas") or []
                    header_rows = []
                    item_rows = []
                    for item in datas:
                        if not isinstance(item, dict):
                            continue
                        io_id = to_int(item.get("io_id")) or 0
                        ts_value = to_int(item.get("ts"))
                        if ts_value is not None:
                            max_seen_ts = max(max_seen_ts or 0, int(ts_value))
                        header_rows.append(
                            {
                                "io_id": int(io_id),
                                "o_id": to_int(item.get("o_id")),
                                "so_id": str(item.get("so_id") or ""),
                                "as_id": to_int(item.get("as_id")),
                                "owner_co_id": to_int(item.get("owner_co_id")),
                                "owner_co_name": str(item.get("owner_co_name") or ""),
                                "l_id": str(item.get("l_id") or ""),
                                "logistics_company": str(item.get("logistics_company") or ""),
                                "creator": to_int(item.get("creator")),
                                "creator_name": str(item.get("creator_name") or ""),
                                "io_date": parse_datetime(item.get("io_date")),
                                "warehouse": str(item.get("warehouse") or ""),
                                "modified": parse_datetime(item.get("modified")),
                                "lc_id": str(item.get("lc_id") or ""),
                                "shop_id": to_int(item.get("shop_id")),
                                "aftersale_remark": str(item.get("aftersale_remark") or ""),
                                "ts": ts_value,
                                "status": str(item.get("status") or ""),
                                "wh_id": to_int(item.get("wh_id")),
                                "wms_co_id": to_int(item.get("wms_co_id")),
                                "drp_co_name": str(item.get("drp_co_name") or ""),
                                "drp_co_id_to": to_int(item.get("drp_co_id_to")),
                                "drp_co_id_from": to_int(item.get("drp_co_id_from")),
                                "type": str(item.get("type") or ""),
                                "raw_json": json.dumps(item, ensure_ascii=False),
                            }
                        )
                        for sub in item.get("items") or []:
                            if not isinstance(sub, dict):
                                continue
                            item_rows.append(
                                {
                                    "ioi_id": int(to_int(sub.get("ioi_id")) or 0),
                                    "io_id": int(io_id),
                                    "sku_id": str(sub.get("sku_id") or ""),
                                    "i_id": str(sub.get("i_id") or ""),
                                    "unit": str(sub.get("unit") or ""),
                                    "qty": to_int(sub.get("qty")),
                                    "name": str(sub.get("name") or ""),
                                    "properties_value": str(sub.get("properties_value") or ""),
                                    "sale_price": sub.get("sale_price"),
                                    "sale_amount": sub.get("sale_amount"),
                                    "raw_so_id": str(sub.get("raw_so_id") or ""),
                                    "bu_id": to_int(sub.get("bu_id")),
                                    "raw_json": json.dumps(sub, ensure_ascii=False),
                                }
                            )

                    with session_scope() as session:
                        total_upsert += upsert_aftersale_received(session, header_rows)
                        total_upsert += upsert_aftersale_received_items(session, item_rows)

                    if not bool(data.get("has_next")):
                        break
                    page_index += 1
                    await asyncio.sleep(0)
                if not ok:
                    break
                with session_scope() as session:
                    checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                    checkpoint.cursor_datetime = end_dt
                    checkpoint.last_success_at = checkpoint.updated_at
                    checkpoint.last_error = None
                slice_count += 1
                start_dt = end_dt
                await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, page_index, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="start_ts")
        if max_seen_ts is not None and max_seen_ts > int(checkpoint.cursor_ts or 0):
            checkpoint.cursor_ts = int(max_seen_ts)
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "page_count": page_index,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_ts": max_seen_ts,
    }


async def sync_as_express_registers(page_size: int = 500, max_pages: int = 5000, window_days: int = 7, start_datetime: str | None = None) -> dict[str, Any]:
    resource = "as_express_register"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                payload = await jst_api_call_with_page_retry(
                    "/open/webapi/aftersaleapi/getasexpress",
                    {
                        "page_index": int(page_index),
                        "page_size": int(page_size),
                        "begin_time": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "end_time": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    },
                )
                api_calls += 1
                if payload.get("code") not in (0, None):
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                as_list = []
                if isinstance(data, dict):
                    as_list = data.get("as_express_list") or []
                rows = []
                for item in as_list:
                    if not isinstance(item, dict):
                        continue
                    rows.append(
                        {
                            "l_id": str(item.get("l_id") or ""),
                            "logistics_company": str(item.get("logistics_company") or ""),
                            "total_qty": item.get("total_qty"),
                            "warehouse_receipt": item.get("warehouse_receipt"),
                            "creator_name": str(item.get("creator_name") or ""),
                            "created": parse_datetime(item.get("created")),
                            "enabled": bool(item.get("enabled") if item.get("enabled") is not None else True),
                            "warehouse_remark": str(item.get("warehouse_remark") or ""),
                            "remark": str(item.get("remark") or ""),
                            "labels": str(item.get("labels") or ""),
                            "wms_co_name": str(item.get("wms_co_name") or ""),
                            "receipt_date": parse_datetime(item.get("receipt_date")),
                            "timestamp": to_int(item.get("timestamp")),
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                with session_scope() as session:
                    total_upsert += upsert_as_express_registers(session, rows)

                page_meta = payload.get("page") if isinstance(payload.get("page"), dict) else {}
                pages = to_int(page_meta.get("pages")) or to_int(payload.get("pages")) or 1
                if page_index >= pages or not as_list:
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_cb_channels() -> dict[str, Any]:
    resource = "cb_channels"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        job = _create_job(session, resource, dimension, job_type="full")
        job_id = int(job.id)

    api_calls = 0
    total_upsert = 0
    last_error = None
    ok = True
    try:
        payload = await jst_api_call_with_page_retry("/open/webapi/cblogisticsapi/cbchannels/getuseropenlogisticsinfo", {})
        api_calls += 1
        if payload.get("code") != 0:
            ok = False
            last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
        else:
            data = payload.get("data") or []
            rows = []
            for item in data if isinstance(data, list) else []:
                if not isinstance(item, dict):
                    continue
                rows.append(
                    {
                        "delivery_id": to_int(item.get("delivery_id")),
                        "delivery_name": str(item.get("delivery_name") or ""),
                        "original_delivery_code": str(item.get("original_delivery_code") or ""),
                        "original_delivery_name": str(item.get("original_delivery_name") or ""),
                        "open_channels_json": json.dumps(item.get("open_channels") or [], ensure_ascii=False),
                        "raw_json": json.dumps(item, ensure_ascii=False),
                    }
                )
            with session_scope() as session:
                total_upsert += upsert_cb_channels(session, rows)
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
                checkpoint.cursor_datetime = datetime.now()
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, 1, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_cb_item_declares(page_size: int = 500, max_pages: int = 5000, window_days: int = 7, start_datetime: str | None = None) -> dict[str, Any]:
    resource = "cb_item_declare"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                payload = await jst_api_call_with_page_retry(
                    "/open/webapi/cb/cbitem/getdeclares",
                    {
                        "page_index": int(page_index),
                        "page_size": int(page_size),
                        "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    },
                )
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                rows = []
                for item in (data.get("data") or []) if isinstance(data, dict) else []:
                    if not isinstance(item, dict):
                        continue
                    rows.append(
                        {
                            "sku_id": str(item.get("sku_id") or ""),
                            "i_id": str(item.get("i_id") or ""),
                            "declare_name_z_n": str(item.get("declare_name_z_n") or ""),
                            "declare_name_e_n": str(item.get("declare_name_e_n") or ""),
                            "declare_amount": item.get("declare_amount"),
                            "is_get_price": bool(item.get("is_get_price") or False),
                            "declare_weight": item.get("declare_weight"),
                            "is_get_weight": bool(item.get("is_get_weight") or False),
                            "hs_code": str(item.get("hs_code") or ""),
                            "post_tax_num": str(item.get("post_tax_num") or ""),
                            "unit1": str(item.get("unit1") or ""),
                            "unit2": str(item.get("unit2") or ""),
                            "is_liquid": bool(item.get("is_liquid") or False),
                            "is_battery": bool(item.get("is_battery") or False),
                            "is_paste": bool(item.get("is_paste") or False),
                            "is_powder": bool(item.get("is_powder") or False),
                            "is_magnetic": bool(item.get("is_magnetic") or False),
                            "is_fluid": bool(item.get("is_fluid") or False),
                            "is_special_cargo": bool(item.get("is_special_cargo") or False),
                            "other_attr_json": json.dumps(item.get("other_attr") or {}, ensure_ascii=False),
                            "attrinfos_json": json.dumps(item.get("attrinfos") or [], ensure_ascii=False),
                            "modified": parse_datetime(item.get("modified")),
                            "raw_json": json.dumps(item, ensure_ascii=False),
                        }
                    )
                with session_scope() as session:
                    total_upsert += upsert_cb_item_declares(session, rows)
                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_cb_orders(page_size: int = 500, max_pages: int = 5000, window_days: int = 7, start_datetime: str | None = None) -> dict[str, Any]:
    resource = "cb_order"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                payload = await jst_api_call_with_page_retry(
                    "/open/webapi/cb/cborder/getorders",
                    {
                        "current_page": int(page_index),
                        "page_size": int(page_size),
                        "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    },
                )
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                orders = data.get("data") or []
                header_rows = []
                item_rows = []
                for order in orders:
                    if not isinstance(order, dict):
                        continue
                    o_id = to_int(order.get("o_id")) or 0
                    header_rows.append(
                        {
                            "o_id": int(o_id),
                            "so_id": str(order.get("so_id") or ""),
                            "shop_id": to_int(order.get("shop_id")),
                            "status": str(order.get("status") or ""),
                            "shop_status": str(order.get("shop_status") or ""),
                            "order_date": parse_datetime(order.get("order_date")),
                            "send_date": parse_datetime(order.get("send_date")),
                            "pay_amount": order.get("pay_amount"),
                            "freight": order.get("freight"),
                            "first_freight": order.get("first_freight"),
                            "outerwms_freight": order.get("outerwms_freight"),
                            "weight": order.get("weight"),
                            "f_weight": order.get("f_weight"),
                            "receiver_country": str(order.get("receiver_country") or ""),
                            "receiver_state": str(order.get("receiver_state") or ""),
                            "receiver_city": str(order.get("receiver_city") or ""),
                            "receiver_district": str(order.get("receiver_district") or ""),
                            "receiver_town": str(order.get("receiver_town") or ""),
                            "receiver_address": str(order.get("receiver_address") or ""),
                            "receiver_name": str(order.get("receiver_name") or ""),
                            "receiver_mobile": str(order.get("receiver_mobile") or ""),
                            "receiver_phone": str(order.get("receiver_phone") or ""),
                            "receiver_zip": str(order.get("receiver_zip") or ""),
                            "logistics_company": str(order.get("logistics_company") or ""),
                            "lc_id": str(order.get("lc_id") or ""),
                            "l_id": str(order.get("l_id") or ""),
                            "wms_co_id": to_int(order.get("wms_co_id")),
                            "currency": str(order.get("currency") or ""),
                            "labels": str(order.get("labels") or ""),
                            "ts": to_int(order.get("ts")),
                            "raw_json": json.dumps(order, ensure_ascii=False),
                        }
                    )
                    for sub in order.get("order_items") or []:
                        if not isinstance(sub, dict):
                            continue
                        item_rows.append(
                            {
                                "oid": int(to_int(sub.get("oid")) or 0),
                                "o_id": int(o_id),
                                "sku_id": str(sub.get("sku_id") or ""),
                                "i_id": str(sub.get("i_id") or ""),
                                "shop_sku_id": str(sub.get("shop_sku_id") or ""),
                                "shop_i_id": str(sub.get("shop_i_id") or ""),
                                "properties_value": str(sub.get("properties_value") or ""),
                                "amount": sub.get("amount"),
                                "base_price": sub.get("base_price"),
                                "price": sub.get("price"),
                                "qty": sub.get("qty"),
                                "name": str(sub.get("name") or ""),
                                "refund_status": str(sub.get("refund_status") or ""),
                                "is_gift": bool(sub.get("is_gift") or False),
                                "item_status": str(sub.get("item_status") or ""),
                                "batch_id": str(sub.get("batch_id") or ""),
                                "produced_date": parse_datetime(sub.get("produced_date")),
                                "expiration_date": parse_datetime(sub.get("expiration_date")),
                                "raw_json": json.dumps(sub, ensure_ascii=False),
                            }
                        )

                with session_scope() as session:
                    total_upsert += upsert_cb_orders(session, header_rows)
                    total_upsert += upsert_cb_order_items(session, item_rows)

                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_cb_refunds(page_size: int = 500, max_pages: int = 5000, window_days: int = 7, start_datetime: str | None = None) -> dict[str, Any]:
    resource = "cb_refund"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime
        if start_datetime:
            start_dt = parse_datetime(start_datetime) or start_dt

    now = datetime.now()
    window = timedelta(days=max(1, min(int(window_days), 7)))
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0
    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                payload = await jst_api_call_with_page_retry(
                    "/open/webapi/cb/cborder/getrefunds",
                    {
                        "current_page": int(page_index),
                        "page_size": int(page_size),
                        "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    },
                )
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                refunds = data.get("data") or []
                header_rows = []
                item_rows = []
                for refund in refunds:
                    if not isinstance(refund, dict):
                        continue
                    as_id = to_int(refund.get("as_id")) or 0
                    header_rows.append(
                        {
                            "as_id": int(as_id),
                            "outer_as_id": str(refund.get("outer_as_id") or ""),
                            "o_id": str(refund.get("o_id") or ""),
                            "so_id": str(refund.get("so_id") or ""),
                            "type": str(refund.get("type") or ""),
                            "created": parse_datetime(refund.get("created")),
                            "modified": parse_datetime(refund.get("modified")),
                            "status": str(refund.get("status") or ""),
                            "shop_status": str(refund.get("shop_status") or ""),
                            "refund": str(refund.get("refund") or ""),
                            "payment": str(refund.get("payment") or ""),
                            "good_status": str(refund.get("good_status") or ""),
                            "shop_id": str(refund.get("shop_id") or ""),
                            "logistics_company": str(refund.get("logistics_company") or ""),
                            "l_id": str(refund.get("l_id") or ""),
                            "wms_co_id": str(refund.get("wms_co_id") or ""),
                            "ts": str(refund.get("ts") or ""),
                            "raw_json": json.dumps(refund, ensure_ascii=False),
                        }
                    )
                    for sub in refund.get("refund_items") or []:
                        if not isinstance(sub, dict):
                            continue
                        item_rows.append(
                            {
                                "asi_id": int(to_int(sub.get("asi_id")) or 0),
                                "as_id": int(as_id),
                                "sku_id": str(sub.get("sku_id") or ""),
                                "qty": str(sub.get("qty") or ""),
                                "defective_qty": str(sub.get("defective_qty") or ""),
                                "price": str(sub.get("price") or ""),
                                "amount": str(sub.get("amount") or ""),
                                "name": str(sub.get("name") or ""),
                                "pic": str(sub.get("pic") or ""),
                                "type": str(sub.get("type") or ""),
                                "properties_value": str(sub.get("properties_value") or ""),
                                "outer_oi_id": str(sub.get("outer_oi_id") or ""),
                                "sku_type": str(sub.get("sku_type") or ""),
                                "r_qty": str(sub.get("r_qty") or ""),
                                "combine_sku_id": str(sub.get("combine_sku_id") or ""),
                                "receive_date": parse_datetime(sub.get("receive_date")),
                                "shop_sku_id": str(sub.get("shop_sku_id") or ""),
                                "i_id": str(sub.get("i_id") or ""),
                                "is_gift": str(sub.get("is_gift") or ""),
                                "raw_json": json.dumps(sub, ensure_ascii=False),
                            }
                        )

                with session_scope() as session:
                    total_upsert += upsert_cb_refunds(session, header_rows)
                    total_upsert += upsert_cb_refund_items(session, item_rows)

                if not bool(data.get("has_next")):
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
        "cursor_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None,
    }


async def sync_cb_package_info(package_id: str) -> dict[str, Any]:
    resource = "cb_package_info"
    pid = str(package_id or "").strip()
    dimension: dict[str, Any] = {"package_id": pid}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        job = _create_job(session, resource, dimension, job_type="full")
        job_id = int(job.id)

    api_calls = 0
    total_upsert = 0
    last_error = None
    ok = True
    try:
        if not pid:
            ok = False
            last_error = "package_id is required"
        else:
            payload = await jst_api_call_with_page_retry("/open/webapi/cbdtwapi/cbdtw/getpackageinfo", {"package_id": pid})
            api_calls += 1
            if payload.get("code") != 0:
                ok = False
                last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
            else:
                data = payload.get("data") or {}
                row = {
                    "package_id": pid,
                    "warehouse_id": str(data.get("warehouse_id") or ""),
                    "warehouse_name": str(data.get("warehouse_name") or ""),
                    "raw_json": json.dumps(payload, ensure_ascii=False),
                }
                with session_scope() as session:
                    total_upsert += upsert_cb_package_infos(session, [row])
                    checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
                    checkpoint.cursor_datetime = datetime.now()
                    checkpoint.last_success_at = checkpoint.updated_at
                    checkpoint.last_error = None
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, 1, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_allocate_fees(
    modify_start_time: str,
    modify_end_time: str,
    io_ids: list[str] | None = None,
    first_trip_codes: list[str] | None = None,
    page_size: int = 500,
    max_pages: int = 5000,
) -> dict[str, Any]:
    resource = "allocate_fee"
    dimension: dict[str, Any] = {}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        job = _create_job(session, resource, dimension, job_type="full")
        job_id = int(job.id)

    api_calls = 0
    total_upsert = 0
    last_error = None
    ok = True
    page_num = 1
    try:
        start_dt = parse_datetime(modify_start_time)
        end_dt = parse_datetime(modify_end_time)
        if not start_dt or not end_dt:
            ok = False
            last_error = "modify_start_time and modify_end_time are required"
        else:
            io_ids = [str(x) for x in (io_ids or []) if str(x).strip()]
            first_trip_codes = [str(x) for x in (first_trip_codes or []) if str(x).strip()]
            if not io_ids and not first_trip_codes:
                ok = False
                last_error = "io_ids or first_trip_codes is required"
            else:
                while page_num <= max_pages:
                    payload = await jst_api_call_with_page_retry(
                        "/open/webapi/wmsapi/allocate/loadallocatefeepv2",
                        {
                            "modify_start_time": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                            "modify_end_time": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                            "page_num": int(page_num),
                            "page_size": int(page_size),
                            "io_ids": io_ids,
                            "first_trip_codes": first_trip_codes,
                        },
                    )
                    api_calls += 1
                    if payload.get("code") != 0:
                        ok = False
                        last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                        break
                    data = payload.get("data") or {}
                    rows = []
                    for item in (data.get("allocatefee_detail_list") or []) if isinstance(data, dict) else []:
                        if not isinstance(item, dict):
                            continue
                        rows.append(
                            {
                                "first_trip_code": str(item.get("first_trip_code") or ""),
                                "modify_time": parse_datetime(item.get("modify_time")),
                                "real_sent_date": parse_datetime(item.get("real_sent_date")),
                                "io_ids_json": json.dumps(item.get("io_ids") or [], ensure_ascii=False),
                                "logistics_info_json": json.dumps(item.get("logistics_info") or [], ensure_ascii=False),
                                "sku_fees_json": json.dumps(item.get("sku_fees") or [], ensure_ascii=False),
                                "raw_json": json.dumps(item, ensure_ascii=False),
                            }
                        )
                    with session_scope() as session:
                        total_upsert += upsert_allocate_fees(session, rows)
                    if not rows or len(rows) < int(page_size):
                        break
                    page_num += 1
                    await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, page_num, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="full")
        checkpoint.last_error = last_error if not ok else None
        if ok:
            checkpoint.cursor_datetime = datetime.now()
            checkpoint.last_success_at = checkpoint.updated_at

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "page_count": page_num,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_item_sku_up_from_items(page_size: int = 500, max_pages: int = 5000) -> dict[str, Any]:
    resource = "item_sku_up"
    dimension = {}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime

    now = datetime.now()
    window = timedelta(days=7)
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True

    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                payload = await jst_api_call_with_page_retry(
                    "/open/mall/item/query",
                    {
                        "page_index": int(page_index),
                        "page_size": int(page_size),
                        "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    },
                )
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                items = data.get("datas") or []
                sku_rows = []
                up_rows = []
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    i_id = str(item.get("i_id") or "")
                    for sku in item.get("skus") or []:
                        if not isinstance(sku, dict):
                            continue
                        sku_rows.append({
                            "i_id": i_id,
                            "sku_id": str(sku.get("sku_id") or ""),
                            "name": str(sku.get("name") or ""),
                            "properties_value": str(sku.get("properties_value") or ""),
                            "sale_price": sku.get("sale_price", None),
                            "cost_price": sku.get("cost_price", None),
                            "weight": sku.get("weight", None),
                            "remark": str(sku.get("remark") or ""),
                            "raw_json": json.dumps(sku, ensure_ascii=False),
                        })
                    for up in item.get("ups") or []:
                        if not isinstance(up, dict):
                            continue
                        up_rows.append({
                            "i_id": i_id,
                            "sku_id": str(up.get("sku_id") or ""),
                            "p_id": to_int(up.get("p_id")),
                            "p_name": str(up.get("p_name") or ""),
                            "pv_id": to_int(up.get("pv_id")),
                            "pv_name": str(up.get("pv_name") or ""),
                            "raw_json": json.dumps(up, ensure_ascii=False),
                        })
                with session_scope() as session:
                    if sku_rows:
                        total_upsert += upsert_item_skus(session, sku_rows)
                    if up_rows:
                        total_upsert += upsert_item_ups(session, up_rows)

                has_next = bool(data.get("has_next"))
                if not has_next:
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, page_index, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def sync_produced_batches_from_purchasein(
    owner_co_id: int | None = None,
    page_size: int = 500,
    max_pages: int = 5000,
    window_days: int = 7,
    start_datetime: str | None = None,
) -> dict[str, Any]:
    resource = "produced_batch"
    dimension = {"owner_co_id": int(owner_co_id) if owner_co_id is not None else None}
    job_id = None
    with session_scope() as session:
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        job = _create_job(session, resource, dimension, job_type="incremental")
        job_id = int(job.id)
        start_dt = checkpoint.cursor_datetime

    now = datetime.now()
    window = timedelta(days=max(1, int(window_days)))
    if start_datetime:
        parsed = parse_datetime(start_datetime)
        if parsed is not None:
            start_dt = parsed
    if start_dt is None:
        start_dt = now - window
    if start_dt > now:
        start_dt = now - window

    total_upsert = 0
    api_calls = 0
    last_error = None
    ok = True
    slice_count = 0

    try:
        while start_dt < now:
            end_dt = min(start_dt + window, now)
            page_index = 1
            while page_index <= max_pages:
                params: dict[str, Any] = {
                    "page_index": int(page_index),
                    "page_size": int(page_size),
                    "modified_begin": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_end": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                }
                if owner_co_id is not None:
                    params["owner_co_id"] = int(owner_co_id)
                payload = await jst_api_call_with_page_retry("/open/webapi/wmsapi/purchasein/purchaseinquery", params)
                api_calls += 1
                if payload.get("code") != 0:
                    ok = False
                    last_error = f"code={payload.get('code')} msg={payload.get('msg')}"
                    break
                data = payload.get("data") or {}
                datas = data.get("datas") or []
                batch_rows = []
                for pi in datas:
                    if not isinstance(pi, dict):
                        continue
                    io_id = int(pi.get("io_id") or 0)
                    wms_co_id = to_int(pi.get("wms_co_id"))
                    for item in pi.get("items") or []:
                        if not isinstance(item, dict):
                            continue
                        for batch in item.get("batchs") or []:
                            if not isinstance(batch, dict):
                                continue
                            batch_rows.append({
                                "sku_id": str(item.get("sku_id") or ""),
                                "i_id": str(item.get("i_id") or ""),
                                "batch_id": str(batch.get("batch_id") or ""),
                                "produced_date": parse_datetime(batch.get("product_date") or batch.get("produced_date")),
                                "expiration_date": parse_datetime(batch.get("expiration_date")),
                                "supplier_id": to_int(batch.get("supplier_id")),
                                "supplier_name": str(batch.get("supplier_name") or ""),
                                "udi": str(batch.get("udi") or ""),
                                "qty": batch.get("qty", None),
                                "status": str(batch.get("status") or ""),
                                "wms_co_id": wms_co_id,
                                "source_io_id": io_id,
                                "source_io_type": "purchasein",
                                "created": parse_datetime(batch.get("created")),
                                "raw_json": json.dumps(batch, ensure_ascii=False),
                            })
                with session_scope() as session:
                    if batch_rows:
                        total_upsert += upsert_produced_batches(session, batch_rows)

                has_next = bool(data.get("has_next"))
                if not has_next:
                    break
                page_index += 1
                await asyncio.sleep(0)
            if not ok:
                break
            with session_scope() as session:
                checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
                checkpoint.cursor_datetime = end_dt
                checkpoint.last_success_at = checkpoint.updated_at
                checkpoint.last_error = None
            slice_count += 1
            start_dt = end_dt
            await asyncio.sleep(0)
    except Exception as e:
        ok = False
        last_error = str(e)

    with session_scope() as session:
        if job_id is not None:
            _finish_job(session, job_id, ok, total_upsert, slice_count, api_calls, last_error)
        checkpoint = _get_or_create_checkpoint(session, resource, dimension, cursor_type="modified_window")
        checkpoint.last_error = last_error if not ok else None

    return {
        "ok": ok,
        "job_id": job_id,
        "resource": resource,
        "slice_count": slice_count,
        "api_call_count": api_calls,
        "row_count": total_upsert,
        "last_error": last_error,
    }


async def run_sync(resource: str, payload: dict[str, Any]) -> dict[str, Any]:
    resource = (resource or "").strip().lower()
    if resource == "inventory":
        return await sync_inventory(
            wms_co_id=to_int(payload.get("wms_co_id")) or 0,
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource == "order":
        return await sync_orders(
            shop_id=to_int(payload.get("shop_id")),
            archive=bool(payload.get("archive") or False),
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"order_archive", "order_archived"}:
        return await sync_orders(
            shop_id=to_int(payload.get("shop_id")),
            archive=True,
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource == "aftersale":
        return await sync_aftersales(
            shop_id=to_int(payload.get("shop_id")),
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"aftersale_archive", "aftersale_archived"}:
        return await sync_aftersales(
            shop_id=to_int(payload.get("shop_id")),
            archive=True,
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"order_action_log", "order_action", "order_actionlog"}:
        return await sync_order_action_logs(
            action_name=str(payload.get("action_name") or ""),
            o_id=to_int(payload.get("o_id")),
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 800,
        )
    if resource in {"inventory_count", "inventorycount"}:
        return await sync_inventory_counts(
            owner_co_id=to_int(payload.get("owner_co_id")),
            status=str(payload.get("status") or ""),
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"pack_inventory", "packinventory"}:
        return await sync_pack_inventory(
            wms_co_id=to_int(payload.get("wms_co_id")),
            owner_co_id=to_int(payload.get("owner_co_id")),
            pack_type=str(payload.get("pack_type") or ""),
            is_load_all_wms=bool(payload.get("is_load_all_wms") or False),
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
        )
    if resource in {"outbound", "out"}:
        return await sync_outbounds(
            shop_id=to_int(payload.get("shop_id")),
            wms_co_id=to_int(payload.get("wms_co_id")),
            archive=bool(payload.get("archive") or False),
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"outbound_archive", "outbound_archived"}:
        return await sync_outbounds(
            shop_id=to_int(payload.get("shop_id")),
            wms_co_id=to_int(payload.get("wms_co_id")),
            archive=True,
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"purchaseout", "purchase_out"}:
        return await sync_purchaseouts(
            owner_co_id=to_int(payload.get("owner_co_id")),
            status=str(payload.get("status") or ""),
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"purchasein", "purchase_in"}:
        return await sync_purchaseins(
            owner_co_id=to_int(payload.get("owner_co_id")),
            wms_co_id=to_int(payload.get("wms_co_id")),
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"shop", "shops"}:
        return await sync_shops(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
        )
    if resource in {"company_user", "company_users"}:
        return await sync_company_users(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 2000,
        )
    if resource in {"wms_partner", "wms_partners"}:
        return await sync_wms_partners(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 2000,
        )
    if resource in {"logistics_company", "logistics_companies"}:
        return await sync_logistics_companies(
            wms_co_id=to_int(payload.get("wms_co_id")),
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
        )
    if resource in {"drp_supplier", "drp_suppliers"}:
        return await sync_drp_partners("supplier", page_size=to_int(payload.get("page_size")) or 500, max_pages=to_int(payload.get("max_pages")) or 5000)
    if resource in {"drp_channel", "drp_channels"}:
        return await sync_drp_partners("channel", page_size=to_int(payload.get("page_size")) or 500, max_pages=to_int(payload.get("max_pages")) or 5000)
    if resource in {"drp_partner", "drp_partners"}:
        # 分销伙伴 = 供应商 + 渠道，分别拉取
        supplier_result = await sync_drp_partners("supplier", page_size=to_int(payload.get("page_size")) or 500, max_pages=to_int(payload.get("max_pages")) or 5000)
        channel_result = await sync_drp_partners("channel", page_size=to_int(payload.get("page_size")) or 500, max_pages=to_int(payload.get("max_pages")) or 5000)
        ok = supplier_result.get("ok") and channel_result.get("ok")
        return {
            "ok": ok,
            "resource": resource,
            "row_count": (supplier_result.get("row_count", 0) or 0) + (channel_result.get("row_count", 0) or 0),
            "last_error": supplier_result.get("last_error") or channel_result.get("last_error") or "",
        }
    if resource in {"category", "categories"}:
        return await sync_categories(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
        )
    if resource in {"sku", "skus"}:
        return await sync_skus(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            load_sku_bin=bool(payload.get("load_sku_bin") if payload.get("load_sku_bin") is not None else True),
        )
    if resource in {"item", "items"}:
        return await sync_items(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
        )
    if resource in {"combine_sku", "combine_skus"}:
        return await sync_combine_skus(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
        )
    if resource in {"skumap", "skumaps"}:
        return await sync_skumaps(
            shop_id=to_int(payload.get("shop_id")),
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
        )
    if resource in {"supplier_sku", "supplier_skus"}:
        return await sync_supplier_skus(
            page_size=to_int(payload.get("page_size")) or 200,
            max_pages=to_int(payload.get("max_pages")) or 2000,
        )
    if resource in {"bom", "boms"}:
        return await sync_boms(
            page_size=to_int(payload.get("page_size")) or 2000,
            max_pages=to_int(payload.get("max_pages")) or 2000,
        )
    if resource in {"sku_history_cost_price", "sku_cost_price"}:
        sku_ids = [str(x) for x in (payload.get("sku_ids") or []) if str(x).strip()]
        if not sku_ids:
            # bootstrap: auto-fetch sku_ids from synced t_jst_sku table
            try:
                from jst_models.masterdata import JstSku
                with session_scope() as session:
                    result = session.query(JstSku.sku_id).all()
                    sku_ids = [row[0] for row in result if row[0]]
            except Exception:
                pass
        if not sku_ids:
            return {"ok": False, "error": "sku_ids is required and no SKU data synced yet"}
        return await sync_sku_history_cost_price(
            sku_ids=sku_ids,
            wms_co_ids=[to_int(x) for x in (payload.get("wms_co_ids") or []) if to_int(x) is not None] or None,
            get_way=str(payload.get("get_way") or "newest"),
        )
    if resource in {"supplier", "suppliers"}:
        return await sync_suppliers(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
        )
    if resource in {"purchase", "purchases"}:
        return await sync_purchases(
            status=str(payload.get("status") or ""),
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"manufacture", "manufactures"}:
        return await sync_manufactures(
            date_type=to_int(payload.get("date_type")) or 1,  # 1=创建时间
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"purchase_booking", "purchasebooking", "purchase_bookings"}:
        return await sync_purchase_bookings(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"allocate", "allocates"}:
        return await sync_allocates(
            owner_co_id=to_int(payload.get("owner_co_id")),
            type=str(payload.get("type") or ""),
            page_size=to_int(payload.get("page_size")) or 30,
            max_pages=to_int(payload.get("max_pages")) or 800,
            window_days=to_int(payload.get("window_days")) or 1,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"otherinout", "other_inout", "otherinouts"}:
        return await sync_otherinouts(
            owner_co_id=to_int(payload.get("owner_co_id")),
            wms_co_id=to_int(payload.get("wms_co_id")),
            status=str(payload.get("status") or ""),
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"logistic", "logistics"}:
        return await sync_logistics(
            shop_id=to_int(payload.get("shop_id")),
            date_type=to_int(payload.get("date_type")) or 0,
            page_size=to_int(payload.get("page_size")) or 30,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"logistic_archive", "logistics_archive"}:
        return await sync_logistics(
            shop_id=to_int(payload.get("shop_id")),
            date_type=to_int(payload.get("date_type")) or 3,  # 3=发货时间
            is_archive=True,
            page_size=to_int(payload.get("page_size")) or 30,
            max_pages=to_int(payload.get("max_pages")) or 800,
            window_days=to_int(payload.get("window_days")) or 1,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"aftersale_received", "aftersale_receiveds"}:
        return await sync_aftersale_received(
            shop_id=to_int(payload.get("shop_id")),
            wms_co_id=to_int(payload.get("wms_co_id")),
            page_size=to_int(payload.get("page_size")) or 30,
            max_pages=to_int(payload.get("max_pages")) or 800,
            window_days=to_int(payload.get("window_days")) or 1,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"as_express_register", "as_express"}:
        return await sync_as_express_registers(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"cb_channels", "cb_channel"}:
        return await sync_cb_channels()
    if resource in {"cb_item_declare", "cb_item_declares"}:
        return await sync_cb_item_declares(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"cb_order", "cb_orders"}:
        return await sync_cb_orders(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"cb_refund", "cb_refunds"}:
        return await sync_cb_refunds(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    if resource in {"cb_package_info", "cb_package"}:
        return await sync_cb_package_info(str(payload.get("package_id") or ""))
    if resource in {"allocate_fee", "allocate_fees"}:
        # bootstrap 时自动用时间范围兜底 + 从本地 allocate 表取 io_ids
        modify_start = str(payload.get("modify_start_time") or "")
        modify_end = str(payload.get("modify_end_time") or "")
        io_ids = [str(x) for x in (payload.get("io_ids") or []) if str(x).strip()] or None
        first_trip_codes = [str(x) for x in (payload.get("first_trip_codes") or []) if str(x).strip()] or None
        if not modify_start:
            start_dt_str = str(payload.get("start_datetime") or "") or "2020-01-01"
            modify_start = parse_datetime(start_dt_str)
            modify_start = modify_start.strftime("%Y-%m-%d %H:%M:%S") if modify_start else ""
            modify_end = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if not io_ids and not first_trip_codes:
            # 从已同步的 t_jst_allocate 表获取 io_id 列表（取最近1000条）
            try:
                from jst_models.outbound import JstAllocate
                with session_scope() as session:
                    result = session.query(JstAllocate.io_id).order_by(JstAllocate.modified.desc()).limit(1000).all()
                    io_ids = [str(row[0]) for row in result if row[0]]
            except Exception:
                pass
        if not io_ids and not first_trip_codes:
            return {"ok": False, "error": "io_ids or first_trip_codes is required, and no allocate data synced yet"}
        return await sync_allocate_fees(
            modify_start_time=modify_start,
            modify_end_time=modify_end,
            io_ids=io_ids,
            first_trip_codes=first_trip_codes,
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 800,
        )
    if resource in {"item_sku_up", "item_sku", "item_up"}:
        return await sync_item_sku_up_from_items(
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
        )
    if resource in {"produced_batch", "produced_batches"}:
        return await sync_produced_batches_from_purchasein(
            owner_co_id=to_int(payload.get("owner_co_id")),
            page_size=to_int(payload.get("page_size")) or 500,
            max_pages=to_int(payload.get("max_pages")) or 5000,
            window_days=to_int(payload.get("window_days")) or 7,
            start_datetime=str(payload.get("start_datetime") or "") or None,
        )
    return {"ok": False, "error": f"unsupported resource: {resource}"}
