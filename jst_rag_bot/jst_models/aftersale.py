from __future__ import annotations

from datetime import datetime

from sqlalchemy import BIGINT, Boolean, DateTime, Index, Integer, String
from sqlalchemy.dialects.mysql import LONGTEXT, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column

from config import MYSQL_TABLE_PREFIX
from db import Base
from .sync import TimestampMixin


class JstAfterSale(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_aftersale"

    as_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    outer_as_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    o_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    type: Mapped[str] = mapped_column(String(64), default="", nullable=False)

    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    as_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_status: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    question_type: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    warehouse: Mapped[str] = mapped_column(String(255), default="", nullable=False)

    refund: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    payment: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    free_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    good_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    node: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    order_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)

    shop_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    logistics_company: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    l_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    wh_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    confirm_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    freight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)

    drp_co_id_from: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    drp_co_id_to: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    drp_co_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    receiver_mobile: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    receiver_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    shop_buyer_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    labels: Mapped[str] = mapped_column(LONGTEXT, default="", nullable=False)

    ts: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_shop_modified", JstAfterSale.shop_id, JstAfterSale.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_status_modified", JstAfterSale.status, JstAfterSale.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_soid", JstAfterSale.so_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_lid", JstAfterSale.l_id)


class JstAfterSaleItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_aftersale_item"

    asi_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    as_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    r_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    defective_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    pic: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    outer_oi_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    sku_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    recieve_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    combine_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    raw_so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_item_asid", JstAfterSaleItem.as_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_item_sku", JstAfterSaleItem.sku_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_item_outer_oi", JstAfterSaleItem.outer_oi_id)


class JstAfterSaleReceived(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_aftersale_received"

    io_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    o_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    as_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    owner_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    owner_co_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    l_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    logistics_company: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    creator: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    creator_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    io_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    warehouse: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    lc_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    aftersale_remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    ts: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    wh_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    drp_co_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    drp_co_id_to: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    drp_co_id_from: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_received_modified", JstAfterSaleReceived.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_received_shop_modified", JstAfterSaleReceived.shop_id, JstAfterSaleReceived.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_received_soid", JstAfterSaleReceived.so_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_received_lid", JstAfterSaleReceived.l_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_received_wms_modified", JstAfterSaleReceived.wms_co_id, JstAfterSaleReceived.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_received_ts", JstAfterSaleReceived.ts)


class JstAfterSaleReceivedItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_aftersale_received_item"

    ioi_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    io_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    unit: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    sale_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    sale_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    raw_so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    bu_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_received_item_ioid", JstAfterSaleReceivedItem.io_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_aftersale_received_item_sku", JstAfterSaleReceivedItem.sku_id)


class JstAsExpressRegister(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_as_express_register"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    l_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    logistics_company: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    total_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    warehouse_receipt: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    creator_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    warehouse_remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    labels: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    wms_co_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    receipt_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    timestamp: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_as_express_register_lid", JstAsExpressRegister.l_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_as_express_register_created", JstAsExpressRegister.created)
Index(
    f"ux_{MYSQL_TABLE_PREFIX}jst_as_express_register_lid_created",
    JstAsExpressRegister.l_id,
    JstAsExpressRegister.created,
    unique=True,
)
