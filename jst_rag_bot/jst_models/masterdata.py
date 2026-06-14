from __future__ import annotations

from datetime import datetime

from sqlalchemy import BIGINT, Boolean, DateTime, Index, Integer, String
from sqlalchemy.dialects.mysql import LONGTEXT, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column

from config import MYSQL_TABLE_PREFIX
from db import Base
from .sync import TimestampMixin


class JstShop(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_shop"

    shop_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    shop_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    shop_site: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    shop_url: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    nick: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    session_expired: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    session_uid: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    short_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    group_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    group_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    session_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_shop_co", JstShop.co_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_shop_session_status", JstShop.session_status)


class JstCompanyUser(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_company_user"

    u_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    enabled: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    last_login_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    ug_names_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    ug_ids: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    roles: Mapped[str] = mapped_column(LONGTEXT, default="", nullable=False)
    role_ids: Mapped[str] = mapped_column(LONGTEXT, default="", nullable=False)
    pwd_modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    emp_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    creator: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    modifier: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_company_user_modified", JstCompanyUser.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_company_user_enabled", JstCompanyUser.enabled)


class JstWmsPartner(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_wms_partner"

    wms_co_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    is_main: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    remark1: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    remark2: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_wms_partner_co", JstWmsPartner.co_id)


class JstLogisticsCompany(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_logistics_company"

    lc_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    lc_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_logistics_company_modified", JstLogisticsCompany.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_logistics_company_wms", JstLogisticsCompany.wms_co_id)


class JstDrpPartner(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_drp_partner"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    partner_type: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    co_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    partner_co_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    apply_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    confirm_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    bill_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    contact_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    supplier_remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    supplier_salesman_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    dis_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_drp_partner_type_status", JstDrpPartner.partner_type, JstDrpPartner.status)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_drp_partner_updated", JstDrpPartner.updated)


class JstCategory(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_category"

    c_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    parent_c_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    sort: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_pv: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pv_names_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    enable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_category_modified", JstCategory.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_category_parent", JstCategory.parent_c_id)


class JstSku(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_sku"

    sku_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    short_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    sale_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    cost_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    color: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    c_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    category: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    pic: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    pic_big: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    enabled: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    market_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    brand: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    supplier_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    supplier_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    sku_code: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    supplier_sku_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    supplier_i_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    vc_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    sku_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    creator: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    item_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    stock_disabled: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unit: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shelf_life: Mapped[int | None] = mapped_column(Integer, nullable=True)
    labels: Mapped[str] = mapped_column(LONGTEXT, default="", nullable=False)
    production_licence: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    l: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    w: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    h: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    is_series_number: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    batch_enabled: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    autoid: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    bin: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    other_bin_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    min_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    max_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    overflow_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    pack_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    pack_volume: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    other_price_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    other_attr_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_sku_modified", JstSku.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_sku_iid", JstSku.i_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_sku_name", JstSku.name)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_sku_brand", JstSku.brand)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_sku_enabled", JstSku.enabled)


class JstItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_item"

    i_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    c_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    c_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    s_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    c_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    pic: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    brand: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    weight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    market_price: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    vc_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    item_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    lwh_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    shelf_life: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_item_modified", JstItem.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_item_cid", JstItem.c_id)


class JstItemSku(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_item_sku"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    sale_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    cost_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    weight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(
    f"ux_{MYSQL_TABLE_PREFIX}jst_item_sku_iid_skuid",
    JstItemSku.i_id,
    JstItemSku.sku_id,
    unique=True,
)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_item_sku_sku", JstItemSku.sku_id)


class JstItemUp(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_item_up"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    p_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    p_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    pv_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    pv_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(
    f"ix_{MYSQL_TABLE_PREFIX}jst_item_up_iid",
    JstItemUp.i_id,
)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_item_up_sku", JstItemUp.sku_id)


class JstCombineSku(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_combine_sku"

    sku_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    short_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    vc_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    pic: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    sale_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    weight: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    enty_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    labels: Mapped[str] = mapped_column(LONGTEXT, default="", nullable=False)
    brand: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    cost_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    enabled: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sku_code: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    other_price_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    other_attr_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    lwh_volume_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    item_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    sku_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_combine_sku_modified", JstCombineSku.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_combine_sku_iid", JstCombineSku.i_id)


class JstCombineSkuItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_combine_sku_item"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    combine_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    src_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sale_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(
    f"ux_{MYSQL_TABLE_PREFIX}jst_combine_sku_item_combine_src",
    JstCombineSkuItem.combine_sku_id,
    JstCombineSkuItem.src_sku_id,
    unique=True,
)


class JstSkuMap(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_skumap"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    shop_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    channel: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    link_modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    c_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    raw_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    shop_price: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    pic: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    shop_created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    pull_off_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    outer_sku_code: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    type: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shop_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    link_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    sale_price_min: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    sale_price_max: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_skumap_shop_modified", JstSkuMap.shop_id, JstSkuMap.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_skumap_sku", JstSkuMap.sku_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_skumap_shop_sku", JstSkuMap.shop_sku_id)


class JstSupplierSku(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_supplier_sku"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    supplier_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    supplier_code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    supplier_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    supplier_sku_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    supplier_i_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    cost_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    pack_qty: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    delivery_day: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    purchase_url: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ux_{MYSQL_TABLE_PREFIX}jst_supplier_sku_sku_supplier", JstSupplierSku.sku_id, JstSupplierSku.supplier_id, unique=True)


class JstBomHeader(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_bom_header"

    sku_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_bom_header_modified", JstBomHeader.modified)


class JstBomItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_bom_item"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    item_type: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    outer_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    map_outer_sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    map_sku_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    map_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    map_properties_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    rm_qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    qty: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    modifier_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_bom_item_sku", JstBomItem.sku_id)


class JstSkuHistoryCostPrice(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_sku_history_cost_price"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    wms_co_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    get_way: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    newest_cost_price: Mapped[float | None] = mapped_column(DECIMAL(18, 4), nullable=True)
    cost_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_sku_history_cost_price_sku", JstSkuHistoryCostPrice.sku_id)
Index(
    f"ux_{MYSQL_TABLE_PREFIX}jst_sku_history_cost_price_key",
    JstSkuHistoryCostPrice.sku_id,
    JstSkuHistoryCostPrice.wms_co_id,
    JstSkuHistoryCostPrice.cost_date,
    unique=True,
)


class JstSupplier(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_supplier"

    supplier_id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=False)
    supplier_code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    remark2: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    remark3: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    group_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    depositbank: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    bankaccount: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    acountnumber: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_supplier_modified", JstSupplier.modified)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_supplier_code", JstSupplier.supplier_code)


class JstItemInvoiceBase(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_item_invoice_base"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    sku_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    i_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    spec: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    issuing_office: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    tax_code_short: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    tax_code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    tax_rate_str: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    tax_rate_zero_str: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    sale_price_str: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    qty_str: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    raw_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_item_invoice_base_sku", JstItemInvoiceBase.sku_id)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_item_invoice_base_iid", JstItemInvoiceBase.i_id)
