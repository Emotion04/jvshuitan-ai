# -*- coding:utf-8 -*-
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    env_path = Path(__file__).parent / '.env'
    if env_path.exists():
        load_dotenv(env_path)
except ImportError:
    pass

# ===================== 聚水潭配置 =====================
JST_APP_KEY = os.environ["JST_APP_KEY"]
JST_APP_SECRET = os.environ["JST_APP_SECRET"]
JST_ACCESS_TOKEN = os.environ["JST_ACCESS_TOKEN"]
JST_HOST = 'https://openapi.jushuitan.com'

# ===================== 本地Ollama配置 =====================
OLLAMA_URL = "http://localhost:11434/api/chat"
OLLAMA_MODEL = os.environ.get("JST_OLLAMA_MODEL", "qwen2.5:7b")
# text2sql 专用模型，默认用小模型加速。设空字符串则复用主模型。
TEXT2SQL_MODEL = os.environ.get("JST_TEXT2SQL_MODEL", "qwen3.5:27b")
OLLAMA_EMBEDDING_URL = os.environ.get("JST_OLLAMA_EMBEDDING_URL", "http://localhost:11434/api/embeddings")
OLLAMA_EMBEDDING_MODEL = os.environ.get("JST_OLLAMA_EMBEDDING_MODEL", "nomic-embed-text")
MEMORY_EMBEDDING_DIM = int(os.environ.get("JST_MEMORY_EMBEDDING_DIM", "192"))

# ===================== 聚水潭文档路径 =====================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_API_DOC_DIR = os.path.normpath(os.path.join(BASE_DIR, "..", "API_DOC"))
API_DOC_DIR = os.path.normpath(os.environ.get("JST_API_DOC_DIR", DEFAULT_API_DOC_DIR))
JST_DOC_PATH = API_DOC_DIR

# ===================== 会话记忆配置 =====================
SESSION_HISTORY_MAX_MESSAGES = 80
SESSION_MEMORY_MAX_ITEMS = 64
SESSION_TTL_SECONDS = 24 * 60 * 60

# ===================== MySQL 持久化配置 =====================
MYSQL_HOST = os.environ.get("JST_MYSQL_HOST", "127.0.0.1")
MYSQL_PORT = int(os.environ.get("JST_MYSQL_PORT", "3306"))
MYSQL_USER = os.environ.get("JST_MYSQL_USER", "root")
MYSQL_PASSWORD = os.environ["JST_MYSQL_PASSWORD"]
MYSQL_DATABASE = os.environ.get("JST_MYSQL_DATABASE", "db_jushuitan")
MYSQL_CHARSET = os.environ.get("JST_MYSQL_CHARSET", "utf8mb4")
MYSQL_TABLE_PREFIX = os.environ.get("JST_MYSQL_TABLE_PREFIX", "t_")
MYSQL_ECHO = os.environ.get("JST_MYSQL_ECHO", "0").strip().lower() in {"1", "true", "yes", "on"}

# ===================== 结果归档配置 =====================
RESULT_SAMPLE_ROW_LIMIT = int(os.environ.get("JST_RESULT_SAMPLE_ROW_LIMIT", "20"))
RESULT_SNAPSHOT_ROW_LIMIT = int(os.environ.get("JST_RESULT_SNAPSHOT_ROW_LIMIT", "20"))
DEFAULT_RESULT_ARCHIVE_DIR = os.path.normpath(os.path.join(BASE_DIR, "result_archives"))
RESULT_ARCHIVE_DIR = os.path.normpath(os.environ.get("JST_RESULT_ARCHIVE_DIR", DEFAULT_RESULT_ARCHIVE_DIR))
RESULT_INLINE_GZIP_MAX_BYTES = int(os.environ.get("JST_RESULT_INLINE_GZIP_MAX_BYTES", str(256 * 1024)))
RESULT_CONTEXT_PREVIEW_ROW_LIMIT = int(os.environ.get("JST_RESULT_CONTEXT_PREVIEW_ROW_LIMIT", "60"))

# ===================== 意图链路追踪日志 =====================
INTENT_TRACE_ENABLED = os.environ.get("JST_INTENT_TRACE_ENABLED", "1").strip().lower() in {"1", "true", "yes", "on"}
DEFAULT_INTENT_TRACE_DIR = os.path.normpath(os.path.join(BASE_DIR, "traces"))
INTENT_TRACE_DIR = os.path.normpath(os.environ.get("JST_INTENT_TRACE_DIR", DEFAULT_INTENT_TRACE_DIR))
INTENT_TRACE_MAX_FILE_SIZE_BYTES = int(os.environ.get("JST_INTENT_TRACE_MAX_MB", "5")) * 1024 * 1024
INTENT_TRACE_RETENTION_DAYS = int(os.environ.get("JST_INTENT_TRACE_RETENTION_DAYS", "14"))

# ===================== API语义召回配置 =====================
API_EMBEDDING_WEIGHT = float(os.environ.get("JST_API_EMBEDDING_WEIGHT", "18.0"))

# ===================== 三层数据策略配置 =====================
# 热窗口天数：最近N天的数据全量同步到本地镜像
SYNC_HOT_WINDOW_DAYS = int(os.environ.get("JST_HOT_WINDOW_DAYS", "365"))
# 聚合功能开关
SYNC_AGGREGATE_ENABLED = os.environ.get("JST_AGGREGATE_ENABLED", "1").strip().lower() in {"1", "true", "yes", "on"}
# 历史聚合引导起始日期
AGGREGATE_BOOTSTRAP_START_DATE = os.environ.get("JST_AGGREGATE_BOOTSTRAP_START", "2020-01-01")
# 每日聚合更新时间（24h制，小时）
AGGREGATE_DAILY_HOUR = int(os.environ.get("JST_AGGREGATE_DAILY_HOUR", "2"))
# 聚合引导时每个时间切片的最大翻页数（控制单次引导耗时）
AGGREGATE_BOOTSTRAP_MAX_PAGES_PER_SLICE = int(os.environ.get("JST_AGGREGATE_BOOTSTRAP_MAX_PAGES", "2000"))

# ===================== 服务配置 =====================
SERVER_HOST = os.environ.get("JST_SERVER_HOST", "0.0.0.0")
SERVER_PORT = int(os.environ.get("JST_SERVER_PORT", "5005"))
SYNC_ONLY = ""  # 全部恢复

# ===================== API白名单（由文档自动解析生成，也可手动补充） =====================
MANUAL_WHITELIST = [
    "/open/shops/query",
]
