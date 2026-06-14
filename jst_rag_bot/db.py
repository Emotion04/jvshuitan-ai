# -*- coding:utf-8 -*-
from contextlib import contextmanager
from urllib.parse import quote_plus

from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker

from config import (
    MYSQL_CHARSET,
    MYSQL_DATABASE,
    MYSQL_ECHO,
    MYSQL_HOST,
    MYSQL_PASSWORD,
    MYSQL_PORT,
    MYSQL_TABLE_PREFIX,
    MYSQL_USER,
)


Base = declarative_base()

_ENGINE = None
_SESSION_FACTORY = None


def _build_mysql_url(database_name=""):
    auth_user = quote_plus(str(MYSQL_USER or "root"))
    auth_password = quote_plus(str(MYSQL_PASSWORD or ""))
    db_suffix = f"/{database_name}" if database_name else ""
    return (
        f"mysql+pymysql://{auth_user}:{auth_password}@{MYSQL_HOST}:{MYSQL_PORT}"
        f"{db_suffix}?charset={MYSQL_CHARSET}"
    )


def get_engine():
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = create_engine(
            _build_mysql_url(MYSQL_DATABASE),
            echo=MYSQL_ECHO,
            future=True,
            pool_pre_ping=True,
            pool_recycle=3600,
            connect_args={
                "init_command": "SET SESSION sql_mode='STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION'",
            },
        )
    return _ENGINE


def get_session_factory():
    global _SESSION_FACTORY
    if _SESSION_FACTORY is None:
        _SESSION_FACTORY = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            future=True,
        )
    return _SESSION_FACTORY


@contextmanager
def session_scope():
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def ensure_database_exists():
    engine = create_engine(
        _build_mysql_url(""),
        echo=MYSQL_ECHO,
        future=True,
        pool_pre_ping=True,
        pool_recycle=3600,
        isolation_level="AUTOCOMMIT",
    )
    try:
        with engine.connect() as conn:
            conn.execute(
                text(
                    f"CREATE DATABASE IF NOT EXISTS `{MYSQL_DATABASE}` "
                    f"DEFAULT CHARACTER SET {MYSQL_CHARSET}"
                )
            )
    finally:
        engine.dispose()


def _table_exists(conn, table_name):
    result = conn.execute(
        text(
            """
            SELECT COUNT(*)
            FROM information_schema.TABLES
            WHERE TABLE_SCHEMA = :schema_name AND TABLE_NAME = :table_name
            """
        ),
        {"schema_name": MYSQL_DATABASE, "table_name": table_name},
    )
    return bool(result.scalar())


def _column_exists(conn, table_name, column_name):
    result = conn.execute(
        text(
            """
            SELECT COUNT(*)
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = :schema_name
              AND TABLE_NAME = :table_name
              AND COLUMN_NAME = :column_name
            """
        ),
        {
            "schema_name": MYSQL_DATABASE,
            "table_name": table_name,
            "column_name": column_name,
        },
    )
    return bool(result.scalar())


def _index_exists(conn, table_name, index_name):
    result = conn.execute(
        text(
            """
            SELECT COUNT(*)
            FROM information_schema.STATISTICS
            WHERE TABLE_SCHEMA = :schema_name
              AND TABLE_NAME = :table_name
              AND INDEX_NAME = :index_name
            """
        ),
        {
            "schema_name": MYSQL_DATABASE,
            "table_name": table_name,
            "index_name": index_name,
        },
    )
    return bool(result.scalar())


