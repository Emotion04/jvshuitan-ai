# -*- coding:utf-8 -*-
import copy
import hashlib
import asyncio
import json
import os
import re
import uuid
from datetime import date, datetime, timedelta
from collections import Counter
from decimal import Decimal

import aiohttp

from config import JST_DOC_PATH, OLLAMA_MODEL, OLLAMA_URL, RESULT_CONTEXT_PREVIEW_ROW_LIMIT, API_EMBEDDING_WEIGHT
from embedding_service import build_api_embedding_text, cosine_similarity, embed_text_async, embed_text_sync
from intent_trace import create_tracer
from intent_parser import (
    build_clarification_message as _build_semantic_clarification_message,
    build_semantic_snapshot as _external_build_semantic_snapshot,
)
from param_guard import (
    apply_default_params as _external_apply_default_params,
    clean_args_by_schema as _external_clean_args_by_schema,
    find_missing_required_params as _external_find_missing_required_params,
    validate_args_by_schema as _external_validate_args_by_schema,
)
from field_labels import FIELD_LABELS
from result_query_service import answer_recent_result_query, build_result_followup_hint, build_result_query_trace
from text_to_sql_service import text_to_sql_with_answer
from result_route_router import route as route_result
from result_route_router import (
    ROUTE_RESULT_FOLLOWUP,
    ROUTE_API_QUERY,
    ROUTE_GENERAL_CHAT,
    ROUTE_CONTEXT_CHAT,
    ROUTE_API_DOC,
    ROUTE_PARAM_FILL,
)
from result_intent_classifier import classify as classify_intent
from result_intent_classifier import INTENT_ANALYSIS, INTENT_LOOKUP, INTENT_FIELD_EXPLAIN, INTENT_COMPARISON, INTENT_PAGINATION
from result_analysis_service import analyze as analyze_result
from result_lookup_service import lookup as lookup_result
from result_field_explain_service import explain as explain_field
from task_schema import TASK_PLAN_VERSION, create_empty_plan

_DEBUG = True

_API_FUNCTION_MAP = {
    "/open/shops/query": "query_shops",
    "/open/webapi/userapi/company/getcompanyusers": "query_company_users",
    "/open/wms/partner/query": "query_warehouses",
    "/open/logisticscompany/query": "query_logistics_companies",
    "/open/api/drp/inneropen/partner/channel/querymysupplier": "query_my_suppliers",
    "/open/api/drp/inneropen/partner/supplier/querymychannel": "query_my_channels",
}
_FUNC_TO_API = {v: k for k, v in _API_FUNCTION_MAP.items()}
    
_TYPE_ALIASES = {
    "integer": "integer",
    "int": "integer",
    "number": "number",
    "string": "string",
    "str": "string",
    "boolean": "boolean",
    "bool": "boolean",
}
_JST_TYPE_TO_JSON = dict(_TYPE_ALIASES)

_DOC_CACHE = {
    "doc": None,
    "doc_signature": "",
    "catalog": None,
    "catalog_signature": "",
    "structured": None,
    "structured_signature": "",
    "api_embeddings": None,
}
_DOC_CACHE_SCHEMA_VERSION = 3
_COMMON_PAGE_DEFAULTS = {
    "page_index": 1,
    "current_page": 1,
    "page_num": 1,
    "page_no": 1,
    "page": 1,
    "page_size": 20,
    "pagesize": 20,
    "limit": 20,
}
_MAX_PAGE_SIZE = 200
_LIST_LIKE_PARAM_NAMES = ("ids", "_ids", "id_list", "ids_list")
_LIST_DATA_KEYS = (
    "datas",
    "items",
    "rows",
    "list",
    "inventorys",
    "supplier_vos",
    "channel_vos",
    "sku_list",
    "data_list",
    "result_list",
)
_PAGE_INDEX_PARAM_NAMES = ("page_index", "current_page", "page_num", "page_no", "page")
_PAGE_SIZE_PARAM_NAMES = ("page_size", "pagesize", "limit")
_NO_MATCH_MIN_SCORE = 12
_SKU_SUFFIX_EXPANSION_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_MAX_VARIANT_CALLS = 120
_API_RECALL_STOPWORDS = {
    "api", "接口", "文档", "路径", "参数", "入参", "出参", "调用", "方式",
    "怎么", "如何", "什么", "哪些", "哪个", "有没有", "一下", "帮我", "帮忙",
    "一下子", "看看", "看下", "查下", "查一下", "请问", "一下哈", "一下哦",
}


def _json_default(value):
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            pass
    return str(value)


def _safe_json_dumps(value, **kwargs):
    kwargs.setdefault("ensure_ascii", False)
    kwargs.setdefault("default", _json_default)
    return json.dumps(value, **kwargs)


def _get_doc_cache_file_path():
    return os.path.join(os.path.dirname(__file__), ".cache", "api_catalog_cache.json")


def _get_doc_structured_cache_file_path():
    return os.path.join(os.path.dirname(__file__), ".cache", "api_doc_structured_cache.json")


def _collect_doc_file_states():
    states = []
    for path in _iter_doc_paths():
        try:
            stat = os.stat(path)
        except OSError:
            continue
        states.append({
            "path": os.path.abspath(path),
            "mtime_ns": getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1_000_000_000)),
            "size": stat.st_size,
        })
    states.sort(key=lambda item: item["path"])
    return states


def _compute_doc_cache_signature(file_states):
    payload = {
        "schema_version": _DOC_CACHE_SCHEMA_VERSION,
        "files": file_states,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _load_doc_catalog_from_disk_cache(signature):
    cache_path = _get_doc_cache_file_path()
    if not os.path.exists(cache_path):
        return None
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    if payload.get("schema_version") != _DOC_CACHE_SCHEMA_VERSION:
        return None
    if payload.get("signature") != signature:
        return None
    catalog = payload.get("catalog")
    return catalog if isinstance(catalog, list) else None


def _save_doc_catalog_to_disk_cache(signature, catalog, file_states):
    cache_path = _get_doc_cache_file_path()
    try:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump({
                "schema_version": _DOC_CACHE_SCHEMA_VERSION,
                "signature": signature,
                "file_states": file_states,
                "catalog": catalog,
            }, f, ensure_ascii=False)
    except OSError:
        return


def _load_doc_structured_from_disk_cache(signature):
    cache_path = _get_doc_structured_cache_file_path()
    if not os.path.exists(cache_path):
        return None
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    if payload.get("schema_version") != _DOC_CACHE_SCHEMA_VERSION:
        return None
    if payload.get("signature") != signature:
        return None
    documents = payload.get("documents")
    if not isinstance(documents, list):
        return None
    return {"documents": documents}


def _save_doc_structured_to_disk_cache(signature, documents, file_states):
    cache_path = _get_doc_structured_cache_file_path()
    try:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump({
                "schema_version": _DOC_CACHE_SCHEMA_VERSION,
                "signature": signature,
                "file_states": file_states,
                "documents": documents,
            }, f, ensure_ascii=False)
    except OSError:
        return
_QUERY_ACTION_HINTS = {
    "query": ("查", "查询", "查看", "看看", "获取", "列表", "明细", "信息", "数据", "有哪些"),
    "write": ("新增", "创建", "保存", "上传", "导入", "修改", "更新", "编辑", "维护", "配置"),
    "delete": ("删除", "作废", "停用", "移除"),
}


def _normalize_json_type(raw):
    return _JST_TYPE_TO_JSON.get((raw or "").lower(), "string")


def _iter_doc_paths():
    if os.path.isdir(JST_DOC_PATH):
        for root, _, files in os.walk(JST_DOC_PATH):
            for filename in sorted(files):
                if filename.lower().endswith((".txt", ".md", ".markdown")):
                    yield os.path.join(root, filename)
    elif os.path.isfile(JST_DOC_PATH):
        yield JST_DOC_PATH


def _read_doc_file(path):
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "gbk"):
        try:
            with open(path, "r", encoding=encoding) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
        except OSError:
            return ""
    return ""


def _iter_doc_api_blocks():
    structured = _build_structured_doc_index()
    for document in structured.get("documents", []):
        source_path = document.get("path") or document.get("source_file") or ""
        for item in document.get("api_blocks", []):
            api_path = str(item.get("api_path") or "").strip()
            block = str(item.get("block") or "")
            if api_path and block:
                yield source_path, api_path, block


def _describe_loaded_doc_sources():
    labels = []
    for path in _iter_doc_paths():
        name = os.path.splitext(os.path.basename(path))[0].strip()
        if name and name not in labels:
            labels.append(name)
    return labels


def _load_doc():
    file_states = _collect_doc_file_states()
    signature = _compute_doc_cache_signature(file_states)
    if _DOC_CACHE["doc"] is not None and _DOC_CACHE.get("doc_signature") == signature:
        return _DOC_CACHE["doc"]
    structured = _build_structured_doc_index()
    chunks = [item.get("content", "") for item in structured.get("documents", []) if str(item.get("content", "")).strip()]
    _DOC_CACHE["doc"] = "\n\n".join(chunks)
    _DOC_CACHE["doc_signature"] = signature
    return _DOC_CACHE["doc"]


def _build_structured_doc_index():
    file_states = _collect_doc_file_states()
    signature = _compute_doc_cache_signature(file_states)
    if _DOC_CACHE["structured"] is not None and _DOC_CACHE.get("structured_signature") == signature:
        return _DOC_CACHE["structured"]

    cached = _load_doc_structured_from_disk_cache(signature)
    if isinstance(cached, dict):
        _DOC_CACHE["structured"] = cached
        _DOC_CACHE["structured_signature"] = signature
        return cached

    documents = []
    for path in _iter_doc_paths():
        content = _read_doc_file(path)
        if not content.strip():
            continue
        api_blocks = [
            {
                "api_path": api_path,
                "block": block,
            }
            for api_path, block in _parse_api_blocks(content)
        ]
        documents.append({
            "path": os.path.abspath(path),
            "source_file": os.path.basename(path),
            "content": content,
            "api_blocks": api_blocks,
        })

    structured = {"documents": documents}
    _DOC_CACHE["structured"] = structured
    _DOC_CACHE["structured_signature"] = signature
    _save_doc_structured_to_disk_cache(signature, documents, file_states)
    return structured


def _parse_api_blocks(doc):
    pattern = r"##\s*API\s*[:：]\s*(\S+)\s*\n(.*?)(?=\n##\s*API\s*[:：]|\Z)"
    for match in re.finditer(pattern, doc or "", re.DOTALL):
        yield match.group(1).strip(), match.group(2)


def _parse_description(block):
    match = re.search(r"描述\s*[:：]\s*(.+)", block or "")
    return (match.group(1).strip() if match else "").strip()


def _extract_section(block, title, next_titles):
    next_pattern = "|".join([rf"\n\s*{item}\s*[:：]" for item in next_titles] + [r"\n##\s*API\s*[:：]", r"\Z"])
    pattern = rf"{title}\s*[:：]\s*\n(.*?)(?={next_pattern})"
    match = re.search(pattern, block or "", re.DOTALL)
    return match.group(1) if match else ""


def _parse_input_block(block):
    return _extract_section(block, "入参", ["出参", "返回", "结果"])


def _parse_output_block(block):
    return _extract_section(block, "出参", ["备注", "说明"])


def _extract_default(rest):
    match = re.search(r"默认值?\s*([^\s,，；;]+)", rest or "", re.I)
    if match:
        return match.group(1).strip()
    match = re.search(r"默认\s*([^\s,，；;]+)", rest or "", re.I)
    return match.group(1).strip() if match else None


def _extract_example(rest):
    match = re.search(r"示例值?\s*[:：]?\s*([^,，；;]+)", rest or "", re.I)
    return match.group(1).strip() if match else None


def _coerce_value(value, value_type):
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        if stripped == "":
            return ""
    else:
        stripped = value

    value_type = _normalize_json_type(value_type)
    try:
        if value_type == "integer":
            if isinstance(stripped, bool):
                return int(stripped)
            if isinstance(stripped, (int, float)):
                return int(stripped)
            return int(float(str(stripped)))
        if value_type == "number":
            if isinstance(stripped, bool):
                return int(stripped)
            if isinstance(stripped, int):
                return stripped
            if isinstance(stripped, float):
                return int(stripped) if stripped.is_integer() else stripped
            text = str(stripped).strip()
            if re.fullmatch(r"[+-]?\d+", text):
                return int(text)
            number_value = float(text)
            return int(number_value) if number_value.is_integer() else number_value
        if value_type == "boolean":
            if isinstance(stripped, bool):
                return stripped
            text = str(stripped).strip().lower()
            if text in ("1", "true", "yes", "y", "是", "启用"):
                return True
            if text in ("0", "false", "no", "n", "否", "禁用"):
                return False
            return bool(text)
    except (TypeError, ValueError):
        return value
    return str(stripped)


def _coerce_param_value(param_name, value, value_type):
    name = (param_name or "").lower()
    if name.endswith("_id") or name == "id" or name.endswith("id"):
        integer_value = _coerce_value(value, "integer")
        if isinstance(integer_value, int):
            return integer_value
    if any(name == suffix or name.endswith(suffix) for suffix in _LIST_LIKE_PARAM_NAMES):
        normalized_type = _normalize_json_type(value_type)
        if isinstance(value, list):
            parts = []
            for item in value:
                if item is None:
                    continue
                if normalized_type in ("integer", "number"):
                    item_value = _coerce_value(item, "integer")
                    if isinstance(item_value, int):
                        parts.append(item_value)
                else:
                    text = str(item).strip()
                    if text:
                        parts.append(text)
            if normalized_type in ("integer", "number"):
                return parts
            return ",".join(parts)
        if isinstance(value, str):
            parts = [part.strip() for part in re.split(r"[，,、\s]+", value) if part.strip()]
            if not parts:
                return "" if normalized_type == "string" else []
            if normalized_type in ("integer", "number"):
                normalized = []
                for part in parts:
                    coerced = _coerce_value(part, "integer")
                    if not isinstance(coerced, int):
                        return value
                    normalized.append(coerced)
                return normalized
            return ",".join(parts)
    return _coerce_value(value, value_type)


def _should_expand_sku_suffix(value):
    text = str(value or "").strip()
    if not text:
        return False
    if re.search(r"[A-Za-z]$", text):
        return False
    if re.search(r"[，,、\s]", text):
        return False
    if len(text) > 48:
        return False
    if not re.search(r"\d", text):
        return False
    if not re.search(r"[\u4e00-\u9fff]", text):
        return False
    return True


def _apply_sku_suffix_expansion(api_meta, args, user_input="", existing_variant_count=0):
    if not isinstance(args, dict) or not args:
        return args, [], None
    if not api_meta:
        return args, [], None

    param_names = {param["name"] for param in (api_meta.get("params") or []) if isinstance(param, dict) and param.get("name")}
    sku_param = None
    for candidate in ("sku_ids", "sku_id"):
        if candidate in param_names and candidate in args:
            sku_param = candidate
            break
    if not sku_param:
        return args, [], None

    sku_value = args.get(sku_param)
    if not _should_expand_sku_suffix(sku_value):
        return args, [], None

    base = dict(args)
    base.pop(sku_param, None)

    variants = [{sku_param: str(sku_value).strip()}]
    for letter in _SKU_SUFFIX_EXPANSION_LETTERS:
        variants.append({sku_param: f"{str(sku_value).strip()}{letter}"})

    remaining_budget = max(_MAX_VARIANT_CALLS - int(existing_variant_count), 0)
    if remaining_budget and len(variants) > remaining_budget:
        variants = variants[:remaining_budget]
        note = f"商品编码未写完整，已按“尾部再补 1 位字母”的方式尝试多次请求（本次最多 {remaining_budget} 个候选）。"
        return base, variants, note

    note = "商品编码未写完整，已按“尾部再补 1 位字母”的方式尝试多次请求。"
    return base, variants, note


def _parse_params(input_block):
    params = []
    for line in (input_block or "").splitlines():
        raw = line.rstrip()
        line = raw.strip()
        if not line:
            continue
        match = re.match(r"(?:-\s*)?([A-Za-z0-9_]+)\s*[:：]\s*(.+)", line)
        if not match:
            continue
        name = match.group(1).strip()
        rest = match.group(2).strip()
        lowered = rest.lower()

        ptype = "string"
        for word in re.split(r"[\s,，]+", lowered):
            if word in _TYPE_ALIASES:
                ptype = _TYPE_ALIASES[word]
                break
        if "整数" in rest or "integer" in lowered:
            ptype = "integer"
        elif "数字" in rest or "number" in lowered:
            ptype = "number"
        elif "布尔" in rest or "boolean" in lowered or "bool" in lowered:
            ptype = "boolean"

        required = bool("必填" in rest or "必须" in rest or re.search(r"\brequired\b", lowered))
        default = _extract_default(rest)
        example = _extract_example(rest)
        default_value = _coerce_value(default, ptype) if default is not None else None
        example_value = _coerce_value(example, ptype) if example is not None else None

        skip_patterns = [
            r"^(integer|int|number|string|str|boolean|bool)$",
            r"^(必填|可选|必须|选填)$",
            r"^示例值",
            r"^默认",
            r"^上限",
            r"^\d{4}-\d{2}",
        ]
        desc_parts = []
        for part in re.split(r"[,，]", rest):
            part = part.strip()
            if not part:
                continue
            if any(re.match(pattern, part, re.I) for pattern in skip_patterns):
                continue
            desc_parts.append(part)

        params.append({
            "name": name,
            "type": ptype,
            "required": required,
            "description": "，".join(desc_parts) if desc_parts else name,
            "default": default_value,
            "example": example_value,
        })
    return params


def _extract_schema_description(rest):
    rest = (rest or "").strip()
    if not rest:
        return ""
    if re.search(r"\s{2,}", rest):
        parts = [item.strip() for item in re.split(r"\s{2,}", rest) if item.strip()]
        if len(parts) >= 2:
            return parts[-1]
    pieces = rest.split()
    if len(pieces) >= 2 and re.fullmatch(r"[-@#\w:.]+", pieces[0]):
        return " ".join(pieces[1:]).strip()
    return rest


def _parse_output_schema(output_block):
    fields = []
    container_stack = []
    for raw_line in (output_block or "").splitlines():
        raw = raw_line.rstrip("\r\n")
        stripped = raw.strip()
        if not stripped or "参数接口" in stripped or stripped == "----":
            continue
        indent = len(raw) - len(raw.lstrip(" "))

        anonymous_container_match = re.match(r"^\s*(?:----\s*)?(object|array(?:<object>)?)\s*$", raw, re.I)
        if anonymous_container_match:
            continue

        match = re.match(
            r"^\s*(?:----\s*)?([A-Za-z0-9_]+)\s+([A-Za-z][A-Za-z0-9_<>]*)?\s*(.*)$",
            raw,
            re.I,
        )
        if not match:
            continue

        name = match.group(1).strip()
        field_type = (match.group(2) or "").strip().lower()
        description = _extract_schema_description(match.group(3) or "")

        while container_stack and indent <= container_stack[-1]["indent"]:
            container_stack.pop()

        parent_path = container_stack[-1]["path"] if container_stack else ""
        current_path = f"{parent_path}.{name}" if parent_path else name
        normalized_type = field_type or "string"
        is_container = normalized_type in ("object", "array", "array<object>")
        if not container_stack and name in ("code", "msg", "request_id", "requestid"):
            continue

        fields.append({
            "name": name,
            "description": description or name,
            "type": normalized_type,
            "path": current_path,
            "indent": indent,
            "is_container": is_container,
        })

        if normalized_type == "object":
            container_stack.append({
                "indent": indent,
                "name": name,
                "path": current_path,
            })
        elif normalized_type in ("array", "array<object>"):
            container_stack.append({
                "indent": indent,
                "name": name,
                "path": f"{current_path}[]",
            })
    return fields


def _is_param_alias_noise(text):
    candidate = (text or "").strip()
    if not candidate:
        return True
    if len(candidate) > 24:
        return True
    noise_tokens = ("必填", "可选", "示例", "默认", "最大", "最小", "长度", "格式", "范围", "默认值", "不超过")
    return any(token in candidate for token in noise_tokens)


def _normalize_alias_text(text):
    normalized = re.sub(r"\s+", "", str(text or "").strip())
    normalized = normalized.strip("`'\"")
    return normalized


def _tokenize(text):
    text = (text or "").lower()
    tokens = []
    for match in re.finditer(r"[a-z0-9_]+|[\u4e00-\u9fff]+", text):
        token = match.group(0).strip()
        if not token:
            continue
        tokens.append(token)
        # Chinese intent phrases like “看看店铺信息” should also expose
        # shorter domain keywords such as “店铺” and “信息”.
        if re.fullmatch(r"[\u4e00-\u9fff]+", token):
            length = len(token)
            for size in range(2, min(4, length) + 1):
                for index in range(0, length - size + 1):
                    tokens.append(token[index:index + size])
    return list(dict.fromkeys(item for item in tokens if item.strip()))


def _filter_recall_tokens(tokens):
    filtered = []
    for token in tokens or []:
        if not token:
            continue
        if token in _API_RECALL_STOPWORDS:
            continue
        if len(token) == 1 and not re.search(r"[a-z0-9_]", token):
            continue
        filtered.append(token)
    return list(dict.fromkeys(filtered))


def _build_auto_param_aliases(param):
    aliases = []

    def add_alias(value):
        normalized = _normalize_alias_text(value)
        if len(normalized) < 2 or _is_param_alias_noise(normalized):
            return
        if normalized not in aliases:
            aliases.append(normalized)

    name = (param.get("name") or "").strip()
    description = (param.get("description") or "").strip()
    short_desc = _short_label_from_description(description)

    for candidate in _expand_param_name_aliases(name):
        add_alias(candidate)
    add_alias(short_desc)

    for chunk in re.split(r"[,，;/；、()（）:：]", description):
        chunk = chunk.strip()
        if not chunk:
            continue
        add_alias(chunk)
        add_alias(re.sub(r"\s+", "", chunk))

    normalized_desc = _normalize_alias_text(short_desc)
    if normalized_desc:
        add_alias(normalized_desc.replace("Id", "id"))
        add_alias(normalized_desc.replace("Id", "ID"))

    lowered = name.lower()
    if lowered.endswith("_id") or lowered.endswith("id") or lowered == "id":
        if normalized_desc:
            add_alias(normalized_desc + "id")
            add_alias(normalized_desc + "ID")
        if "编号" in description and normalized_desc:
            add_alias(normalized_desc.replace("编号", "id"))
            add_alias(normalized_desc.replace("编号", "ID"))
    if "名称" in description and normalized_desc:
        add_alias(normalized_desc.replace("名称", "名字"))
    if "编码" in description and normalized_desc:
        add_alias(normalized_desc.replace("编码", "编号"))
    if any(token in lowered for token in ("begin", "start", "from")) and "时间" in description:
        add_alias("开始时间")
        add_alias("起始时间")
        if normalized_desc:
            add_alias(normalized_desc)
    if any(token in lowered for token in ("end", "finish", "to")) and "时间" in description:
        add_alias("结束时间")
        add_alias("截止时间")
        if normalized_desc:
            add_alias(normalized_desc)
    return aliases


def _ensure_api_embeddings(catalog):
    if _DOC_CACHE.get("api_embeddings"):
        return
    _DOC_CACHE["api_embeddings"] = {}
    for entry in catalog:
        try:
            embedding_text = build_api_embedding_text(entry)
            vector, _ = embed_text_sync(embedding_text)
            if vector:
                _DOC_CACHE["api_embeddings"][entry["api_path"]] = vector
        except Exception:
            pass


def _get_api_embedding(api_path):
    embeddings = _DOC_CACHE.get("api_embeddings") or {}
    return embeddings.get(api_path)


def _score_api_embedding(user_embedding, api_path):
    if not user_embedding:
        return 0
    api_embedding = _get_api_embedding(api_path)
    if not api_embedding:
        return 0
    similarity = cosine_similarity(user_embedding, api_embedding)
    return int(similarity * API_EMBEDDING_WEIGHT)


def _build_api_catalog():
    file_states = _collect_doc_file_states()
    signature = _compute_doc_cache_signature(file_states)
    if _DOC_CACHE["catalog"] is not None and _DOC_CACHE.get("catalog_signature") == signature:
        return _DOC_CACHE["catalog"]

    cached_catalog = _load_doc_catalog_from_disk_cache(signature)
    if isinstance(cached_catalog, list):
        _DOC_CACHE["catalog"] = cached_catalog
        _DOC_CACHE["catalog_signature"] = signature
        _ensure_api_embeddings(cached_catalog)
        return cached_catalog

    catalog = []
    for source_path, api_path, block in _iter_doc_api_blocks():
        description = _parse_description(block)
        input_block = _parse_input_block(block)
        output_block = _parse_output_block(block)
        params = _parse_params(input_block)
        output_fields = _parse_output_schema(output_block)
        for param in params:
            param["aliases"] = _build_auto_param_aliases(param)
        input_schema = _build_input_schema({"params": params})
        output_schema = _build_output_schema({"output_fields": output_fields})

        func_name = _API_FUNCTION_MAP.get(api_path)
        if not func_name:
            parts = [item for item in api_path.split("/") if item and item != "open"]
            func_name = re.sub(r"[^a-zA-Z0-9_]", "_", "_".join(parts))
            _API_FUNCTION_MAP[api_path] = func_name
            _FUNC_TO_API[func_name] = api_path

        keyword_text = " ".join([
            api_path,
            description,
            os.path.basename(source_path),
            input_block,
            output_block,
            " ".join([param["name"] for param in params]),
            " ".join([param["description"] for param in params]),
            " ".join([" ".join(param.get("aliases") or []) for param in params]),
            " ".join([field["name"] for field in output_fields[:20]]),
            " ".join([field["description"] for field in output_fields[:20]]),
        ])
        catalog.append({
            "name": func_name,
            "api_path": api_path,
            "description": description or func_name,
            "params": params,
            "required_params": [param["name"] for param in params if param.get("required")],
            "output_fields": output_fields,
            "input_schema": input_schema,
            "output_schema": output_schema,
            "input_block": input_block,
            "output_block": output_block,
            "doc_block": block,
            "source_file": os.path.basename(source_path),
            "keywords": list(dict.fromkeys(_tokenize(keyword_text))),
        })

    _DOC_CACHE["catalog"] = catalog
    _DOC_CACHE["catalog_signature"] = signature
    _save_doc_catalog_to_disk_cache(signature, catalog, file_states)
    _ensure_api_embeddings(catalog)
    return catalog


def _build_input_schema(api_meta):
    properties = {}
    required = []
    param_order = []
    for param in (api_meta or {}).get("params", []):
        if not isinstance(param, dict):
            continue
        name = str(param.get("name") or "").strip()
        if not name:
            continue
        field_schema = {
            "type": param.get("type") or "string",
            "description": param.get("description") or "",
            "required": bool(param.get("required")),
        }
        aliases = [item for item in (param.get("aliases") or []) if item][:8]
        if aliases:
            field_schema["aliases"] = aliases
        if param.get("default") not in (None, ""):
            field_schema["default"] = param.get("default")
        if param.get("example") not in (None, ""):
            field_schema["example"] = param.get("example")
        properties[name] = field_schema
        param_order.append(name)
        if param.get("required"):
            required.append(name)
    return {
        "type": "object",
        "required": required,
        "properties": properties,
        "param_order": param_order,
    }


def _build_output_schema(api_meta, limit=40):
    fields = []
    row_path = ""
    for field in (api_meta or {}).get("output_fields", []):
        if not isinstance(field, dict):
            continue
        path = str(field.get("path") or field.get("name") or "").strip()
        if not path:
            continue
        if not row_path and "[]" in path:
            row_path = path.split("[]", 1)[0]
        fields.append({
            "name": str(field.get("name") or "").strip(),
            "path": path,
            "type": str(field.get("type") or "string"),
            "description": str(field.get("description") or "").strip(),
            "is_container": bool(field.get("is_container")),
        })
        if len(fields) >= limit:
            break
    return {
        "row_path": row_path,
        "fields": fields,
    }


def _get_api_input_schema(api_meta):
    cached = api_meta.get("input_schema") if isinstance(api_meta, dict) else None
    if isinstance(cached, dict) and cached:
        return cached
    return _build_input_schema(api_meta or {})


def _get_api_output_schema(api_meta):
    cached = api_meta.get("output_schema") if isinstance(api_meta, dict) else None
    if isinstance(cached, dict) and cached:
        return cached
    return _build_output_schema(api_meta or {})


