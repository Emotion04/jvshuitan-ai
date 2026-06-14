# -*- coding:utf-8 -*-
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.mysql import LONGTEXT, LONGBLOB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from config import MYSQL_TABLE_PREFIX
from db import Base


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ChatSession(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}chat_session"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    current_topic: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    last_api_url: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    last_result_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    topic_memory_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    snapshot_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)

    messages = relationship("ChatMessage", back_populates="session", cascade="all, delete-orphan")
    api_calls = relationship("ApiCall", back_populates="session", cascade="all, delete-orphan")
    api_results = relationship("ApiResult", back_populates="session", cascade="all, delete-orphan")
    memory_items = relationship("MemoryItem", back_populates="session", cascade="all, delete-orphan")


class ChatMessage(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}chat_message"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey(f"{ChatSession.__tablename__}.id"), nullable=False, index=True)
    request_id: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    content: Mapped[str] = mapped_column(LONGTEXT, default="", nullable=False)
    route_type: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    route_reason: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    message_type: Mapped[str] = mapped_column(String(32), default="text", nullable=False)
    linked_api_call_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    linked_api_result_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)

    session = relationship("ChatSession", back_populates="messages")


class ApiCall(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}api_call"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey(f"{ChatSession.__tablename__}.id"), nullable=False, index=True)
    message_id: Mapped[int | None] = mapped_column(ForeignKey(f"{ChatMessage.__tablename__}.id"), nullable=True, index=True)
    api_path: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    tool_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    request_args_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    normalized_args_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    page_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    success: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result_summary_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)

    session = relationship("ChatSession", back_populates="api_calls")
    message = relationship("ChatMessage")
    api_result = relationship("ApiResult", back_populates="api_call", uselist=False)


class ApiResult(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}api_result"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey(f"{ChatSession.__tablename__}.id"), nullable=False, index=True)
    message_id: Mapped[int | None] = mapped_column(ForeignKey(f"{ChatMessage.__tablename__}.id"), nullable=True, index=True)
    api_call_id: Mapped[int | None] = mapped_column(ForeignKey(f"{ApiCall.__tablename__}.id"), nullable=True, index=True)
    api_path: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    tool_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    result_type: Mapped[str] = mapped_column(String(32), default="table", nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    headers_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    summary_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    stats_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    sample_rows_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    tool_calls_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)
    blob_storage_type: Mapped[str] = mapped_column(String(32), default="db_gzip", nullable=False)
    blob_path: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    storage_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result_json_gzip: Mapped[bytes | None] = mapped_column(LONGBLOB, nullable=True)

    session = relationship("ChatSession", back_populates="api_results")
    message = relationship("ChatMessage")
    api_call = relationship("ApiCall", back_populates="api_result")


class MemoryItem(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}memory_item"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey(f"{ChatSession.__tablename__}.id"), nullable=False, index=True)
    memory_type: Mapped[str] = mapped_column(String(64), default="note", nullable=False, index=True)
    memory_key: Mapped[str] = mapped_column(String(512), default="", nullable=False, index=True)
    memory_value: Mapped[str] = mapped_column(Text, default="", nullable=False)
    source_message_id: Mapped[int | None] = mapped_column(ForeignKey(f"{ChatMessage.__tablename__}.id"), nullable=True, index=True)
    score: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    embedding_dim: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    embedding_text_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    embedding_vector_json: Mapped[str] = mapped_column(LONGTEXT, default="[]", nullable=False)

    session = relationship("ChatSession", back_populates="memory_items")
    source_message = relationship("ChatMessage")


class MessageResultLink(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}message_result_link"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[int] = mapped_column(ForeignKey(f"{ChatMessage.__tablename__}.id"), nullable=False, index=True)
    api_result_id: Mapped[int] = mapped_column(ForeignKey(f"{ApiResult.__tablename__}.id"), nullable=False, index=True)
    relation_type: Mapped[str] = mapped_column(String(32), default="primary", nullable=False)

    message = relationship("ChatMessage")
    api_result = relationship("ApiResult")


# ==================== 聚合统计表（三层数据策略 - 冷聚合层） ====================

class OrderDailyStats(Base, TimestampMixin):
    """订单日统计聚合表"""
    __tablename__ = f"{MYSQL_TABLE_PREFIX}order_daily_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stat_date: Mapped[datetime] = mapped_column(DateTime(timezone=False), nullable=False, index=True)
    shop_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shop_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    order_status: Mapped[str] = mapped_column(String(50), default="", nullable=False)
    order_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_amount: Mapped[float] = mapped_column(default=0.0, nullable=False)
    paid_amount: Mapped[float] = mapped_column(default=0.0, nullable=False)
    refund_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    refund_amount: Mapped[float] = mapped_column(default=0.0, nullable=False)
    cod_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)