def ensure_runtime_schema():
    table_session = f"{MYSQL_TABLE_PREFIX}chat_session"
    table_api_result = f"{MYSQL_TABLE_PREFIX}api_result"
    table_message_result_link = f"{MYSQL_TABLE_PREFIX}message_result_link"
    engine = get_engine()
    with engine.begin() as conn:
        if _table_exists(conn, table_api_result):
            api_result_columns = {
                "result_type": "VARCHAR(32) NOT NULL DEFAULT 'table'",
                "blob_storage_type": "VARCHAR(32) NOT NULL DEFAULT 'db_gzip'",
                "blob_path": "VARCHAR(512) NOT NULL DEFAULT ''",
                "storage_size_bytes": "INT NULL",
            }
            for column_name, definition in api_result_columns.items():
                if not _column_exists(conn, table_api_result, column_name):
                    conn.execute(
                        text(
                            f"ALTER TABLE `{table_api_result}` "
                            f"ADD COLUMN `{column_name}` {definition}"
                        )
                    )

        table_memory_item = f"{MYSQL_TABLE_PREFIX}memory_item"
        if _table_exists(conn, table_memory_item):
            memory_columns = {
                "embedding_model": "VARCHAR(128) NOT NULL DEFAULT ''",
                "embedding_dim": "INT NOT NULL DEFAULT 0",
                "embedding_text_hash": "VARCHAR(64) NOT NULL DEFAULT ''",
                "embedding_vector_json": "LONGTEXT NOT NULL",
            }
            for column_name, definition in memory_columns.items():
                if not _column_exists(conn, table_memory_item, column_name):
                    conn.execute(
                        text(
                            f"ALTER TABLE `{table_memory_item}` "
                            f"ADD COLUMN `{column_name}` {definition}"
                        )
                    )

        if _table_exists(conn, table_session):
            last_result_index = f"ix_{MYSQL_TABLE_PREFIX}chat_session_last_result"
            if not _index_exists(conn, table_session, last_result_index):
                conn.execute(
                    text(
                        f"CREATE INDEX `{last_result_index}` "
                        f"ON `{table_session}` (`last_result_id`)"
                    )
                )
        memory_hash_index = f"ix_{MYSQL_TABLE_PREFIX}memory_item_text_hash"
        if _table_exists(conn, table_memory_item) and not _index_exists(conn, table_memory_item, memory_hash_index):
            conn.execute(
                text(
                    f"CREATE INDEX `{memory_hash_index}` "
                    f"ON `{table_memory_item}` (`embedding_text_hash`)"
                )
            )

        if not _table_exists(conn, table_message_result_link):
            conn.execute(
                text(
                    f"""
                    CREATE TABLE `{table_message_result_link}` (
                      `id` INT NOT NULL AUTO_INCREMENT,
                      `message_id` INT NOT NULL,
                      `api_result_id` INT NOT NULL,
                      `relation_type` VARCHAR(32) NOT NULL DEFAULT 'primary',
                      `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                      `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                      PRIMARY KEY (`id`),
                      KEY `ix_{MYSQL_TABLE_PREFIX}message_result_link_message_id` (`message_id`),
                      KEY `ix_{MYSQL_TABLE_PREFIX}message_result_link_api_result_id` (`api_result_id`),
                      KEY `ix_{MYSQL_TABLE_PREFIX}message_result_link_message_result` (`message_id`, `api_result_id`)
                    ) ENGINE=InnoDB DEFAULT CHARSET={MYSQL_CHARSET}
                    """
                )
            )

        # 确保聚合统计表存在（三层数据策略 - 冷聚合层）
        _ensure_aggregate_tables(conn)


def init_db():
    ensure_database_exists()
    import db_models  # noqa: F401
    import jst_models  # noqa: F401

    Base.metadata.create_all(bind=get_engine())
    ensure_runtime_schema()