def build_tools_from_doc():
    tools = []
    for api_meta in _build_api_catalog():
        input_schema = _get_api_input_schema(api_meta)
        properties = {}
        for name, field_schema in (input_schema.get("properties") or {}).items():
            properties[name] = {
                "type": field_schema.get("type") or "string",
                "description": field_schema.get("description") or "",
            }
        tools.append({
            "type": "function",
            "function": {
                "name": api_meta["name"],
                "description": api_meta["description"],
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": input_schema.get("required") or [],
                },
            },
        })
    return tools


def _strip_think_tags(text):
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text or "", flags=re.I)
    return cleaned.strip()


def _extract_first_json_object(text):
    text = _strip_think_tags(text or "")
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.I)
    if fence_match:
        candidate = fence_match.group(1).strip()
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass

    start = text.find("{")
    if start < 0:
        return None

    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                snippet = text[start:index + 1]
                try:
                    return json.loads(snippet)
                except json.JSONDecodeError:
                    return None
    return None


async def _ollama_chat(messages, max_retries=2):
    payload = {
        "model": OLLAMA_MODEL,
        "stream": False,
        "messages": messages,
        "options": {"temperature": 0},
    }
    last_error = ""
    for attempt in range(max_retries + 1):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    OLLAMA_URL,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=180),
                ) as resp:
                    if resp.status != 200:
                        last_error = f"HTTP {resp.status}: {(await resp.text())[:200]}"
                        continue
                    data = await resp.json()
                    content = _strip_think_tags(data.get("message", {}).get("content", ""))
                    if _DEBUG:
                        print(f"  [DEBUG] Ollama planner response chars={len(content)}")
                    return {"content": content}
        except Exception as exc:
            last_error = str(exc)
            if attempt == max_retries:
                if _DEBUG:
                    print(f"  [DEBUG] Ollama planner failed: {last_error}")
                return {"content": "", "error": last_error}
    return {"content": "", "error": last_error}


async def _ollama_chat_text(messages, retry_hint="", max_retries=2):
    result = await _ollama_chat(messages, max_retries=max_retries)
    content = (result.get("content") or "").strip()
    if content:
        return result

    hint = (retry_hint or "").strip() or "请直接输出最终回答文本，不要只输出 <think> 标签或空内容。"
    retry_messages = list(messages or [])
    retry_messages.append({"role": "user", "content": hint})
    retry = await _ollama_chat(retry_messages, max_retries=max_retries)
    retry_content = (retry.get("content") or "").strip()
    if retry_content:
        return retry
    return result


def _find_api_meta(api_path="", func_name=""):
    for api_meta in _build_api_catalog():
        if api_path and api_meta["api_path"] == api_path:
            return api_meta
        if func_name and api_meta["name"] == func_name:
            return api_meta
    return None


def _infer_query_action_family(user_input, is_doc_question=False):
    if is_doc_question:
        return "doc"
    text = (user_input or "").strip().lower()
    if not text:
        return "unknown"
    if any(term.lower() in text for term in _QUERY_ACTION_HINTS["delete"]):
        return "delete"
    if any(term.lower() in text for term in _QUERY_ACTION_HINTS["write"]):
        return "write"
    if any(term.lower() in text for term in _QUERY_ACTION_HINTS["query"]):
        return "query"
    return "unknown"


def _score_action_constraint(query_action, api_meta):
    api_action = _api_action_family(api_meta)
    if query_action == "doc":
        return 0
    if query_action == "unknown":
        if api_action == "query":
            return 6
        if api_action in {"write", "delete"}:
            return -8
        return 0
    if api_action == query_action:
        return 16
    if query_action == "query" and api_action in {"write", "delete"}:
        return -20
    if query_action in {"write", "delete"} and api_action == "query":
        return -8
    return -6


def _field_match_score(query, api_meta):
    score = 0
    query = query.lower()
    for param in api_meta.get("params", []):
        if param["name"].lower() in query:
            score += 8
        for alias in param.get("aliases") or []:
            alias_text = str(alias or "").strip().lower()
            if alias_text and alias_text in query:
                score += 6
        if param.get("description") and any(token in query for token in _tokenize(param["description"])):
            score += 2
    for field in api_meta.get("output_fields", [])[:30]:
        if field["name"].lower() in query:
            score += 3
        desc = field.get("description", "")
        if desc and any(token in query for token in _tokenize(desc)):
            score += 1
    return score


def _score_semantic_overlap(query_tokens, api_meta):
    keywords = set(api_meta.get("keywords") or [])
    overlap = [token for token in query_tokens if token in keywords]
    if not overlap:
        return 0
    strong_overlap = [
        token for token in overlap
        if len(token) >= 3 or re.fullmatch(r"[\u4e00-\u9fff]{2,}", token)
    ]
    score = len(overlap) * 4
    if len(overlap) >= 2:
        score += 4
    if strong_overlap:
        score += min(len(strong_overlap), 3) * 2
    return score


def _score_relation_overlap(query_text, api_meta):
    haystack = " ".join([
        str(api_meta.get("description") or ""),
        str(api_meta.get("api_path") or ""),
        str(api_meta.get("name") or ""),
    ]).lower()
    relation_pairs = (
        ("商品", "供应商"),
        ("店铺", "商品"),
        ("订单", "商品"),
        ("仓库", "库存"),
    )
    score = 0
    for left, right in relation_pairs:
        if left in query_text and right in query_text and left in haystack and right in haystack:
            score += 10
    return score


def _score_subject_overlap(query_text, api_meta):
    haystack = " ".join([
        str(api_meta.get("description") or ""),
        str(api_meta.get("api_path") or ""),
        " ".join([field.get("description") or field.get("name") or "" for field in (api_meta.get("output_fields") or [])[:12]]),
    ]).lower()
    subject_aliases = {
        "店铺": ("店铺", "shop", "shops"),
        "商品": ("商品", "sku", "item"),
        "订单": ("订单", "order"),
        "库存": ("库存", "inventory", "stock"),
        "供应商": ("供应商", "supplier"),
        "仓库": ("仓库", "wms", "warehouse"),
    }
    score = 0
    for subject, aliases in subject_aliases.items():
        if subject not in query_text:
            continue
        if any(alias in haystack for alias in aliases):
            score += 12
    return score


def _score_api_doc(user_input, api_meta):
    query = (user_input or "").strip().lower()
    query_tokens = _filter_recall_tokens(_tokenize(query))
    score = 0
    reasons = []
    is_doc_question = _looks_like_api_doc_question(user_input)
    query_action = _infer_query_action_family(user_input, is_doc_question=is_doc_question)

    if api_meta["api_path"].lower() in query:
        return {"score": 999, "reasons": ["用户明确提到了接口路径"]}

    overlap_score = _score_semantic_overlap(query_tokens, api_meta)
    if overlap_score:
        score += overlap_score
        reasons.append("命中描述/字段关键词")

    relation_score = _score_relation_overlap(query, api_meta)
    if relation_score:
        score += relation_score
        reasons.append("命中业务对象关系")

    subject_score = _score_subject_overlap(query, api_meta)
    if subject_score:
        score += subject_score
        reasons.append("命中核心业务对象")

    action_score = _score_action_constraint(query_action, api_meta)
    if action_score:
        score += action_score
        reasons.append("动作类型约束")

    field_score = _field_match_score(query, api_meta)
    if field_score:
        score += field_score
        reasons.append("参数或返回字段匹配")

    if api_meta["name"].lower() in query:
        score += 15
        reasons.append("命中函数名")
    path_parts = [part.lower() for part in api_meta["api_path"].split("/") if part]
    path_hits = sum(1 for part in path_parts if len(part) > 2 and part in query)
    if path_hits:
        score += path_hits * 5
        reasons.append("命中路径片段")
    if is_doc_question:
        reasons.append("当前更像在问接口信息")

    return {"score": score, "reasons": reasons}


def _candidate_action_label(api_meta):
    mapping = {
        "query": "查询类",
        "write": "写入类",
        "delete": "删除类",
        "unknown": "待确认",
    }
    return mapping.get(_api_action_family(api_meta), "待确认")


def _sample_output_fields(api_meta, limit=4):
    samples = []
    for field in (api_meta.get("output_fields") or [])[:20]:
        if not isinstance(field, dict):
            continue
        text = (field.get("description") or field.get("name") or "").strip()
        if text and text not in samples:
            samples.append(text)
        if len(samples) >= limit:
            break
    return samples


def _build_candidate_recommendation_reason(api_meta, score_meta=None, rank_index=0):
    score_meta = score_meta or {}
    description = (api_meta.get("description") or api_meta.get("name") or "未命名接口").strip()
    reasons = [str(item).strip() for item in (score_meta.get("reasons") or []) if str(item).strip()]
    prefix = "当前优先推荐" if rank_index == 0 else f"候选 {rank_index + 1}"
    if reasons:
        return f"{prefix}：{description}；匹配依据是“{'、'.join(reasons[:3])}”。"
    return f"{prefix}：这个接口更偏向“{description}”这类需求。"


def _build_candidate_selection_hint(api_meta):
    action_label = _candidate_action_label(api_meta)
    required_params = [item for item in (api_meta.get("required_params") or []) if item][:3]
    output_fields = _sample_output_fields(api_meta, limit=3)
    parts = [f"更偏向{action_label}场景"]
    if required_params:
        parts.append(f"通常要提供 {'、'.join(required_params)}")
    if output_fields:
        parts.append(f"常见返回 {'、'.join(output_fields)}")
    return "；".join(parts) + "。"


def _candidate_payload(api_meta, score=0, rank=0, reason_tags=None, recommendation_reason="", selection_hint=""):
    params = [param for param in (api_meta.get("params") or []) if isinstance(param, dict) and param.get("name")]
    required_display = [_format_param_display_label(param) for param in params if param.get("required")]
    optional_display = [_format_param_display_label(param) for param in params if not param.get("required")]
    return {
        "name": api_meta["name"],
        "api_path": api_meta["api_path"],
        "description": api_meta["description"],
        "params": api_meta.get("params", []),
        "required_params": [item for item in required_display if item][:6],
        "optional_params_sample": [item for item in optional_display if item][:4],
        "input_schema": _get_api_input_schema(api_meta),
        "output_schema": _get_api_output_schema(api_meta),
        "output_fields_sample": _sample_output_fields(api_meta),
        "action_family": _api_action_family(api_meta),
        "action_label": _candidate_action_label(api_meta),
        "rank": rank,
        "reason_tags": [item for item in (reason_tags or []) if item][:3],
        "recommendation_reason": recommendation_reason,
        "selection_hint": selection_hint,
        "is_recommended": rank == 1,
        "score": score,
    }


def _build_candidate_payloads(user_input, candidates, limit=3):
    payloads = []
    for index, api_meta in enumerate(candidates[:limit]):
        score_meta = _score_api_doc(user_input, api_meta)
        payloads.append(
            _candidate_payload(
                api_meta,
                score=score_meta.get("score", 0),
                rank=index + 1,
                reason_tags=score_meta.get("reasons", []),
                recommendation_reason=_build_candidate_recommendation_reason(api_meta, score_meta=score_meta, rank_index=index),
                selection_hint=_build_candidate_selection_hint(api_meta),
            )
        )
    return payloads


def _build_no_match_message(user_input):
    doc_sources = _describe_loaded_doc_sources()
    scope_text = f"当前已加载文档：{'、'.join(doc_sources)}。" if doc_sources else "当前未识别到已加载的 API 文档范围。"
    requested = (user_input or "").strip() or "当前需求"
    return (
        f"我先帮您查了一轮，目前在已加载的 API 文档里，还没有找到和“{requested}”明确对应的可调用接口。\n\n"
        f"{scope_text}\n"
        "如果您愿意，我们可以继续往下缩小范围。您可以直接告诉我：\n"
        "1. 您想查的是哪类对象，比如商品、店铺、用户、仓库、物流；\n"
        "2. 您更关心查询、新增、修改，还是同步；\n"
        "3. 或者把业务描述再说具体一点，我来帮您改写成更容易命中的问法。"
    )


def _build_api_mode_suggestion_message(user_input, conversation_context=None, memory_notes=None):
    requested = (user_input or "").strip() or "这个需求"
    lines = [
        f"“{requested}”这句更像是在查询聚水潭业务数据，通常需要走 API 调用流程。",
        "你当前在“正常聊天”模式，我这边不会直接触发接口查询。",
    ]

    recalled, _ = _lightweight_recall_api_candidates(
        user_input,
        selected_api=None,
        limit=2,
        conversation_context=conversation_context,
        memory_notes=memory_notes,
    )
    candidates = [meta for _, meta in recalled[:2]]
    if candidates:
        tips = []
        for item in candidates[:2]:
            api_path = item.get("api_path") or item.get("name") or ""
            desc = item.get("description") or item.get("name") or "未提供描述"
            if api_path:
                tips.append(f"- {api_path}：{desc}")
        if tips:
            lines.extend([
                "按当前已加载的 API 文档，我接下来大概率会去匹配这些接口：",
                *tips,
            ])

    lines.append("建议你先切换到底部的“API调用”，再把这句话发一次，我就可以继续帮你查。")
    return "\n".join(lines)


def _build_chat_background(user_input, conversation_context=None, memory_notes=None, recent_result=None):
    doc_sources = _describe_loaded_doc_sources()
    doc_scope = f"已加载 API 文档：{'、'.join(doc_sources)}。" if doc_sources else "当前没有可用的 API 文档。"
    capability_lines = [
        "你可以正常和用户聊天，回答解释类、判断类、建议类问题。",
        "当用户的问题不是在发起 API 调用时，直接用大模型正常回答，不要强行转成接口调用。",
        "正常回答时要直接回应用户问题，不要解释自己正在走什么流程或当前是什么模式。",
        "不要出现“接口调用”“这轮对话”“我已直接回应”等内部描述。",
        "语气自然、口语化，像真实客服或助手在交流。",
        "回答完当前问题后，可以顺势补一句简短引导，但不要喧宾夺主。",
        "当用户在问聚水潭能力、接口、参数、调用方式时，可以结合已加载的 API 文档回答。",
        "只有在用户明确表达查询/新增/修改/调用接口等意图时，才进入 API 匹配或执行流程。",
        "不能编造接口返回结果；没有实际调用过的内容，要明确说明是基于文档或常识的回答。",
    ]

    doc_lines = []
    if _contains_api_intent_terms(user_input) or _looks_like_api_doc_question(user_input):
        recalled, _ = _lightweight_recall_api_candidates(
            user_input,
            selected_api=None,
            limit=3,
            conversation_context=conversation_context,
            memory_notes=memory_notes,
        )
        candidates = [meta for _, meta in recalled[:3]]
        for index, api_meta in enumerate(candidates[:3], 1):
            doc_lines.append(
                f"{index}. {api_meta['api_path']} - {api_meta.get('description') or api_meta.get('name') or '未提供描述'}"
            )

    background = [
        "系统能力说明:",
        *[f"- {line}" for line in capability_lines],
        "",
        doc_scope,
    ]
    if doc_lines:
        background.extend([
            "",
            "和当前问题较相关的文档接口:",
            *[f"- {line}" for line in doc_lines],
        ])
    if isinstance(recent_result, dict) and recent_result:
        recent_api = (recent_result.get("api_url") or recent_result.get("tool_name") or "").strip()
        if recent_api:
            background.extend([
                "",
                f"最近一次已执行接口: {recent_api}",
            ])
    return "\n".join(background).strip()


def _should_lock_selected_api(user_input, selected_api=None):
    if not isinstance(selected_api, dict) or not selected_api:
        return False

    if selected_api.get("user_selected"):
        return True

    pending_missing = selected_api.get("missing_required_params") or []
    if pending_missing and _looks_like_param_fill(user_input, missing_required_params=pending_missing):
        return True

    return _looks_like_pagination_followup(user_input, strict=False)


def _lightweight_recall_api_candidates(user_input, selected_api=None, limit=8,
                                      conversation_context=None, memory_notes=None,
                                      user_embedding=None):
    if _should_lock_selected_api(user_input, selected_api=selected_api):
        matched = _find_api_meta(
            api_path=(selected_api.get("api_path") or "").strip(),
            func_name=(selected_api.get("name") or "").strip(),
        )
        if matched:
            return [(999, matched)], None

    recent_api = _extract_recent_api_from_context(conversation_context, memory_notes) if _looks_like_pagination_followup(user_input, strict=False) else None
    catalog = _build_api_catalog()
    ranked = []
    for api_meta in catalog:
        scored = _score_api_doc(user_input, api_meta)
        score = scored["score"]
        if recent_api and api_meta["api_path"] == recent_api["api_path"]:
            score += 24
        # 融入向量相似度得分
        if user_embedding:
            embedding_score = _score_api_embedding(user_embedding, api_meta["api_path"])
            score += embedding_score
        ranked.append((score, api_meta))
    ranked.sort(key=lambda item: item[0], reverse=True)
    top = [(score, meta) for score, meta in ranked[:limit] if score > 0]
    if not top and recent_api:
        top = [(24, recent_api)]

    if not top:
        return [], recent_api

    best_score = top[0][0]
    if not recent_api and best_score < _NO_MATCH_MIN_SCORE:
        return [], recent_api

    return top, recent_api


def _build_api_rerank_candidate_summary(score, api_meta):
    params = api_meta.get("params") or []
    required_params = [param["name"] for param in params if param.get("required")]
    optional_params = [param["name"] for param in params if not param.get("required")]
    output_fields = [field.get("name") for field in (api_meta.get("output_fields") or [])[:8] if field.get("name")]
    return {
        "api_path": api_meta["api_path"],
        "function_name": api_meta["name"],
        "description": api_meta.get("description") or api_meta.get("name") or "",
        "action_family": _api_action_family(api_meta),
        "recall_score": score,
        "required_params": required_params,
        "optional_params_sample": optional_params[:6],
        "output_fields_sample": output_fields,
        "source_file": api_meta.get("source_file") or "",
    }


def _api_action_family(api_meta):
    description = api_meta.get("description") or ""
    api_path = (api_meta.get("api_path") or "").lower()
    if any(term in description for term in ("新增", "修改", "上传", "保存", "更新", "维护")) or any(
        term in api_path for term in ("upload", "save", "update")
    ):
        return "write"
    if any(term in description for term in ("删除", "作废")):
        return "delete"
    if any(term in description for term in ("查询", "列表")) or any(term in api_path for term in ("query", "list", "get")):
        return "query"
    return "unknown"


async def _rerank_api_candidates_with_llm(user_input, recalled, conversation_context=None, memory_notes=None):
    if len(recalled) <= 1:
        return {
            "ordered_api_paths": [item[1]["api_path"] for item in recalled],
            "selected_api_path": recalled[0][1]["api_path"] if recalled else "",
            "reason": "候选不足 2 个，直接使用轻召回结果",
            "confidence": "high",
            "requires_selection": False,
        }

    context_text = _build_context_text(conversation_context, memory_notes)
    candidate_summaries = [
        _build_api_rerank_candidate_summary(score, api_meta)
        for score, api_meta in recalled
    ]
    prompt = (
        "你是聚水潭 API 选择器。你的任务是从已召回的候选接口中，选出最匹配用户当前意图的接口，并给出排序。\n"
        "你必须严格输出一个 JSON 对象，不要输出任何额外文字。\n\n"
        "示例：\n"
        "用户输入: 店铺数据\n"
        "候选接口: [{\"api_path\":\"/open/shops/query\",\"action_family\":\"query\",\"description\":\"查询店铺列表\"},{\"api_path\":\"/open/jushuitan/skumap/upload\",\"action_family\":\"write\",\"description\":\"上传店铺商品资料\"}]\n"
        "Assistant: {\"intent_action\":\"query\",\"selected_api_path\":\"/open/shops/query\",\"ordered_api_paths\":[\"/open/shops/query\",\"/open/jushuitan/skumap/upload\"],\"reason\":\"用户仅提到对象名词，无写操作词，默认偏向查询接口\",\"confidence\":\"high\",\"requires_selection\":false}\n\n"
        "用户输入: 上传店铺数据\n"
        "候选接口: [{\"api_path\":\"/open/shops/query\",\"action_family\":\"query\",\"description\":\"查询店铺列表\"},{\"api_path\":\"/open/jushuitan/skumap/upload\",\"action_family\":\"write\",\"description\":\"上传店铺商品资料\"}]\n"
        "Assistant: {\"intent_action\":\"write\",\"selected_api_path\":\"/open/jushuitan/skumap/upload\",\"ordered_api_paths\":[\"/open/jushuitan/skumap/upload\",\"/open/shops/query\"],\"reason\":\"用户明确使用'上传'表示写操作，优先匹配上传接口\",\"confidence\":\"high\",\"requires_selection\":false}\n\n"
        "用户输入: 仓库列表对应什么接口\n"
        "候选接口: [{\"api_path\":\"/open/wms/partner/query\",\"action_family\":\"query\",\"description\":\"查询仓库列表\"}]\n"
        "Assistant: {\"intent_action\":\"doc\",\"selected_api_path\":\"/open/wms/partner/query\",\"ordered_api_paths\":[\"/open/wms/partner/query\"],\"reason\":\"用户询问'对应什么接口'，意图是查文档而非实际调用\",\"confidence\":\"high\",\"requires_selection\":false}\n\n"
        "用户输入: 看看商品信息\n"
        "候选接口: [{\"api_path\":\"/open/api/drp/inneropen/partner/channel/querymysupplier\",\"action_family\":\"query\",\"description\":\"查询供应商列表\"},{\"api_path\":\"/open/inventory/query\",\"action_family\":\"query\",\"description\":\"查询商品库存\"}]\n"
        "Assistant: {\"intent_action\":\"query\",\"selected_api_path\":\"\",\"ordered_api_paths\":[\"/open/api/drp/inneropen/partner/channel/querymysupplier\",\"/open/inventory/query\"],\"reason\":\"用户问'商品信息'范围较广，两个候选都说得通，需要用户进一步确认\",\"confidence\":\"medium\",\"requires_selection\":true}\n\n"
        "规则：\n"
        "1. 只能在 candidates 提供的候选中选择，不能编造新接口。\n"
        "2. 优先理解用户真实意图，不要只做关键词重叠。\n"
        "3. 先判断用户动作类型：query(查询/列表/看信息)、write(新增/修改/维护/上传/保存)、delete(删除/作废)、doc(问接口文档)。\n"
        "4. 如果用户没有明确写操作词，不能仅因字段相似就优先选上传、保存、更新接口。\n"
        "5. 如果用户只说对象或关系名词，默认更偏向 query，而不是 write。\n"
        "6. 优先选择 description 最贴近用户问题的候选；required_params 和 output_fields 只作为辅助参考，不要让零散字段压过 description。\n"
        "7. 如果前两名都说得通、无法自信判断，请设置 requires_selection=true。\n"
        "输出格式：\n"
        "{\n"
        "  \"intent_action\": \"query|write|delete|doc\",\n"
        "  \"selected_api_path\": \"\",\n"
        "  \"ordered_api_paths\": [\"\", \"\"],\n"
        "  \"reason\": \"\",\n"
        "  \"confidence\": \"high|medium|low\",\n"
        "  \"requires_selection\": false\n"
        "}"
    )
    user_message = (
        f"用户输入:\n{user_input}\n\n"
        f"对话历史与背景:\n{context_text if context_text else '无'}\n\n"
        f"候选接口 candidates:\n{_safe_json_dumps(candidate_summaries, indent=2)}"
    )
    result = await _ollama_chat_text([
        {"role": "system", "content": prompt},
        {"role": "user", "content": user_message},
    ], retry_hint="请只输出一个 JSON 对象，包含 intent_action、selected_api_path、ordered_api_paths、reason、confidence、requires_selection。")
    parsed = _extract_first_json_object(result.get("content", ""))
    if not isinstance(parsed, dict):
        return {}
    ordered_api_paths = [
        str(item).strip()
        for item in (parsed.get("ordered_api_paths") or [])
        if str(item).strip()
    ]
    selected_api_path = (parsed.get("selected_api_path") or "").strip()
    intent_action = (parsed.get("intent_action") or "").strip().lower()
    confidence = (parsed.get("confidence") or "").strip().lower()
    requires_selection = bool(parsed.get("requires_selection"))
    if confidence not in {"high", "medium", "low"}:
        confidence = "medium"
    return {
        "intent_action": intent_action,
        "selected_api_path": selected_api_path,
        "ordered_api_paths": ordered_api_paths,
        "reason": (parsed.get("reason") or "").strip(),
        "confidence": confidence,
        "requires_selection": requires_selection,
    }


async def _rank_api_candidates(user_input, selected_api=None, limit=4, conversation_context=None, memory_notes=None, tracer=None):
    # 计算用户输入的向量，用于语义相似度评分
    user_embedding = None
    user_embedding_model = ""
    try:
        user_embedding, user_embedding_model = await embed_text_async(user_input)
    except Exception:
        pass

    recalled, recent_api = _lightweight_recall_api_candidates(
        user_input,
        selected_api=selected_api,
        limit=max(limit + 2, 8),
        conversation_context=conversation_context,
        memory_notes=memory_notes,
        user_embedding=user_embedding,
    )

    if tracer:
        tracer.log_api_recall(
            candidates=[_build_api_rerank_candidate_summary(s, m) for s, m in recalled],
            method="keyword+embedding" if user_embedding else "keyword",
            user_embedding_dim=len(user_embedding) if user_embedding else 0,
        )
    if not recalled:
        return [], False

    if len(recalled) == 1:
        return [recalled[0][1]], False

    reranked = await _rerank_api_candidates_with_llm(
        user_input,
        recalled,
        conversation_context=conversation_context,
        memory_notes=memory_notes,
    )
    api_map = {api_meta["api_path"]: api_meta for _, api_meta in recalled}
    ordered = []
    for api_path in reranked.get("ordered_api_paths", []):
        api_meta = api_map.get(api_path)
        if api_meta and api_meta not in ordered:
            ordered.append(api_meta)
    if reranked.get("selected_api_path"):
        selected = api_map.get(reranked["selected_api_path"])
        if selected and (not ordered or ordered[0]["api_path"] != selected["api_path"]):
            ordered = [selected] + [item for item in ordered if item["api_path"] != selected["api_path"]]
    for _, api_meta in recalled:
        if api_meta not in ordered:
            ordered.append(api_meta)

    intent_action = reranked.get("intent_action") or ""
    if intent_action in {"query", "write", "delete"}:
        preferred = [item for item in ordered if _api_action_family(item) == intent_action]
        others = [item for item in ordered if _api_action_family(item) != intent_action]
        if preferred:
            ordered = preferred + others

    ordered = ordered[:limit]

    # 收紧自动执行规则：只有唯一候选时才允许自动执行；
    # 只要存在多个可行候选，就先返回候选列表让用户确认。
    requires_selection = len(ordered) > 1
    if len(ordered) <= 1:
        requires_selection = False
    elif reranked and reranked.get("requires_selection"):
        requires_selection = True
    elif reranked and reranked.get("confidence") in {"medium", "low"}:
        requires_selection = True
    elif not reranked and len(recalled) > 1:
        best_score = recalled[0][0]
        second_score = recalled[1][0]
        if recent_api and recalled[0][1]["api_path"] == recent_api["api_path"] and best_score - second_score > 8:
            requires_selection = True
        elif best_score < 18 or best_score - second_score <= 4:
            requires_selection = True

    if tracer:
        tracer.log_rerank(
            selected_api_path=ordered[0]["api_path"] if ordered else "",
            confidence=reranked.get("confidence", "") if reranked else "",
            ordered_paths=[m["api_path"] for m in ordered],
            reason=reranked.get("reason", "") if reranked else "",
            requires_selection=requires_selection,
        )

    return ordered, requires_selection


def _extract_page_ranges(user_input):
    text = user_input or ""
    match = re.search(
        r"第\s*([0-9零〇一二三四五六七八九十百千两]+)\s*(?:到|-|~|至)\s*([0-9零〇一二三四五六七八九十百千两]+)\s*页",
        text,
    )
    if match:
        start = _coerce_chinese_number(match.group(1))
        end = _coerce_chinese_number(match.group(2))
        if isinstance(start, int) and isinstance(end, int) and 1 <= start <= end:
            return list(range(start, end + 1))

    match = re.search(r"前\s*([0-9零〇一二三四五六七八九十百千两]+)\s*页", text)
    if match:
        count = _coerce_chinese_number(match.group(1))
        if isinstance(count, int) and 1 <= count <= 200:
            return list(range(1, count + 1))

    match = re.search(
        r"第\s*([0-9零〇一二三四五六七八九十百千两][0-9零〇一二三四五六七八九十百千两,，、\s]*)\s*页",
        text,
    )
    if match:
        inner = match.group(1)
        parts = [item.strip() for item in re.split(r"[，,、\s]+", inner) if item.strip()]
        pages = []
        for part in parts:
            value = _coerce_chinese_number(part)
            if isinstance(value, int) and value > 0:
                pages.append(value)
        if len(pages) >= 2:
            deduped = []
            seen = set()
            for value in pages:
                if value not in seen:
                    seen.add(value)
                    deduped.append(value)
            return deduped

    pages = []
    for raw in re.findall(r"第\s*([0-9零〇一二三四五六七八九十百千两]+)\s*页", text):
        value = _coerce_chinese_number(raw)
        if isinstance(value, int) and value > 0:
            pages.append(value)
    if len(pages) >= 2:
        deduped = []
        seen = set()
        for value in pages:
            if value not in seen:
                seen.add(value)
                deduped.append(value)
        return deduped
    return []


