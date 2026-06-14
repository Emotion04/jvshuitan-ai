from __future__ import annotations

from datetime import datetime

from sqlalchemy import BIGINT, Boolean, DateTime, Index, Integer, String, func
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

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


class JstSyncCheckpoint(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_sync_checkpoint"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    resource: Mapped[str] = mapped_column(String(64), nullable=False)
    dimension_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    dimension_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    cursor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    cursor_value: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    cursor_ts: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    cursor_datetime: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    cursor_extra_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    last_error: Mapped[str | None] = mapped_column(LONGTEXT, nullable=True)


Index(
    f"ux_{MYSQL_TABLE_PREFIX}jst_sync_checkpoint_resource_dimension",
    JstSyncCheckpoint.resource,
    JstSyncCheckpoint.dimension_hash,
    unique=True,
)
Index(
    f"ix_{MYSQL_TABLE_PREFIX}jst_sync_checkpoint_resource_updated",
    JstSyncCheckpoint.resource,
    JstSyncCheckpoint.updated_at,
)


class JstSyncJob(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_sync_job"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    resource: Mapped[str] = mapped_column(String(64), nullable=False)
    dimension_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    page_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    api_call_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    row_count: Mapped[int] = mapped_column(BIGINT, default=0, nullable=False)
    checkpoint_before_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    checkpoint_after_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    last_error: Mapped[str | None] = mapped_column(LONGTEXT, nullable=True)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_sync_job_resource_status", JstSyncJob.resource, JstSyncJob.status)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_sync_job_created", JstSyncJob.created_at)


class JstOperationLog(Base, TimestampMixin):
    __tablename__ = f"{MYSQL_TABLE_PREFIX}jst_operation_log"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    api_path: Mapped[str] = mapped_column(String(255), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    request_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    response_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    message: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    related_keys_json: Mapped[str] = mapped_column(LONGTEXT, default="{}", nullable=False)


Index(f"ix_{MYSQL_TABLE_PREFIX}jst_operation_log_api_created", JstOperationLog.api_path, JstOperationLog.created_at)
Index(f"ix_{MYSQL_TABLE_PREFIX}jst_operation_log_success_created", JstOperationLog.success, JstOperationLog.created_at)