def _ensure_aggregate_tables(conn):
    """确保聚合统计表存在"""
    agg_tables = {
        f"{MYSQL_TABLE_PREFIX}order_daily_stats": """
            CREATE TABLE `{table}` (
              `id` INT NOT NULL AUTO_INCREMENT,
              `stat_date` DATE NOT NULL,
              `shop_id` INT NOT NULL DEFAULT 0,
              `shop_name` VARCHAR(200) NOT NULL DEFAULT '',
              `order_status` VARCHAR(50) NOT NULL DEFAULT '',
              `order_count` INT NOT NULL DEFAULT 0,
              `total_amount` DOUBLE NOT NULL DEFAULT 0,
              `paid_amount` DOUBLE NOT NULL DEFAULT 0,
              `refund_count` INT NOT NULL DEFAULT 0,
              `refund_amount` DOUBLE NOT NULL DEFAULT 0,
              `cod_count` INT NOT NULL DEFAULT 0,
              `source_json` TEXT NOT NULL,
              `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
              `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
              PRIMARY KEY (`id`),
              UNIQUE KEY `uk_date_shop_status` (`stat_date`, `shop_id`, `order_status`),
              KEY `ix_{prefix}order_daily_date` (`stat_date`),
              KEY `ix_{prefix}order_daily_date_shop_status` (`stat_date`, `shop_id`, `order_status`)
            ) ENGINE=InnoDB DEFAULT CHARSET={charset}
        """,
        f"{MYSQL_TABLE_PREFIX}aftersale_daily_stats": """
            CREATE TABLE `{table}` (
              `id` INT NOT NULL AUTO_INCREMENT,
              `stat_date` DATE NOT NULL,
              `shop_id` INT NOT NULL DEFAULT 0,
              `shop_name` VARCHAR(200) NOT NULL DEFAULT '',
              `refund_status` VARCHAR(50) NOT NULL DEFAULT '',
              `as_count` INT NOT NULL DEFAULT 0,
              `refund_amount` DOUBLE NOT NULL DEFAULT 0,
              `item_quantity` INT NOT NULL DEFAULT 0,
              `source_json` TEXT NOT NULL,
              `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
              `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
              PRIMARY KEY (`id`),
              UNIQUE KEY `uk_date_shop_status` (`stat_date`, `shop_id`, `refund_status`),
              KEY `ix_{prefix}aftersale_daily_date` (`stat_date`)
            ) ENGINE=InnoDB DEFAULT CHARSET={charset}
        """,
        f"{MYSQL_TABLE_PREFIX}outbound_daily_stats": """
            CREATE TABLE `{table}` (
              `id` INT NOT NULL AUTO_INCREMENT,
              `stat_date` DATE NOT NULL,
              `shop_id` INT NOT NULL DEFAULT 0,
              `shop_name` VARCHAR(200) NOT NULL DEFAULT '',
              `outbound_status` VARCHAR(50) NOT NULL DEFAULT '',
              `outbound_count` INT NOT NULL DEFAULT 0,
              `total_amount` DOUBLE NOT NULL DEFAULT 0,
              `sku_quantity` INT NOT NULL DEFAULT 0,
              `source_json` TEXT NOT NULL,
              `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
              `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
              PRIMARY KEY (`id`),
              UNIQUE KEY `uk_date_shop_status` (`stat_date`, `shop_id`, `outbound_status`),
              KEY `ix_{prefix}outbound_daily_date` (`stat_date`)
            ) ENGINE=InnoDB DEFAULT CHARSET={charset}
        """,
        f"{MYSQL_TABLE_PREFIX}purchase_daily_stats": """
            CREATE TABLE `{table}` (
              `id` INT NOT NULL AUTO_INCREMENT,
              `stat_date` DATE NOT NULL,
              `supplier_id` INT NOT NULL DEFAULT 0,
              `supplier_name` VARCHAR(200) NOT NULL DEFAULT '',
              `purchase_status` VARCHAR(50) NOT NULL DEFAULT '',
              `purchase_count` INT NOT NULL DEFAULT 0,
              `total_amount` DOUBLE NOT NULL DEFAULT 0,
              `item_quantity` INT NOT NULL DEFAULT 0,
              `source_json` TEXT NOT NULL,
              `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
              `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
              PRIMARY KEY (`id`),
              UNIQUE KEY `uk_date_supplier_status` (`stat_date`, `supplier_id`, `purchase_status`),
              KEY `ix_{prefix}purchase_daily_date` (`stat_date`)
            ) ENGINE=InnoDB DEFAULT CHARSET={charset}
        """,
        f"{MYSQL_TABLE_PREFIX}inventory_daily_snapshot": """
            CREATE TABLE `{table}` (
              `id` INT NOT NULL AUTO_INCREMENT,
              `stat_date` DATE NOT NULL,
              `wms_co_id` INT NOT NULL DEFAULT 0,
              `sku_count` INT NOT NULL DEFAULT 0,
              `total_qty` INT NOT NULL DEFAULT 0,
              `total_lock_qty` INT NOT NULL DEFAULT 0,
              `total_defective_qty` INT NOT NULL DEFAULT 0,
              `total_virtual_qty` INT NOT NULL DEFAULT 0,
              `source_json` TEXT NOT NULL,
              `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
              `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
              PRIMARY KEY (`id`),
              UNIQUE KEY `uk_date_wms` (`stat_date`, `wms_co_id`),
              KEY `ix_{prefix}inventory_snapshot_date` (`stat_date`)
            ) ENGINE=InnoDB DEFAULT CHARSET={charset}
        """,
        f"{MYSQL_TABLE_PREFIX}aggregate_bootstrap_progress": """
            CREATE TABLE `{table}` (
              `id` INT NOT NULL AUTO_INCREMENT,
              `resource` VARCHAR(64) NOT NULL,
              `status` VARCHAR(32) NOT NULL DEFAULT 'pending',
              `last_slice_date` DATE NULL,
              `total_slices` INT NOT NULL DEFAULT 0,
              `completed_slices` INT NOT NULL DEFAULT 0,
              `total_rows` INT NOT NULL DEFAULT 0,
              `error_msg` VARCHAR(1024) NOT NULL DEFAULT '',
              `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
              `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
              PRIMARY KEY (`id`),
              UNIQUE KEY `uk_resource` (`resource`),
              KEY `ix_{prefix}agg_progress_resource` (`resource`)
            ) ENGINE=InnoDB DEFAULT CHARSET={charset}
        """,
    }

    for table_name, sql_template in agg_tables.items():
        if not _table_exists(conn, table_name):
            sql = sql_template.format(table=table_name, prefix=MYSQL_TABLE_PREFIX, charset=MYSQL_CHARSET)
            conn.execute(text(sql))