def _has_discrete_page_list(user_input):
    text = user_input or ""
    if re.search(
        r"第\s*[0-9零〇一二三四五六七八九十百千两]+(?:\s*[，,、]\s*[0-9零〇一二三四五六七八九十百千两]+)+\s*页",
        text,
    ):
        return True
    if re.search(
        r"第\s*[0-9零〇一二三四五六七八九十百千两]+(?:\s+[0-9零〇一二三四五六七八九十百千两]+)+\s*页",
        text,
    ) and not re.search(r"(?:到|-|~|至)", text):
        return True
    return False


def _extract_value_after(label, text, require_connector=False):
    connector_pattern = r"(?:\s+|是|为|=|:|：)"
    if require_connector:
        pattern = rf"{re.escape(label)}{connector_pattern}\s*([^\s,，。；;]+)"
    else:
        pattern = rf"{re.escape(label)}\s*(?:是|为|=|:|：)?\s*([^\s,，。；;]+)"
    match = re.search(pattern, text or "", re.I)
    return match.group(1).strip() if match else None


_PARAM_TOKEN_TYPO_ALIASES = {
    "supplier": ("supper", "suplier"),
}


def _expand_param_name_aliases(name):
    aliases = []
    normalized = (name or "").strip()
    if not normalized:
        return aliases
    parts = [part for part in re.split(r"[_\s]+", normalized.lower()) if part]
    if not parts:
        return aliases

    def add(value):
        value = (value or "").strip()
        if len(value) < 2:
            return
        if value not in aliases:
            aliases.append(value)

    for separator in ("_", "", " "):
        add(separator.join(parts))

    for index, part in enumerate(parts):
        typo_aliases = _PARAM_TOKEN_TYPO_ALIASES.get(part, ())
        if not typo_aliases:
            continue
        for typo in typo_aliases:
            typo_parts = list(parts)
            typo_parts[index] = typo
            for separator in ("_", "", " "):
                add(separator.join(typo_parts))
    return aliases


def _build_param_aliases(param):
    aliases = []

    def add_alias(value):
        value = (value or "").strip()
        if len(value) < 2:
            return
        if value not in aliases:
            aliases.append(value)

    name = (param.get("name") or "").strip()
    description = (param.get("description") or "").strip()

    for alias in (param.get("aliases") or []):
        add_alias(alias)
    for alias in _expand_param_name_aliases(name):
        add_alias(alias)

    # Add Chinese-friendly aliases for common ID fields and page fields.
    if name.endswith("_id") or name == "id" or name.endswith("id"):
        base = name[:-3] if name.endswith("_id") else name[:-2] if name.endswith("id") else name
        base = base.replace("_", "")
        if base:
            add_alias(f"{base}id")
            add_alias(f"{base}ID")
            add_alias(f"{base}编号")
            add_alias(f"{base}_id")
    if name in ("supplier_id", "supplierid"):
        add_alias("供应商id")
        add_alias("供应商ID")
        add_alias("供应商的id")
        add_alias("supper_id")
        add_alias("supperid")
    if name in ("sku_id", "skuid"):
        add_alias("商品id")
        add_alias("商品ID")
        add_alias("商品的id")
        add_alias("商品编码")
    if name in ("sku_ids", "skus", "sku_id_list", "skuid_list"):
        add_alias("商品编码")
        add_alias("商品编码列表")
        add_alias("sku")
        add_alias("SKU")
    if name in ("i_id", "iid"):
        add_alias("款式id")
        add_alias("款式编码")
    if name in ("i_ids", "i_id_list", "iid_list"):
        add_alias("款式编码")
        add_alias("款式编码列表")
    if name in _PAGE_INDEX_PARAM_NAMES:
        add_alias("第几页")
        add_alias("页码")
    if name in ("page_size", "pagesize", "limit"):
        add_alias("每页条数")
        add_alias("每页数量")
    if name in ("name", "names", "item_name", "sku_name"):
        add_alias("商品名称")
        add_alias("商品名")
        add_alias("名称")

    if "商品编码" in description:
        add_alias("商品编码")
    if "款式编码" in description:
        add_alias("款式编码")
    if "商品名称" in description:
        add_alias("商品名称")
        add_alias("商品名")

    for chunk in re.split(r"[,，;/；、()（）:：]+", description):
        chunk = chunk.strip()
        if not chunk:
            continue
        add_alias(chunk)
        add_alias(re.sub(r"\s+", "", chunk))

    return aliases


def _extract_enum_value_from_description(text, param):
    query = (text or "").strip()
    if not query:
        return None
    description = (param.get("description") or "").strip()
    if not description:
        return None

    matches = re.findall(r"([A-Za-z0-9_-]+)\s*[:：]\s*([^;；,，]+)", description)
    for raw_value, raw_label in matches:
        label = raw_label.strip()
        if not label:
            continue
        label_variants = {
            label,
            re.sub(r"\s+", "", label),
            re.sub(r"[（(].*?[）)]", "", label).strip(),
        }
        if any(variant and variant in query for variant in label_variants):
            return _coerce_param_value(param.get("name", ""), raw_value, param.get("type", "string"))

    name = (param.get("name") or "").lower()
    desc_lower = description.lower()
    query_lower = query.lower()
    if param.get("type") == "boolean" or "状态" in description or "enable" in name or "启用" in description:
        positives = ("启用", "已启用", "开启", "可用", "正常", "有效")
        negatives = ("禁用", "停用", "关闭", "不可用", "失效")
        if any(token in query for token in positives):
            return True
        if any(token in query for token in negatives):
            return False
        if "enabled" in query_lower and "false" in query_lower:
            return False
        if "enabled" in query_lower and "true" in query_lower:
            return True

    if "总数量" in description and "只查总数" in query:
        return 2
    if "分页列表" in description and ("只查列表" in query or "只查询列表" in query):
        return 1
    if "分页列表和总数量" in description and ("查列表和总数" in query or "查总数和列表" in query):
        return 0
    return None


def _short_label_from_description(description):
    text = (description or "").strip()
    if not text:
        return ""
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    text = re.split(r"[，,；;。.!?]", text, 1)[0].strip()
    text = re.sub(r"[（(].*?[）)]", "", text).strip()
    return text


def _format_param_display_label(param):
    if not isinstance(param, dict):
        return ""
    name = (param.get("name") or "").strip()
    if not name:
        return ""
    description = _short_label_from_description(param.get("description") or "")
    if description and description != name:
        return f"{name}({description})"
    return name


def _extract_pagination_args_from_text(user_input, api_meta):
    text = user_input or ""
    extracted = {}
    page_key = _pick_page_param_name(api_meta)
    page_size_key = _pick_page_size_param_name(api_meta)

    page_match = re.search(r"第\s*([0-9零〇一二三四五六七八九十百千两]+)\s*页", text)
    if page_match:
        page_value = _coerce_chinese_number(page_match.group(1))
        if isinstance(page_value, int) and page_value > 0 and page_key:
            extracted[page_key] = page_value

    compact_page_size_match = re.search(
        r"(?:第\s*)?([0-9零〇一二三四五六七八九十百千两]+)\s*页\s*([0-9零〇一二三四五六七八九十百千两]+)\s*(?:条|條|个|件|笔|筆|条数据|条记录)",
        text,
        re.I,
    )
    if compact_page_size_match:
        compact_page_value = _coerce_chinese_number(compact_page_size_match.group(1))
        compact_size_value = _coerce_chinese_number(compact_page_size_match.group(2))
        if isinstance(compact_page_value, int) and compact_page_value > 0 and page_key:
            extracted[page_key] = compact_page_value
        if isinstance(compact_size_value, int) and compact_size_value > 0 and page_size_key:
            extracted[page_size_key] = compact_size_value

    page_size_match = re.search(
        r"(?:每页|一页|每一页|每頁|一頁)\s*([0-9零〇一二三四五六七八九十百千两]+)\s*(?:条|條|个|件|笔|筆|条数据|条记录)?",
        text,
        re.I,
    )
    if page_size_match:
        size_value = _coerce_chinese_number(page_size_match.group(1))
        if isinstance(size_value, int) and size_value > 0 and page_size_key:
            extracted[page_size_key] = size_value

    reversed_page_size_match = re.search(
        r"([0-9零〇一二三四五六七八九十百千两]+)\s*(?:条|條|个|件|笔|筆|条数据|条记录)\s*(?:一页|每页|每一页|每頁|一頁)",
        text,
        re.I,
    )
    if reversed_page_size_match:
        size_value = _coerce_chinese_number(reversed_page_size_match.group(1))
        if isinstance(size_value, int) and size_value > 0 and page_size_key:
            extracted[page_size_key] = size_value

    leading_range_match = re.search(
        r"\b([0-9零〇一二三四五六七八九十百千两]+)\s*(?:到|-|~|至)\s*([0-9零〇一二三四五六七八九十百千两]+)\s*(?:条|條|个|件|笔|筆|条数据|条记录)\b",
        text,
        re.I,
    )
    if leading_range_match:
        start_value = _coerce_chinese_number(leading_range_match.group(1))
        end_value = _coerce_chinese_number(leading_range_match.group(2))
        if start_value == 1 and isinstance(end_value, int) and end_value > 0:
            if page_key and page_key not in extracted:
                extracted[page_key] = 1
            if page_size_key and page_size_key not in extracted:
                extracted[page_size_key] = end_value

    leading_batch_match = re.search(
        r"(?:先看|先查|先返回|先给我看|先给我|先来|先拿|先取|先拉|先展示|先显示|先看下|先看看|先查下|先查一下|给我看|给我来|给我返回|给我查|查前|看前|返回前|给我先看|给我先来|前)\s*([0-9零〇一二三四五六七八九十百千两]+)\s*(?:条|條|个|件|笔|筆|条数据|条记录)\b",
        text,
        re.I,
    )
    if leading_batch_match:
        size_value = _coerce_chinese_number(leading_batch_match.group(1))
        if isinstance(size_value, int) and size_value > 0:
            if page_key and page_key not in extracted:
                extracted[page_key] = 1
            if page_size_key and page_size_key not in extracted:
                extracted[page_size_key] = size_value

    return extracted


def _extract_max_pages_from_text(user_input):
    text = user_input or ""
    match = re.search(r"(?:最多|最大|上限|只翻|只取|最多翻)\s*([0-9零〇一二三四五六七八九十百千两]+)\s*页", text)
    if not match:
        return None
    value = _coerce_chinese_number(match.group(1))
    if isinstance(value, int) and value > 0:
        return value
    return None


def _try_parse_date_token(token):
    token = (token or "").strip()
    if not token:
        return None
    compact = re.sub(r"\s+", "", token)
    for pattern in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d"):
        try:
            return datetime.strptime(compact, pattern).date()
        except ValueError:
            continue
    match = re.fullmatch(r"(\d{1,2})月(\d{1,2})日", compact)
    if match:
        month = int(match.group(1))
        day = int(match.group(2))
        year = date.today().year
        try:
            return date(year, month, day)
        except ValueError:
            return None
    return None


def _try_parse_datetime_value(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, 0, 0, 0)
    text = str(value).strip()
    if not text:
        return None
    compact = re.sub(r"\s+", " ", text)
    for pattern in (
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
        "%Y.%m.%d %H:%M:%S",
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%Y.%m.%d",
        "%Y%m%d",
    ):
        try:
            if pattern.endswith("%H:%M:%S"):
                return datetime.strptime(compact, pattern)
            day = datetime.strptime(re.sub(r"\s+", "", compact), pattern).date()
            return datetime(day.year, day.month, day.day, 0, 0, 0)
        except ValueError:
            continue
    return None


def _parse_time_range_from_text(user_input):
    text = (user_input or "").strip()
    if not text:
        return None
    compact = re.sub(r"\s+", "", text)
    today = date.today()
    if "今天" in compact:
        start = datetime(today.year, today.month, today.day, 0, 0, 0)
        end = datetime(today.year, today.month, today.day, 23, 59, 59)
        return start, end
    if "昨天" in compact:
        day = today - timedelta(days=1)
        start = datetime(day.year, day.month, day.day, 0, 0, 0)
        end = datetime(day.year, day.month, day.day, 23, 59, 59)
        return start, end
    if "前天" in compact:
        day = today - timedelta(days=2)
        start = datetime(day.year, day.month, day.day, 0, 0, 0)
        end = datetime(day.year, day.month, day.day, 23, 59, 59)
        return start, end

    recent_days = re.search(r"(?:近|最近|过去)(\d{1,3})天", compact)
    if recent_days:
        days = int(recent_days.group(1))
        if 1 <= days <= 365:
            end_day = today
            start_day = today - timedelta(days=days - 1)
            start = datetime(start_day.year, start_day.month, start_day.day, 0, 0, 0)
            end = datetime(end_day.year, end_day.month, end_day.day, 23, 59, 59)
            return start, end

    if "本月" in compact:
        start_day = date(today.year, today.month, 1)
        if today.month == 12:
            next_month = date(today.year + 1, 1, 1)
        else:
            next_month = date(today.year, today.month + 1, 1)
        end_day = next_month - timedelta(days=1)
        start = datetime(start_day.year, start_day.month, start_day.day, 0, 0, 0)
        end = datetime(end_day.year, end_day.month, end_day.day, 23, 59, 59)
        return start, end

    if "上月" in compact:
        first_this_month = date(today.year, today.month, 1)
        last_month_end = first_this_month - timedelta(days=1)
        start_day = date(last_month_end.year, last_month_end.month, 1)
        end_day = last_month_end
        start = datetime(start_day.year, start_day.month, start_day.day, 0, 0, 0)
        end = datetime(end_day.year, end_day.month, end_day.day, 23, 59, 59)
        return start, end

    range_match = re.search(
        r"(?:从|自)?\s*([0-9]{4}[-/.]?[0-9]{1,2}[-/.]?[0-9]{1,2}|[0-9]{8}|\d{1,2}月\d{1,2}日)\s*(?:开始|起|起始)?\s*[，,、\s]*?(?:到|至|-|~)\s*([0-9]{4}[-/.]?[0-9]{1,2}[-/.]?[0-9]{1,2}|[0-9]{8}|\d{1,2}月\d{1,2}日)\s*(?:结束|止)?",
        text,
    )
    if range_match:
        start_date = _try_parse_date_token(range_match.group(1))
        end_date = _try_parse_date_token(range_match.group(2))
        if start_date and end_date and start_date <= end_date:
            start = datetime(start_date.year, start_date.month, start_date.day, 0, 0, 0)
            end = datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59)
            return start, end

    single_match = re.search(r"([0-9]{4}[-/.]?[0-9]{1,2}[-/.]?[0-9]{1,2}|[0-9]{8}|\d{1,2}月\d{1,2}日)", text)
    if single_match:
        single = _try_parse_date_token(single_match.group(1))
        if single:
            start = datetime(single.year, single.month, single.day, 0, 0, 0)
            end = datetime(single.year, single.month, single.day, 23, 59, 59)
            return start, end

    return None


def _format_time_value(value, prefers_datetime=True):
    if not isinstance(value, datetime):
        return value
    if prefers_datetime:
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return value.strftime("%Y-%m-%d")


def _looks_like_time_param(name):
    lowered = (name or "").lower()
    return "time" in lowered or lowered.endswith("_at") or lowered.endswith("time")


def _extract_time_range_args_from_text(user_input, api_meta):
    if not isinstance(api_meta, dict) or not api_meta:
        return {}
    params = [
        param
        for param in (api_meta.get("params") or [])
        if isinstance(param, dict) and param.get("name")
    ]
    if not params:
        return {}
    name_map = {param["name"]: param for param in params}


    begin_candidates = []
    end_candidates = []
    for name in name_map:
        lowered = name.lower()
        if any(token in lowered for token in ("begin", "start", "from")):
            begin_candidates.append(name)
        if any(token in lowered for token in ("end", "to")):
            end_candidates.append(name)

    def base_key(name):
        lowered = name.lower()
        lowered = re.sub(r"(begin|start|from)", "", lowered)
        lowered = re.sub(r"(end|to)", "", lowered)
        return re.sub(r"[_\-\s]+", "", lowered).strip()

    pairs = []
    for begin_name in begin_candidates:
        begin_base = base_key(begin_name)
        for end_name in end_candidates:
            end_base = base_key(end_name)
            if begin_base and begin_base == end_base:
                pairs.append((begin_name, end_name))
    if not pairs:
        fallback_pairs = [
            ("begin_date", "end_date"),
            ("start_date", "end_date"),
            ("start_time", "end_time"),
            ("modified_begin", "modified_end"),
            ("modified_time_begin", "modified_time_end"),
            ("created_begin", "created_end"),
            ("create_time_begin", "create_time_end"),
            ("update_time_begin", "update_time_end"),
        ]
        for begin_name, end_name in fallback_pairs:
            if begin_name in name_map and end_name in name_map:
                pairs.append((begin_name, end_name))
                break

    if not pairs:
        return {}

    begin_name, end_name = pairs[0]
    begin_param = name_map.get(begin_name, {}) or {}
    end_param = name_map.get(end_name, {}) or {}
    explicit_time_pattern = r"([0-9]{4}[-/.][0-9]{1,2}[-/.][0-9]{1,2}(?:\s+[0-9]{2}:[0-9]{2}:[0-9]{2})?)"

    begin_aliases = _build_param_aliases(begin_param) or [begin_name]
    end_aliases = _build_param_aliases(end_param) or [end_name]
    explicit_begin = None
    explicit_end = None
    for alias in begin_aliases:
        match = re.search(rf"{re.escape(alias)}\s*(?:是|为|=|:|：)\s*{explicit_time_pattern}", user_input or "", re.I)
        if match:
            explicit_begin = match.group(1)
            break
    for alias in end_aliases:
        match = re.search(rf"{re.escape(alias)}\s*(?:是|为|=|:|：)\s*{explicit_time_pattern}", user_input or "", re.I)
        if match:
            explicit_end = match.group(1)
            break
    if explicit_begin and explicit_end:
        return {
            begin_name: explicit_begin.replace("/", "-").replace(".", "-"),
            end_name: explicit_end.replace("/", "-").replace(".", "-"),
        }

    parsed = _parse_time_range_from_text(user_input)
    if not parsed:
        return {}
    start_dt, end_dt = parsed
    prefers_datetime = _looks_like_time_param(begin_name) or _looks_like_time_param(end_name)
    return {
        begin_name: _format_time_value(start_dt, prefers_datetime=prefers_datetime),
        end_name: _format_time_value(end_dt, prefers_datetime=prefers_datetime),
    }


def _extract_time_range_limit_days(api_meta, begin_name, end_name):
    if not api_meta:
        return None
    param_map = {param["name"]: param for param in (api_meta.get("params") or []) if isinstance(param, dict) and param.get("name")}
    begin_desc = (param_map.get(begin_name, {}) or {}).get("description") or ""
    end_desc = (param_map.get(end_name, {}) or {}).get("description") or ""
    for desc in (begin_desc, end_desc):
        match = re.search(r"间隔\s*[≤<=]\s*(\d{1,3})\s*天", desc)
        if match:
            try:
                value = int(match.group(1))
                if 1 <= value <= 365:
                    return value
            except Exception:
                continue
    return None


def _build_time_range_segments(start_dt, end_dt, max_days):
    if not isinstance(start_dt, datetime) or not isinstance(end_dt, datetime):
        return []
    if not isinstance(max_days, int) or max_days <= 0:
        return []
    start_day = start_dt.date()
    end_day = end_dt.date()
    if start_day > end_day:
        return []
    segments = []
    current = start_day
    while current <= end_day:
        segment_end = min(end_day, current + timedelta(days=max_days - 1))
        seg_start_dt = datetime(current.year, current.month, current.day, 0, 0, 0)
        seg_end_dt = datetime(segment_end.year, segment_end.month, segment_end.day, 23, 59, 59)
        segments.append((seg_start_dt, seg_end_dt))
        current = segment_end + timedelta(days=1)
    return segments


def _apply_time_range_constraints(api_meta, args):
    inferred = _infer_time_range_from_args(args)
    if not inferred:
        return args, [], None
    begin_name = inferred.get("begin_param")
    end_name = inferred.get("end_param")
    begin_value = inferred.get("begin")
    end_value = inferred.get("end")
    if not begin_name or not end_name:
        return args, [], None
    begin_dt = _try_parse_datetime_value(begin_value)
    end_dt = _try_parse_datetime_value(end_value)
    if not begin_dt or not end_dt:
        return args, [], None
    max_days = _extract_time_range_limit_days(api_meta, begin_name, end_name)
    if not max_days:
        return args, [], None
    if (end_dt.date() - begin_dt.date()).days <= max_days - 1:
        return args, [], None

    segments = _build_time_range_segments(begin_dt, end_dt, max_days=max_days)
    if not segments:
        return args, [], None
    segments = segments[:20]

    prefers_datetime = _looks_like_time_param(begin_name) or _looks_like_time_param(end_name)
    base = dict(args or {})
    base.pop(begin_name, None)
    base.pop(end_name, None)
    variants = [
        {
            begin_name: _format_time_value(seg_start, prefers_datetime=prefers_datetime),
            end_name: _format_time_value(seg_end, prefers_datetime=prefers_datetime),
        }
        for seg_start, seg_end in segments
    ]
    note = f"接口时间范围限制为 ≤{max_days} 天，已自动拆分为 {len(segments)} 段查询。"
    return base, variants, note


def _infer_time_range_from_args(args):
    if not isinstance(args, dict) or not args:
        return None
    begin_candidates = []
    end_candidates = []
    for key in args:
        lowered = str(key).lower()
        if any(token in lowered for token in ("begin", "start", "from")):
            begin_candidates.append(key)
        if any(token in lowered for token in ("end", "to")):
            end_candidates.append(key)

    def base_key(name):
        lowered = str(name).lower()
        lowered = re.sub(r"(begin|start|from)", "", lowered)
        lowered = re.sub(r"(end|to)", "", lowered)
        return re.sub(r"[_\-\s]+", "", lowered).strip()

    for begin_name in begin_candidates:
        begin_base = base_key(begin_name)
        if not begin_base:
            continue
        for end_name in end_candidates:
            if begin_base == base_key(end_name):
                begin_value = args.get(begin_name)
                end_value = args.get(end_name)
                if begin_value not in (None, "") and end_value not in (None, ""):
                    return {
                        "begin_param": begin_name,
                        "end_param": end_name,
                        "begin": begin_value,
                        "end": end_value,
                    }
    return None


def _build_semantic_snapshot(user_input, api_meta, args):
    return _external_build_semantic_snapshot(
        user_input,
        api_meta,
        args,
        action_family=_api_action_family(api_meta) if api_meta else "unknown",
        page_index_param_names=_PAGE_INDEX_PARAM_NAMES,
        page_size_param_names=_PAGE_SIZE_PARAM_NAMES,
        positive_int_coercer=_coerce_positive_int,
    )


def _extract_args_from_text(user_input, api_meta):
    text = user_input or ""
    extracted = {}
    extracted.update(_extract_time_range_args_from_text(text, api_meta))
    extracted.update(_extract_pagination_args_from_text(text, api_meta))

    for param in api_meta.get("params", []):
        if param["name"] in extracted:
            continue
        raw_value = _extract_value_after(param["name"], text)
        if raw_value is None:
            for alias in _build_param_aliases(param):
                if alias == param["name"]:
                    continue
                raw_value = _extract_value_after(alias, text, require_connector=True)
                if raw_value is not None:
                    break
        if raw_value is None:
            semantic_value = _extract_enum_value_from_description(text, param)
            if semantic_value is not None:
                extracted[param["name"]] = semantic_value
                continue
            # 口语参数补丁：针对 supplier/sku/iid 的专用口语正则。
            # 在模型先行架构下，LLM 会先尝试解释这些参数；
            # 此处的正则作为 LLM 未覆盖时的补充（fallback），不删除以保持纯正则回退路径的完整性。
            # Special handling for supplier/product relationship queries.
            if param["name"] in ("supplier_id", "supplierid"):
                match = re.search(r"(?:供应商|supplier|supper)\s*(?:的)?\s*(?:id|ID|编号|_id)?\s*(?:是|为|=|:|：)?\s*(\d+)", text, re.I)
                if match:
                    extracted[param["name"]] = int(match.group(1))
                    continue
            if param["name"] in ("sku_id", "skuid"):
                match = re.search(r"(?:商品|sku)\s*(?:的)?\s*(?:id|ID|编号|编码)?\s*(?:是|为|=|:|：)?\s*([A-Za-z0-9_-]+)", text, re.I)
                if match:
                    extracted[param["name"]] = match.group(1)
                    continue
            if param["name"] in ("i_id", "iid"):
                match = re.search(r"(?:款式|i_id|iid)\s*(?:的)?\s*(?:id|ID|编号|编码|_id)?\s*(?:是|为|=|:|：)?\s*([A-Za-z0-9_-]+)", text, re.I)
                if match:
                    extracted[param["name"]] = match.group(1)
                    continue
            continue
        extracted[param["name"]] = _coerce_param_value(param["name"], raw_value, param["type"])

    return extracted


def _extract_recent_args_from_result(recent_result):
    if not isinstance(recent_result, dict):
        return {}
    biz = recent_result.get("biz")
    if not isinstance(biz, dict) or not biz:
        return {}
    if biz.get("multi_call") and isinstance(biz.get("calls"), list):
        for item in reversed(biz.get("calls") or []):
            if isinstance(item, dict) and item:
                return dict(item)
        return {}
    return {
        key: value
        for key, value in biz.items()
        if key not in {"multi_call", "call_count", "calls", "page_index_list"}
    }


def _coerce_positive_int(value):
    coerced = _coerce_value(value, "integer")
    if isinstance(coerced, int) and coerced > 0:
        return coerced
    return None


def _coerce_chinese_number(value):
    text = str(value or "").strip()
    if not text:
        return None
    if re.fullmatch(r"\d+", text):
        try:
            return int(text)
        except Exception:
            return None
    digit_map = {
        "零": 0,
        "〇": 0,
        "一": 1,
        "二": 2,
        "两": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
    }
    if len(text) == 1:
        return digit_map.get(text)
    if "十" in text:
        if text.count("十") != 1:
            return None
        tens_text, ones_text = text.split("十", 1)
        tens = 1 if tens_text == "" else digit_map.get(tens_text)
        ones = 0 if ones_text == "" else digit_map.get(ones_text)
        if tens is None or ones is None:
            return None
        return tens * 10 + ones
    return None


def _pick_page_param_name(api_meta, args=None):
    args = args or {}
    for name in _PAGE_INDEX_PARAM_NAMES:
        if name in args:
            return name
    for name in _PAGE_INDEX_PARAM_NAMES:
        if any(param["name"] == name for param in api_meta.get("params", [])):
            return name
    return ""


def _pick_page_size_param_name(api_meta, args=None):
    args = args or {}
    for name in _PAGE_SIZE_PARAM_NAMES:
        if name in args:
            return name
    for name in _PAGE_SIZE_PARAM_NAMES:
        if any(param["name"] == name for param in api_meta.get("params", [])):
            return name
    return ""


def _looks_like_pagination_followup(user_input, strict=True):
    """检测是否为分页/追问类输入。

    strict=True: 仅匹配显式翻页词（下一页、第N页等），max 40 chars
    strict=False: 同时匹配广义追问词（继续、还是、之前…等），max 80 chars
    """
    text = (user_input or "").strip()
    max_len = 40 if strict else 80
    if not text or len(text) > max_len:
        return False
    if _looks_like_api_doc_question(text):
        return False
    if any(term in text for term in ("接口", "文档", "参数", "字段", "has_next")):
        return False

    # 广义追问词（原 _is_followup_query 逻辑）
    if not strict:
        followup_terms = (
            "继续", "还是", "也", "再", "上面", "刚才", "之前", "上一", "这个", "那个", "它", "他们", "这些", "那些",
            "同样", "按这个", "换成", "改成", "只看", "筛一下", "过滤", "第", "下一页", "上一页", "前",
        )
        if any(term in text for term in followup_terms):
            return True

    # 显式翻页词
    compact = re.sub(r"\s+", "", text)
    if re.search(r"(下一页|下页|后一页|上一页|上页|前一页)", compact):
        return True
    if re.fullmatch(r"(?:翻到|切到|看|查)?第\d+页", compact):
        return True
    if re.fullmatch(r"(?:只看|仅看|看下|看看)?第\d+页", compact):
        return True
    return False