class AftersaleDailyStats(Base, TimestampMixin):
    """售后单日统计聚合表"""
    __tablename__ = f"{MYSQL_TABLE_PREFIX}aftersale_daily_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stat_date: Mapped[datetime] = mapped_column(DateTime(timezone=False), nullable=False, index=True)
    shop_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shop_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    refund_status: Mapped[str] = mapped_column(String(50), default="", nullable=False)
    as_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    refund_amount: Mapped[float] = mapped_column(default=0.0, nullable=False)
    item_quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)


class OutboundDailyStats(Base, TimestampMixin):
    """出库单日统计聚合表"""
    __tablename__ = f"{MYSQL_TABLE_PREFIX}outbound_daily_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stat_date: Mapped[datetime] = mapped_column(DateTime(timezone=False), nullable=False, index=True)
    shop_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shop_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    outbound_status: Mapped[str] = mapped_column(String(50), default="", nullable=False)
    outbound_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_amount: Mapped[float] = mapped_column(default=0.0, nullable=False)
    sku_quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)


class PurchaseDailyStats(Base, TimestampMixin):
    """采购单日统计聚合表"""
    __tablename__ = f"{MYSQL_TABLE_PREFIX}purchase_daily_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stat_date: Mapped[datetime] = mapped_column(DateTime(timezone=False), nullable=False, index=True)
    supplier_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    supplier_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    purchase_status: Mapped[str] = mapped_column(String(50), default="", nullable=False)
    purchase_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_amount: Mapped[float] = mapped_column(default=0.0, nullable=False)
    item_quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)


class InventoryDailySnapshot(Base, TimestampMixin):
    """库存日快照聚合表（每日库存盘点）"""
    __tablename__ = f"{MYSQL_TABLE_PREFIX}inventory_daily_snapshot"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stat_date: Mapped[datetime] = mapped_column(DateTime(timezone=False), nullable=False, index=True)
    wms_co_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sku_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_lock_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_defective_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_virtual_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)


class AggregateBootstrapProgress(Base, TimestampMixin):
    """聚合引导进度表（记录每个资源的聚合构建进度）"""
    __tablename__ = f"{MYSQL_TABLE_PREFIX}aggregate_bootstrap_progress"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    resource: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    last_slice_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    total_slices: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_slices: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_msg: Mapped[str] = mapped_column(String(1024), default="", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}chat_message_session_created", ChatMessage.session_id, ChatMessage.created_at)
Index(f"ix_{MYSQL_TABLE_PREFIX}api_call_session_created", ApiCall.session_id, ApiCall.created_at)
Index(f"ix_{MYSQL_TABLE_PREFIX}api_result_session_created", ApiResult.session_id, ApiResult.created_at)
Index(f"ix_{MYSQL_TABLE_PREFIX}memory_item_session_type", MemoryItem.session_id, MemoryItem.memory_type)
Index(f"ix_{MYSQL_TABLE_PREFIX}message_result_link_message_result", MessageResultLink.message_id, MessageResultLink.api_result_id)

# 聚合表复合索引
Index(f"ix_{MYSQL_TABLE_PREFIX}order_daily_date_shop_status", OrderDailyStats.stat_date, OrderDailyStats.shop_id, OrderDailyStats.order_status)
Index(f"ix_{MYSQL_TABLE_PREFIX}aftersale_daily_date_shop_status", AftersaleDailyStats.stat_date, AftersaleDailyStats.shop_id, AftersaleDailyStats.refund_status)
Index(f"ix_{MYSQL_TABLE_PREFIX}outbound_daily_date_shop_status", OutboundDailyStats.stat_date, OutboundDailyStats.shop_id, OutboundDailyStats.outbound_status)
Index(f"ix_{MYSQL_TABLE_PREFIX}purchase_daily_date_supplier_status", PurchaseDailyStats.stat_date, PurchaseDailyStats.supplier_id, PurchaseDailyStats.purchase_status)
Index(f"ix_{MYSQL_TABLE_PREFIX}inventory_snapshot_date_wms", InventoryDailySnapshot.stat_date, InventoryDailySnapshot.wms_co_id)
