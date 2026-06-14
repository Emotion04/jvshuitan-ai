from __future__ import annotations

from datetime import datetime

from sqlalchemy import BIGINT, Boolean, DateTime, Index, Integer, String
from sqlalchemy.dialects.mysql import LONGTEXT, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column

from config import MYSQL_TABLE_PREFIX
from db import Base
from .sync import TimestampMixin


class JstOrder(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_order"

    o_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    shop_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)

    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_status: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    order_from: Mapped[str] = mapped_column(String(64), default="", nullable=False)

    order_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    pay_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    send_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)

    pay_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    paid_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    freight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    first_freight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    outerwms_freight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    free_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)

    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    node: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    labels: Mapped[str] = mapped_column(LONGTEXT, default="", nullable=False)
    seller_flag: Mapped[int | None] = mapped_column(Integer, nullable=True)

    shop_buyer_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    open_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)

    receiver_country: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    receiver_state: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_city: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_district: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_town: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_address: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    receiver_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_mobile: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    receiver_phone: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    receiver_email: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    receiver_zip: Mapped[str] = mapped_column(String(64), default="", nullable=False)

    logistics_company: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    lc_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    l_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)

    question_type: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    question_desc: Mapped[str] = mapped_column(String(512), default="", nullable=False)

    outer_pay_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    invoice_title: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    invoice_type: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    invoice_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    buyer_tax_no: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    currency: Mapped[str] = mapped_column(String(64), default="", nullable=False)

    plan_delivery_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    shipment: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    merge_so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    is_cod: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    ts: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ux_{MYSQL_TABLE_PREFIX}jst_order_shop_so", JstOrder.shop_id, JstOrder.so_id, unique=True)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_order_shop_modified", JstOrder.shop_id, JstOrder.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_order_status_modified", JstOrder.status, JstOrder.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_order_lid", JstOrder.l_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_order_merge_so", JstOrder.merge_so_id)


class JstOrderPay(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_order_pay"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    o_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    is_order_pay: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    buyer_account: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    pay_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    outer_pay_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    pay_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    payment: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    pay_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_order_pay_oid", JstOrderPay.o_id)
Index(f"ux_{MYSQL_TABLE_PREFIX}jst_order_pay_oid_payid", JstOrderPay.o_id, JstOrderPay.pay_id, unique=True)


class JstOrderItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_order_item"

    oid: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    o_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    base_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    refund_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    refund_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    refund_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    item_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    outer_oi_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    show_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    src_combine_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    sku_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    is_gift: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    produced_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    batch_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    expiration_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    ts: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_order_item_oid", JstOrderItem.o_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_order_item_sku", JstOrderItem.sku_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_order_item_outer_oi", JstOrderItem.outer_oi_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_order_item_raw_so", JstOrderItem.raw_so_id)


class JstOrderActionLog(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_order_action_log"

    oa_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    o_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    remark: Mapped[str] = mapped_column(LONGTEXT, default="", nullable=False)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    creator_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_order_action_log_oid_created", JstOrderActionLog.o_id, JstOrderActionLog.created)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_order_action_log_created", JstOrderActionLog.created)


class JstLogistic(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_logistic"

    o_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    shop_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    as_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    send_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    freight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    weight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    lc_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    l_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    logistics_company: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_logistic_shop_send", JstLogistic.shop_id, JstLogistic.send_date)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_logistic_modified", JstLogistic.updated_at)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_logistic_lid", JstLogistic.l_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_logistic_soid", JstLogistic.so_id)


class JstLogisticItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_logistic_item"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    o_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outer_oi_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    refund_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    cls_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_logistic_item_oid", JstLogisticItem.o_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_logistic_item_sku", JstLogisticItem.sku_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_logistic_item_outer_oi", JstLogisticItem.outer_oi_id)
Index(
    f"ux_{MYSQL_TABLE_PREFIX}jst_logistic_item_key",
    JstLogisticItem.o_id,
    JstLogisticItem.outer_oi_id,
    JstLogisticItem.sku_id,
    unique=True,
)


class JstCbChannel(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_cb_channel"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    delivery_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    delivery_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    original_delivery_code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    original_delivery_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    open_channels_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ux_{MYSQL_TABLE_PREFIX}jst_cb_channel_delivery", JstCbChannel.delivery_id, unique=True)


class JstCbItemDeclare(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_cb_item_declare"

    sku_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    declare_name_z_n: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    declare_name_e_n: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    declare_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    is_get_price: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    declare_weight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    is_get_weight: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    hs_code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    post_tax_num: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    unit1: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    unit2: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    is_liquid: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_battery: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_paste: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_powder: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_magnetic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_fluid: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_special_cargo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    other_attr_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    attrinfos_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_cb_item_declare_modified", JstCbItemDeclare.modified)


class JstCbOrder(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_cb_order"

    o_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_status: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    order_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    send_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    pay_amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    freight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    first_freight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    outerwms_freight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    weight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    f_weight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    receiver_country: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    receiver_state: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_city: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_district: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_town: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_address: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    receiver_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    receiver_mobile: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    receiver_phone: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    receiver_zip: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    logistics_company: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    lc_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    l_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    currency: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    labels: Mapped[str] = mapped_column(LONGTEXT, default="", nullable=False)
    ts: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_cb_order_shop_modified", JstCbOrder.shop_id, JstCbOrder.updated_at)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_cb_order_status", JstCbOrder.status)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_cb_order_soid", JstCbOrder.so_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_cb_order_lid", JstCbOrder.l_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_cb_order_ts", JstCbOrder.ts)


class JstCbOrderItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_cb_order_item"

    oid: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    o_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    amount: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    base_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    refund_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    is_gift: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    item_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    batch_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    produced_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    expiration_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_cb_order_item_oid", JstCbOrderItem.o_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_cb_order_item_sku", JstCbOrderItem.sku_id)


class JstCbRefund(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_cb_refund"

    as_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    outer_as_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    o_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    so_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_status: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    refund: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    payment: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    good_status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    logistics_company: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    l_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    wms_co_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    ts: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_cb_refund_modified", JstCbRefund.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_cb_refund_soid", JstCbRefund.so_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_cb_refund_lid", JstCbRefund.l_id)


class JstCbRefundItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_cb_refund_item"

    asi_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    as_id: Mapped[int] = mapped_column(BIGINT, nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    qty: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    defective_qty: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    price: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    amount: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    pic: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    outer_oi_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    sku_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    r_qty: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    combine_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    receive_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    shop_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    is_gift: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_cb_refund_item_asid", JstCbRefundItem.as_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_cb_refund_item_sku", JstCbRefundItem.sku_id)


class JstCbPackageInfo(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_cb_package_info"

    package_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    warehouse_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    warehouse_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


class JstAllocateFee(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_allocate_fee"

    first_trip_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    modify_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    real_sent_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    io_ids_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    logistics_info_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    sku_fees_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_allocate_fee_modify", JstAllocateFee.modify_time)