_PAGINATION_TEXT_PATTERN = re.compile(
    r"第\s*[0-9零〇一二三四五六七八九十百千两]+\s*页"
    r"|每页\s*[0-9零〇一二三四五六七八九十百千两]+\s*(?:条|條|个|件|笔|筆)?"
    r"|第\s*[0-9零〇一二三四五六七八九十百千两]+\s*(?:到|-|~|至)\s*[0-9零〇一二三四五六七八九十百千两]+\s*页"
    r"|(?:\b第\s*)?[0-9零〇一二三四五六七八九十百千两]+\s*页\s*[0-9零〇一二三四五六七八九十百千两]+\s*(?:条|條|个|件|笔|筆)"
    r"|[0-9零〇一二三四五六七八九十百千两]+\s*(?:条|條|个|件|笔|筆)\s*(?:一页|每页)"
    r"|(?:先看|先查|先返回|先来|给我看|给我来|给我返回|给我查|查前|看前|返回前|前)\s*[0-9零〇一二三四五六七八九十百千两]+\s*(?:条|條|个|件|笔|筆)"
    r"|\b1\s*(?:到|-|~|至)\s*[0-9零〇一二三四五六七八九十百千两]+\s*(?:条|條|个|件|笔|筆)"
)


def _has_pagination_text_pattern(text):
    """共享的分页文本检测，避免在多个 _looks_like_* 函数中重复正则。"""
    return bool(_PAGINATION_TEXT_PATTERN.search((text or "").strip()))


def _resolve_followup_target_page(user_input, current_page):
    text = (user_input or "").strip()
    explicit_page = re.search(r"第\s*(\d+)\s*页", text)
    if explicit_page:
        return int(explicit_page.group(1))
    compact = re.sub(r"\s+", "", text)
    if re.search(r"(下一页|下页|后一页)", compact):
        return current_page + 1
    if re.search(r"(上一页|上页|前一页)", compact):
        return current_page - 1
    return None


def _extract_filter_phrase(user_input):
    text = (user_input or "").strip()
    patterns = [
        r"(?:只看|仅看|只要|仅要|只显示|仅显示|筛选|过滤|按|按照)\s*([\u4e00-\u9fffA-Za-z0-9_\-]+)\s*(?:的)?\s*([\u4e00-\u9fffA-Za-z0-9_\-]+)?",
        r"(?:按|按照)\s*([\u4e00-\u9fffA-Za-z0-9_\-]+)\s*(?:为|是|=|:|：)?\s*([\u4e00-\u9fffA-Za-z0-9_\-]+)"
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            parts = [item for item in match.groups() if item]
            if parts:
                return " ".join(parts)
    if "只看" in text or "筛选" in text or "过滤" in text or "按" in text:
        cleaned = re.sub(r"[。？！!?]", "", text)
        cleaned = re.sub(r"\s+", "", cleaned)
        cleaned = re.sub(r"^(只看|仅看|只要|仅要|只显示|仅显示|筛选|过滤|按|按照)", "", cleaned)
        cleaned = re.sub(r"(吧|一下|一下子|呢|就行|的)$", "", cleaned)
        return cleaned.strip() or None
    return None


def _extract_result_summary_request(user_input):
    text = (user_input or "").strip()
    summary_terms = (
        "总结", "总结一下", "总结下", "概括", "概括一下", "概括下", "汇总", "汇总一下",
        "解释", "解释一下", "说明", "说明一下", "帮我总结", "帮我概括", "帮我汇总",
        "分析", "分析一下", "分析下", "帮我分析", "看下规律", "看看规律", "有什么规律",
        "有什么特征", "有什么异常", "帮我看下", "归纳一下", "归纳下", "说一下", "讲一下",
    )
    return any(term in text for term in summary_terms)


def _extract_result_field_request(user_input):
    text = (user_input or "").strip()
    field_terms = ("店铺名", "店铺名称", "仓库名", "仓库名称", "编号", "名称", "状态", "第几条", "第几页", "字段", "表头")
    return any(term in text for term in field_terms)


def _build_pagination_followup_plan(
    user_input,
    recent_result=None,
    selected_api=None,
    conversation_context=None,
    memory_notes=None,
):
    if not _looks_like_pagination_followup(user_input):
        return None

    result_hint = build_result_followup_hint(user_input, recent_result=recent_result)
    if result_hint:
        return {
            "content": result_hint.get("content", ""),
            "route_type": ROUTE_RESULT_FOLLOWUP,
            "route_reason": result_hint.get("route_reason", "识别为结果追问"),
        }

    selected_api = selected_api or {}
    api_meta = _find_api_meta(
        api_path=(selected_api.get("api_path") or recent_result.get("api_url") or "").strip()
        if isinstance(recent_result, dict) else (selected_api.get("api_path") or "").strip(),
        func_name=(selected_api.get("name") or (recent_result or {}).get("tool_name") or "").strip()
        if isinstance(recent_result, dict) else (selected_api.get("name") or "").strip(),
    )
    if not api_meta:
        api_meta = _extract_recent_api_from_context(conversation_context, memory_notes)
    if not api_meta:
        return {
            "content": "我这边没有拿到上一轮可继续翻页的查询上下文。你先重新发一次要查的对象，我再接着帮你翻页。",
            "route_type": ROUTE_CONTEXT_CHAT,
            "route_reason": "用户希望继续翻页，但缺少上一轮查询上下文",
        }

    recent_args = _extract_recent_args_from_result(recent_result)
    page_key = _pick_page_param_name(api_meta, args=recent_args)
    if not page_key:
        return {
            "content": f"上一轮匹配到的是 `{api_meta['api_path']}`，但我没有识别到它的分页参数，所以暂时不能直接按“下一页”继续。你可以把具体页码或筛选条件再发我一次。",
            "route_type": ROUTE_CONTEXT_CHAT,
            "route_reason": "上一轮接口未识别到可沿用的分页参数",
        }

    merged_args = _apply_default_params(api_meta, recent_args, user_input=user_input)
    merged_args = _clean_args_by_schema(api_meta, merged_args)
    current_page = _coerce_positive_int(merged_args.get(page_key)) or 1
    target_page = _resolve_followup_target_page(user_input, current_page)
    if not isinstance(target_page, int):
        return None
    if target_page < 1:
        return {
            "content": "已经是第一页了，不能再往前翻了。你如果要，我也可以帮你重新查第一页内容。",
            "route_type": ROUTE_RESULT_FOLLOWUP,
            "route_reason": "用户请求上一页，但当前已在第一页",
        }

    merged_args[page_key] = target_page
    page_size_key = _pick_page_size_param_name(api_meta, args=merged_args)
    if page_size_key:
        page_size_value = _coerce_positive_int(merged_args.get(page_size_key))
        if page_size_value is not None:
            merged_args[page_size_key] = page_size_value

    plan = _normalize_plan({
        "analysis": f"已识别为分页续查，沿用上一轮 `{api_meta['api_path']}` 的查询条件，切换到第 {target_page} 页继续查询。",
        "selected_api": {
            "name": api_meta["name"],
            "api_path": api_meta["api_path"],
            "description": api_meta["description"],
        },
        "tasks": [{
            "tool_name": api_meta["name"],
            "api_path": api_meta["api_path"],
            "args": merged_args,
            "reason": f"根据用户追问继续翻页到第 {target_page} 页",
        }],
    }, user_input, api_meta)
    return {
        "api_meta": api_meta,
        "plan": plan,
        "route_type": ROUTE_API_QUERY,
        "route_reason": "识别为沿用上一轮条件的分页续查",
    }


def _build_context_text(conversation_context, memory_notes):
    blocks = []
    if conversation_context:
        pairs = []
        # Keep a richer short-term history so follow-up questions like “继续查这个”
        # can be tied back to the correct prior API, parameters and result summary.
        for item in conversation_context[-16:]:
            role = item.get("role", "")
            content = (item.get("content", "") or "").strip()
            if content:
                role_display = "用户" if role == "user" else "助手"
                pairs.append(f"{role_display}: {content}")
        if pairs:
            blocks.append("--- 最近对话历史（按时间顺序，优先用于理解省略、代词和追问） ---\n" + "\n".join(pairs))

    if memory_notes:
        notes = [f"- {note}" for note in memory_notes[-16:] if note]
        if notes:
            blocks.append("--- 长期关键记忆/背景（接口、参数、用户偏好、待补全状态） ---\n" + "\n".join(notes))

    return "\n\n".join(blocks).strip()





def _extract_recent_api_from_context(conversation_context=None, memory_notes=None):
    api_pattern = re.compile(r"(/open/[A-Za-z0-9_./-]+)")
    func_pattern = re.compile(r"最近一次成功匹配的接口是\s*([^\s；,，]+)")
    sources = []
    for item in conversation_context or []:
        content = (item.get("content", "") or "").strip()
        if content:
            sources.append(content)
    sources.extend([note for note in (memory_notes or []) if note])

    for content in reversed(sources):
        match = api_pattern.search(content)
        if match:
            api_meta = _find_api_meta(api_path=match.group(1))
            if api_meta:
                return api_meta
        match = func_pattern.search(content)
        if match:
            api_meta = _find_api_meta(api_path=match.group(1), func_name=match.group(1))
            if api_meta:
                return api_meta
    return None


def _normalize_task_list(raw_tasks, api_meta):
    tasks = []
    if isinstance(raw_tasks, dict):
        raw_tasks = [raw_tasks]
    if not isinstance(raw_tasks, list):
        raw_tasks = []

    for item in raw_tasks:
        if not isinstance(item, dict):
            continue
        args = item.get("args")
        if not isinstance(args, dict):
            args = {}

        args_variants = item.get("args_variants")
        if not isinstance(args_variants, list):
            args_variants = []
        args_variants = [variant for variant in args_variants if isinstance(variant, dict)]

        pagination = item.get("pagination")
        if not isinstance(pagination, dict):
            pagination = {}

        page_range = []
        mode = (pagination.get("mode") or "").strip().lower()
        start = pagination.get("start")
        end = pagination.get("end")
        if mode in ("", "range", "explicit"):
            if isinstance(start, int) and isinstance(end, int) and start <= end:
                page_range = list(range(start, end + 1))

        task = {
            "tool_name": item.get("tool_name") or api_meta["name"],
            "api_path": item.get("api_path") or api_meta["api_path"],
            "args": dict(args),
            "args_variants": args_variants,
            "pagination": dict(pagination) if pagination else {},
            "reason": item.get("reason", ""),
        }
        if page_range:
            page_key = _pick_page_param_name(api_meta, args=task["args"]) or "page_index"
            for number in page_range:
                expanded = copy.deepcopy(task)
                expanded["args"][page_key] = number
                expanded["pagination"] = {}
                tasks.append(expanded)
        else:
            tasks.append(task)
    return tasks


def _apply_default_params(api_meta, args, user_input=""):
    return _external_apply_default_params(
        api_meta,
        args,
        user_input=user_input,
        coerce_param_value=_coerce_param_value,
        common_page_defaults=_COMMON_PAGE_DEFAULTS,
        max_page_size=_MAX_PAGE_SIZE,
        page_size_param_names=_PAGE_SIZE_PARAM_NAMES,
        page_index_param_names=_PAGE_INDEX_PARAM_NAMES,
    )


def _clean_args_by_schema(api_meta, args):
    return _external_clean_args_by_schema(
        api_meta,
        args,
        coerce_param_value=_coerce_param_value,
    )


def _validate_args_by_schema(api_meta, args):
    return _external_validate_args_by_schema(
        api_meta,
        args,
        coerce_param_value=_coerce_param_value,
    )


def _find_missing_required_params(api_meta, args):
    return _external_find_missing_required_params(
        api_meta,
        args,
        common_page_defaults=_COMMON_PAGE_DEFAULTS,
    )


def _normalize_plan(raw_plan, user_input, api_meta):
    plan = create_empty_plan(user_input)
    if isinstance(raw_plan, dict):
        plan.update({key: value for key, value in raw_plan.items() if key in plan})

    plan["version"] = TASK_PLAN_VERSION
    plan["user_input"] = user_input or ""
    plan["analysis"] = (plan.get("analysis") or "").strip()
    plan["requires_user_input"] = bool(plan.get("requires_user_input"))
    
    if api_meta:
        plan["selected_api"] = {
            "name": api_meta["name"],
            "api_path": api_meta["api_path"],
            "description": api_meta["description"],
        }
        plan["tasks"] = _normalize_task_list((raw_plan or {}).get("tasks"), api_meta)

        if not plan["tasks"] and not plan["requires_user_input"]:
            plan["tasks"] = [{
                "tool_name": api_meta["name"],
                "api_path": api_meta["api_path"],
                "args": {},
                "reason": "默认执行单次查询",
            }]
    else:
        plan["tasks"] = []

    plan["missing_required_params"] = [
        item for item in (raw_plan or {}).get("missing_required_params", [])
        if isinstance(item, dict) and item.get("name")
    ]
    return plan


def _build_fallback_plan(user_input, api_meta):
    extracted = _extract_args_from_text(user_input, api_meta)
    page_ranges = _extract_page_ranges(user_input)
    raw_tasks = []
    if page_ranges:
        page_key = next(
            (name for name in _PAGE_INDEX_PARAM_NAMES if any(p["name"] == name for p in api_meta["params"])),
            "page_index",
        )
        for number in page_ranges:
            task_args = dict(extracted)
            task_args[page_key] = number
            raw_tasks.append({
                "tool_name": api_meta["name"],
                "api_path": api_meta["api_path"],
                "args": task_args,
                "reason": f"分页范围查询，第 {number} 页",
            })
    else:
        raw_tasks.append({
            "tool_name": api_meta["name"],
            "api_path": api_meta["api_path"],
            "args": extracted,
            "reason": "根据用户输入做单次查询",
        })

    selected_api = {
        "name": api_meta["name"],
        "api_path": api_meta["api_path"],
        "description": api_meta["description"],
    }
    if extracted:
        selected_api["preset_args"] = extracted

    return _normalize_plan({
        "analysis": f"已识别用户意图，准备调用 `{api_meta['api_path']}`。",
        "selected_api": selected_api,
        "tasks": raw_tasks,
    }, user_input, api_meta)


async def _plan_tool_calls_with_llm(user_input, api_meta, conversation_context=None, memory_notes=None, selected_api=None):
    context_text = _build_context_text(conversation_context, memory_notes)
    pending_missing = []
    if isinstance(selected_api, dict):
        pending_missing = selected_api.get("missing_required_params") or []
        preset_args = selected_api.get("preset_args") or {}
    else:
        preset_args = {}
    
    params_text = _safe_json_dumps(api_meta["params"], indent=2)
    required_params = [param["name"] for param in api_meta["params"] if param.get("required")]
    optional_params = [param["name"] for param in api_meta["params"] if not param.get("required")]
    param_summary = "\n".join([
        f"必填参数: {_format_param_names(required_params)}",
        f"可选参数: {_format_param_names(optional_params)}",
    ])
    source_file = api_meta.get("source_file") or "未知文档"
    raw_input_block = (api_meta.get("input_block") or "").strip()
    raw_output_block = (api_meta.get("output_block") or "").strip()
    
    prompt = (
        "你是聚水潭 API 任务规划器。你的目标是理解用户意图并产出结构化的任务执行计划。\n"
        "你必须严格输出 JSON 格式，不要有任何多余文字。\n\n"
        "示例：\n"
        "用户输入: 查询所有店铺，每页30条\n"
        "Selected API: {\"name\":\"query_shops\",\"api_path\":\"/open/shops/query\",\"description\":\"查询店铺列表\"}\n"
        "Assistant: {\"analysis\":\"用户要查询店铺并指定了分页参数\",\"requires_user_input\":false,\"missing_required_params\":[],\"tasks\":[{\"tool_name\":\"query_shops\",\"api_path\":\"/open/shops/query\",\"args\":{\"page_size\":30},\"reason\":\"按用户指定的分页参数查询店铺列表\"}]}\n\n"
        "用户输入: 查询第一页店铺，每页50条，只看生效的\n"
        "Selected API: {\"name\":\"query_shops\",\"api_path\":\"/open/shops/query\",\"description\":\"查询店铺列表\"}\n"
        "Assistant: {\"analysis\":\"用户指定了分页和状态筛选条件\",\"requires_user_input\":false,\"missing_required_params\":[],\"tasks\":[{\"tool_name\":\"query_shops\",\"api_path\":\"/open/shops/query\",\"args\":{\"page_index\":1,\"page_size\":50},\"reason\":\"按用户指定的分页和筛选条件查询店铺\"}]}\n\n"
        "用户输入: 继续\n"
        "对话历史: 上一轮查询了店铺列表，已展示第1页\n"
        "Selected API: {\"name\":\"query_shops\",\"api_path\":\"/open/shops/query\",\"description\":\"查询店铺列表\"}\n"
        "Assistant: {\"analysis\":\"用户说’继续’，指向上一轮的店铺列表查询。继承上轮参数并翻页\",\"requires_user_input\":false,\"missing_required_params\":[],\"tasks\":[{\"tool_name\":\"query_shops\",\"api_path\":\"/open/shops/query\",\"args\":{},\"pagination\":{\"mode\":\"auto\",\"start\":2,\"max_pages\":50,\"stop_when\":\"empty_or_short_page\"},\"reason\":\"继承上一轮店铺查询参数，从第2页开始继续翻看\"}]}\n\n"
        "规则：\n"
        "1. 只能使用提供的 selected_api 参数生成 tasks。\n"
        "2. 你必须先完整阅读 selected_api 的原始入参和出参文档，再决定如何组装 args 和如何总结结果。\n"
        "3. 必须结合最近对话历史和关键记忆理解省略表达、代词和追问，例如’这个/那个/继续/再查/下一页/换成X’通常指向上一轮接口或参数。\n"
        "4. 如果当前输入与上一轮任务相关，请继承上一轮可复用参数，并只用当前输入覆盖发生变化的参数。\n"
        "5. 如果用户在这一轮补充了上一轮缺失的参数，请将其整合进 args。\n"
        "6. 必填参数处理规则：若文档写了默认值，直接使用默认值；若是 page_index/page_size/current_page/page_no/page/limit 这类分页必填参数而文档没写默认值，也不要追问用户，交给执行层补默认值。\n"
        "7. 非必填参数若用户和上下文都未提及，请不要在 args 中列出；即使文档写了示例值，也不能把示例值当成用户入参。\n"
        "8. 允许同一个 API 多次调用：当用户要求多条件/多对象分别查询（例如多个店铺、多个状态、多个时间段）时，可以产出多个 task，或使用 args_variants 生成多组入参。\n"
        "9. 分页：\n"
        "   - 显式范围（如’前3页’、’第2到5页’）：使用 pagination: {\"mode\":\"range\",\"start\":2,\"end\":5}，系统会展开为多次调用。\n"
        "   - 自动翻页取全（如’全部/全量/取完/翻到最后’）：使用 pagination: {\"mode\":\"auto\",\"start\":1,\"max_pages\":50,\"stop_when\":\"empty_or_short_page\"}。\n"
        "10. 如果当前输入明显开启全新主题，不要强行继承旧参数。\n"
        "11. 所有参数含义、可选值、状态枚举、字段语义都必须严格以原始文档为准，不能臆造。\n"
        "12. 只有在经过上述默认值补全后仍然缺失关键必填参数时，才能设置 requires_user_input=true，并在 missing_required_params 中列出。\n"
        "JSON Schema:\n"
        "{\n"
        "  \"analysis\": \"对用户意图的简短分析\",\n"
        "  \"requires_user_input\": false,\n"
        "  \"missing_required_params\": [{\"name\": \"\", \"type\": \"\", \"description\": \"\"}],\n"
        "  \"tasks\": [\n"
        "    {\n"
        "      \"tool_name\": \"函数名\",\n"
        "      \"api_path\": \"API路径\",\n"
        "      \"args\": {},\n"
        "      \"args_variants\": [{\"some_param\": \"override\"}],\n"
        "      \"pagination\": {\"mode\": \"auto|range\", \"start\": 1, \"end\": 3, \"max_pages\": 50, \"stop_when\": \"empty_or_short_page\"},\n"
        "      \"reason\": \"为什么要执行这个任务\"\n"
        "    }\n"
        "  ]\n"
        "}\n"
    )
    
    output_text = _safe_json_dumps(api_meta.get("output_fields", []), indent=2)
    user_message = (
        f"用户当前输入: {user_input}\n\n"
        f"已选定的 API (selected_api):\n{_safe_json_dumps({'name': api_meta['name'], 'api_path': api_meta['api_path'], 'description': api_meta['description']}, indent=2)}\n\n"
        f"文档来源文件: {source_file}\n\n"
        f"原始入参文档:\n{raw_input_block if raw_input_block else '无'}\n\n"
        f"参数摘要:\n{param_summary}\n\n"
        f"原始出参文档:\n{raw_output_block if raw_output_block else '无'}\n\n"
        f"API 参数详细定义:\n{params_text}\n\n"
        f"API 出参关键字段:\n{output_text}\n\n"
        f"对话历史与背景:\n{context_text if context_text else '无背景。'}\n\n"
        f"上一轮待补全参数:\n{_safe_json_dumps(pending_missing, indent=2) if pending_missing else '[]'}"
    )
    
    result = await _ollama_chat([
        {"role": "system", "content": prompt},
        {"role": "user", "content": user_message},
    ])
    content = result.get("content", "")
    parsed = _extract_first_json_object(content)

    if preset_args:
        if not isinstance(parsed, dict):
            parsed = {}
        parsed.setdefault("analysis", f"已根据用户当前输入锁定 `{api_meta['api_path']}` 并准备执行。")
        parsed.setdefault("requires_user_input", False)
        parsed.setdefault("missing_required_params", [])
        tasks = parsed.get("tasks") if isinstance(parsed.get("tasks"), list) else []
        if not tasks:
            tasks = [{
                "tool_name": api_meta["name"],
                "api_path": api_meta["api_path"],
                "args": dict(preset_args),
                "reason": "基于用户明确条件直接查询",
            }]
        else:
            for task in tasks:
                if isinstance(task, dict):
                    task.setdefault("args", {})
                    if isinstance(task.get("args"), dict):
                        merged_args = dict(preset_args)
                        merged_args.update(task.get("args") or {})
                        task["args"] = merged_args
        parsed["tasks"] = tasks
    
    if not isinstance(parsed, dict):
        return _build_fallback_plan(user_input, api_meta)
    
    return _normalize_plan(parsed, user_input, api_meta)


def _build_api_selection_message(api_candidates):
    count = len([item for item in (api_candidates or []) if isinstance(item, dict)])
    if count <= 0:
        return "我先帮您筛出了几个可能相关的接口，您可以直接选择最符合的一项继续。"
    return f"我先帮您筛出最相关的 {count} 个候选接口。第一张是当前更推荐的选项；如果您暂时拿不准，也可以告诉我您到底想查什么字段、对象或动作，我再继续帮您缩小范围。"


def _build_missing_params_message(api_meta, missing_required_params):
    labels = [f"`{item['name']}` ({item.get('description') or item['name']})" for item in missing_required_params if item.get("name")]
    names = "、".join(labels) if labels else "必要参数"
    return (
        f"要继续帮您调用 `{api_meta['api_path']}`，我这边还差几个关键参数：\n\n"
        f"{names}\n\n"
        "您直接把参数值发给我就行，按自然语言说也可以；我会尽量自动识别并继续执行。"
    )


def _format_param_names(params):
    names = [item for item in params if item]
    if not names:
        return "无"
    text = "、".join(names[:6])
    if len(names) > 6:
        text += " 等"
    return text


def _build_api_doc_answer(user_input, api_candidates):
    candidates = [item for item in (api_candidates or []) if isinstance(item, dict)]
    if not candidates:
        return _build_no_match_message(user_input)

    lines = ["我先帮您查了下文档，和这个问题最相关的接口主要有：", ""]
    for index, api_meta in enumerate(candidates[:3], 1):
        params = [param for param in (api_meta.get("params") or []) if isinstance(param, dict) and param.get("name")]
        required_params = [param["name"] for param in params if param.get("required")]
        optional_params = [param["name"] for param in params if not param.get("required")]
        if not required_params:
            required_params = [
                param for param in (api_meta.get("required_params") or [])
                if isinstance(param, str) and param.strip()
            ]
        required_text = _format_param_names(required_params)
        optional_text = _format_param_names(optional_params)
        lines.append(
            f"{index}. `{api_meta['api_path']}`\n"
            f"   用途：{api_meta.get('description') or api_meta.get('name') or '未提供描述'}\n"
            f"   必填参数：{required_text}\n"
            f"   可选参数：{optional_text}"
        )

    lines.extend([
        "",
        "如果您愿意，我下一步可以继续帮您做两件事：",
        "1. 直接告诉您其中某个接口的入参和出参；",
        "2. 按您的业务目标，帮您判断到底该调用哪一个。",
    ])
    return "\n".join(lines)


def _build_followup_suggestion(api_meta, combined_result):
    rows, _ = _extract_rows_from_result(combined_result)
    if rows:
        fields = []
        for field in (api_meta or {}).get("output_fields", [])[:6]:
            name = (field.get("description") or field.get("name") or "").strip()
            if name and name not in fields:
                fields.append(name)
        if fields:
            return f"您还可以继续追问这些结果里的字段，比如：{'、'.join(fields[:4])}。"
        return "如果您愿意，我还可以继续帮您筛选、翻页、汇总，或者解释结果里的字段含义。"
    if isinstance(combined_result, dict) and combined_result.get("code") in (0, 200):
        return "如果您愿意，我也可以继续帮您换条件再查，或者解释这次返回内容的含义。"
    return ""


async def execute_tool(func_name, arguments):
    api_meta = _find_api_meta(func_name=func_name)
    if not api_meta:
        return {"code": 404, "msg": f"未知工具: {func_name}", "data": {}}

    api_path = api_meta["api_path"]
    params = arguments or {}

    # 本地优先：读请求尝试从本地镜像回答
    from local_first_router import try_local_first
    hit, local_result, source = await try_local_first(api_path, params)
    if hit and local_result:
        local_result["data_source"] = "local_mirror"
        return local_result

    from jst_api import jst_api_call
    result = await jst_api_call(api_path, params)
    if isinstance(result, dict):
        result["data_source"] = "jst_api"
    return result


async def execute_tool_plan(task, on_tool_call=None):
    api_meta = _find_api_meta(api_path=task.get("api_path", ""), func_name=task.get("tool_name", ""))
    if not api_meta:
        return {
            "name": task.get("tool_name", ""),
            "api_path": task.get("api_path", ""),
            "args": task.get("args", {}) or {},
            "result": {"code": 404, "msg": "未找到对应 API", "data": {}},
        }

    args, validation_issues = _validate_args_by_schema(api_meta, task.get("args", {}) or {})
    if validation_issues:
        return {
            "name": api_meta["name"],
            "api_path": api_meta["api_path"],
            "args": args,
            "result": {
                "code": 400,
                "msg": "参数校验失败：" + "；".join([item.get("description", "") for item in validation_issues[:4] if item.get("description")]),
                "data": {
                    "validation_issues": validation_issues,
                },
            },
        }

    api_path = api_meta["api_path"]
    data_source = "jst_api"

    # 本地优先：读请求尝试从本地镜像回答
    from local_first_router import try_local_first
    hit, local_result, source = await try_local_first(api_path, args)
    if hit and local_result:
        result = local_result
        data_source = "local_mirror"
    else:
        from jst_api import jst_api_call
        result = await jst_api_call(api_path, args)

    if isinstance(result, dict):
        result["data_source"] = data_source

    record = {
        "name": api_meta["name"],
        "api_path": api_path,
        "args": args,
        "result": result,
    }
    if on_tool_call:
        await on_tool_call(record["name"], record["api_path"], record["args"], record["result"])
    return record


def _get_page_size_from_args(args):
    if not isinstance(args, dict):
        return None
    for key in ("page_size", "pagesize", "limit"):
        value = args.get(key)
        if isinstance(value, int) and value > 0:
            return value
    return None


def _extract_pagination_meta(api_result, page_key=""):
    payload = api_result if isinstance(api_result, dict) else {}
    data = payload.get("data", {}) if isinstance(payload.get("data", {}), dict) else {}
    page = data.get("page", {}) if isinstance(data.get("page", {}), dict) else {}

    def pick_bool(*values):
        for value in values:
            if isinstance(value, bool):
                return value
        return None

    def pick_int(*values):
        for value in values:
            if isinstance(value, bool):
                continue
            if isinstance(value, int):
                return value
            if isinstance(value, str):
                value = value.strip()
                if value.isdigit():
                    return int(value)
        return None

    current_page = pick_int(
        (data.get(page_key) if page_key else None),
        data.get("page_index"),
        data.get("current_page"),
        data.get("page_num"),
        data.get("page_no"),
        page.get("page_index"),
        page.get("current_page"),
        page.get("page_num"),
        page.get("page_no"),
        page.get("_current_page"),
        page.get("index"),
    )
    total_pages = pick_int(
        data.get("pages"),
        data.get("page_count"),
        data.get("total_pages"),
        page.get("pages"),
        page.get("page_count"),
        page.get("total_pages"),
    )
    has_next = pick_bool(
        data.get("has_next"),
        page.get("has_next"),
        data.get("hasNext"),
        page.get("hasNext"),
    )
    return {
        "current_page": current_page,
        "total_pages": total_pages,
        "has_next": has_next,
    }


def _should_stop_auto_pagination(result, rows, page_size, stop_when, meta):
    payload = result if isinstance(result, dict) else {}
    if payload.get("code") not in (0, 200):
        return True
    if not rows:
        return True
    if isinstance(meta.get("has_next"), bool) and meta.get("has_next") is False:
        return True
    current_page = meta.get("current_page")
    total_pages = meta.get("total_pages")
    if isinstance(current_page, int) and isinstance(total_pages, int) and total_pages > 0 and current_page >= total_pages:
        return True
    if stop_when in ("empty", "until_empty"):
        return False
    if stop_when in ("empty_or_short_page", "until_short_page", "until_end"):
        if page_size and len(rows) < page_size:
            return True
        return False
    return False


def _is_page_size_too_large_error(api_result):
    payload = api_result if isinstance(api_result, dict) else {}
    msg = str(payload.get("msg") or payload.get("message") or "")
    if not msg:
        data = payload.get("data", {})
        if isinstance(data, dict):
            msg = str(data.get("msg") or "")
    msg = msg.strip()
    if not msg:
        return False
    return bool(re.search(
        r"(page_size|pagesize|limit|每页|分页|条数).*(过大|太大|超过|最大|上限|不能超过|不允许|超出)",
        msg,
        re.I,
    ))


def _is_rate_limited_error(api_result):
    payload = api_result if isinstance(api_result, dict) else {}
    code = payload.get("code", None)
    msg = str(payload.get("msg") or payload.get("message") or "").strip()
    if code in (199, 429):
        return True
    if msg and ("调用太频繁" in msg or "请稍后再试" in msg or "调用频次超过限制" in msg or "频次超过限制" in msg):
        return True
    return False


async def _execute_task_expanded(task, on_tool_call=None):
    if not isinstance(task, dict):
        return []

    base_args = task.get("args", {}) if isinstance(task.get("args"), dict) else {}
    variants = task.get("args_variants")
    if not isinstance(variants, list) or not variants:
        variants = [{}]
    variants = [variant for variant in variants if isinstance(variant, dict)]
    if not variants:
        variants = [{}]

    pagination = task.get("pagination")
    if not isinstance(pagination, dict):
        pagination = {}
    mode = (pagination.get("mode") or "").strip().lower()

    calls = []
    for variant in variants:
        variant_args = dict(base_args)
        variant_args.update(variant or {})

        if mode == "auto":
            api_meta = _find_api_meta(api_path=task.get("api_path", ""), func_name=task.get("tool_name", ""))
            page_key = (pagination.get("page_param") or "").strip() or next(
                (name for name in _PAGE_INDEX_PARAM_NAMES if api_meta and any(p["name"] == name for p in api_meta.get("params", []))),
                "page_index",
            )
            page_size_key = _pick_page_size_param_name(api_meta, args=variant_args) if api_meta else None
            start = pagination.get("start")
            if not isinstance(start, int) or start <= 0:
                start = 1
            max_pages = pagination.get("max_pages")
            if not isinstance(max_pages, int) or max_pages <= 0:
                max_pages = None
            stop_when = (pagination.get("stop_when") or "").strip().lower() or "empty_or_short_page"
            desired_page_size = pagination.get("force_page_size")
            if page_size_key and isinstance(desired_page_size, int) and desired_page_size > 0:
                variant_args[page_size_key] = desired_page_size
            page_size = _get_page_size_from_args(variant_args)
            concurrency = pagination.get("concurrency")
            if not isinstance(concurrency, int) or concurrency <= 0:
                concurrency = 6
            concurrency = min(max(concurrency, 1), 12)

            async def fetch_page(page_value):
                page_args = dict(variant_args)
                page_args[page_key] = page_value
                page_task = {
                    "tool_name": task.get("tool_name", ""),
                    "api_path": task.get("api_path", ""),
                    "args": page_args,
                    "reason": task.get("reason", ""),
                }
                record = await execute_tool_plan(page_task, on_tool_call=on_tool_call)
                retry_attempts = 0
                while isinstance(record, dict) and _is_rate_limited_error(record.get("result", {})) and retry_attempts < 30:
                    await asyncio.sleep(min(60.0, 1.2 * (2 ** retry_attempts)))
                    record = await execute_tool_plan(page_task, on_tool_call=on_tool_call)
                    retry_attempts += 1
                if isinstance(record, dict):
                    record["_page_value"] = page_value
                return record

            end_page = (start + max_pages - 1) if isinstance(max_pages, int) and max_pages > 0 else None
            first_record = await fetch_page(start)
            calls.append(first_record)

            first_result = first_record.get("result", {}) if isinstance(first_record, dict) else {}
            if page_size_key and _is_page_size_too_large_error(first_result):
                fallback_page_size = pagination.get("fallback_page_size")
                if not isinstance(fallback_page_size, int) or fallback_page_size <= 0:
                    fallback_page_size = 20
                if fallback_page_size != _get_page_size_from_args(variant_args):
                    variant_args[page_size_key] = fallback_page_size
                    page_size = _get_page_size_from_args(variant_args)
                    calls.pop()
                    first_record = await fetch_page(start)
                    calls.append(first_record)
                    first_result = first_record.get("result", {}) if isinstance(first_record, dict) else {}
            first_rows, _ = _extract_rows_from_result(first_result)
            meta = _extract_pagination_meta(first_result, page_key=page_key)
            if _should_stop_auto_pagination(first_result, first_rows, page_size, stop_when, meta):
                continue

            total_pages = meta.get("total_pages")
            if isinstance(total_pages, int) and total_pages > start:
                last_page = total_pages if end_page is None else min(total_pages, end_page)
                next_page = start + 1
                stop_reached = False
                while next_page <= last_page and not stop_reached:
                    batch_pages = list(range(next_page, min(next_page + concurrency, last_page + 1)))
                    semaphore = asyncio.Semaphore(concurrency)

                    async def guarded(page_value):
                        async with semaphore:
                            return await fetch_page(page_value)

                    batch_records = await asyncio.gather(*[guarded(page_value) for page_value in batch_pages])
                    batch_records = [item for item in batch_records if isinstance(item, dict)]
                    batch_records.sort(key=lambda item: item.get("_page_value", 0))
                    for record in batch_records:
                        calls.append(record)
                        result = record.get("result", {}) if isinstance(record, dict) else {}
                        rows, _ = _extract_rows_from_result(result)
                        meta = _extract_pagination_meta(result, page_key=page_key)
                        if _should_stop_auto_pagination(result, rows, page_size, stop_when, meta):
                            stop_reached = True
                            break
                    next_page = batch_pages[-1] + 1
                continue

            next_page = start + 1
            stop_reached = False
            while not stop_reached and (end_page is None or next_page <= end_page):
                upper_bound = (end_page + 1) if end_page is not None else (next_page + concurrency)
                batch_pages = list(range(next_page, min(next_page + concurrency, upper_bound)))
                semaphore = asyncio.Semaphore(concurrency)

                async def guarded(page_value):
                    async with semaphore:
                        return await fetch_page(page_value)

                batch_records = await asyncio.gather(*[guarded(page_value) for page_value in batch_pages])
                batch_records = [item for item in batch_records if isinstance(item, dict)]
                batch_records.sort(key=lambda item: item.get("_page_value", 0))
                for record in batch_records:
                    calls.append(record)
                    result = record.get("result", {}) if isinstance(record, dict) else {}
                    rows, _ = _extract_rows_from_result(result)
                    meta = _extract_pagination_meta(result, page_key=page_key)
                    if _should_stop_auto_pagination(result, rows, page_size, stop_when, meta):
                        stop_reached = True
                        break
                next_page = batch_pages[-1] + 1
        else:
            single_task = {
                "tool_name": task.get("tool_name", ""),
                "api_path": task.get("api_path", ""),
                "args": variant_args,
                "reason": task.get("reason", ""),
            }
            calls.append(await execute_tool_plan(single_task, on_tool_call=on_tool_call))

    return calls


async def execute_planned_tool_calls(plan, on_tool_call=None):
    tool_calls = []
    for task in plan.get("tasks", []):
        tool_calls.extend(await _execute_task_expanded(task, on_tool_call=on_tool_call))
    return tool_calls


def _resolve_row_path(data, row_path):
    current = data
    for key in [item for item in str(row_path or "").split(".") if item]:
        if not isinstance(current, dict):
            return []
        current = current.get(key)
    if isinstance(current, list):
        return [row for row in current if isinstance(row, dict)]
    return []


def _collect_nested_row_candidates(data, prefix=""):
    candidates = []
    if not isinstance(data, dict):
        return candidates
    for key, value in data.items():
        key_text = str(key or "").strip()
        if not key_text:
            continue
        next_prefix = f"{prefix}.{key_text}" if prefix else key_text
        if isinstance(value, list):
            dict_rows = [row for row in value if isinstance(row, dict)]
            if dict_rows:
                score = len(dict_rows) * 2 - next_prefix.count(".")
                if key_text in _LIST_DATA_KEYS:
                    score += 50
                candidates.append((score, next_prefix, dict_rows))
            continue
        if isinstance(value, dict):
            candidates.extend(_collect_nested_row_candidates(value, next_prefix))
    return candidates


def _extract_rows_from_result(api_result, preferred_row_path=""):
    data = api_result.get("data", {}) if isinstance(api_result, dict) else {}
    if not isinstance(data, dict):
        return [], None
    normalized_preferred_path = str(preferred_row_path or "").strip().replace("[]", "")
    if normalized_preferred_path.startswith("data."):
        normalized_preferred_path = normalized_preferred_path[len("data."):]
    if normalized_preferred_path:
        preferred_rows = _resolve_row_path(data, normalized_preferred_path)
        if preferred_rows:
            return preferred_rows, normalized_preferred_path
    for key in _LIST_DATA_KEYS:
        value = data.get(key)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)], key
    nested_candidates = _collect_nested_row_candidates(data)
    if nested_candidates:
        nested_candidates.sort(key=lambda item: (-item[0], len(item[1]), item[1]))
        _, row_path, rows = nested_candidates[0]
        return rows, row_path
    return [], None


