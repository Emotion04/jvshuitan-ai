from __future__ import annotations

from datetime import datetime

from sqlalchemy import BIGINT, DateTime, Index, Integer, String
from sqlalchemy.dialects.mysql import LONGTEXT, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column

from config import MYSQL_TABLE_PREFIX
from db import Base
from .sync import TimestampMixin


class JstPurchaseIn(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_purchasein"

    io_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    po_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    io_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    warehouse: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    tax_rate: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    labels: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    archived: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    merge_so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchasein_modified", JstPurchaseIn.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchasein_wms_modified", JstPurchaseIn.wms_co_id, JstPurchaseIn.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchasein_poid", JstPurchaseIn.po_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchasein_merge_soid", JstPurchaseIn.merge_so_id)


class JstPurchaseInItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_purchasein_item"

    io_i_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    io_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    unit: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    cost_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    cost_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    batch_no: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    tax_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    wh_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    f_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    out_io_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    ts: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    lock_wh_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    extend_remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    l_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    logistics_company: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchasein_item_ioid", JstPurchaseInItem.io_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchasein_item_sku", JstPurchaseInItem.sku_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchasein_item_modified", JstPurchaseInItem.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchasein_item_status_modified", JstPurchaseInItem.status, JstPurchaseInItem.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchasein_item_soid", JstPurchaseInItem.so_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchasein_item_ts", JstPurchaseInItem.ts)


class JstPurchase(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_purchase"

    po_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    po_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    supplier_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    seller: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    tax_rate: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    purchaser_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    send_address: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    plat_so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    outer_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    member_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    member_name_1688: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    online_purchase_memos: Mapped[str] = mapped_column(LONGTEXT, default="", nullable=False)
    term: Mapped[str] = mapped_column(LONGTEXT, default="", nullable=False)
    item_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    confirm_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    finish_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    receive_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    more_rate: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    freight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    lock_lwh_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    lock_priority_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    merge_po_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    source_o_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    payment_method: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchase_modified", JstPurchase.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchase_status_modified", JstPurchase.status, JstPurchase.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchase_supplier", JstPurchase.supplier_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchase_soid", JstPurchase.so_id)


class JstPurchaseItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_purchase_item"

    poi_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    po_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    plan_arive_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    delivery_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    tax_rate: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    qc_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    qc_quality_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    qc_defective_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    in_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    return_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    is_delivery: Mapped[int | None] = mapped_column(Integer, nullable=True)
    labels: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchase_item_poid", JstPurchaseItem.po_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchase_item_sku", JstPurchaseItem.sku_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchase_item_modified", JstPurchaseItem.modified)


class JstManufacture(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_manufacture"

    po_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    po_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    seller: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    send_address: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    term: Mapped[str] = mapped_column(LONGTEXT, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    purchaser_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    labels: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    print_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sub_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    weight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    volume: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    receipt_wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_manufacture_modified", JstManufacture.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_manufacture_status_modified", JstManufacture.status, JstManufacture.modified)


class JstManufactureItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_manufacture_item"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    po_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    item_kind: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    plan_arrive_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    delivery_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    processing_charges: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    io_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_manufacture_item_poid", JstManufactureItem.po_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_manufacture_item_sku", JstManufactureItem.sku_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_manufacture_item_kind", JstManufactureItem.item_kind)
Index(
    f"ux_{MYSQL_TABLE_PREFIX}jst_manufacture_item_key",
    JstManufactureItem.po_id,
    JstManufactureItem.item_kind,
    JstManufactureItem.sku_id,
    JstManufactureItem.i_id,
    JstManufactureItem.properties_value,
    unique=True,
)


class JstPurchaseBooking(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_purchase_booking"

    po_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    merge_po_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    seller_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    seller: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    external_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    plan_arrive_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    send_address: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    creator_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchase_booking_modified", JstPurchaseBooking.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchase_booking_status_modified", JstPurchaseBooking.status, JstPurchaseBooking.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchase_booking_external", JstPurchaseBooking.external_id)


class JstPurchaseBookingItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_purchase_booking_item"

    poi_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    po_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    plan_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    plan_arrive_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    in_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchase_booking_item_poid", JstPurchaseBookingItem.po_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchase_booking_item_sku", JstPurchaseBookingItem.sku_id)


class JstSkuSn(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_sku_sn"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    sn: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    source_io_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    source_io_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    warehouse: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(
    f"ux_{MYSQL_TABLE_PREFIX}jst_sku_sn_sn",
    JstSkuSn.sn,
    unique=True,
)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_sku_sn_sku", JstSkuSn.sku_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_sku_sn_source", JstSkuSn.source_io_id)


class JstPackSn(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_pack_sn"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    pack_sn: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    sku_sns_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    source_io_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    source_io_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    warehouse: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(
    f"ux_{MYSQL_TABLE_PREFIX}jst_pack_sn_sn",
    JstPackSn.pack_sn,
    unique=True,
)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_pack_sn_sku", JstPackSn.sku_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_pack_sn_source", JstPackSn.source_io_id)


class JstProducedBatch(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_produced_batch"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    batch_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    produced_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    expiration_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    supplier_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    udi: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    source_io_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    source_io_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(
    f"ux_{MYSQL_TABLE_PREFIX}jst_produced_batch_sku_batch",
    JstProducedBatch.sku_id,
    JstProducedBatch.batch_id,
    unique=True,
)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_produced_batch_batch", JstProducedBatch.batch_id)
