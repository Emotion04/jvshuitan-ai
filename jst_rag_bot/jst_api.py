# -*- coding:utf-8 -*-
import asyncio
import time
import hashlib
import json
import os
import re
import aiohttp
from config import JST_APP_KEY, JST_APP_SECRET, JST_ACCESS_TOKEN, JST_HOST, JST_DOC_PATH, MANUAL_WHITELIST

_DOC_WHITELIST_CACHE = {"items": None, "signature": ""}
_API_CALL_SEMAPHORE = asyncio.Semaphore(min(max(int(os.environ.get("JST_API_CONCURRENCY", "2")), 1), 12))
_API_CALL_RATE_LOCK = asyncio.Lock()
_API_CALL_LAST_AT = 0.0
_API_BASE_MIN_INTERVAL = min(max(float(os.environ.get("JST_API_MIN_INTERVAL_SECONDS", "1.0")), 0.0), 10.0)
_API_DYNAMIC_MIN_INTERVAL = _API_BASE_MIN_INTERVAL


def get_timestamp():
    return str(int(time.time()))


def get_sign(params):
    sorted_keys = sorted(params.keys())
    s = JST_APP_SECRET
    for k in sorted_keys:
        if k == "sign":
            continue
        s += k + str(params[k])
    return hashlib.md5(s.encode("utf-8")).hexdigest().lower()


def _iter_doc_paths():
    if os.path.isdir(JST_DOC_PATH):
        for root, _, files in os.walk(JST_DOC_PATH):
            for filename in files:
                if filename.lower().endswith((".txt", ".md", ".markdown")):
                    yield os.path.join(root, filename)
    elif os.path.isfile(JST_DOC_PATH):
        yield JST_DOC_PATH


def _collect_doc_file_states():
    states = []
    for path in _iter_doc_paths():
        try:
            stat = os.stat(path)
        except OSError:
            continue
        states.append({
            "path": os.path.abspath(path),
            "size": stat.st_size,
            "mtime_ns": getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1e9)),
        })
    states.sort(key=lambda item: item["path"])
    return states