def _merge_rows(rows):
    merged = []
    seen = set()
    for row in rows:
        marker = _safe_json_dumps(row, sort_keys=True)
        if marker in seen:
            continue
        seen.add(marker)
        merged.append(row)
    return merged


def build_combined_api_result(tool_calls):
    if not tool_calls:
        return {}
    if len(tool_calls) == 1:
        return copy.deepcopy(tool_calls[0].get("result", {}))

    base = copy.deepcopy(tool_calls[-1].get("result", {}))
    all_rows = []
    last_key = None
    success = True
    for call in tool_calls:
        result = call.get("result", {})
        if result.get("code") not in (0, 200):
            success = False
        rows, data_key = _extract_rows_from_result(result)
        if rows:
            all_rows.extend(rows)
            last_key = data_key

    if last_key:
        base.setdefault("data", {})
        base["data"][last_key] = _merge_rows(all_rows)
        base["data"]["merged_call_count"] = len(tool_calls)
        return base

    return {
        "code": 200 if success else 500,
        "msg": "多次调用结果",
        "data": {
            "results": [call.get("result", {}) for call in tool_calls],
            "merged_call_count": len(tool_calls),
        },
    }


def _strip_markdown_fence(text):
    text = (text or "").strip()
    if not text:
        return ""
    lines = text.splitlines()
    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _has_markdown_table(text):
    cleaned = _strip_markdown_fence(text)
    return bool(re.search(r"^\|.+\|\s*$", cleaned, re.MULTILINE)) and "---" in cleaned


def _format_cell(value, key=""):
    if value is None:
        return ""
    if isinstance(value, bool):
        if key == "enabled":
            return "启用" if value else "禁用"
        return "是" if value else "否"
    if isinstance(value, (dict, list)):
        return _safe_json_dumps(value)
    return str(value).replace("|", "/")


def _get_nested_value(data, path):
    if not path:
        return data
    head, _, tail = str(path).partition(".")
    is_array = head.endswith("[]")
    key = head[:-2] if is_array else head
    if not isinstance(data, dict):
        return None
    value = data.get(key)
    if not tail:
        return value
    if is_array:
        if not isinstance(value, list):
            return None
        nested_values = []
        for item in value:
            resolved = _get_nested_value(item, tail)
            if resolved not in (None, "", [], {}):
                nested_values.append(resolved)
        return nested_values
    return _get_nested_value(value, tail)


def _build_doc_field_title_map(api_meta):
    mapping = {}
    if not isinstance(api_meta, dict):
        return mapping
    for field in api_meta.get("output_fields", []):
        name = (field.get("name") or "").strip()
        path = str(field.get("path") or name).strip()
        title = (field.get("description") or name or path).strip()
        if not title:
            continue
        aliases = [name, path]
        if path.startswith("data."):
            aliases.append(path[len("data."):])
        if "[]" in path:
            aliases.append(path.replace("[]", ""))
            if path.startswith("data."):
                aliases.append(path[len("data."):].replace("[]", ""))
        if "." in path:
            aliases.append(path.rsplit(".", 1)[-1].replace("[]", ""))
        for alias in aliases:
            alias_text = str(alias or "").strip()
            if alias_text and alias_text not in mapping:
                mapping[alias_text] = title
    return mapping


def _leaf_field_name(path):
    leaf = str(path or "").strip().replace("[]", "")
    if "." in leaf:
        leaf = leaf.rsplit(".", 1)[-1]
    return leaf


def _flatten_row_scalar_paths(data, prefix=""):
    values = []
    if isinstance(data, dict):
        for key, value in data.items():
            key_text = str(key or "").strip()
            if not key_text:
                continue
            next_prefix = f"{prefix}.{key_text}" if prefix else key_text
            if isinstance(value, dict):
                values.extend(_flatten_row_scalar_paths(value, next_prefix))
                continue
            if isinstance(value, list):
                scalar_items = [item for item in value if not isinstance(item, (dict, list))]
                if scalar_items:
                    values.append(next_prefix)
                continue
            if value not in (None, ""):
                values.append(next_prefix)
        return values
    return values


