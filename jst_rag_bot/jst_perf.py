# -*- coding:utf-8 -*-
"""
聚水潭AI 性能优化补丁
通过 monkey-patch 注入优化，不修改原始文件。
import 即生效，无需改动其他代码。
"""
import asyncio
import os
import time
import json

import aiohttp

try:
    import orjson as _fastjson  # noqa
except ImportError:
    _fastjson = None

# ── 每端点独立并发 ──
_API_CONCURRENCY = int(os.environ.get("JST_API_CONCURRENCY", "5"))
_API_SEMAPHORES: dict[str, asyncio.Semaphore] = {}
_API_RATE_LOCKS: dict[str, asyncio.Lock] = {}
_API_LAST_ATS: dict[str, float] = {}
# 80次/分钟 = 0.75秒间隔/请求
_API_BASE_INTERVAL = float(os.environ.get("JST_API_MIN_INTERVAL_SECONDS", "0.75"))
_API_DYNAMIC_INTERVAL = _API_BASE_INTERVAL
_SHARED_SESSION: aiohttp.ClientSession | None = None
_SESSION_LOCK = asyncio.Lock()


def _sem(api_url):
    if api_url not in _API_SEMAPHORES:
        _API_SEMAPHORES[api_url] = asyncio.Semaphore(_API_CONCURRENCY)
    return _API_SEMAPHORES[api_url]


def _lock(api_url):
    if api_url not in _API_RATE_LOCKS:
        _API_RATE_LOCKS[api_url] = asyncio.Lock()
    return _API_RATE_LOCKS[api_url]


async def _session():
    global _SHARED_SESSION
    if _SHARED_SESSION is None or _SHARED_SESSION.closed:
        async with _SESSION_LOCK:
            if _SHARED_SESSION is None or _SHARED_SESSION.closed:
                conn = aiohttp.TCPConnector(limit=100, limit_per_host=50, ttl_dns_cache=300, force_close=False)
                _SHARED_SESSION = aiohttp.ClientSession(connector=conn, timeout=aiohttp.ClientTimeout(total=30))
    return _SHARED_SESSION


def _is_retryable(payload):
    if not isinstance(payload, dict):
        return False
    code = payload.get("code")
    msg = str(payload.get("msg", "") or "").strip()
    if code in (190, 199, 429):
        return True
    if code == 180:
        return True
    if msg and any(k in msg for k in ("调用太频繁", "请稍后再试", "调用频次超过限制", "频次超过限制")):
        return True
    if code in (180, 190) and msg and ("timestamp" in msg.lower() or "权限" in msg):
        return True
    if isinstance(code, int) and 500 <= code < 600:
        return True
    return False


def apply():
    _patch_jst_api()
    _patch_db()
    _patch_sync()


def _patch_jst_api():
    import jst_api
    from config import JST_APP_KEY, JST_APP_SECRET, JST_ACCESS_TOKEN, JST_HOST

    _wl = jst_api._load_api_whitelist
    _log = jst_api._safe_write_operation_log
    _ts = jst_api.get_timestamp
    _sign = jst_api.get_sign

    async def opt_call(api_url, biz_data):
        wl = _wl()
        if api_url not in wl:
            r = {"msg": "暂无该接口权限，请在文档中注册此API", "code": 403, "data": {}}
            _log(api_url, biz_data, r, duration_ms=0, http_status=403)
            return r
        bs = json.dumps(biz_data, ensure_ascii=False)
        params = {"app_key": JST_APP_KEY, "access_token": JST_ACCESS_TOKEN,
                  "timestamp": _ts(), "version": "2", "charset": "utf-8", "biz": bs}
        params["sign"] = _sign(params)
        headers = {"Content-Type": "application/x-www-form-urlencoded;charset=utf-8"}
        sem = _sem(api_url)
        lock = _lock(api_url)
        session = await _session()
        timeout_s = min(max(float(os.environ.get("JST_API_TIMEOUT_SECONDS", "30")), 5.0), 120.0)
        started = time.monotonic()
        global _API_DYNAMIC_INTERVAL
        while True:
            try:
                async with lock:
                    if _API_DYNAMIC_INTERVAL > 0:
                        now = time.monotonic()
                        last = _API_LAST_ATS.get(api_url, 0.0)
                        gap = _API_DYNAMIC_INTERVAL - (now - last)
                        if gap > 0:
                            await asyncio.sleep(gap)
                    _API_LAST_ATS[api_url] = time.monotonic()
                async with sem:
                    async with session.post(url=JST_HOST + api_url, data=params, headers=headers,
                                            timeout=aiohttp.ClientTimeout(total=timeout_s)) as resp:
                        http_code = int(resp.status)
                        raw = await resp.json()
                code = raw.get("code", 999)
                if code == 0:
                    _API_DYNAMIC_INTERVAL = max(0.0, _API_DYNAMIC_INTERVAL * 0.98)
                    r = {"msg": raw.get("msg", ""), "code": 0, "data": raw.get("data", {}),
                         "request_id": raw.get("request_id", "")}
                    _log(api_url, biz_data, r, duration_ms=int((time.monotonic() - started) * 1000), http_status=http_code)
                    return r
                if _is_retryable(raw):
                    _API_DYNAMIC_INTERVAL = min(max(_API_DYNAMIC_INTERVAL * 1.6, 0.0), 5.0)
                    params["timestamp"] = _ts()
                    params.pop("sign", None)
                    params["sign"] = _sign(params)
                    if code in (190, 199, 429):
                        await asyncio.sleep(10.0)
                    continue
                r = {"msg": raw.get("msg", ""), "code": code, "data": raw.get("data", {}),
                     "request_id": raw.get("request_id", "")}
                _log(api_url, biz_data, r, duration_ms=int((time.monotonic() - started) * 1000), http_status=http_code)
                return r
            except (asyncio.TimeoutError, TimeoutError, aiohttp.ClientConnectionError):
                await asyncio.sleep(10.0)
                continue

    async def page_retry(api_url, biz_data):
        while True:
            r = await opt_call(api_url, biz_data)
            if r.get("code") == 0:
                return r
            if not _is_retryable(r):
                return r
            await asyncio.sleep(0)

    jst_api.jst_api_call = opt_call
    jst_api.jst_api_call_with_page_retry = page_retry
    jst_api._is_retryable_payload = _is_retryable