def _compute_doc_signature(file_states):
    raw = json.dumps(file_states, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _load_api_whitelist():
    file_states = _collect_doc_file_states()
    signature = _compute_doc_signature(file_states)
    if _DOC_WHITELIST_CACHE["items"] is not None and _DOC_WHITELIST_CACHE["signature"] == signature:
        return list(_DOC_WHITELIST_CACHE["items"])
    whitelist = set(MANUAL_WHITELIST)
    for path in _iter_doc_paths():
        for encoding in ("utf-8", "utf-8-sig", "gb18030", "gbk"):
            try:
                with open(path, "r", encoding=encoding) as f:
                    content = f.read()
                matches = re.findall(r'##\s*API\s*[:：]\s*(\S+)', content)
                whitelist.update(matches)
                break
            except UnicodeDecodeError:
                continue
            except OSError:
                break
    items = sorted(whitelist)
    _DOC_WHITELIST_CACHE["items"] = items
    _DOC_WHITELIST_CACHE["signature"] = signature
    return list(items)


def _is_retryable_payload(payload):
    """判断是否应该重试（限流 或 临时错误）"""
    if not isinstance(payload, dict):
        return False
    code = payload.get("code", None)
    msg = str(payload.get("msg", "") or "").strip()
    # 限流 — 等一会再试
    if code in (199, 429):
        return True
    if msg and ("调用太频繁" in msg or "请稍后再试" in msg or "调用频次超过限制" in msg or "频次超过限制" in msg or "频率超过限制" in msg):
        return True
    # code=180 时间戳错误，刷新后可恢复
    if code in (180,) or (msg and "timestamp" in msg.lower()):
        return True
    if code in (190,) or (msg and "权限" in msg):
        return False  # 无API权限，重试无意义
    # 5xx 服务端错误
    if isinstance(code, int) and 500 <= code < 600:
        return True
    return False


def _should_log_operation() -> bool:
    flag = str(os.environ.get("JST_OPERATION_LOG_ENABLED", "0") or "").strip().lower()
    return flag in {"1", "true", "yes", "on"}


def _extract_related_keys(biz_data, result):
    keys = {}
    if isinstance(result, dict) and result.get("request_id"):
        keys["request_id"] = result.get("request_id")

    candidates = {
        "o_id",
        "so_id",
        "order_id",
        "io_id",
        "as_id",
        "po_id",
        "sku_id",
        "l_id",
        "lc_id",
        "wms_co_id",
        "shop_id",
        "owner_co_id",
        "external_id",
    }

    def visit(value):
        if isinstance(value, dict):
            for k, v in value.items():
                if k in candidates and v not in (None, "", [], {}):
                    keys.setdefault(k, v)
                visit(v)
        elif isinstance(value, list):
            for v in value[:50]:
                visit(v)

    visit(biz_data)
    visit(result.get("data") if isinstance(result, dict) else None)
    return keys


def _safe_write_operation_log(api_url, biz_data, result, duration_ms: int | None = None, http_status: int | None = None):
    code = (result or {}).get("code", None) if isinstance(result, dict) else None
    # 默认只记录失败的调用（code != 0），成功的不写日志节省磁盘
    if code == 0 and not _should_log_operation():
        return
    try:
        from db import session_scope
        from jst_models.sync import JstOperationLog

        request_json = json.dumps(biz_data or {}, ensure_ascii=False)
        response_json = json.dumps(result or {}, ensure_ascii=False)
        msg = (result or {}).get("msg", "") if isinstance(result, dict) else ""
        related = _extract_related_keys(biz_data, result)
        related_keys_json = json.dumps(related or {}, ensure_ascii=False)
        success = bool(code == 0)
        status_code = http_status if isinstance(http_status, int) else (code if isinstance(code, int) else None)
        duration_ms = int(duration_ms) if isinstance(duration_ms, (int, float)) else None

        with session_scope() as session:
            session.add(
                JstOperationLog(
                    api_path=str(api_url or ""),
                    tool_name="",
                    request_json=request_json,
                    response_json=response_json,
                    success=success,
                    status_code=status_code,
                    message=str(msg or "")[:1024],
                    duration_ms=duration_ms,
                    related_keys_json=related_keys_json,
                )
            )
    except Exception:
        return


async def jst_api_call(api_url, biz_data):
    api_whitelist = _load_api_whitelist()
    if api_url not in api_whitelist:
        result = {
            "msg": "暂无该接口权限，请在文档中注册此API",
            "code": 403,
            "data": {}
        }
        _safe_write_operation_log(api_url, biz_data, result, duration_ms=0, http_status=403)
        return result
    biz_str = json.dumps(biz_data, ensure_ascii=False)
    params = {
        "app_key": JST_APP_KEY,
        "access_token": JST_ACCESS_TOKEN,
        "timestamp": get_timestamp(),
        "version": "2",
        "charset": "utf-8",
        "biz": biz_str
    }
    params["sign"] = get_sign(params)
    headers = {
        "Content-Type": "application/x-www-form-urlencoded;charset=utf-8"
    }
    try:
        started_at = time.monotonic()
        max_retries = int(os.environ.get("JST_API_MAX_RETRIES", "30"))
        max_retries = min(max(max_retries, 1), 60)
        backoff = float(os.environ.get("JST_API_BACKOFF_SECONDS", "0.6"))
        backoff = min(max(backoff, 0.1), 10.0)
        timeout_seconds = float(os.environ.get("JST_API_TIMEOUT_SECONDS", "30"))
        timeout_seconds = min(max(timeout_seconds, 5.0), 120.0)

        async with aiohttp.ClientSession() as session:
            for attempt in range(max_retries):
                try:
                    async with _API_CALL_SEMAPHORE:
                        async with session.post(
                            url=JST_HOST + api_url,
                            data=params,
                            headers=headers,
                            timeout=aiohttp.ClientTimeout(total=timeout_seconds)
                        ) as response:
                            http_status = int(response.status)
                            raw_data = await asyncio.wait_for(
                                response.json(),
                                timeout=timeout_seconds
                            )
                        # 确保调用间隔不低于配置值
                        await asyncio.sleep(_API_BASE_MIN_INTERVAL)

                    if _is_retryable_payload(raw_data) and attempt < max_retries - 1:
                        # 刷新 timestamp 避免时间漂移
                        params["timestamp"] = get_timestamp()
                        params.pop("sign", None)
                        params["sign"] = get_sign(params)
                        await asyncio.sleep(backoff * (2 ** attempt))
                        continue
                    result = {
                        "msg": raw_data.get("msg", ""),
                        "code": raw_data.get("code", 999),
                        "data": raw_data.get("data", {}),
                        "request_id": raw_data.get("request_id", "")
                    }
                    duration_ms = int((time.monotonic() - started_at) * 1000)
                    _safe_write_operation_log(api_url, biz_data, result, duration_ms=duration_ms, http_status=http_status)
                    return result
                except (asyncio.TimeoutError, TimeoutError, aiohttp.ClientConnectionError) as e:
                    if attempt >= max_retries - 1:
                        raise e
                    await asyncio.sleep(backoff * (2 ** attempt))
    except (asyncio.TimeoutError, TimeoutError):
        result = {
            "msg": "请求超时，请稍后重试",
            "code": 500,
            "data": {}
        }
        _safe_write_operation_log(api_url, biz_data, result, duration_ms=None, http_status=None)
        return result
    except aiohttp.ClientConnectionError:
        result = {
            "msg": "无法连接聚水潭服务器，请检查网络",
            "code": 500,
            "data": {}
        }
        _safe_write_operation_log(api_url, biz_data, result, duration_ms=None, http_status=None)
        return result
    except Exception as e:
        result = {
            "msg": f"请求异常：{str(e)}",
            "code": 500,
            "data": {}
        }
        _safe_write_operation_log(api_url, biz_data, result, duration_ms=None, http_status=None)
        return result


async def jst_api_call_paginated(api_url, biz_data_template, list_key="datas", max_concurrent=8):
    """
    并行翻页调用聚水潭 API，大幅加速大表同步。
    返回: {"code":0, "data": {list_key: [...全部数据...]}, "pages": N, "calls": N}
    """
    page_size = biz_data_template.get("page_size", 50)
    template = {k: v for k, v in biz_data_template.items() if k != "page_index"}

    p1 = await jst_api_call(api_url, {**template, "page_index": 1, "page_size": page_size})
    if p1.get("code") != 0:
        return {**p1, "pages": 0, "calls": 1}

    data = p1.get("data") or {}
    all_items = list(data.get(list_key) or [])
    has_next = bool(data.get("has_next"))
    total_pages = int(data.get("page_count") or 0)

    if not has_next or total_pages <= 1:
        return {**p1, "data": {**data, list_key: all_items}, "pages": 1, "calls": 1}

    total_pages = min(total_pages, 5000)
    sem = asyncio.Semaphore(min(max_concurrent, 12))

    async def fetch_page(pn):
        async with sem:
            return await jst_api_call(api_url, {**template, "page_index": pn, "page_size": page_size})

    page = 2
    while page <= total_pages:
        batch_end = min(page + max_concurrent, total_pages + 1)
        results = await asyncio.gather(*[fetch_page(p) for p in range(page, batch_end)])
        for r in results:
            if isinstance(r, dict) and r.get("code") == 0:
                rd = r.get("data") or {}
                items = rd.get(list_key) or []
                if isinstance(items, list):
                    all_items.extend(items)
                if not bool(rd.get("has_next")):
                    total_pages = 0
                    break
        page = batch_end

    return {
        "code": 0, "msg": "ok (paginated)",
        "data": {**data, list_key: all_items, "has_next": False, "page_count": len(all_items)},
        "pages": (total_pages if total_pages > 0 else page - 1),
        "calls": (total_pages if total_pages > 0 else page - 1),
    }