def _select_doc_output_fields(api_meta, data_key="", object_mode=False):
    selected = []
    for field in (api_meta or {}).get("output_fields", []):
        if not isinstance(field, dict) or field.get("is_container"):
            continue
        path = str(field.get("path") or field.get("name") or "").strip()
        if not path:
            continue
        relative_path = ""
        if data_key:
            marker = f".{data_key}[]."
            if marker in path:
                relative_path = path.split(marker, 1)[1]
            elif path.startswith(f"{data_key}[]."):
                relative_path = path[len(f"{data_key}[]."):]
            else:
                continue
        else:
            if "[]" in path:
                continue
            if path.startswith("data."):
                relative_path = path[len("data."):]
            else:
                relative_path = path
        if not relative_path:
            continue
        selected.append({
            "path": relative_path,
            "title": (field.get("description") or field.get("name") or relative_path).strip(),
        })
    deduped = []
    seen = set()
    for item in selected:
        key = (item["path"], item["title"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def _make_unique_title(title, used_titles, raw_key):
    base_title = (title or "").strip() or raw_key
    if base_title not in used_titles:
        used_titles.add(base_title)
        return base_title
    alias = f"{base_title} ({raw_key})"
    if alias not in used_titles:
        used_titles.add(alias)
        return alias
    index = 2
    while True:
        candidate = f"{base_title} ({raw_key}-{index})"
        if candidate not in used_titles:
            used_titles.add(candidate)
            return candidate
        index += 1


def _pick_table_columns(func_name, rows, user_input="", data_key="", object_mode=False):
    if not rows:
        return []

    api_meta = _find_api_meta(func_name=func_name)
    doc_field_titles = _build_doc_field_title_map(api_meta)
    doc_output_fields = _select_doc_output_fields(api_meta, data_key=data_key, object_mode=object_mode)

    preferred = {
        "query_shops": [
            ("shop_id", "店铺编号"),
            ("shop_name", "店铺名称"),
            ("shop_site", "站点"),
            ("nick", "店铺别名"),
            ("enabled", "状态"),
        ],
        "query_company_users": [
            ("u_id", "用户编号"),
            ("name", "用户名称"),
            ("loginId", "登录账号"),
            ("enabled", "状态"),
            ("created", "创建时间"),
        ],
        "query_warehouses": [
            ("wms_co_id", "仓库编号"),
            ("name", "仓库名称"),
            ("is_main", "是否主仓"),
            ("status", "状态"),
        ],
        "query_logistics_companies": [
            ("lc_id", "快递编码"),
            ("lc_name", "快递公司"),
        ],
        "query_my_suppliers": [
            ("supplier_co_id", "供应商编号"),
            ("co_name", "供应商名称"),
        ],
        "query_my_channels": [
            ("channel_co_id", "渠道编号"),
            ("co_name", "渠道名称"),
        ],
    }

    row_keys = set()
    row_paths = set()
    for row in rows:
        if isinstance(row, dict):
            row_keys.update(row.keys())
            row_paths.update(_flatten_row_scalar_paths(row))

    doc_columns = []
    used_titles = set()
    for field in doc_output_fields:
        path = field["path"]
        title = _make_unique_title(field["title"], used_titles, path)
        if any(_get_nested_value(row, path) not in (None, "", [], {}) for row in rows if isinstance(row, dict)):
            doc_columns.append((path, title))
    if doc_columns:
        return doc_columns

    columns = []
    for key, title in preferred.get(func_name, []):
        if key in row_keys or key in row_paths:
            columns.append((key, _make_unique_title(title, used_titles, key)))
    if columns:
        return columns

    query_tokens = set(_tokenize(user_input))
    scored = []
    candidate_paths = row_paths or row_keys
    for key in candidate_paths:
        leaf_key = _leaf_field_name(key).lower()
        key_text = str(key or "").lower()
        score = 0
        if leaf_key in query_tokens or key_text in query_tokens:
            score += 10
        if any(token in leaf_key or token in key_text for token in query_tokens):
            score += 3
        if leaf_key.endswith("_id") or leaf_key == "id":
            score += 2
        scored.append((score, key))
    scored.sort(key=lambda item: (-item[0], item[1]))

    generic_titles = FIELD_LABELS
    chosen = [key for _, key in scored[: min(max(len(candidate_paths), 8), 20)]]
    if not chosen:
        first_row = next((row for row in rows if isinstance(row, dict) and row), {})
        chosen = _flatten_row_scalar_paths(first_row)[:20] or list(first_row.keys())[:20]
    for key in chosen:
        leaf_key = _leaf_field_name(key)
        title = doc_field_titles.get(key) or doc_field_titles.get(leaf_key) or generic_titles.get(leaf_key, leaf_key or key)
        columns.append((key, _make_unique_title(title, used_titles, key)))
    return columns


def build_table_payload(api_result, user_input="", func_name=None):
    api_meta = _find_api_meta(func_name=func_name) if func_name else None
    output_schema = _get_api_output_schema(api_meta) if api_meta else {}
    preferred_row_path = str(output_schema.get("row_path") or "").strip().replace("[]", "")
    rows, data_key = _extract_rows_from_result(api_result, preferred_row_path=preferred_row_path)
    object_mode = False
    if not rows:
        data = api_result.get("data", {}) if isinstance(api_result, dict) else {}
        if not isinstance(data, dict) or not data:
            return None
        rows = [data]
        data_key = ""
        object_mode = True
    columns = _pick_table_columns(func_name, rows, user_input=user_input, data_key=data_key or "", object_mode=object_mode)
    if not columns:
        return None
    headers = [title for _, title in columns]
    payload_rows = []
    for row in rows:
        payload_rows.append({title: _format_cell(_get_nested_value(row, key), key) for key, title in columns})
    return {
        "headers": headers,
        "rows": payload_rows,
    }


def build_table_payload_from_tool_calls(tool_calls, user_input=""):
    if not tool_calls:
        return None
    combined = build_combined_api_result(tool_calls)
    func_name = tool_calls[-1].get("name")
    return build_table_payload(combined, user_input=user_input, func_name=func_name)


def build_markdown_table(api_result, func_name=None, user_input=""):
    table_data = build_table_payload(api_result, user_input=user_input, func_name=func_name)
    if not table_data:
        return None
    headers = table_data["headers"]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for row in table_data["rows"]:
        lines.append("| " + " | ".join([row.get(header, "") for header in headers]) + " |")
    lines.append("")
    lines.append(f"共 {len(table_data['rows'])} 条")
    return "\n".join(lines)


def _build_recent_result_context(recent_result):
    if not isinstance(recent_result, dict):
        return ""
    blocks = []
    original_query = (recent_result.get("user_input") or "").strip()
    if original_query:
        blocks.append(f"最近一次用户原问题: {original_query}")
    api_url = (recent_result.get("api_url") or recent_result.get("tool_name") or "").strip()
    if api_url:
        blocks.append(f"最近一次接口: {api_url}")
    analysis = (recent_result.get("analysis") or "").strip()
    if analysis:
        blocks.append(f"最近一次结果摘要: {analysis}")
    result_reference = recent_result.get("result_reference") if isinstance(recent_result.get("result_reference"), dict) else {}
    if result_reference:
        ref_bits = []
        if result_reference.get("reference_mode"):
            ref_bits.append(f"引用方式={result_reference.get('reference_mode')}")
        if result_reference.get("active_result_id"):
            ref_bits.append(f"当前结果ID={result_reference.get('active_result_id')}")
        if result_reference.get("quoted_api_result_id"):
            ref_bits.append(f"被引用结果ID={result_reference.get('quoted_api_result_id')}")
        if result_reference.get("root_result_id"):
            ref_bits.append(f"结果链根ID={result_reference.get('root_result_id')}")
        if ref_bits:
            blocks.append("最近一次结果引用信息: " + "；".join(ref_bits))
    biz = recent_result.get("biz")
    if isinstance(biz, dict) and biz:
        blocks.append("最近一次请求参数:\n" + _safe_json_dumps(biz, indent=2))
    table_data = recent_result.get("table_data")
    if isinstance(table_data, dict):
        headers = table_data.get("headers") or []
        rows = table_data.get("rows") or []
        total_rows = recent_result.get("total_rows")
        if isinstance(total_rows, int) and total_rows > 0:
            blocks.append(f"最近一次结果条数: {total_rows}")
        if headers:
            blocks.append("最近一次结果表头: " + "、".join([str(item) for item in headers[:40]]))
        if rows and headers:
            sample_lines = []
            for i, row in enumerate(rows[:5], 1):
                preview = {h: str(row.get(h, ""))[:60] for h in headers[:10]}
                sample_lines.append(f"  [{i}] {_safe_json_dumps(preview)}")
            blocks.append("最近一次结果样本数据（前5行）:\n" + "\n".join(sample_lines))
        result_stats = recent_result.get("result_stats")
        if isinstance(result_stats, dict) and result_stats:
            stats_lines = []
            categorical = result_stats.get("categorical_summaries") or []
            numeric = result_stats.get("numeric_summaries") or []
            times = result_stats.get("time_summaries") or []
            empties = result_stats.get("empty_value_summaries") or []
            for item in categorical[:2]:
                top_values = item.get("top_values") or []
                formatted = "，".join([f"{entry.get('value')}×{entry.get('count')}" for entry in top_values[:4]])
                if item.get("field") and formatted:
                    stats_lines.append(f"{item['field']}分布: {formatted}")
            for item in numeric[:2]:
                if item.get("field"):
                    stats_lines.append(f"{item['field']}范围: {item.get('min')} ~ {item.get('max')}")
            for item in times[:2]:
                if item.get("field"):
                    stats_lines.append(f"{item['field']}范围: {item.get('min')} ~ {item.get('max')}")
            for item in empties[:2]:
                if item.get("field"):
                    stats_lines.append(f"{item['field']}空值数: {item.get('empty_count')}")
            if stats_lines:
                blocks.append("最近一次结果统计摘要:\n" + "\n".join(stats_lines))
        if rows:
            blocks.append(f"最近一次结果已保留 {len(rows)} 行快照，可优先据此回答继续追问。")
            preview_limit = RESULT_CONTEXT_PREVIEW_ROW_LIMIT
            preview_lines = []
            for idx, row in enumerate(rows[:preview_limit], 1):
                preview = _build_recent_result_row_preview(row, headers=headers, limit=6)
                if not preview:
                    preview = _safe_json_dumps(row)
                    if len(preview) > 240:
                        preview = preview[:237] + "..."
                preview_lines.append(f"{idx}. {preview}")
            if len(rows) > preview_limit:
                preview_lines.append(f"...（共 {len(rows)} 行快照，仅展示前 {preview_limit} 行索引预览）")
            blocks.append("最近一次结果索引预览:\n" + "\n".join(preview_lines))

            sample_rows = []
            if len(rows) <= 12:
                sample_indices = list(range(1, len(rows) + 1))
            elif len(rows) <= 30:
                sample_indices = list(range(1, min(9, len(rows) + 1))) + list(range(max(len(rows) - 1, 1), len(rows) + 1))
            else:
                sample_indices = list(range(1, min(6, len(rows) + 1))) + list(range(max(len(rows) - 1, 1), len(rows) + 1))
            seen = set()
            for i in sample_indices:
                if i in seen or i <= 0 or i > len(rows):
                    continue
                seen.add(i)
                row = rows[i - 1]
                if isinstance(row, dict):
                    sample_rows.append({"__row_index": i, **row})
            if sample_rows:
                blocks.append("最近一次结果样例行:\n" + _safe_json_dumps(sample_rows, indent=2))
    return "\n\n".join(blocks).strip()


def _build_recent_dialogue_context(conversation_context=None):
    items = []
    for item in (conversation_context or [])[-10:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role", "")
        content = (item.get("content", "") or "").strip()
        if not content:
            continue
        role_display = "用户" if role == "user" else "助手"
        items.append(f"{role_display}: {content}")
    return "\n".join(items).strip()


def _get_recent_messages(conversation_context=None, role=None, limit=20):
    items = []
    for item in conversation_context or []:
        if not isinstance(item, dict):
            continue
        current_role = (item.get("role") or "").strip()
        if role and current_role != role:
            continue
        content = (item.get("content", "") or "").strip()
        if not content:
            continue
        items.append({"role": current_role, "content": content})
    return items[-limit:]


def _looks_like_recent_messages_query(user_input):
    text = (user_input or "").strip()
    if not text:
        return False
    recall_terms = (
        "刚刚给你发的", "刚刚发的", "我刚刚发了什么", "我刚才发了什么", "我发了什么",
        "我刚刚问了什么", "我刚才问了什么", "我问了什么", "我上一个问题", "我上一条问题",
        "我上个问题", "上个问题是什么", "上一条我问的", "上次我问的", "我上一句说了什么",
        "我问了你什么", "我都问了什么", "我问你什么了", "全部告诉我", "都告诉我",
        "那几条消息", "前几条消息", "刚刚那几条", "最近几条消息", "最近几句",
        "我刚刚说了什么", "我刚才说了什么", "你刚刚说了什么", "你刚才说了什么",
        "我们刚才聊了什么", "刚才聊了什么", "消息是什么", "消息内容"
    )
    if any(term in text for term in recall_terms):
        return True
    normalized = re.sub(r"\s+", "", text)
    recall_patterns = (
        r"我(?:刚刚|刚才|之前|上次|上一次)?(?:都)?(?:问|说|发)(?:了)?你?什么",
        r"我(?:刚刚|刚才|之前|上次|上一条|上一个)?(?:提问|问过)了?什么",
        r"(?:把|将)?我(?:刚刚|刚才|之前|上次|上一次)?(?:问|说|发)的(?:内容|消息|问题)?(?:全部|都)?告诉我",
    )
    return any(re.search(pattern, normalized) for pattern in recall_patterns)


def _detect_recent_messages_role(text):
    text = (text or "").strip()
    if not text:
        return None
    user_terms = (
        "我刚刚发", "我刚才发", "我发了什么", "我刚刚说", "我刚才说", "我说了什么", "给你发的",
        "我刚刚问了什么", "我刚才问了什么", "我问了什么", "我上一个问题", "我上一条问题",
        "我上个问题", "上次我问的", "上一条我问的", "我问了你什么", "我都问了什么", "我问你什么了",
        "我刚刚问的", "我刚才问的", "我问的全部", "把我刚刚问的", "把我刚才问的"
    )
    assistant_terms = (
        "你刚刚说", "你刚才说", "你的回答", "你回复了什么", "你上一个回答", "你上一条回复"
    )
    if any(term in text for term in user_terms):
        return "user"
    if any(term in text for term in assistant_terms):
        return "assistant"
    normalized = re.sub(r"\s+", "", text)
    if re.search(r"我(?:刚刚|刚才|之前|上次|上一次)?(?:都)?(?:问|说|发)(?:了)?你?什么", normalized):
        return "user"
    if re.search(r"(?:把|将)?我(?:刚刚|刚才|之前|上次|上一次)?问的(?:内容|消息|问题)?(?:全部|都)?告诉我", normalized):
        return "user"
    if re.search(r"你(?:刚刚|刚才|之前|上次|上一次)?(?:都)?(?:说|回复|回答)(?:了)?什么", normalized):
        return "assistant"
    return None


def _build_recent_messages_answer(user_input, conversation_context=None):
    text = (user_input or "").strip()
    if not text:
        return ""
    if not _looks_like_recent_messages_query(text):
        return ""

    role = _detect_recent_messages_role(text)

    max_messages = 20 if role == "user" or ("全部" in text or "都" in text) else 8
    recent_messages = _get_recent_messages(conversation_context, role=role, limit=max_messages)
    if not recent_messages:
        return "这轮开始前的消息记录我这边没有拿到，所以现在没法准确复述。你可以再发一遍，我接下来会顺着记住。"

    if role == "user":
        header = "你刚刚发给我的几条消息是："
    elif role == "assistant":
        header = "我刚刚回复过你的几条内容是："
    else:
        header = "我们刚刚的几条消息是："

    lines = [header]
    for index, item in enumerate(recent_messages, 1):
        role_display = "你" if item["role"] == "user" else "我"
        lines.append(f"{index}. {role_display}说：{item['content']}")
    lines.append("如果你要，我也可以直接接着其中某一条继续处理。")
    return "\n".join(lines)


def _should_answer_from_conversation_context(user_input, conversation_context=None, recent_result=None):
    text = (user_input or "").strip()
    if not text:
        return False
    dialogue_context = _build_recent_dialogue_context(conversation_context)
    if not dialogue_context and not _build_recent_result_context(recent_result):
        return False
    if _looks_like_pagination_followup(text):
        return True

    api_action_terms = (
        "查询", "查一下", "查下", "调用", "接口", "API", "上传", "新增", "创建", "更新", "删除", "同步",
        "店铺", "商品", "用户信息", "仓库", "物流公司", "供应商", "分销商"
    )
    if any(term in text for term in api_action_terms):
        return False

    social_terms = (
        "你好", "您好", "hi", "hello", "哈喽", "在吗", "谢谢", "感谢", "辛苦了", "好的", "ok", "可以", "嗯"
    )
    meta_terms = (
        "我刚刚问了什么", "我上一个问题", "上一条消息", "上一句", "上个问题", "上次我问的",
        "你刚刚说了什么", "你上一个回答", "你还记得", "你记得吗", "我们刚才聊到哪", "继续刚才的话题",
        "总结一下刚才", "复述一下", "解释一下刚才", "什么意思", "你是谁", "你能做什么",
        "刚刚给你发的那几条消息", "刚刚那几条消息", "前几条消息", "最近几条消息", "消息是什么"
    )
    return len(text) <= 160 and (
        any(term in text.lower() for term in social_terms)
        or any(term in text for term in meta_terms)
        or _looks_like_recent_messages_query(text)
    )


def _should_answer_from_recent_context(user_input, recent_result=None):
    text = (user_input or "").strip()
    if not text or not isinstance(recent_result, dict):
        return False
    if not _build_recent_result_context(recent_result):
        return False
    if _looks_like_pagination_followup(text):
        return True
    api_action_terms = ("查询", "查一下", "查下", "调用", "接口", "API", "上传", "新增", "创建", "更新", "删除", "同步")
    if any(term in text for term in api_action_terms):
        return False
    table_data = recent_result.get("table_data") or {}
    rows = table_data.get("rows") or []
    result_reference = recent_result.get("result_reference") if isinstance(recent_result.get("result_reference"), dict) else {}
    if result_reference.get("quoted_api_result_id") or result_reference.get("active_result_id"):
        if len(text) <= 120 and any(term in text for term in ("引用", "追问", "继续", "接着", "这条", "这几条", "上一轮", "上轮")):
            return True
    if build_result_followup_hint(text, recent_result=recent_result):
        return True
    if _extract_recent_result_row_index(text, rows) is not None:
        return True
    follow_terms = (
        "上次", "刚才", "上一条", "上一个", "结果里", "结果中", "这个", "那个", "这些", "哪些",
        "第一个", "第二个", "最后一个", "第一条", "第二条", "最后一条", "最后那个", "最后那条",
        "最后一行", "最后呢", "那最后", "最后一个呢", "最后一条呢", "帮我总结", "总结一下", "解释一下",
        "分析一下", "分析下", "帮我分析", "规律", "特征", "异常", "分布", "占比",
        "什么意思", "为什么", "哪个", "哪家", "叫什么", "是什么", "有没有", "是否", "有哪些", "字段", "表头",
        "数据", "里面", "明细", "行", "那条", "这条", "刚查到", "刚刚查到", "上一轮", "上轮",
        "下一页", "上一页", "前一页", "后页", "翻页", "引用中", "已绑定"
    )
    return len(text) <= 120 and any(term in text for term in follow_terms)


def _normalize_match_text(text):
    return re.sub(r"[\s\-_:/：,.，。!?！？、()（）\[\]【】\"'`]", "", str(text or "")).lower()


def _extract_recent_result_row_index(text, rows):
    if any(term in text for term in ("第一个", "第一条")):
        return 0
    if any(term in text for term in ("第二个", "第二条")):
        return 1
    compact = re.sub(r"\s+", "", str(text or ""))
    if rows:
        if any(term in text for term in ("最后一个", "最后一条", "最后那个", "最后那条", "最后一行", "最后呢", "那最后")):
            return len(rows) - 1
        if re.search(r"最后(?:的)?(?:(?:一)?个|(?:一)?条|那(?:个|条)|一行)?(?:呢|吗|嘛|？|\?)?$", compact):
            return len(rows) - 1
    match = re.search(r"第\s*([0-9]+|[一二三四五六七八九十两零〇]+)\s*(?:条|个|行)", text)
    if match:
        value = _coerce_chinese_number(match.group(1))
        if isinstance(value, int) and value > 0:
            return value - 1
    return None


def _pick_recent_result_header(text, headers):
    normalized_text = _normalize_match_text(text)
    text_tokens = set(_tokenize(text))
    best_header = ""
    best_score = 0
    for header in headers or []:
        header_text = str(header or "").strip()
        if not header_text:
            continue
        normalized_header = _normalize_match_text(header_text)
        score = 0
        if normalized_header and normalized_header in normalized_text:
            score += 20 + len(normalized_header)
        if normalized_text and normalized_text in normalized_header:
            score += 12
        header_tokens = set(_tokenize(header_text))
        overlap = text_tokens & header_tokens
        if overlap:
            score += len(overlap) * 4
        if any(token and token in normalized_text for token in header_tokens if len(token) >= 2):
            score += 3
        if score > best_score:
            best_score = score
            best_header = header_text
    return best_header if best_score >= 6 else ""


def _format_recent_result_values(values, limit=12):
    items = [str(value).strip() for value in values if str(value).strip()]
    if not items:
        return ""
    unique_values = list(dict.fromkeys(items))
    shown = unique_values[:limit]
    suffix = " 等" if len(unique_values) > limit else ""
    return "、".join(shown) + suffix


def _select_recent_result_preview_headers(headers, rows, limit=5):
    normalized_headers = [str(header).strip() for header in (headers or []) if str(header).strip()]
    if not normalized_headers:
        return []

    preferred_keywords = (
        "名称", "名字", "编号", "编码", "id", "ID", "状态", "类型", "店铺", "商品", "供应商",
        "sku", "SKU", "时间", "日期",
    )
    preferred = []
    for header in normalized_headers:
        if any(keyword.lower() in header.lower() for keyword in preferred_keywords):
            preferred.append(header)
    ordered = list(dict.fromkeys(preferred + normalized_headers))
    if rows:
        ordered = [header for header in ordered if any(row.get(header) not in (None, "") for row in rows if isinstance(row, dict))]
    return ordered[:limit]


def _build_recent_result_row_preview(row, headers=None, limit=5):
    if not isinstance(row, dict):
        return ""
    show_headers = _select_recent_result_preview_headers(headers or list(row.keys()), [row], limit=limit)
    if not show_headers:
        show_headers = [key for key, value in row.items() if value not in (None, "")][:limit]
    parts = []
    for header in show_headers[:limit]:
        value = row.get(header, "")
        if value in (None, ""):
            continue
        parts.append(f"{header}={value}")
    return "，".join(parts)


def _build_recent_result_summary_answer(recent_result, headers, rows, total_rows):
    retained_rows = len(rows)
    lines = []
    if total_rows:
        if retained_rows and total_rows > retained_rows:
            lines.append(f"基于上一轮结果，我先做个简要总结：总共 {total_rows} 条，我当前保留了前 {retained_rows} 条结果快照。")
        else:
            lines.append(f"基于上一轮结果，我先做个简要总结：当前共 {total_rows} 条记录。")
    elif retained_rows:
        lines.append(f"基于上一轮结果，我先做个简要总结：当前保留了 {retained_rows} 条结果快照。")

    visible_headers = _select_recent_result_preview_headers(headers, rows, limit=8)
    if visible_headers:
        lines.append("主要可见字段有：" + "、".join(visible_headers) + "。")

    if rows:
        first_preview = _build_recent_result_row_preview(rows[0], headers=headers, limit=5)
        last_preview = _build_recent_result_row_preview(rows[-1], headers=headers, limit=5)
        if first_preview:
            lines.append("第一条样例：" + first_preview + "。")
        if len(rows) > 1 and last_preview:
            lines.append("最后一条样例：" + last_preview + "。")

        supplier_key = ""
        for header in headers or []:
            if "供应商名称" in str(header):
                supplier_key = str(header)
                break
        if supplier_key:
            counts = {}
            for row in rows:
                if not isinstance(row, dict):
                    continue
                value = row.get(supplier_key)
                value = str(value).strip() if value not in (None, "") else ""
                if not value:
                    continue
                counts[value] = counts.get(value, 0) + 1
            if counts:
                top_items = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:5]
                parts = [f"{name}×{count}" for name, count in top_items]
                lines.append(f"{supplier_key}分布（快照内）：{ '，'.join(parts) }。")

        time_key = ""
        for header in headers or []:
            header_text = str(header)
            if "创建时间" in header_text:
                time_key = header_text
                break
        if not time_key:
            for header in headers or []:
                header_text = str(header)
                if "时间" in header_text or "日期" in header_text:
                    time_key = header_text
                    break
        if time_key:
            time_values = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                value = row.get(time_key)
                value = str(value).strip() if value not in (None, "") else ""
                if not value:
                    continue
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?)?", value):
                    time_values.append(value)
            if time_values:
                time_values = sorted(time_values)
                lines.append(f"{time_key}范围（快照内）：{time_values[0]} ~ {time_values[-1]}。")

        empties = []
        normalized_headers = [str(header).strip() for header in (headers or []) if str(header).strip()]
        for header in normalized_headers:
            empty_count = 0
            for row in rows:
                if not isinstance(row, dict):
                    continue
                value = row.get(header)
                if value in (None, "", [], {}):
                    empty_count += 1
            if empty_count:
                empties.append((header, empty_count))
        if empties:
            empties = sorted(empties, key=lambda item: (-item[1], item[0]))[:5]
            parts = [f"{name}空{count}" for name, count in empties]
            lines.append("空值较多字段（快照内）： " + "，".join(parts) + "。")

    analysis = (recent_result.get("analysis") or "").strip()
    if analysis:
        lines.append("上一次结果说明：" + analysis)

    if not lines:
        return ""
    lines.append("如果你要，我可以继续按字段筛选、对比首尾、找异常值，或者继续做汇总分析。")
    return "\n".join(lines)


def _build_recent_result_direct_answer(user_input, recent_result=None):
    return answer_recent_result_query(user_input, recent_result=recent_result)


def _looks_like_result_analysis_request(user_input):
    text = (user_input or "").strip()
    if not text:
        return False
    analysis_terms = (
        "分析", "分析一下", "分析下", "帮我分析", "解释", "解释一下", "说明一下", "总结", "总结一下",
        "概括", "概括一下", "归纳", "归纳一下", "看规律", "规律", "特征", "异常", "异常值",
        "趋势", "原因", "为什么", "结论", "亮点", "风险", "分布", "占比", "结构", "洞察",
        "看一下这个结果", "基于结果", "基于这条结果", "基于上一轮", "沿用这条", "继续分析", "结果分析",
        "表里的数据", "表中数据", "表数据", "这表", "这张表", "这个表", "表里的内容", "表里的记录",
    )
    exact_lookup_terms = (
        "几条", "多少条", "多少行", "表头", "字段", "哪一列", "第几条", "第几个", "第一个", "最后一个",
        "有哪些", "都有哪些", "列出来", "下一页", "上一页", "筛选", "过滤", "按", "等于",
        "每个", "各个", "各自", "分别", "多少个", "多少件", "有多少", "名称", "名字", "编号",
    )
    if any(term in text for term in exact_lookup_terms):
        return False
    if any(term in text for term in analysis_terms):
        return True
    recent_followup_terms = (
        "继续", "接着", "再看", "再分析", "再总结", "继续分析", "继续追问", "基于这个结果", "基于上一条结果",
        "这条", "这几条", "上一轮", "上轮", "结果里", "结果中", "引用", "追问", "引用中", "已绑定",
        "哪个", "哪条", "哪个字段", "哪几个", "首条", "尾条", "最后一条", "根据这个结果", "按这个结果",
    )
    # Short follow-up questions containing causal/explanatory words or explicit result-followup signals
    # are better handled by the model analysis branch than by rule-based row lookup.
    return len(text) <= 80 and (
        any(term in text for term in ("为什么", "怎么看", "意味着什么", "说明什么"))
        or any(term in text for term in recent_followup_terms)
    )


def _build_recent_result_analysis_context(recent_result):
    if not isinstance(recent_result, dict):
        return ""
    lines = []
    original_query = (recent_result.get("user_input") or "").strip()
    if original_query:
        lines.append(f"上一轮原始问题: {original_query}")
    api_url = (recent_result.get("api_url") or recent_result.get("tool_name") or "").strip()
    if api_url:
        lines.append(f"结果来源接口: {api_url}")
    total_rows = recent_result.get("total_rows")
    if isinstance(total_rows, int):
        lines.append(f"结果总行数: {total_rows}")
    analysis = (recent_result.get("analysis") or "").strip()
    if analysis:
        lines.append(f"上一轮结果说明: {analysis}")

    table_data = recent_result.get("table_data") if isinstance(recent_result.get("table_data"), dict) else {}
    headers = [str(item).strip() for item in (table_data.get("headers") or []) if str(item).strip()]
    if headers:
        lines.append("结果字段: " + "、".join(headers[:20]))

    result_stats = recent_result.get("result_stats") if isinstance(recent_result.get("result_stats"), dict) else {}
    if result_stats:
        lines.append("结构化统计摘要:")
        categorical = result_stats.get("categorical_summaries") or []
        for item in categorical[:4]:
            field = item.get("field")
            top_values = item.get("top_values") or []
            parts = [f"{entry.get('value')}×{entry.get('count')}" for entry in top_values[:5] if entry.get("value") not in (None, "")]
            if field and parts:
                lines.append(f"- {field}分布: {'，'.join(parts)}")
        numeric = result_stats.get("numeric_summaries") or []
        for item in numeric[:4]:
            field = item.get("field")
            if field:
                lines.append(f"- {field}范围: {item.get('min')} ~ {item.get('max')}")
        times = result_stats.get("time_summaries") or []
        for item in times[:3]:
            field = item.get("field")
            if field:
                lines.append(f"- {field}时间范围: {item.get('min')} ~ {item.get('max')}")
        empties = result_stats.get("empty_value_summaries") or []
        for item in empties[:4]:
            field = item.get("field")
            if field:
                lines.append(f"- {field}空值数: {item.get('empty_count')}")

    compare_payload = recent_result.get("result_compare") if isinstance(recent_result.get("result_compare"), dict) else {}
    if compare_payload:
        summary = (compare_payload.get("summary") or "").strip()
        if summary:
            lines.append(f"与上一版本结果对比: {summary}")
        key_field = (compare_payload.get("key_field") or "").strip()
        if key_field:
            lines.append(f"对比主键: {key_field}")
        changed = compare_payload.get("changed") or []
        if changed:
            sample = changed[0]
            change_lines = []
            for item in (sample.get("changes") or [])[:5]:
                field = item.get("field")
                if field:
                    change_lines.append(f"{field}: {item.get('previous')} -> {item.get('current')}")
            if change_lines:
                lines.append(f"变更示例({key_field or '主键'}={sample.get('key')}): " + "；".join(change_lines))

    sample_rows = recent_result.get("sample_rows")
    if not isinstance(sample_rows, list) or not sample_rows:
        sample_rows = (table_data.get("rows") or [])[:8]
    sample_rows = [row for row in sample_rows if isinstance(row, dict)][:8]
    if sample_rows:
        lines.append("样例数据行:")
        lines.append(_safe_json_dumps(sample_rows, indent=2))

    biz = recent_result.get("biz")
    if isinstance(biz, dict) and biz:
        lines.append("请求入参:")
        lines.append(_safe_json_dumps(biz, indent=2))
    return "\n".join(lines).strip()


async def _answer_recent_result_analysis(user_input, conversation_context=None, memory_notes=None, recent_result=None):
    analysis_context = _build_recent_result_analysis_context(recent_result)
    if not analysis_context:
        return ""
    context_text = _build_context_text(conversation_context or [], memory_notes or [])
    prompt = (
        "你是聚水潭数据分析助手。\n"
        "当前任务不是调用新 API，而是基于上一轮查询结果、已有统计摘要和对话上下文，回答用户关于结果的分析型追问。\n"
        "要求：\n"
        "1. 只能依据提供的数据、统计摘要、对比信息和对话内容回答，不能编造未提供的事实。\n"
        "2. 用户问“分析/解释/总结/异常/规律/特征/趋势”时，优先给出结论，再列出 2-4 条证据。\n"
        "3. 如果用户问异常，先指出你能从数据里观察到的异常点或可疑点；不要臆造业务根因，只能说“从当前结果看可能是……”或“仅凭当前结果无法确认原因”。\n"
        "4. 如果结果里有对比摘要，可适当结合新增、减少、变化来解释。\n"
        "5. 回答要像聊天助手，简洁、自然、可读，不要输出 JSON，不要暴露系统流程。\n"
        "6. 如果信息不足，明确指出缺什么，并建议用户继续筛选、补字段或重新查询。\n"
    )
    user_message = (
        f"用户当前追问: {user_input}\n\n"
        f"可用结果分析材料:\n{analysis_context}\n\n"
        f"对话历史与记忆:\n{context_text if context_text else '无'}"
    )
    result = await _ollama_chat_text([
        {"role": "system", "content": prompt},
        {"role": "user", "content": user_message},
    ])
    return (result.get("content") or "").strip()


def _looks_like_assistant_capability_question(user_input):
    text = (user_input or "").strip()
    if not text:
        return False
    lowered = text.lower()
    assistant_terms = ("你", "助手", "系统", "大模型", "ollama", "模型")
    capability_terms = (
        "你能", "能不能", "会不会", "怎么回答", "怎么处理", "正常聊天", "直接调用大模型",
        "如果不是api调用", "如果不是 api 调用", "结合系统", "结合api文档", "结合 api 文档",
        "不要强行", "应该直接", "你应该", "实现",
    )
    return any(term in text for term in assistant_terms) and any(term in lowered for term in capability_terms)


def _should_answer_general_chat(user_input):
    text = (user_input or "").strip()
    if not text or len(text) > 120:
        return False
    if _looks_like_assistant_capability_question(text):
        return True

    # Anything that looks like a follow-up to a recent API result should not be
    # downgraded to generic chat even if it uses conversational wording.
    if _looks_like_pagination_followup(text):
        return False
    if _extract_filter_phrase(text) or _extract_result_summary_request(text) or _extract_result_field_request(text):
        return False

    if _contains_api_intent_terms(text):
        return False

    chat_terms = (
        "你好", "您好", "hi", "hello", "哈喽", "在吗", "谢谢", "感谢", "辛苦了", "好的", "ok", "可以", "嗯",
        "你是谁", "你能做什么", "怎么用", "怎么使用", "帮助", "帮我", "介绍一下"
    )
    lowered = text.lower()
    return any(term in lowered for term in chat_terms) or any(term in text for term in chat_terms)


_ROUTE_API_MODE_SUGGESTION = "api_mode_suggestion"
_ROUTE_API_SELECTION = "api_selection"
_ROUTE_NO_MATCH = "no_match"

_API_ACTION_TERMS = (
    "查询", "查一下", "查下", "调用", "接口", "API", "上传", "新增", "创建", "更新", "删除", "同步",
    "店铺", "商品", "用户", "仓库", "物流", "供应商", "分销商", "分页", "参数", "筛选", "翻页",
    "sku", "SKU", "类目", "分类", "库存", "资料", "列表", "编码", "编号",
)


def _contains_api_intent_terms(text):
    text = (text or "").strip()
    if not text:
        return False
    lowered = text.lower()
    return any(term.lower() in lowered for term in _API_ACTION_TERMS)


_WRITE_INTENT_TERMS = (
    "新增", "创建", "上传", "同步", "更新", "修改", "删除", "取消", "确认",
    "审核", "合并", "拆分", "导入", "导出", "推送", "注册", "变更",
    "添加", "增加", "移除", "移除", "设为", "标记",
)


def _is_write_intent(text):
    """检测用户意图是否为写操作（新增/修改/删除/同步等）"""
    text = (text or "").strip()
    if not text:
        return False
    return any(term in text for term in _WRITE_INTENT_TERMS)


def _looks_like_api_doc_question(user_input):
    text = (user_input or "").strip()
    if not text:
        return False
    doc_terms = (
        "api是什么", "API是什么", "什么api", "什么API", "什么接口", "接口是什么", "有哪些接口",
        "接口有哪些", "api有哪些", "API有哪些", "api 路径", "API 路径", "接口路径", "文档里", "入参", "出参",
        "参数有哪些", "怎么调用", "调用方式", "对应接口", "对应的api", "对应的API"
    )
    return any(term in text for term in doc_terms)


def _looks_like_param_fill(user_input, missing_required_params=None):
    text = (user_input or "").strip()
    if not text or len(text) > 120:
        return False
    if _contains_api_intent_terms(text) and not re.search(r"[:：=]", text):
        return False

    missing_required_params = missing_required_params or []
    missing_names = [
        (item.get("name") or "").strip()
        for item in missing_required_params
        if isinstance(item, dict) and item.get("name")
    ]
    lowered = text.lower()
    if any(name.lower() in lowered for name in missing_names):
        return True

    if re.fullmatch(r"[\d,\s，、:：=\-_/A-Za-z\u4e00-\u9fff.]+", text):
        if re.search(r"[:：=]", text):
            return True
        if re.fullmatch(r"[\d,\s，、\-_/A-Za-z.]+", text):
            return True
    if _has_pagination_text_pattern(text):
        return True
    return False


def should_resume_pending_param_fill(user_input, missing_required_params=None):
    return _looks_like_param_fill(user_input, missing_required_params=missing_required_params)


def _looks_like_api_query(user_input):
    text = (user_input or "").strip()
    if not text:
        return False
    if re.search(r"/open/[A-Za-z0-9_./-]+", text):
        return True
    if _contains_api_intent_terms(text):
        return True
    if _has_pagination_text_pattern(text):
        return True
    if re.search(r"\b(page_index|page_size|current_page|page_num|limit)\b", text, re.I):
        return True
    return False


def _looks_like_identifier_query(user_input):
    text = (user_input or "").strip()
    if not text:
        return False
    if re.search(r"[\u4e00-\u9fff]", text):
        return False
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,32}", text):
        return False
    if _contains_api_intent_terms(text):
        return False
    return True


def _looks_like_broad_api_query(user_input, api_candidates=None):
    text = (user_input or "").strip()
    if not text or len(text) > 16:
        return False
    if re.search(r"/open/[A-Za-z0-9_./-]+", text):
        return False
    if re.search(r"[:：=]|\d", text):
        return False
    if _looks_like_api_doc_question(text) or _is_followup_query(text):
        return False

    action_family = _infer_query_action_family(text)
    if action_family not in {"query", "unknown"}:
        return False

    object_terms = (
        "店铺", "商品", "订单", "仓库", "物流", "供应商", "分销商", "用户", "库存", "资料", "列表", "信息",
    )
    if not any(term in text for term in object_terms):
        return False

    candidates = [item for item in (api_candidates or []) if isinstance(item, dict)]
    if len(candidates) < 2:
        return False
    return True


def _contains_high_risk_confirmation(user_input, required_phrase=""):
    text = (user_input or "").strip()
    if not text:
        return False
    compact = re.sub(r"\s+", "", text)
    if required_phrase:
        required = re.sub(r"\s+", "", required_phrase)
        if required and required in compact:
            return True
    return any(token in compact for token in ("确认", "确定", "执行", "继续执行", "直接删除", "就删", "就是要删"))


def _is_waiting_high_risk_confirmation(selected_api):
    return bool(isinstance(selected_api, dict) and selected_api.get("confirmation_required"))


def _build_high_risk_confirmation_message(selected_api):
    api_path = (selected_api or {}).get("api_path") or ""
    description = (selected_api or {}).get("description") or ""
    phrase = (selected_api or {}).get("confirmation_phrase") or "确认"
    label = f"{api_path}（{description}）" if api_path and description else api_path or "该接口"
    return (
        f"{label} 属于高风险操作。为避免误操作，我这边先不直接执行。\n"
        f"如果你确认要继续，请回复“{phrase}”。"
    )