def _patch_db():
    import db
    _orig = db.create_engine

    def patched(*a, **kw):
        kw.setdefault("pool_size", int(os.environ.get("JST_MYSQL_POOL_SIZE", "30")))
        kw.setdefault("max_overflow", int(os.environ.get("JST_MYSQL_MAX_OVERFLOW", "40")))
        return _orig(*a, **kw)

    db.create_engine = patched


def _patch_sync():
    """注入冷却期跳过 + 更新默认参数 + 包装 run_sync"""
    try:
        import jst_sync_service as svc
        from datetime import datetime, timedelta

        svc.INTER_SLICE_SLEEP = 0.0

        def _cooldown():
            return int(os.environ.get("JST_SYNC_COOLDOWN_SECONDS", "300"))

        def _should_skip(resource: str) -> bool:
            """双重跳过：冷却期内 或 游标已追上（数据已最新）"""
            from db import session_scope
            with session_scope() as s:
                cd = _cooldown()
                # 1. 冷却期：最近刚同步成功
                if cd > 0:
                    r = (s.query(svc.JstSyncCheckpoint)
                         .filter(svc.JstSyncCheckpoint.resource == resource,
                                 svc.JstSyncCheckpoint.last_success_at >= datetime.now() - timedelta(seconds=cd))
                         .first())
                    if r:
                        return True
                # 2. 游标已追上：cursor_datetime 接近当前，无新数据
                cs = int(os.environ.get("JST_SYNC_SKIP_SECONDS", "120"))
                if cs > 0:
                    r = (s.query(svc.JstSyncCheckpoint)
                         .filter(svc.JstSyncCheckpoint.resource == resource,
                                 svc.JstSyncCheckpoint.cursor_datetime >= datetime.now() - timedelta(seconds=cs))
                         .first())
                    if r:
                        return True
            return False

        svc._get_sync_cooldown_seconds = _cooldown
        svc._should_skip_sync = _should_skip

        # 慢资源信号量：游标落后>30天的只允许2个同时跑
        _slow_sem = asyncio.Semaphore(2)

        # 包装 run_sync：先检查冷却期
        _orig_run_sync = svc.run_sync

        async def run_sync_wrapped(resource: str, payload: dict):
            r = (resource or "").strip().lower()
            # 检查是否为慢资源，需获取慢信号量
            is_slow = False
            try:
                from db import session_scope
                with session_scope() as s:
                    cp = (s.query(svc.JstSyncCheckpoint)
                          .filter(svc.JstSyncCheckpoint.resource == r)
                          .first())
                    if cp and cp.cursor_datetime:
                        age = (datetime.now() - cp.cursor_datetime).days
                        is_slow = age > 30
                    elif cp and not cp.cursor_datetime:
                        is_slow = True  # 从未同步过
            except Exception:
                pass

            if _should_skip(r):
                return {
                    "ok": True, "resource": r, "skipped": True,
                    "reason": f"冷却期内（{_cooldown()}秒内已同步），跳过",
                    "row_count": 0, "api_call_count": 0,
                }
            # 慢资源限流：最多2个同时跑，其余等待
            if is_slow:
                async with _slow_sem:
                    return await _orig_run_sync(r, payload)
            return await _orig_run_sync(r, payload)

        svc.run_sync = run_sync_wrapped

    except Exception:
        pass

    # 补丁 aggregate_bootstrap
    try:
        import aggregate_bootstrap as ab
        ab.INTER_PAGE_SLEEP = 0.0
        ab.INTER_SLICE_SLEEP = 0.01
        for cfg in ab.AGGREGATE_RESOURCES.values():
            cfg["page_size"] = 500
            cfg["max_pages_per_slice"] = 5000
    except Exception:
        pass


apply()
