from __future__ import annotations

from datetime import datetime

from sqlalchemy import BIGINT, DateTime, Index, Integer, String
from sqlalchemy.dialects.mysql import LONGTEXT, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column

from config import MYSQL_TABLE_PREFIX
from db import Base
from .sync import TimestampMixin


class JstInventory(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_inventory"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    sku_id: Mapped[str] = mapped_column(String(64), nullable=False)
    wms_co_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    ts: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)

    qty: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    order_lock: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    pick_lock: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    virtual_qty: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    purchase_qty: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    return_qty: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    in_qty: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    defective_qty: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    customize_qty_1: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    customize_qty_2: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    customize_qty_3: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    allocate_qty: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    sale_refund_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    min_qty: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    max_qty: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    lock_qty: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(
    f"ux_{MYSQL_TABLE_PREFIX}jst_inventory_sku_wms",
    JstInventory.sku_id,
    JstInventory.wms_co_id,
    unique=True,
)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_inventory_wms_modified", JstInventory.wms_co_id, JstInventory.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_inventory_ts", JstInventory.ts)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_inventory_sku", JstInventory.sku_id)


class JstInventoryCount(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_inventory_count"

    io_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    io_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    warehouse: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    creator_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    wh_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    f_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    lock_wh_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    lock_wh_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    labels: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_inventory_count_modified", JstInventoryCount.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_inventory_count_wms_modified", JstInventoryCount.wms_co_id, JstInventoryCount.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_inventory_count_status_modified", JstInventoryCount.status, JstInventoryCount.modified)


class JstInventoryCountItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_inventory_count_item"

    ioi_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    io_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    r_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    batch_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    product_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    expiration_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_inventory_count_item_ioid", JstInventoryCountItem.io_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_inventory_count_item_sku", JstInventoryCountItem.sku_id)


class JstPackInventory(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_pack_inventory"

    pack_item_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    pack_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    wh_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    pack_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    bin: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    bin_group: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    batch_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    supplier_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    produced_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    expiration_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    msg: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    request_id: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_pack_inventory_wms_packitem", JstPackInventory.wms_co_id, JstPackInventory.pack_item_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_pack_inventory_sku", JstPackInventory.sku_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_pack_inventory_bin", JstPackInventory.bin)