async def _route_user_intent_with_llm(user_input, conversation_context=None, recent_result=None, selected_api=None):
    context_text = _build_recent_dialogue_context(conversation_context)
    recent_result_text = _build_recent_result_context(recent_result)
    pending_missing = []
    if isinstance(selected_api, dict):
        pending_missing = selected_api.get("missing_required_params") or []
    prompt = (
        "你是一个意图路由器。请判断用户这一轮输入应走哪条处理路径。\n"
        "只输出 JSON，不要输出其他文字。\n\n"
        "示例：\n"
        "用户输入: 这个怎么样\n"
        "最近查询结果: 有最近查询结果\n"
        "Assistant: {\"route_type\":\"recent_result_followup\",\"reason\":\"用户用代词'这个'引用上一轮结果，询问评价/分析，无明确新API意图\"}\n\n"
        "用户输入: 帮我查一下所有店铺\n"
        "最近查询结果: 无\n"
        "Assistant: {\"route_type\":\"api_query\",\"reason\":\"用户明确要求查询店铺列表，'查一下'是查询动作，'所有店铺'是明确业务对象\"}\n\n"
        "用户输入: 库存查询接口需要什么参数\n"
        "最近查询结果: 无\n"
        "Assistant: {\"route_type\":\"api_doc_lookup\",\"reason\":\"用户在询问接口的入参信息，属于API文档查询，不是要实际调用接口查数据\"}\n\n"
        "用户输入: 帮我看看这个结果\n"
        "最近查询结果: 有最近查询结果\n"
        "Assistant: {\"route_type\":\"recent_result_followup\",\"reason\":\"用户请求查看/分析已有查询结果，'这个结果'指向近期产物\"}\n\n"
        "用户输入: 那个呢\n"
        "最近查询结果: 无\n"
        "Assistant: {\"route_type\":\"context_chat\",\"reason\":\"用户使用代词'那个'，无明确新API意图和结果上下文，更像延续对话\"}\n\n"
        "可选 route_type 只有以下几种：\n"
        "- general_chat: 普通聊天/打招呼/介绍能力/感谢\n"
        "- context_chat: 基于最近对话继续聊天、回顾、解释\n"
        "- recent_result_followup: 基于上一轮查询结果继续追问\n"
        "- api_doc_lookup: 用户在问某个业务对应什么接口、接口路径、入参出参、怎么调用\n"
        "- param_fill: 针对上一轮缺失参数进行补充\n"
        "- api_query: 需要匹配并调用 API\n"
        "输出格式：{\"route_type\":\"...\",\"reason\":\"...\"}"
    )
    user_message = (
        f"用户输入:\n{user_input}\n\n"
        f"最近对话:\n{context_text if context_text else '无'}\n\n"
        f"最近查询结果:\n{recent_result_text if recent_result_text else '无'}\n\n"
        f"待补全参数:\n{_safe_json_dumps(pending_missing, indent=2) if pending_missing else '[]'}"
    )
    result = await _ollama_chat_text([
        {"role": "system", "content": prompt},
        {"role": "user", "content": user_message},
    ], retry_hint="请只输出一个 JSON 对象，格式如 {\"route_type\":\"general_chat\",\"reason\":\"...\"}，不要输出多余文字。")
    parsed = _extract_first_json_object(result.get("content", ""))
    if not isinstance(parsed, dict):
        return {}
    route_type = (parsed.get("route_type") or "").strip()
    if route_type not in {
        ROUTE_GENERAL_CHAT,
        ROUTE_CONTEXT_CHAT,
        ROUTE_RESULT_FOLLOWUP,
        ROUTE_API_DOC,
        ROUTE_PARAM_FILL,
        ROUTE_API_QUERY,
    }:
        return {}
    return {
        "route_type": route_type,
        "reason": (parsed.get("reason") or "").strip(),
    }


async def _try_aggregate_fallback(user_input: str) -> dict | None:
    """
    当 Text-to-SQL 在本地镜像查不到数据时，尝试从聚合表回答。

    适用于跨年度对比、历史趋势、汇总统计等不需要逐行明细的查询。
    返回 None 表示聚合表也无法回答，需要走 API 路径。
    """
    from config import SYNC_HOT_WINDOW_DAYS
    from aggregate_query_service import (
        can_answer_from_aggregates,
        has_aggregate_data,
        query_order_daily_trend,
        query_aftersale_daily_trend,
        query_outbound_daily_trend,
    )
    from datetime import datetime, timedelta as td

    # 1. 从用户输入提取时间范围
    time_range = _extract_time_range_args_from_text(user_input, {})
    if not time_range:
        # 尝试检测跨年对比意图
        if not any(kw in (user_input or "") for kw in ("对比", "去年", "前年", "同期", "同比", "往年", "以前", "历史")):
            return None

    # 2. 构建日期范围
    begin = time_range.get("begin") or time_range.get("modified_begin")
    end = time_range.get("end") or time_range.get("modified_end")
    now = datetime.now()
    if not begin:
        # 对于"去年""前年"等关键词，估算一个范围
        if "去年" in (user_input or ""):
            begin = (now - td(days=365 * 2)).strftime("%Y-%m-%d")
            end = (now - td(days=365)).strftime("%Y-%m-%d")
        elif "前年" in (user_input or ""):
            begin = (now - td(days=365 * 3)).strftime("%Y-%m-%d")
            end = (now - td(days=365 * 2)).strftime("%Y-%m-%d")
    if not end:
        end = now.strftime("%Y-%m-%d")
    if not begin:
        return None

    # 3. 检查是否需要聚合表
    if not can_answer_from_aggregates((begin, end), SYNC_HOT_WINDOW_DAYS):
        return None  # 完全在热窗口内，Text-to-SQL 失败是其他原因

    # 4. 确定资源类型
    resource = "order"
    if any(kw in (user_input or "") for kw in ("售后", "退款", "退货")):
        resource = "aftersale"
    elif any(kw in (user_input or "") for kw in ("出库", "发货", "物流")):
        resource = "outbound"

    if not has_aggregate_data(resource):
        return None

    # 5. 查询聚合表
    try:
        if resource == "order":
            data = query_order_daily_trend(begin, end)
        elif resource == "aftersale":
            data = query_aftersale_daily_trend(begin, end)
        elif resource == "outbound":
            data = query_outbound_daily_trend(begin, end)
        else:
            return None

        if not data:
            return None

        # 6. 构造回答
        total = sum(row.get("order_count", row.get("as_count", row.get("outbound_count", 0))) for row in data)
        amount = sum(row.get("total_amount", row.get("refund_amount", 0)) for row in data)
        period_label = f"{begin} ~ {end}"
        summary = f"根据历史统计数据（{period_label}）：共 {total} 条记录"
        if amount:
            summary += f"，合计金额 {amount:,.2f} 元"

        return {
            "ok": True,
            "content": summary + f"\n\n（数据来源：历史聚合统计表，共 {len(data)} 天数据。如需逐条明细可进一步追问。）",
            "route_type": "aggregate_fallback",
            "route_reason": f"历史数据查询（{period_label}），从聚合表返回",
            "table_data": {
                "headers": list(data[0].keys()) if data else [],
                "rows": [list(row.values()) for row in data[:60]],
            },
            "data": data,
        }
    except Exception:
        return None


async def _route_user_intent(user_input, conversation_context=None, memory_notes=None, recent_result=None, selected_api=None, force_mode="auto"):
    force_mode = (force_mode or "auto").strip().lower()
    pending_missing = []
    if isinstance(selected_api, dict):
        pending_missing = selected_api.get("missing_required_params") or []

    # 高风险操作确认
    if _is_waiting_high_risk_confirmation(selected_api):
        phrase = (selected_api or {}).get("confirmation_phrase") or ""
        if _contains_high_risk_confirmation(user_input, required_phrase=phrase):
            selected_api = dict(selected_api or {})
            selected_api["confirmation_required"] = False
            return {"route_type": ROUTE_API_QUERY, "reason": "用户已确认高风险操作"}
        return {"route_type": ROUTE_CONTEXT_CHAT, "reason": "高风险操作待确认"}

    # ===== 第一阶段：上下文驱动的语义路由（新方案） =====
    # 使用新的结果追问路由器进行初步路由判断
    # 它遵循"先看上下文，再看意图"的设计原则
    new_route = route_result(
        user_input,
        recent_result=recent_result,
        session_state=None,
        conversation_context=conversation_context,
        selected_api=selected_api,
        pending_missing_params=pending_missing,
        force_mode=force_mode,
    )
    new_route_type = new_route.get("route_type", "")
    has_result_context = new_route.get("has_result_context", False)

    # 如果新路由器给出了确定性判断，优先采用
    if new_route_type and new_route_type != ROUTE_CONTEXT_CHAT:
        return {
            "route_type": new_route_type,
            "reason": new_route.get("reason", ""),
            "has_result_context": has_result_context,
        }

    # ===== 第二阶段：原有规则作为补充 =====
    # 强制模式处理
    if force_mode == "api":
        if isinstance(selected_api, dict) and selected_api:
            if _is_waiting_high_risk_confirmation(selected_api):
                return {"route_type": ROUTE_CONTEXT_CHAT, "reason": "用户手动切换到 API调用 模式，但当前高风险操作仍未确认"}
            pending_missing = selected_api.get("missing_required_params") or []
            if pending_missing:
                return {"route_type": ROUTE_PARAM_FILL, "reason": "用户手动切换到 API调用 模式，但当前仍缺少参数"}
            return {"route_type": ROUTE_API_QUERY, "reason": "用户手动切换到 API调用 模式，直接执行已选接口"}
        return {"route_type": ROUTE_API_QUERY, "reason": "用户手动切换到 API调用 模式"}
    if force_mode == "chat":
        if _should_answer_from_recent_context(user_input, recent_result=recent_result):
            return {"route_type": ROUTE_RESULT_FOLLOWUP, "reason": "用户手动切换到 正常聊天 模式，优先基于最近结果继续回复"}
        if _should_answer_from_conversation_context(
            user_input,
            conversation_context=conversation_context,
            recent_result=recent_result,
        ):
            return {"route_type": ROUTE_CONTEXT_CHAT, "reason": "用户手动切换到 正常聊天 模式，优先顺着上下文继续回复"}
        if _looks_like_api_query(user_input):
            return {"route_type": _ROUTE_API_MODE_SUGGESTION, "reason": "用户锁定在正常聊天模式，但输入更像 API 查询需求"}
        return {"route_type": ROUTE_GENERAL_CHAT, "reason": "用户手动切换到 正常聊天 模式"}

    # 补充规则检查（处理新路由器可能漏掉的边界情况）
    if pending_missing and _looks_like_param_fill(user_input, missing_required_params=pending_missing):
        return {"route_type": ROUTE_PARAM_FILL, "reason": "看起来像在补充上一轮缺失参数"}
    if _looks_like_assistant_capability_question(user_input):
        return {"route_type": ROUTE_GENERAL_CHAT, "reason": "用户在询问助手能力或回答方式"}
    if _looks_like_api_doc_question(user_input):
        return {"route_type": ROUTE_API_DOC, "reason": "用户在询问接口信息或文档内容"}
    if _looks_like_api_query(user_input):
        return {"route_type": ROUTE_API_QUERY, "reason": "用户表达了明确的 API 查询意图"}

    # 有结果上下文的情况
    if has_result_context:
        if _should_answer_from_recent_context(user_input, recent_result=recent_result):
            return {"route_type": ROUTE_RESULT_FOLLOWUP, "reason": "用户在追问上一轮结果", "has_result_context": True}
        if _should_answer_from_conversation_context(
            user_input,
            conversation_context=conversation_context,
            recent_result=recent_result,
        ):
            return {"route_type": ROUTE_CONTEXT_CHAT, "reason": "用户在延续最近对话", "has_result_context": True}
        return {"route_type": ROUTE_CONTEXT_CHAT, "reason": "有上下文但意图不明确", "has_result_context": True}

    # ===== 第三阶段：LLM 兜底 =====
    if _should_answer_general_chat(user_input):
        return {"route_type": ROUTE_GENERAL_CHAT, "reason": "用户在进行普通聊天"}
    if _looks_like_identifier_query(user_input):
        return {"route_type": ROUTE_GENERAL_CHAT, "reason": "用户输入看起来像代码/编号，需要先确认含义"}

    llm_route = await _route_user_intent_with_llm(
        user_input,
        conversation_context=conversation_context,
        recent_result=recent_result,
        selected_api=selected_api,
    )
    if llm_route:
        return llm_route
    if _contains_api_intent_terms(user_input):
        return {"route_type": ROUTE_API_QUERY, "reason": "默认按 API 查询意图处理"}
    return {"route_type": ROUTE_GENERAL_CHAT, "reason": "未识别到明确 API 意图，默认按正常聊天处理"}


def _build_agent_response(content="", route_type=ROUTE_API_QUERY, route_reason="", tracer=None, **kwargs):
    if tracer:
        tracer.log_end(final_route_type=route_type)
        tracer.flush()
    payload = {
        "content": content,
        "route_type": route_type,
        "route_reason": route_reason,
        "tool_calls_made": [],
        "no_match_found": False,
        "requires_api_selection": False,
        "api_candidates": [],
        "selected_api": {},
        "requires_user_input": False,
        "missing_required_params": [],
        "pending_tool_name": "",
        "pending_api_url": "",
        "semantic": {},
    }
    payload.update(kwargs)
    return payload


async def _answer_from_conversation_context(user_input, conversation_context=None, memory_notes=None, recent_result=None):
    direct_answer = _build_recent_messages_answer(user_input, conversation_context=conversation_context)
    if direct_answer:
        return direct_answer
    dialogue_context = _build_recent_dialogue_context(conversation_context)
    recent_result_context = _build_recent_result_context(recent_result)
    if not dialogue_context and not recent_result_context:
        return ""
    notes = [f"- {note}" for note in (memory_notes or [])[-12:] if note]
    chat_background = _build_chat_background(
        user_input,
        conversation_context=conversation_context,
        memory_notes=memory_notes,
        recent_result=recent_result,
    )
    prompt = (
        "你是聚水潭智能助手。\n"
        "当前任务是正常聊天、承接上下文或回答关于上一轮对话的提问，不要强行匹配 API。\n"
        "要求：\n"
        "1. 优先根据最近对话和最近结果回答。\n"
        "2. 如果用户在问“我刚刚问了什么/你刚刚说了什么/我们刚才聊到哪”，请直接基于对话历史回答。\n"
        "3. 只有在上下文完全不足时，才说当前无法判断。\n"
        "4. 必要时可以结合系统能力说明和已加载 API 文档背景回答，但不要把普通聊天强行变成接口调用。\n"
        "5. 直接回答用户问题，不要解释自己正在怎么回答，也不要提接口、模式、流程、路由或系统判断。\n"
        "6. 不要出现“接口调用”“这轮对话”“我已直接回应”“不走接口调用”等内部话术。\n"
        "7. 回答自然、简洁、像聊天助手，不要输出 JSON。\n"
        "8. 尽量先正面回答，再补一句简短引导，不要上来就说教。\n"
    )
    user_message = (
        f"用户当前输入: {user_input}\n\n"
        f"最近对话:\n{dialogue_context if dialogue_context else '无'}\n\n"
        f"最近查询结果:\n{recent_result_context if recent_result_context else '无'}\n\n"
        f"关键记忆:\n{chr(10).join(notes) if notes else '无'}\n\n"
        f"系统与文档背景:\n{chat_background if chat_background else '无'}"
    )
    result = await _ollama_chat_text([
        {"role": "system", "content": prompt},
        {"role": "user", "content": user_message},
    ])
    return (result.get("content") or "").strip()


async def _answer_general_chat(user_input, conversation_context=None, memory_notes=None):
    dialogue_context = _build_recent_dialogue_context(conversation_context)
    notes = [f"- {note}" for note in (memory_notes or [])[-8:] if note]
    chat_background = _build_chat_background(
        user_input,
        conversation_context=conversation_context,
        memory_notes=memory_notes,
        recent_result=None,
    )
    prompt = (
        "你是聚水潭智能助手。\n"
        "当前任务是正常聊天或回答非 API 执行类问题，不要强行匹配 API，也不要编造查询结果。\n"
        "要求：\n"
        "1. 直接回答用户问题，不解释系统流程，不自述自己正在怎么处理。\n"
        "2. 不要出现“接口调用”“这轮对话”“我已直接回应”“不走接口调用”等内部话术。\n"
        "3. 回答自然、简洁、友好，像真实客服或聊天助手。\n"
        "4. 如果用户的问题不是 API 调用请求，就直接正常回答。\n"
        "5. 如果用户问你能做什么，重点说明你可以理解自然语言、识别意图、结合 API 文档解释接口，并在需要时调用聚水潭 API 查询数据。\n"
        "6. 如果问题和聚水潭接口/能力有关，可以结合已加载 API 文档背景回答，但要说明是基于文档，不是实际查询结果。\n"
        "7. 如果用户只是打招呼、感谢、确认、闲聊，就直接自然回应。\n"
        "8. 回答聚焦用户当前问题，避免空话、套话和机械模板。\n"
        "9. 回答里尽量带一点服务感，可以在结尾补 1 句自然引导。\n"
        "10. 不要输出 JSON。\n"
    )
    user_message = (
        f"用户当前输入: {user_input}\n\n"
        f"最近对话:\n{dialogue_context if dialogue_context else '无'}\n\n"
        f"关键记忆:\n{chr(10).join(notes) if notes else '无'}\n\n"
        f"系统与文档背景:\n{chat_background if chat_background else '无'}"
    )
    result = await _ollama_chat_text([
        {"role": "system", "content": prompt},
        {"role": "user", "content": user_message},
    ])
    return (result.get("content") or "").strip()


async def _answer_from_recent_context(user_input, conversation_context=None, memory_notes=None, recent_result=None):
    if _looks_like_result_analysis_request(user_input):
        analysis_answer = await _answer_recent_result_analysis(
            user_input,
            conversation_context=conversation_context,
            memory_notes=memory_notes,
            recent_result=recent_result,
        )
        if analysis_answer:
            return analysis_answer
    direct_answer = _build_recent_result_direct_answer(user_input, recent_result=recent_result)
    if direct_answer:
        return direct_answer
    recent_context = _build_recent_result_context(recent_result)
    dialogue_context = _build_recent_dialogue_context(conversation_context)
    # 没有结果上下文也没有对话上下文 → 无法回答
    if not recent_context and not dialogue_context:
        return ""
    context_text = _build_context_text(conversation_context or [], memory_notes or [])
    # 根据有无结果上下文调整 prompt
    if recent_context:
        prompt = (
            "你是聚水潭助手，当前任务不是调用新 API，而是基于最近一次查询结果和已有对话来回答用户追问。\n"
            "要求：\n"
            "1. 只能依据提供的最近结果和对话内容回答，不能编造。\n"
            "2. 如果上下文里没有足够信息，明确说无法从上一轮结果判断，并建议用户补充或重新查询。\n"
            "3. 回答自然、简洁、口语化，适合继续对话。\n"
            "4. 如果能回答，优先直接给结论，再补一句说明。\n"
            "5. 不要输出 JSON。\n"
        )
        user_message = (
            f"用户追问: {user_input}\n\n"
            f"最近结果上下文:\n{recent_context}\n\n"
            f"对话历史与记忆:\n{context_text if context_text else '无'}"
        )
    else:
        prompt = (
            "你是聚水潭助手，请基于最近的对话上下文回答用户追问。\n"
            "要求：\n"
            "1. 只能依据提供的对话内容回答，不能编造查询结果。\n"
            "2. 如果上下文里没有足够信息，明确说当前对话中没有相关信息。\n"
            "3. 回答自然、简洁、口语化。\n"
            "4. 不要输出 JSON。\n"
        )
        user_message = (
            f"用户追问: {user_input}\n\n"
            f"最近对话:\n{dialogue_context}\n\n"
            f"关键记忆:\n{context_text if context_text else '无'}"
        )
    result = await _ollama_chat_text([
        {"role": "system", "content": prompt},
        {"role": "user", "content": user_message},
    ])
    return (result.get("content") or "").strip()


def _build_result_summary(api_meta, tool_calls, combined_result, user_input=""):
    rows, _ = _extract_rows_from_result(combined_result)
    pagination_hint = "已按默认最大页量自动翻页，直到没有更多数据。"
    api_path = api_meta.get("api_path") or api_meta.get("name") or "当前接口"
    call_count = len(tool_calls)

    if rows:
        count_text = f"共拿到 {len(rows)} 条数据。"
        followup = _build_followup_suggestion(api_meta, combined_result)
        if call_count > 1:
            base = f"我已经锁定到 `{api_path}`，并完成了 {call_count} 次接口调用，{count_text}{pagination_hint}"
        else:
            base = f"我已经锁定到 `{api_path}`，并完成了本次查询，{count_text}{pagination_hint}"
        return f"{base}\n\n{followup}" if followup else base

    if isinstance(combined_result, dict) and combined_result.get("code") in (0, 200):
        msg = (combined_result.get("msg") or "").strip()
        if msg:
            return f"我已经锁定到 `{api_path}` 并完成调用，当前返回：{msg}。{pagination_hint}如果您愿意，我也可以继续按店铺名、店铺ID、状态等条件细查。"
        return f"我已经锁定到 `{api_path}` 并完成调用。{pagination_hint}如果需要，我可以继续按条件筛选或重新查询。"

    msg = (combined_result.get("msg") or "").strip()
    code = combined_result.get("code")
    if msg:
        return f"我已经锁定到 `{api_path}` 并完成调用，当前返回：{msg}（code={code}）。{pagination_hint}如果您愿意，我也可以继续帮您换条件再查一次。"
    return f"我已经锁定到 `{api_path}` 并完成调用，不过这次没有拿到可直接展示的列表数据。{pagination_hint}您可以换个筛选条件，或者告诉我想查哪个字段，我继续帮您调整。"


async def _smart_result_lookup(user_input, headers, rows, recent_result=None):
    """
    LLM 驱动的结果语义查询。
    当规则匹配失败时，让 LLM 看到实际列名和样本数据，做语义映射和操作规划。

    返回 dict: {answer, ...} 或 {"answer": ""} 表示 LLM 也无法处理。
    """
    if not headers or not rows:
        return {"answer": ""}

    def _coerce_float(value):
        if value in (None, ""):
            return None
        import re as _re
        try:
            if isinstance(value, bool):
                return None
            if isinstance(value, (int, float)):
                return float(value)
            text = str(value).replace(",", "").strip()
            m = _re.search(r"-?\d+(?:\.\d+)?", text)
            return float(m.group(0)) if m else None
        except Exception:
            return None

    sample_rows = rows[:10]
    context_lines = [f"列名: {', '.join(headers)}"]
    context_lines.append(f"\n前{len(sample_rows)}行样本数据:")
    for i, row in enumerate(sample_rows, 1):
        preview = {h: str(row.get(h, ""))[:80] for h in headers[:15]}
        context_lines.append(f"  [{i}] {_safe_json_dumps(preview)}")

    prompt = (
        "你是数据分析助手。用户在对已有查询结果进行追问。\n"
        "你需要：\n"
        "1. 理解用户的自然语言，将其映射到实际列名（注意：用户可能用同义词，如'站点'可能对应'platform'/'site'列）\n"
        "2. 理解用户想要什么操作：分组统计(group_count)、筛选(filter)、排序(sort)、最值(extreme)、查看某行(row)、还是需要直接回答(direct_answer)\n"
        "3. 只输出一个 JSON 对象，不要输出其他文字。\n\n"
        "可用操作类型:\n"
        "- group_count: 按某字段分组统计计数，如'哪个站点的店铺最多'\n"
        "- filter: 按条件筛选，如'包含旗舰的'\n"
        "- sort: 按字段排序，如'按金额从大到小'\n"
        "- extreme: 找最大/最小值，如'金额最高的'\n"
        "- row: 查看第N条记录\n"
        "- direct_answer: 无法映射到上述操作时，直接根据样本数据回答\n\n"
        "输出格式:\n"
        '{"operation":"group_count","group_field":"实际列名","top_n":5,"ascending":false,"reason":"按站点分组统计店铺数，从多到少"}\n'
        '{"operation":"filter","field":"实际列名","value":"筛选值","operator":"contains","reason":"筛选包含旗舰的店铺"}\n'
        '{"operation":"sort","field":"实际列名","ascending":false,"reason":"按金额降序"}\n'
        '{"operation":"extreme","field":"实际列名","mode":"max","reason":"找金额最高的记录"}\n'
        '{"operation":"row","index":3,"reason":"查看第3条"}\n'
        '{"operation":"direct_answer","answer":"直接回答的文本","reason":"..."}\n'
    )
    user_message = (
        f"用户追问: {user_input}\n\n"
        f"数据上下文:\n" + "\n".join(context_lines)
    )
    result = await _ollama_chat_text([
        {"role": "system", "content": prompt},
        {"role": "user", "content": user_message},
    ], retry_hint="请只输出一个 JSON 对象，不要输出多余文字。")
    content = (result.get("content") or "").strip()
    parsed = _extract_first_json_object(content)
    if not isinstance(parsed, dict):
        return {"answer": ""}

    operation = (parsed.get("operation") or "").strip()
    reason = (parsed.get("reason") or "").strip()

    if operation == "direct_answer":
        return {"answer": parsed.get("answer", ""), "lookup_type": "llm_direct", "matched_field": ""}

    if operation == "group_count":
        group_field = (parsed.get("group_field") or "").strip()
        if not group_field or group_field not in headers:
            return {"answer": ""}
        top_n = int(parsed.get("top_n", 5))
        ascending = bool(parsed.get("ascending"))
        counter = Counter()
        for r in rows:
            v = str(r.get(group_field, "") or "").strip()
            if v:
                counter[v] += 1
        if not counter:
            return {"answer": f"「{group_field}」列没有可统计的值。"}
        most_common = counter.most_common(top_n)
        if ascending:
            most_common = list(reversed(most_common))
        total_count = sum(counter.values())
        lines = [f"按「{group_field}」分组统计（共 {len(counter)} 个不同值，{total_count} 条记录）："]
        for i, (v, c) in enumerate(most_common, 1):
            pct = c / total_count * 100 if total_count else 0
            lines.append(f"{i}. {v}：{c} 条（{pct:.1f}%）")
        if len(counter) > top_n:
            lines.append(f"...还有 {len(counter) - top_n} 个值未展示。")
        return {"answer": "\n".join(lines), "lookup_type": "llm_group_count", "matched_field": group_field}

    if operation == "filter":
        field = (parsed.get("field") or "").strip()
        value = (parsed.get("value") or "").strip()
        op = (parsed.get("operator") or "contains").strip()
        if not field or field not in headers:
            return {"answer": ""}
        filtered = []
        for r in rows:
            cell = str(r.get(field, "") or "")
            if op == "contains" and value.lower() in cell.lower():
                filtered.append(r)
            elif op == "eq" and cell.lower() == value.lower():
                filtered.append(r)
        if not filtered:
            return {"answer": f"「{field}」中没有找到包含「{value}」的记录。", "lookup_type": "llm_filter", "matched_field": field}
        lines = [f"「{field}」包含「{value}」的记录（共 {len(filtered)} 条）："]
        for i, r in enumerate(filtered[:10], 1):
            preview = "，".join([f"{h}={r.get(h, '')}" for h in headers[:6]])
            lines.append(f"{i}. {preview}")
        if len(filtered) > 10:
            lines.append(f"...还有 {len(filtered) - 10} 条。")
        return {"answer": "\n".join(lines), "lookup_type": "llm_filter", "matched_field": field}

    if operation == "sort":
        field = (parsed.get("field") or "").strip()
        ascending = bool(parsed.get("ascending"))
        if not field or field not in headers:
            return {"answer": ""}
        sorted_rows = sorted(rows, key=lambda r: (
            _coerce_float(r.get(field)) is None,
            _coerce_float(r.get(field)) if _coerce_float(r.get(field)) is not None else str(r.get(field, "")),
        ), reverse=not ascending)
        order_text = "升序" if ascending else "降序"
        lines = [f"按「{field}」{order_text}排列，前 8 条："]
        for i, r in enumerate(sorted_rows[:8], 1):
            preview = "，".join([f"{h}={r.get(h, '')}" for h in headers[:6]])
            lines.append(f"{i}. {preview}")
        return {"answer": "\n".join(lines), "lookup_type": "llm_sort", "matched_field": field}

    if operation == "extreme":
        field = (parsed.get("field") or "").strip()
        mode = (parsed.get("mode") or "max").strip()
        if not field or field not in headers:
            return {"answer": ""}
        candidates = [(r, _coerce_float(r.get(field))) for r in rows if _coerce_float(r.get(field)) is not None]
        if not candidates:
            return {"answer": f"「{field}」列没有可比较的数值。"}
        best_row, best_val = max(candidates, key=lambda x: x[1]) if mode == "max" else min(candidates, key=lambda x: x[1])
        mode_text = "最高" if mode == "max" else "最低"
        preview = "，".join([f"{h}={best_row.get(h, '')}" for h in headers[:8]])
        return {"answer": f"「{field}」{mode_text}的记录：{best_val}\n{preview}", "lookup_type": "llm_extreme", "matched_field": field}

    if operation == "row":
        index = int(parsed.get("index", 1)) - 1
        if 0 <= index < len(rows):
            return {"answer": f"第 {index + 1} 条：\n```json\n{_safe_json_dumps(rows[index], indent=2)}\n```", "lookup_type": "llm_row"}
        return {"answer": f"当前结果中没有第 {index + 1} 条记录（共 {len(rows)} 条）。"}

    return {"answer": ""}


