from __future__ import annotations

from datetime import datetime

from sqlalchemy import BIGINT, Boolean, DateTime, Index, Integer, String
from sqlalchemy.dialects.mysql import LONGTEXT, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column

from config import MYSQL_TABLE_PREFIX
from db import Base
from .sync import TimestampMixin


class JstOutbound(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_outbound"

    io_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    o_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    order_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    invoice_title: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    shop_buyer_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    open_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)

    receiver_country: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    receiver_state: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_city: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_district: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_town: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_address: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    receiver_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_phone: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    receiver_mobile: Mapped[str] = mapped_column(String(64), default="", nullable=False)

    buyer_message: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    is_cod: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pay_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    paid_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    free_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    freight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    first_freight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    outerwms_freight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    weight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    f_weight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    f_volume: Mapped[str] = mapped_column(String(64), default="", nullable=False)

    l_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    lc_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    io_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    stock_enabled: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    labels: Mapped[str] = mapped_column(LONGTEXT, default="", nullable=False)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    owner_oid: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    business_staff: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    currency: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    pay_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    logistics_company: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    wave_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    seller_flag: Mapped[int | None] = mapped_column(Integer, nullable=True)
    merge_so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    node: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    ts: Mapped[int | None] = mapped_column(BIGINT, nullable=True)

    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_outbound_shop_modified", JstOutbound.shop_id, JstOutbound.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_outbound_status_modified", JstOutbound.status, JstOutbound.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_outbound_lid", JstOutbound.l_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_outbound_soid", JstOutbound.so_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_outbound_wms_modified", JstOutbound.wms_co_id, JstOutbound.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_outbound_ts", JstOutbound.ts)


class JstOutboundItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_outbound_item"

    io_i_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    io_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    sale_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    io_i_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    sale_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    unit: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    sale_base_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    combine_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    is_gift: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    outer_io_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    batch_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    product_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    supplier_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    expiration_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_outbound_item_ioid", JstOutboundItem.io_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_outbound_item_sku", JstOutboundItem.sku_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_outbound_item_raw_so", JstOutboundItem.raw_so_id)


class JstPurchaseOut(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_purchaseout"

    io_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    io_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    created_po_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    f_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    warehouse: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    receiver_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_mobile: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    receiver_state: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_city: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_district: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_address: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    wh_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    po_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    wms_co_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    seller_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    seller_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    labels: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    wave_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    logistics_company: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    free_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    lc_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    l_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    archived: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    creator_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    lock_wh_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    lock_wh_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    out_io_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchaseout_modified", JstPurchaseOut.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchaseout_status_modified", JstPurchaseOut.status, JstPurchaseOut.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchaseout_soid", JstPurchaseOut.so_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchaseout_lid", JstPurchaseOut.l_id)


class JstPurchaseOutItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_purchaseout_item"

    ioi_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    io_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    tax_rate: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    cost_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    cost_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    batch_no: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchaseout_item_ioid", JstPurchaseOutItem.io_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_purchaseout_item_sku", JstPurchaseOutItem.sku_id)


class JstAllocate(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_allocate"

    io_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    io_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    warehouse: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    link_warehouse: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    f_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    wh_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    link_wh_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    link_wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    link_io_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    wave_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    creator_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    lock_wh_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    lock_link_wh_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    out_io_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    labels_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    receiver_name_en: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    receiver_mobile_en: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    receiver_state: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_city: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_district: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_address: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    l_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    lc_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    logistics_company: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_allocate_modified", JstAllocate.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_allocate_status_modified", JstAllocate.status, JstAllocate.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_allocate_soid", JstAllocate.so_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_allocate_lid", JstAllocate.l_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_allocate_wms_modified", JstAllocate.wms_co_id, JstAllocate.modified)





class JstAllocateItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_allocate_item"

    ioi_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    io_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    cost_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    cost_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    r_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    batch_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    product_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    expiration_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    unit: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_allocate_item_ioid", JstAllocateItem.io_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_allocate_item_sku", JstAllocateItem.sku_id)


class JstOtherInOut(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_otherinout"

    io_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    io_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    f_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    warehouse: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    receiver_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_mobile: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    receiver_state: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_city: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_district: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_address: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    wh_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    labels: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    creator_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    wave_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    drop_co_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    inout_user: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    l_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    lc_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    logistics_company: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    lock_wh_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    lock_wh_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    ts: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_otherinout_modified", JstOtherInOut.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_otherinout_status_modified", JstOtherInOut.status, JstOtherInOut.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_otherinout_type_modified", JstOtherInOut.type, JstOtherInOut.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_otherinout_wms_modified", JstOtherInOut.wms_co_id, JstOtherInOut.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_otherinout_soid", JstOtherInOut.so_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_otherinout_lid", JstOtherInOut.l_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_otherinout_ts", JstOtherInOut.ts)


class JstOtherInOutItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_otherinout_item"

    ioi_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    io_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    unit: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    cost_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    cost_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    sale_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    sale_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    batch_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    product_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    expiration_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_otherinout_item_ioid", JstOtherInOutItem.io_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_otherinout_item_sku", JstOtherInOutItem.sku_id)
