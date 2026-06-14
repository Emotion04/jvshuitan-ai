CREATE DATABASE IF NOT EXISTS `db_jushuitan`
DEFAULT CHARACTER SET utf8mb4
DEFAULT COLLATE utf8mb4_general_ci;

USE `db_jushuitan`;

CREATE TABLE IF NOT EXISTS `t_chat_session` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `session_id` VARCHAR(64) NOT NULL,
  `title` VARCHAR(255) NOT NULL DEFAULT '',
  `status` VARCHAR(32) NOT NULL DEFAULT 'active',
  `current_topic` VARCHAR(255) NOT NULL DEFAULT '',
  `last_api_url` VARCHAR(255) NOT NULL DEFAULT '',
  `last_result_id` INT NULL,
  `topic_memory_json` LONGTEXT NOT NULL,
  `snapshot_json` LONGTEXT NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_t_chat_session_session_id` (`session_id`),
  KEY `ix_t_chat_session_last_result` (`last_result_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `t_chat_message` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `session_id` INT NOT NULL,
  `request_id` VARCHAR(64) NOT NULL DEFAULT '',
  `role` VARCHAR(16) NOT NULL,
  `content` LONGTEXT NOT NULL,
  `route_type` VARCHAR(64) NOT NULL DEFAULT '',
  `route_reason` VARCHAR(255) NOT NULL DEFAULT '',
  `message_type` VARCHAR(32) NOT NULL DEFAULT 'text',
  `linked_api_call_id` INT NULL,
  `linked_api_result_id` INT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `ix_t_chat_message_session_id` (`session_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `t_api_call` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `session_id` INT NOT NULL,
  `message_id` INT NULL,
  `api_path` VARCHAR(255) NOT NULL DEFAULT '',
  `tool_name` VARCHAR(255) NOT NULL DEFAULT '',
  `request_args_json` LONGTEXT NOT NULL,
  `normalized_args_json` LONGTEXT NOT NULL,
  `page_index` INT NULL,
  `page_size` INT NULL,
  `status_code` INT NULL,
  `success` TINYINT(1) NOT NULL DEFAULT 1,
  `duration_ms` INT NULL,
  `result_summary_json` LONGTEXT NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `ix_t_api_call_session_id` (`session_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `t_api_result` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `session_id` INT NOT NULL,
  `message_id` INT NULL,
  `api_call_id` INT NULL,
  `api_path` VARCHAR(255) NOT NULL DEFAULT '',
  `tool_name` VARCHAR(255) NOT NULL DEFAULT '',
  `result_type` VARCHAR(32) NOT NULL DEFAULT 'table',
  `row_count` INT NOT NULL DEFAULT 0,
  `headers_json` LONGTEXT NOT NULL,
  `summary_json` LONGTEXT NOT NULL,
  `stats_json` LONGTEXT NOT NULL,
  `sample_rows_json` LONGTEXT NOT NULL,
  `tool_calls_json` LONGTEXT NOT NULL,
  `blob_storage_type` VARCHAR(32) NOT NULL DEFAULT 'db_gzip',
  `blob_path` VARCHAR(512) NOT NULL DEFAULT '',
  `storage_size_bytes` INT NULL,
  `result_json_gzip` LONGBLOB NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `ix_t_api_result_session_id` (`session_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `t_memory_item` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `session_id` INT NOT NULL,
  `memory_type` VARCHAR(64) NOT NULL DEFAULT 'note',
  `memory_key` VARCHAR(128) NOT NULL DEFAULT '',
  `memory_value` TEXT NOT NULL,
  `source_message_id` INT NULL,
  `score` INT NOT NULL DEFAULT 100,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `ix_t_memory_item_session_id` (`session_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `t_message_result_link` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `message_id` INT NOT NULL,
  `api_result_id` INT NOT NULL,
  `relation_type` VARCHAR(32) NOT NULL DEFAULT 'primary',
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `ix_t_message_result_link_message_id` (`message_id`),
  KEY `ix_t_message_result_link_api_result_id` (`api_result_id`),
  KEY `ix_t_message_result_link_message_result` (`message_id`, `api_result_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ===================== 聚水潭业务镜像表（补充新增） =====================

CREATE TABLE IF NOT EXISTS `t_jst_item_sku` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `i_id` VARCHAR(64) NOT NULL DEFAULT '',
  `sku_id` VARCHAR(64) NOT NULL DEFAULT '',
  `name` VARCHAR(255) NOT NULL DEFAULT '',
  `properties_value` VARCHAR(255) NOT NULL DEFAULT '',
  `sale_price` DECIMAL(18,4) NULL,
  `cost_price` DECIMAL(18,4) NULL,
  `weight` DECIMAL(18,4) NULL,
  `remark` VARCHAR(512) NOT NULL DEFAULT '',
  `raw_json` LONGTEXT NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `ux_t_jst_item_sku_iid_skuid` (`i_id`, `sku_id`),
  KEY `ix_t_jst_item_sku_sku` (`sku_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `t_jst_item_up` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `i_id` VARCHAR(64) NOT NULL DEFAULT '',
  `sku_id` VARCHAR(64) NOT NULL DEFAULT '',
  `p_id` BIGINT NULL,
  `p_name` VARCHAR(255) NOT NULL DEFAULT '',
  `pv_id` BIGINT NULL,
  `pv_name` VARCHAR(255) NOT NULL DEFAULT '',
  `raw_json` LONGTEXT NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `ix_t_jst_item_up_iid` (`i_id`),
  KEY `ix_t_jst_item_up_sku` (`sku_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `t_jst_sku_sn` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `sku_id` VARCHAR(64) NOT NULL DEFAULT '',
  `i_id` VARCHAR(64) NOT NULL DEFAULT '',
  `sn` VARCHAR(128) NOT NULL DEFAULT '',
  `status` VARCHAR(64) NOT NULL DEFAULT '',
  `source_io_id` BIGINT NULL,
  `source_io_type` VARCHAR(64) NOT NULL DEFAULT '',
  `wms_co_id` BIGINT NULL,
  `warehouse` VARCHAR(255) NOT NULL DEFAULT '',
  `created` DATETIME NULL,
  `raw_json` LONGTEXT NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `ux_t_jst_sku_sn_sn` (`sn`),
  KEY `ix_t_jst_sku_sn_sku` (`sku_id`),
  KEY `ix_t_jst_sku_sn_source` (`source_io_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `t_jst_pack_sn` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `sku_id` VARCHAR(64) NOT NULL DEFAULT '',
  `i_id` VARCHAR(64) NOT NULL DEFAULT '',
  `pack_sn` VARCHAR(128) NOT NULL DEFAULT '',
  `sku_sns_json` LONGTEXT NOT NULL,
  `status` VARCHAR(64) NOT NULL DEFAULT '',
  `source_io_id` BIGINT NULL,
  `source_io_type` VARCHAR(64) NOT NULL DEFAULT '',
  `wms_co_id` BIGINT NULL,
  `warehouse` VARCHAR(255) NOT NULL DEFAULT '',
  `created` DATETIME NULL,
  `raw_json` LONGTEXT NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `ux_t_jst_pack_sn_sn` (`pack_sn`),
  KEY `ix_t_jst_pack_sn_sku` (`sku_id`),
  KEY `ix_t_jst_pack_sn_source` (`source_io_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `t_jst_produced_batch` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `sku_id` VARCHAR(64) NOT NULL DEFAULT '',
  `i_id` VARCHAR(64) NOT NULL DEFAULT '',
  `batch_id` VARCHAR(64) NOT NULL DEFAULT '',
  `produced_date` DATETIME NULL,
  `expiration_date` DATETIME NULL,
  `supplier_id` BIGINT NULL,
  `supplier_name` VARCHAR(255) NOT NULL DEFAULT '',
  `udi` VARCHAR(255) NOT NULL DEFAULT '',
  `qty` DECIMAL(18,4) NULL,
  `status` VARCHAR(64) NOT NULL DEFAULT '',
  `wms_co_id` BIGINT NULL,
  `source_io_id` BIGINT NULL,
  `source_io_type` VARCHAR(64) NOT NULL DEFAULT '',
  `created` DATETIME NULL,
  `raw_json` LONGTEXT NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `ux_t_jst_produced_batch_sku_batch` (`sku_id`, `batch_id`),
  KEY `ix_t_jst_produced_batch_batch` (`batch_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `t_jst_item_invoice_base` (
  `id` BIGINT NOT NULL AUTO_INCREMENT,
  `sku_id` VARCHAR(64) NOT NULL DEFAULT '',
  `i_id` VARCHAR(64) NOT NULL DEFAULT '',
  `type` VARCHAR(64) NOT NULL DEFAULT '',
  `name` VARCHAR(255) NOT NULL DEFAULT '',
  `spec` VARCHAR(255) NOT NULL DEFAULT '',
  `issuing_office` VARCHAR(255) NOT NULL DEFAULT '',
  `tax_code_short` VARCHAR(64) NOT NULL DEFAULT '',
  `tax_code` VARCHAR(64) NOT NULL DEFAULT '',
  `tax_rate_str` VARCHAR(64) NOT NULL DEFAULT '',
  `tax_rate_zero_str` VARCHAR(64) NOT NULL DEFAULT '',
  `sale_price_str` VARCHAR(64) NOT NULL DEFAULT '',
  `qty_str` VARCHAR(64) NOT NULL DEFAULT '',
  `raw_json` LONGTEXT NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `ix_t_jst_item_invoice_base_sku` (`sku_id`),
  KEY `ix_t_jst_item_invoice_base_iid` (`i_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