async def _handle_result_followup(
    user_input,
    recent_result=None,
    conversation_context=None,
    memory_notes=None,
    route_reason="",
    on_chunk=None,
    on_thinking_chunk=None,
    tracer=None,
):
    """
    结果追问专用处理器。

    使用意图分类器确定追问子类型，然后分发给：
    - 分析专用回答器 (result_analysis → result_analysis_service.analyze)
    - 精确查询专用回答器 (result_lookup → result_lookup_service.lookup)
    - 字段解释专用回答器 (field_explain → result_field_explain_service.explain)
    - 对比 → result_query_service.answer_recent_result_query
    - 翻页 → _build_pagination_followup_plan
    - 兜底 → _answer_from_recent_context (LLM)
    """
    if on_thinking_chunk:
        await on_thinking_chunk("我先结合上一轮结果，判断您这次具体是要分析、查找、解释字段，还是对比翻页。")

    # 先用意图分类器判断追问子类型
    classification = classify_intent(
        user_input,
        recent_result=recent_result,
    )
    intent_type = classification.get("intent_type", "")
    confidence = classification.get("confidence", 0)
    reason = classification.get("reason", "")

    if tracer:
        tracer.log_intent_classify(
            intent_type=intent_type,
            confidence=confidence,
            reason=reason,
        )

    # 1) 翻页续查 → 使用现有的 pagination followup
    if intent_type == INTENT_PAGINATION:
        pagination_followup = _build_pagination_followup_plan(
            user_input,
            recent_result=recent_result,
            conversation_context=conversation_context,
            memory_notes=memory_notes,
        )
        if pagination_followup and pagination_followup.get("content"):
            if on_chunk:
                await on_chunk(pagination_followup["content"])
            return _build_agent_response(
                content=pagination_followup["content"],
                route_type=ROUTE_RESULT_FOLLOWUP,
                route_reason=f"{route_reason or reason}（{intent_type}, confidence={confidence:.2f}）",
            )
        # Fall through if no pagination plan was produced

    # 2) 精确查询 → lookup service
    if intent_type == INTENT_LOOKUP:
        lookup_answer = lookup_result(user_input, recent_result=recent_result)
        if lookup_answer and lookup_answer.get("answer"):
            if on_chunk:
                await on_chunk(lookup_answer["answer"])
            return _build_agent_response(
                content=lookup_answer["answer"],
                route_type=ROUTE_RESULT_FOLLOWUP,
                route_reason=f"{route_reason or reason}（{intent_type}, confidence={confidence:.2f}）",
            )

    # 3) 字段解释 → field explain service
    if intent_type == INTENT_FIELD_EXPLAIN:
        explain_answer = explain_field(user_input, recent_result=recent_result)
        if explain_answer and explain_answer.get("explanation"):
            if on_chunk:
                await on_chunk(explain_answer["explanation"])
            return _build_agent_response(
                content=explain_answer["explanation"],
                route_type=ROUTE_RESULT_FOLLOWUP,
                route_reason=f"{route_reason or reason}（{intent_type}, confidence={confidence:.2f}）",
            )

    # 4) 对比 → existing result compare logic
    if intent_type == INTENT_COMPARISON:
        comparison_result = recent_result.get("comparison_result") if isinstance(recent_result, dict) else None
        if isinstance(comparison_result, dict) or isinstance(recent_result.get("comparison_result"), dict):
            compare_answer = answer_recent_result_query(user_input, recent_result=recent_result)
            if compare_answer:
                if on_chunk:
                    await on_chunk(compare_answer)
                return _build_agent_response(
                    content=compare_answer,
                    route_type=ROUTE_RESULT_FOLLOWUP,
                    route_reason=f"{route_reason or reason}（{intent_type}, confidence={confidence:.2f}）",
                )
        # If no comparison baseline available → fall through

    # 5) 分析 → analysis service
    if intent_type == INTENT_ANALYSIS:
        analysis_answer = analyze_result(
            user_input,
            recent_result=recent_result,
        )
        if analysis_answer and analysis_answer.get("analysis_text"):
            if on_chunk:
                await on_chunk(analysis_answer["analysis_text"])
            return _build_agent_response(
                content=analysis_answer["analysis_text"],
                route_type=ROUTE_RESULT_FOLLOWUP,
                route_reason=f"{route_reason or reason}（{intent_type}, confidence={confidence:.2f}）",
            )

    # 6) 智能 LLM 查询 → 让 LLM 看到实际列名+样本数据做语义映射
    table_data = recent_result.get("table_data") if isinstance(recent_result, dict) else {}
    headers = [str(h).strip() for h in (table_data.get("headers") or []) if str(h).strip()]
    rows = [r for r in (table_data.get("rows") or []) if isinstance(r, dict)]
    if headers and rows:
        smart_answer = await _smart_result_lookup(user_input, headers, rows, recent_result=recent_result)
        if smart_answer and smart_answer.get("answer"):
            if on_chunk:
                await on_chunk(smart_answer["answer"])
            return _build_agent_response(
                content=smart_answer["answer"],
                route_type=ROUTE_RESULT_FOLLOWUP,
                route_reason=f"{route_reason or reason}（llm_smart_lookup, {smart_answer.get('lookup_type', '')}）",
            )

    # 7) 兜底 → LLM 上下文回答
    if on_thinking_chunk:
        await on_thinking_chunk("我先结合上一轮结果，理解您这次是在追问哪一部分内容。")
    context_answer = await _answer_from_recent_context(
        user_input,
        conversation_context=conversation_context,
        memory_notes=memory_notes,
        recent_result=recent_result,
    )
    if context_answer:
        if on_chunk:
            await on_chunk(context_answer)
        return _build_agent_response(
            content=context_answer,
            route_type=ROUTE_RESULT_FOLLOWUP,
            route_reason=route_reason,
        )

    return None


async def chat_with_tools(
    user_input,
    conversation_context=None,
    memory_notes=None,
    recent_result=None,
    selected_api=None,
    force_mode="auto",
    on_chunk=None,
    on_thinking_chunk=None,
    on_tool_call=None,
):
    """
    Main entry point: Rank APIs -> Plan Tasks -> (Execute Tasks if ready)
    """
    conversation_context = conversation_context or []
    memory_notes = memory_notes or []

    tracer = create_tracer(request_id=uuid.uuid4().hex[:12], session_id="")
    if tracer:
        tracer.start(user_input, chat_mode=force_mode, force_api_selection=bool(selected_api))

    route_decision = await _route_user_intent(
        user_input,
        conversation_context=conversation_context,
        memory_notes=memory_notes,
        recent_result=recent_result,
        selected_api=selected_api,
        force_mode=force_mode,
    )
    route_type = route_decision.get("route_type", ROUTE_API_QUERY)
    route_reason = route_decision.get("reason", "")
    has_result_context = route_decision.get("has_result_context", False)

    if tracer:
        tracer.log_route(
            route_type=route_type,
            reason=route_reason,
            source="result_route_router",
            has_result_context=has_result_context,
        )

    # ── Text-to-SQL: 先尝试本地 MySQL 全量查询 ──
    _text2sql_skip_routes = {ROUTE_GENERAL_CHAT, ROUTE_API_DOC, ROUTE_PARAM_FILL}
    if force_mode != "chat" and route_type not in _text2sql_skip_routes and not selected_api:
        if not _is_write_intent(user_input):
            if on_thinking_chunk:
                await on_thinking_chunk("正在查询本地数据库...")
            text2sql_result = await text_to_sql_with_answer(
                user_input,
                conversation_context=conversation_context,
                memory_notes=memory_notes,
            )
            if text2sql_result["ok"] and text2sql_result["rows"]:
                content = text2sql_result.get("answer", "")
                table_data = text2sql_result.get("table_data")
                analysis = text2sql_result.get("analysis", [])
                if table_data:
                    table_data["analysis"] = analysis
                if on_chunk:
                    await on_chunk(content)
                if tracer:
                    tracer.log_end(final_route_type=ROUTE_API_QUERY)
                    tracer.flush()
                return _build_agent_response(
                    tracer=tracer,
                    content=content,
                    route_type=ROUTE_API_QUERY,
                    route_reason="text_to_sql: " + (text2sql_result.get("explanation", "")),
                    table_data=table_data,
                    tool_calls_made=[{
                        "name": "text_to_sql",
                        "api_path": text2sql_result.get("sql", ""),
                        "args": {"user_input": user_input},
                        "result": {
                            "data_source": "local_mirror",
                            "rows": text2sql_result["rows"],
                            "total": text2sql_result["total"],
                        },
                    }],
                )
            if text2sql_result.get("error") and _DEBUG:
                print(f"  [DEBUG] text2sql fallback: {text2sql_result['error']}")

        # ── 聚合表降级：Text-to-SQL 失败了但可能因为数据不在热窗口内 ──
        if not (text2sql_result.get("ok") and text2sql_result.get("rows")):
            agg_result = await _try_aggregate_fallback(user_input)
            if agg_result and agg_result.get("ok"):
                if on_chunk:
                    await on_chunk(agg_result.get("content", ""))
                if tracer:
                    tracer.log_end(final_route_type=agg_result.get("route_type", ROUTE_API_QUERY))
                    tracer.flush()
                return _build_agent_response(
                    tracer=tracer,
                    content=agg_result.get("content", ""),
                    route_type=agg_result.get("route_type", ROUTE_API_QUERY),
                    route_reason=agg_result.get("route_reason", "aggregate_fallback"),
                    table_data=agg_result.get("table_data"),
                    tool_calls_made=[{
                        "name": "aggregate_query",
                        "api_path": "",
                        "args": {"user_input": user_input},
                        "result": {"data_source": "aggregate_table", **agg_result},
                    }],
                )

    pagination_followup = None

    if force_mode != "chat":
        pagination_followup = _build_pagination_followup_plan(
            user_input,
            recent_result=recent_result,
            selected_api=selected_api,
            conversation_context=conversation_context,
            memory_notes=memory_notes,
        )
        if pagination_followup:
            route_type = pagination_followup.get("route_type", route_type)
            route_reason = pagination_followup.get("route_reason", route_reason)
            if pagination_followup.get("content"):
                content = pagination_followup.get("content", "")
                if on_chunk:
                    await on_chunk(content)
                return _build_agent_response(tracer=tracer, 
                    content=content,
                    route_type=route_type,
                    route_reason=route_reason,
                )

    if route_type == ROUTE_RESULT_FOLLOWUP:
        followup_response = await _handle_result_followup(
            user_input,
            recent_result=recent_result,
            conversation_context=conversation_context,
            memory_notes=memory_notes,
            route_reason=route_reason,
            on_chunk=on_chunk,
            on_thinking_chunk=on_thinking_chunk,
            tracer=tracer,
        )
        if followup_response:
            if tracer:
                tracer.log_end(final_route_type=followup_response.get("route_type", ""))
                tracer.flush()
            return followup_response
        # Fall through to API query if follow-up handler produced no answer

    if route_type == ROUTE_CONTEXT_CHAT:
        if on_thinking_chunk:
            await on_thinking_chunk("我先顺着我们刚才的上下文继续理解，不急着触发 API。")
        context_answer = await _answer_from_conversation_context(
            user_input,
            conversation_context=conversation_context,
            memory_notes=memory_notes,
            recent_result=recent_result,
        )
        if context_answer:
            if on_chunk:
                await on_chunk(context_answer)
            return _build_agent_response(tracer=tracer, 
                content=context_answer,
                route_type=ROUTE_CONTEXT_CHAT,
                route_reason=route_reason,
            )

    if route_type == _ROUTE_API_MODE_SUGGESTION:
        if on_thinking_chunk:
            await on_thinking_chunk("我先判断这句更适合直接聊天回复，还是更适合走 API 查询。")
        suggestion = _build_api_mode_suggestion_message(
            user_input,
            conversation_context=conversation_context,
            memory_notes=memory_notes,
        )
        if on_chunk:
            await on_chunk(suggestion)
        return _build_agent_response(tracer=tracer, 
            content=suggestion,
            route_type=_ROUTE_API_MODE_SUGGESTION,
            route_reason=route_reason,
            suggested_mode="api",
        )

    if route_type == ROUTE_GENERAL_CHAT:
        if on_thinking_chunk:
            await on_thinking_chunk("我先按您的问题直接回答。")
        chat_answer = await _answer_general_chat(
            user_input,
            conversation_context=conversation_context,
            memory_notes=memory_notes,
        )
        if chat_answer:
            if on_chunk:
                await on_chunk(chat_answer)
            return _build_agent_response(tracer=tracer, 
                content=chat_answer,
                route_type=ROUTE_GENERAL_CHAT,
                route_reason=route_reason,
            )
        fallback = "我这边暂时没生成出有效回复。你把问题再发一次，或者换个说法试试。"
        if on_chunk:
            await on_chunk(fallback)
        return _build_agent_response(tracer=tracer, 
            content=fallback,
            route_type=ROUTE_GENERAL_CHAT,
            route_reason=route_reason,
        )

    # 1. Ranking & Selection
    api_meta = None
    plan = None
    if pagination_followup and pagination_followup.get("api_meta") and pagination_followup.get("plan"):
        api_meta = pagination_followup["api_meta"]
        plan = pagination_followup["plan"]
        candidates = [api_meta]
        requires_selection = False
    else:
        candidates, requires_selection = await _rank_api_candidates(
            user_input,
            selected_api=selected_api,
            conversation_context=conversation_context,
            memory_notes=memory_notes,
            tracer=tracer,
        )

    if route_type == ROUTE_API_DOC:
        content = _build_api_doc_answer(
            user_input,
            _build_candidate_payloads(user_input, candidates, limit=3),
        )
        if on_thinking_chunk:
            await on_thinking_chunk("这次您更像是在问接口文档信息，我先帮您整理相关 API，而不是直接执行调用。")
        return _build_agent_response(tracer=tracer, 
            content=content,
            route_type=ROUTE_API_DOC,
            route_reason=route_reason,
            api_candidates=_build_candidate_payloads(user_input, candidates, limit=3),
        )

    if not candidates:
        content = _build_no_match_message(user_input)
        if on_thinking_chunk:
            await on_thinking_chunk(content)
        if tracer:
            tracer.log_no_match()
        return _build_agent_response(tracer=tracer,
            content=content,
            route_type=_ROUTE_NO_MATCH,
            route_reason=route_reason,
            no_match_found=True,
        )

    # If multiple candidates and no explicit selection yet
    if requires_selection and not selected_api:
        api_candidates = _build_candidate_payloads(user_input, candidates, limit=3)
        content = _build_api_selection_message(api_candidates)
        if on_thinking_chunk:
            await on_thinking_chunk("我先筛到几条比较接近的接口，接下来帮您进一步确认最匹配的是哪一个。")
        return _build_agent_response(tracer=tracer, 
            content=content,
            route_type=_ROUTE_API_SELECTION,
            route_reason=route_reason,
            requires_api_selection=True,
            api_candidates=api_candidates,
        )

    if not selected_api and _looks_like_broad_api_query(
        user_input,
        api_candidates=candidates[:4],
    ):
        api_candidates = _build_candidate_payloads(user_input, candidates, limit=3)
        content = _build_api_doc_answer(user_input, api_candidates)
        if on_thinking_chunk:
            await on_thinking_chunk("这句更像是在泛泛地看某类对象，我先把最相关的接口范围整理出来，再由您决定下一步是看文档还是直接查。")
        return _build_agent_response(tracer=tracer, 
            content=content,
            route_type=_ROUTE_API_SELECTION,
            route_reason=route_reason or "用户输入较宽泛，先收敛接口范围",
            requires_api_selection=True,
            api_candidates=api_candidates,
        )

    # 2. Planning
    api_meta = api_meta or candidates[0]
    action_family = _api_action_family(api_meta)
    if action_family == "delete":
        confirmation_phrase = "确认删除"
        selected_payload = {
            "name": api_meta["name"],
            "api_path": api_meta["api_path"],
            "description": api_meta.get("description") or api_meta.get("name") or "",
            "confirmation_required": True,
            "confirmation_phrase": confirmation_phrase,
            "action_family": action_family,
        }
        if not _contains_high_risk_confirmation(user_input, required_phrase=confirmation_phrase):
            content = _build_high_risk_confirmation_message(selected_payload)
            if on_thinking_chunk:
                await on_thinking_chunk("我识别到这次是高风险操作，先需要你确认后再继续。")
            return _build_agent_response(tracer=tracer, 
                content=content,
                route_type=ROUTE_CONTEXT_CHAT,
                route_reason="高风险接口需要确认",
                selected_api=selected_payload,
                requires_user_input=True,
                pending_tool_name=api_meta["name"],
                pending_api_url=api_meta["api_path"],
            )
    if on_thinking_chunk:
        if pagination_followup and pagination_followup.get("plan"):
            await on_thinking_chunk(f"我先沿用上一轮 `{api_meta['api_path']}` 的条件，直接帮您续查分页结果。")
        else:
            await on_thinking_chunk(f"我先按您的意思锁定到 `{api_meta['api_path']}`，接着帮您整理参数并准备执行。")

    plan = plan or await _plan_tool_calls_with_llm(
        user_input,
        api_meta,
        conversation_context=conversation_context,
        memory_notes=memory_notes,
        selected_api=selected_api,
    )
    if not plan.get("tasks") and not plan.get("requires_user_input"):
        fallback_args = _extract_args_from_text(user_input, api_meta)
        if isinstance(selected_api, dict) and selected_api.get("preset_args"):
            merged_preset_args = dict(selected_api.get("preset_args") or {})
            merged_preset_args.update(fallback_args)
            fallback_args = merged_preset_args
        plan["tasks"] = [{
            "tool_name": api_meta["name"],
            "api_path": api_meta["api_path"],
            "args": fallback_args,
            "reason": "规划结果未生成有效任务，回退为基于当前输入的单次查询",
        }]
    if force_mode == "api" and isinstance(selected_api, dict) and selected_api.get("preset_args"):
        preset_args = dict(selected_api.get("preset_args") or {})
        if not plan.get("tasks"):
            plan["tasks"] = [{
                "tool_name": api_meta["name"],
                "api_path": api_meta["api_path"],
                "args": dict(preset_args),
                "reason": "API 模式下基于当前输入直接执行",
            }]
        else:
            for task in plan.get("tasks", []):
                if isinstance(task, dict):
                    merged_args = dict(preset_args)
                    merged_args.update(task.get("args") or {})
                    task["args"] = merged_args

    # Apply defaults and check for missing required params
    extracted_args = _extract_args_from_text(user_input, api_meta)
    explicit_pagination_args = _extract_pagination_args_from_text(user_input, api_meta)
    explicit_time_args = _extract_time_range_args_from_text(user_input, api_meta)
    explicit_pages = _extract_page_ranges(user_input)
    if force_mode == "api" and isinstance(selected_api, dict) and selected_api.get("preset_args"):
        extracted_args = dict(selected_api.get("preset_args") or {}) | extracted_args
    final_tasks = []
    all_missing = []
    for task in plan.get("tasks", []):
        # 模型先行：LLM 先解读，正则填空+校验
        merged_task_args = dict(task.get("args", {}) or {})
        merged_task_args.update(extracted_args)
        if explicit_pagination_args:
            merged_task_args.update(explicit_pagination_args)
        if explicit_time_args:
            merged_task_args.update(explicit_time_args)
        args = _apply_default_params(api_meta, merged_task_args, user_input=user_input)
        args, validation_issues = _validate_args_by_schema(api_meta, args)
        args, time_range_variants, time_note = _apply_time_range_constraints(api_meta, args)

        missing = _find_missing_required_params(api_meta, args)
        for item in validation_issues:
            if not any(
                existing.get("name") == item.get("name") and existing.get("description") == item.get("description")
                for existing in all_missing
            ):
                all_missing.append(item)
        if missing:
            if force_mode == "api":
                for item in missing:
                    if not any(existing.get("name") == item.get("name") for existing in all_missing):
                        all_missing.append(item)
            else:
                all_missing.extend(missing)

        raw_variants = task.get("args_variants")
        if not isinstance(raw_variants, list):
            raw_variants = []
        cleaned_variants = []
        for variant in raw_variants:
            if not isinstance(variant, dict):
                continue
            variant_clean, variant_issues = _validate_args_by_schema(api_meta, variant)
            if variant_issues:
                for item in variant_issues:
                    if not any(
                        existing.get("name") == item.get("name") and existing.get("description") == item.get("description")
                        for existing in all_missing
                    ):
                        all_missing.append(item)
                continue
            merged = dict(args)
            merged.update(variant_clean)
            variant_missing = _find_missing_required_params(api_meta, merged)
            if variant_missing:
                all_missing.extend(variant_missing)
            cleaned_variants.append(variant_clean)
        if time_range_variants:
            for variant in time_range_variants:
                if not isinstance(variant, dict) or not variant:
                    continue
                variant_clean = _clean_args_by_schema(api_meta, variant)
                if variant_clean and variant_clean not in cleaned_variants:
                    cleaned_variants.append(variant_clean)
        if time_note:
            reason = (task.get("reason") or "").strip()
            task["reason"] = f"{reason}；{time_note}" if reason else time_note

        args, sku_variants, sku_note = _apply_sku_suffix_expansion(
            api_meta,
            args,
            user_input=user_input,
            existing_variant_count=len(cleaned_variants),
        )
        if sku_variants:
            for variant in sku_variants:
                if not isinstance(variant, dict) or not variant:
                    continue
                variant_clean = _clean_args_by_schema(api_meta, variant)
                if variant_clean and variant_clean not in cleaned_variants:
                    cleaned_variants.append(variant_clean)
        if sku_note:
            reason = (task.get("reason") or "").strip()
            task["reason"] = f"{reason}；{sku_note}" if reason else sku_note

        pagination = task.get("pagination")
        if not isinstance(pagination, dict):
            pagination = {}
        mode = (pagination.get("mode") or "").strip().lower()
        if not mode:
            page_key_candidate = _pick_page_param_name(api_meta)
            page_size_candidate = _pick_page_size_param_name(api_meta)
            has_pagination = bool(page_key_candidate or page_size_candidate)
            user_specified_page = bool(page_key_candidate and isinstance(explicit_pagination_args, dict) and page_key_candidate in explicit_pagination_args)
            user_specified_page_size = bool(
                _get_page_size_from_args(explicit_pagination_args)
                or _get_page_size_from_args(extracted_args)
                or _get_page_size_from_args(task.get("args", {}) if isinstance(task.get("args"), dict) else {})
            )
            has_explicit_page_range = isinstance(explicit_pages, list) and len(explicit_pages) >= 2
            if has_pagination and not user_specified_page and not user_specified_page_size and not has_explicit_page_range:
                pagination = {
                    "mode": "auto",
                    "start": 1,
                    "stop_when": "empty_or_short_page",
                    "force_page_size": 100,
                    "fallback_page_size": 20,
                }
                mode = "auto"
        if mode in ("auto", "until_end", "until_empty", "until_short_page"):
            page_key = pagination.get("page_param") or next(
                (name for name in _PAGE_INDEX_PARAM_NAMES if any(p["name"] == name for p in api_meta["params"])),
                "page_index",
            )
            start = pagination.get("start")
            if not isinstance(start, int):
                start = args.get(page_key)
            if not isinstance(start, int) or start <= 0:
                start = 1
            explicit_max_pages = _extract_max_pages_from_text(user_input)
            max_pages = explicit_max_pages if isinstance(explicit_max_pages, int) and explicit_max_pages > 0 else None
            stop_when = (pagination.get("stop_when") or "").strip().lower() or "empty_or_short_page"
            normalized_pagination = {
                "mode": "auto",
                "page_param": page_key,
                "start": start,
                "stop_when": stop_when,
            }
            if isinstance(max_pages, int) and max_pages > 0:
                normalized_pagination["max_pages"] = max_pages
            for extra_key in ("concurrency", "force_page_size", "fallback_page_size"):
                value = pagination.get(extra_key)
                if value is not None:
                    normalized_pagination[extra_key] = value
            pagination = normalized_pagination
        else:
            pagination = {}
        
        task["tool_name"] = api_meta["name"]
        task["api_path"] = api_meta["api_path"]
        task["args"] = args
        task["args_variants"] = cleaned_variants
        task["pagination"] = pagination
        final_tasks.append(task)

    if isinstance(explicit_pages, list) and len(explicit_pages) >= 2:
        page_key = _pick_page_param_name(api_meta, args=final_tasks[0].get("args", {}) if final_tasks else {})
        if page_key:
            existing_pages = []
            has_pagination_mode = False
            for item in final_tasks:
                pagination = item.get("pagination") if isinstance(item, dict) else {}
                if isinstance(pagination, dict) and pagination:
                    has_pagination_mode = True
                args = item.get("args") if isinstance(item, dict) else {}
                if isinstance(args, dict) and isinstance(args.get(page_key), int):
                    existing_pages.append(args.get(page_key))
            should_force_discrete_pages = _has_discrete_page_list(user_input)
            if (should_force_discrete_pages or not has_pagination_mode) and len(set(existing_pages)) <= 1:
                expanded_tasks = []
                for item in final_tasks:
                    base = copy.deepcopy(item)
                    base.setdefault("args", {})
                    base["pagination"] = {}
                    for page_value in explicit_pages:
                        cloned = copy.deepcopy(base)
                        cloned["args"][page_key] = page_value
                        expanded_tasks.append(cloned)
                final_tasks = expanded_tasks
    
    plan["tasks"] = final_tasks

    if tracer and final_tasks:
        first_task = final_tasks[0]
        tracer.log_param_extraction(
            api_path=api_meta.get("api_path", ""),
            llm_args=first_task.get("args", {}),
            regex_args=extracted_args,
            merged_args=first_task.get("args", {}),
        )

    # Deduplicate missing params.
    # Only trust execution-layer validation here, because planner-generated
    # missing_required_params may ignore defaults and common pagination rules.
    dedup_missing = []
    seen_names = set()
    for item in all_missing:
        name = item.get("name", "")
        if not name or name in seen_names:
            continue
        seen_names.add(name)
        dedup_missing.append(item)
    
    if dedup_missing:
        plan["requires_user_input"] = True
        plan["missing_required_params"] = dedup_missing
    else:
        # Trust the execution-layer validation instead of stale or hallucinated planner output.
        plan["requires_user_input"] = False
        plan["missing_required_params"] = []

    if tracer:
        tracer.log_param_validation(
            issues=dedup_missing,
            missing_required=dedup_missing,
        )

    plan["semantic"] = _build_semantic_snapshot(
        user_input,
        api_meta,
        final_tasks[0].get("args", {}) if final_tasks else {},
    )
    semantic = plan.get("semantic", {}) if isinstance(plan.get("semantic"), dict) else {}

    # Provide analysis chunk if available
    analysis_text = plan.get("analysis") or f"准备调用 `{api_meta['api_path']}` 获取数据。"
    if on_thinking_chunk:
        await on_thinking_chunk(f"\n我的理解是：{analysis_text}")

    # 3. Decision: User Input Required?
    if plan.get("requires_user_input"):
        content = _build_missing_params_message(api_meta, plan.get("missing_required_params", []))
        return _build_agent_response(tracer=tracer, 
            content=content,
            route_type=ROUTE_PARAM_FILL,
            route_reason=route_reason or "调用前仍缺少关键必填参数",
            selected_api=plan.get("selected_api", {}),
            requires_user_input=True,
            missing_required_params=plan.get("missing_required_params", []),
            pending_tool_name=api_meta["name"],
            pending_api_url=api_meta["api_path"],
            plan=plan,
            semantic=plan.get("semantic", {}),
        )

    if semantic.get("needs_clarification"):
        content = _build_semantic_clarification_message(semantic)
        return _build_agent_response(tracer=tracer, 
            content=content,
            route_type=ROUTE_PARAM_FILL,
            route_reason=semantic.get("ambiguity_reason", "") or "语义仍有歧义，需要先澄清",
            selected_api=plan.get("selected_api", {}),
            requires_user_input=True,
            missing_required_params=[],
            pending_tool_name=api_meta["name"],
            pending_api_url=api_meta["api_path"],
            plan=plan,
            semantic=semantic,
        )

    # 4. Execution
    if on_thinking_chunk:
        await on_thinking_chunk("\n计划已就绪，开始执行 API 调用...")

    tool_calls_made = await execute_planned_tool_calls(plan, on_tool_call=on_tool_call)

    if tracer:
        for call in (tool_calls_made or []):
            tracer.log_execution(
                api_path=call.get("api_path", ""),
                status_code=call.get("status_code"),
                success=call.get("success", False),
                row_count=call.get("row_count", 0),
                pagination_info=call.get("pagination") or {},
            )

    # 5. Result Summary
    combined_result = build_combined_api_result(tool_calls_made)
    final_content = _build_result_summary(api_meta, tool_calls_made, combined_result, user_input=user_input)
    
    if on_chunk:
        await on_chunk(final_content)

    return _build_agent_response(tracer=tracer, 
        content=final_content,
        route_type=ROUTE_API_QUERY,
        route_reason=route_reason,
        tool_calls_made=tool_calls_made,
        selected_api=plan.get("selected_api", {}),
        plan=plan,
        semantic=plan.get("semantic", {}),
    )
