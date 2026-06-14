# -*- coding:utf-8 -*-
"""
后台定时同步调度器（架构核心：离线同步 + 增量推进 + 可观测进度）

实现架构文档定义的"数据同步层"后台运行能力：
- 按资源分级定时（高频 10-30min / 中频 1-2h / 低频 6-24h）
- 防重叠：同一资源同一时刻只允许一个同步任务运行
- 可观测：每资源记录 last_run / last_success / last_error / consecutive_failures
- 夜间校准：每日凌晨自动运行 reconcile，检测本地与远端数据一致性

使用方式：
    from sync_scheduler import SyncScheduler
    scheduler = SyncScheduler()
    scheduler.start()
    # ... app runs ...
    scheduler.stop()
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from config import SYNC_HOT_WINDOW_DAYS, SYNC_AGGREGATE_ENABLED, AGGREGATE_DAILY_HOUR

logger = logging.getLogger(__name__)


# ==================== 同步间隔配置（秒） ====================

SYNC_INTERVALS: dict[str, int] = {
    "inventory": 900,
    "pack_inventory": 1800,
    "inventory_count": 3600,
    "order": 36000,
    "order_archive": 86400,
    "order_action_log": 1800,
    "aftersale": 36000,
    "aftersale_archive": 86400,
    "aftersale_received": 1800,
    "outbound": 600,
    "outbound_archive": 86400,
    "purchaseout": 1800,
    "logistic": 1800,
    "logistic_archive": 86400,
    "purchasein": 1800,
    "purchase": 3600,
    "manufacture": 3600,
    "purchase_booking": 3600,
    "produced_batch": 3600,
    "allocate": 1800,
    "otherinout": 1800,
    "as_express_register": 3600,
    "cb_order": 3600,
    "cb_refund": 3600,
    "shop": 21600,
    "wms_partner": 21600,
    "company_user": 43200,
    "logistics_company": 43200,
    "drp_partner": 43200,
    "category": 43200,
    "sku": 21600,
    "item": 21600,
    "combine_sku": 21600,
    "skumap": 21600,
    "supplier": 43200,
    "supplier_sku": 43200,
    "bom": 43200,
    "sku_history_cost_price": 86400,
    "item_sku_up": 21600,
    "cb_channel": 21600,
    "cb_item_declare": 21600,
    "allocate_fee": 36000,
}

# 默认间隔（未在列表中明确定义的资源）
DEFAULT_SYNC_INTERVAL = 3600  # 1 hour

# 夜间校准时间 (24h制，小时)
RECONCILE_HOUR = 3  # 凌晨3点

# 连续失败熔断阈值
CIRCUIT_BREAKER_THRESHOLD = 10


@dataclass
class ResourceStatus:
    """单个资源的同步状态"""
    resource: str
    interval: int
    last_run: float | None = None           # 上次运行时间戳
    last_success: float | None = None        # 上次成功完成时间戳
    last_error: str = ""                     # 最近错误信息
    last_error_time: float | None = None     # 最近错误时间
    consecutive_failures: int = 0            # 连续失败次数
    running: bool = False                    # 是否正在运行
    total_runs: int = 0                      # 总运行次数
    total_successes: int = 0                 # 总成功次数
    total_failures: int = 0                  # 总失败次数
    paused: bool = False                     # 是否暂停


class SyncScheduler:
    """后台同步调度器"""

    def __init__(self, intervals: dict[str, int] | None = None):
        self._intervals = dict(intervals or SYNC_INTERVALS)
        self._status: dict[str, ResourceStatus] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._running = False
        self._started_at: float | None = None
        self._reconcile_task: asyncio.Task | None = None
        self._aggregate_task: asyncio.Task | None = None
        self._on_sync_complete: callable | None = None  # callback for external consumers
        # 聚合操作追踪
        self._aggregate_bootstrap_running = False
        self._aggregate_daily_running = False
        self._aggregate_cancel_event: asyncio.Event | None = None

    def get_aggregate_cancel_event(self) -> asyncio.Event:
        """获取或创建聚合操作取消事件"""
        if self._aggregate_cancel_event is None:
            self._aggregate_cancel_event = asyncio.Event()
        return self._aggregate_cancel_event

    def cancel_aggregates(self) -> int:
        """取消所有正在运行的聚合操作"""
        count = 0
        if self._aggregate_cancel_event and not self._aggregate_cancel_event.is_set():
            self._aggregate_cancel_event.set()
            count += 1
            logger.info("Aggregate cancel signal sent")
        # 重置事件以便后续使用
        self._aggregate_cancel_event = None
        self._aggregate_bootstrap_running = False
        self._aggregate_daily_running = False
        # cancel aggregate task if running
        if self._aggregate_task and not self._aggregate_task.done():
            self._aggregate_task.cancel()
            count += 1
        return count

    def aggregate_status(self) -> dict[str, bool]:
        return {
            "bootstrap_running": self._aggregate_bootstrap_running,
            "daily_running": self._aggregate_daily_running,
        }

    # ---- public API ----

    @property
    def running(self) -> bool:
        return self._running

    @property
    def started_at(self) -> float | None:
        return self._started_at

    def set_on_sync_complete(self, callback: callable) -> None:
        """注册同步完成回调，用于外部（如app.py）感知同步任务完成"""
        self._on_sync_complete = callback

    def get_interval(self, resource: str) -> int:
        return self._intervals.get(resource, DEFAULT_SYNC_INTERVAL)

    def set_interval(self, resource: str, seconds: int) -> None:
        self._intervals[resource] = seconds
        if resource in self._status:
            self._status[resource].interval = seconds

    def get_all_status(self) -> dict[str, dict[str, Any]]:
        """获取所有资源的同步状态摘要"""
        result = {}
        for resource, status in sorted(self._status.items()):
            result[resource] = {
                "interval": status.interval,
                "running": status.running,
                "paused": status.paused,
                "last_run": datetime.fromtimestamp(status.last_run).strftime("%Y-%m-%d %H:%M:%S") if status.last_run else None,
                "last_success": datetime.fromtimestamp(status.last_success).strftime("%Y-%m-%d %H:%M:%S") if status.last_success else None,
                "last_error": status.last_error[:200] if status.last_error else "",
                "consecutive_failures": status.consecutive_failures,
                "total_runs": status.total_runs,
                "total_successes": status.total_successes,
                "total_failures": status.total_failures,
            }
        return result

    def get_resource_status(self, resource: str) -> dict[str, Any] | None:
        status = self._status.get(resource)
        if status is None:
            return None
        return {
            "resource": status.resource,
            "interval": status.interval,
            "running": status.running,
            "paused": status.paused,
            "last_run": datetime.fromtimestamp(status.last_run).strftime("%Y-%m-%d %H:%M:%S") if status.last_run else None,
            "last_success": datetime.fromtimestamp(status.last_success).strftime("%Y-%m-%d %H:%M:%S") if status.last_success else None,
            "last_error": status.last_error[:500] if status.last_error else "",
            "consecutive_failures": status.consecutive_failures,
            "total_runs": status.total_runs,
            "total_successes": status.total_successes,
            "total_failures": status.total_failures,
        }

    def pause(self, resource: str) -> None:
        """暂停某资源的同步"""
        if resource in self._status:
            self._status[resource].paused = True
            logger.info("Sync paused for resource: %s", resource)

    def resume(self, resource: str) -> None:
        """恢复某资源的同步"""
        if resource in self._status:
            self._status[resource].paused = False
            self._status[resource].consecutive_failures = 0
            logger.info("Sync resumed for resource: %s", resource)

    def pause_all_running(self) -> int:
        """暂停所有正在运行的同步（同时设置 paused 标记）"""
        count = 0
        for resource, status in self._status.items():
            if status.running:
                status.paused = True
                count += 1
                logger.info("Force-paused running sync: %s", resource)
        return count

    def running_count(self) -> int:
        """返回当前正在运行的同步任务数"""
        return sum(1 for s in self._status.values() if s.running)

    def trigger_now(self, resource: str, force: bool = False) -> bool:
        """立即触发某资源的同步（异步，不等待）"""
        if resource not in self._status:
            return False
        task = self._tasks.get(resource)
        if task and not task.done():
            if force:
                task.cancel()
                logger.info("Force-cancelled old task for %s, creating new trigger", resource)
            else:
                logger.info("Sync already running for %s, skip manual trigger", resource)
                return False
        self._status[resource].paused = False
        self._status[resource].running = False
        self._status[resource].consecutive_failures = 0
        t = asyncio.create_task(self._run_sync_for_resource(resource))
        self._tasks[resource] = t
        return True

    async def start(self) -> None:
        """启动所有资源的定时同步循环 + 夜间校准 + 每日聚合更新"""
        if self._running:
            return
        self._running = True
        self._started_at = time.time()

        # 启动时清理历史僵尸 job
        try:
            from db import session_scope
            from sqlalchemy import text
            with session_scope() as s:
                s.execute(text("UPDATE t_jst_sync_job SET status='zombie', finished_at=NOW() WHERE status='running' AND TIMESTAMPDIFF(MINUTE, started_at, NOW()) > 10"))
                s.commit()
        except Exception:
            pass

        # 支持环境变量/配置 SYNC_ONLY 只同步指定资源
        from config import SYNC_ONLY as _cfg_only
        only = os.environ.get("JST_SYNC_ONLY", _cfg_only).strip()
        only_set = {r.strip() for r in only.split(",") if r.strip()} if only else None

        # 为每个资源配置一个独立的循环任务
        for resource, interval in sorted(self._intervals.items()):
            if only_set and resource not in only_set:
                continue  # 跳过不在白名单中的资源
            self._status[resource] = ResourceStatus(resource=resource, interval=interval)
            task = asyncio.create_task(self._resource_loop(resource))
            self._tasks[resource] = task

        logger.info("SyncScheduler starting with %d resources%s", len(self._tasks),
                    f" (filtered by JST_SYNC_ONLY={only})" if only else "")

        # 夜间校准循环
        self._reconcile_task = asyncio.create_task(self._reconcile_loop())

        # 每日聚合更新循环
        self._aggregate_task = asyncio.create_task(self._aggregate_daily_loop())

        logger.info("SyncScheduler started, %d resource loops + reconcile + aggregate loop", len(self._tasks))

    async def stop(self, grace_timeout: float = 30) -> None:
        """优雅停止所有同步循环"""
        if not self._running:
            return
        self._running = False
        logger.info("SyncScheduler stopping...")

        for resource, task in list(self._tasks.items()):
            task.cancel()
        if self._reconcile_task:
            self._reconcile_task.cancel()
        if self._aggregate_task:
            self._aggregate_task.cancel()

        all_tasks = list(self._tasks.values())
        if self._reconcile_task:
            all_tasks.append(self._reconcile_task)
        if self._aggregate_task:
            all_tasks.append(self._aggregate_task)

        await asyncio.wait(all_tasks, timeout=grace_timeout)
        logger.info("SyncScheduler stopped")

    # ---- internal ----

    async def _resource_loop(self, resource: str) -> None:
        """单个资源的无限循环：启动即运行 → 等待间隔 → 再运行"""
        status = self._status[resource]

        # 启动时立即执行首次同步（各资源错开 0-30s 避免同时请求）
        initial_jitter = hash(resource) % 30
        await asyncio.sleep(initial_jitter * 0.1)  # 0~3s 微错开

        first_run = True
        while self._running:
            try:
                if not status.paused and not status.running:
                    await self._run_sync_for_resource(resource)
                if first_run:
                    first_run = False
                await self._sleep_until_next(resource)
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Unexpected error in resource loop for %s", resource)
                await asyncio.sleep(60)

    async def _run_sync_for_resource(self, resource: str) -> None:
        """执行单个资源的单次同步"""
        status = self._status.get(resource)
        if status is None:
            return
        if status.running:
            return

        status.running = True
        status.last_run = time.time()
        status.total_runs += 1
        start = time.time()

        try:
            from jst_sync_service import run_sync

            result = await run_sync(resource, {})
            elapsed = time.time() - start

            status.last_success = time.time()
            status.consecutive_failures = 0
            status.total_successes += 1
            status.last_error = ""

            row_count = result.get("total_rows", result.get("row_count", 0)) if isinstance(result, dict) else 0
            logger.info(
                "Sync success [%s] duration=%.1fs rows=%s",
                resource, elapsed, row_count,
            )

            if self._on_sync_complete:
                try:
                    self._on_sync_complete(resource, result)
                except Exception:
                    logger.exception("on_sync_complete callback error for %s", resource)

        except asyncio.CancelledError:
            status.running = False
            raise
        except Exception:
            elapsed = time.time() - start
            status.consecutive_failures += 1
            status.total_failures += 1
            status.last_error = traceback.format_exc()
            status.last_error_time = time.time()
            logger.error(
                "Sync failed [%s] duration=%.1fs consecutive=%d: %s",
                resource, elapsed, status.consecutive_failures,
                str(status.last_error)[:300],
            )

            # 连续失败超过阈值则暂停该资源
            if status.consecutive_failures >= CIRCUIT_BREAKER_THRESHOLD:
                status.paused = True
                logger.warning(
                    "Circuit breaker tripped for %s after %d consecutive failures",
                    resource, status.consecutive_failures,
                )
        finally:
            status.running = False

    async def _sleep_until_next(self, resource: str) -> None:
        """等待到下一次同步时间，支持动态间隔"""
        status = self._status.get(resource)
        if status is None:
            return

        interval = status.interval
        # 连续失败时增加退避
        if status.consecutive_failures > 0:
            backoff = min(status.consecutive_failures * 60, 600)  # 最多退避10分钟
            interval = max(interval, backoff)

        sleep_seconds = interval
        # 分小段 sleep，以便能及时响应 stop
        check_interval = 10
        slept = 0
        while slept < sleep_seconds and self._running:
            await asyncio.sleep(min(check_interval, sleep_seconds - slept))
            slept += check_interval

    async def _reconcile_loop(self) -> None:
        """夜间校准循环：每天凌晨对低频资源做一次全量校准"""
        while self._running:
            try:
                now = datetime.now()
                # 计算下一个凌晨 RECONCILE_HOUR 点
                next_run = now.replace(hour=RECONCILE_HOUR, minute=0, second=0, microsecond=0)
                if next_run <= now:
                    next_run += timedelta(days=1)
                wait_seconds = (next_run - now).total_seconds()

                logger.info("Next reconcile scheduled at %s (in %.0f min)", next_run.isoformat(), wait_seconds / 60)

                # 分段等待
                while wait_seconds > 0 and self._running:
                    step = min(wait_seconds, 300)
                    await asyncio.sleep(step)
                    wait_seconds -= step

                if not self._running:
                    break

                logger.info("Starting nightly reconcile...")
                await self._do_reconcile()

            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Reconcile loop error")
                await asyncio.sleep(600)

    async def _aggregate_daily_loop(self) -> None:
        """每日聚合更新循环：每天凌晨从热镜像计算昨日统计写入聚合表"""
        if not SYNC_AGGREGATE_ENABLED:
            logger.info("Aggregate daily update disabled via config")
            return

        aggregate_resources = ["order", "aftersale", "outbound", "purchase", "inventory"]

        while self._running:
            try:
                now = datetime.now()
                # 计算下一个聚合更新时间
                next_run = now.replace(hour=AGGREGATE_DAILY_HOUR, minute=0, second=0, microsecond=0)
                if next_run <= now:
                    next_run += timedelta(days=1)
                wait_seconds = (next_run - now).total_seconds()
                logger.info("Next aggregate update at %s (in %.0f min)", next_run.isoformat(), wait_seconds / 60)

                # 分段等待
                while wait_seconds > 0 and self._running:
                    step = min(wait_seconds, 300)
                    await asyncio.sleep(step)
                    wait_seconds -= step

                if not self._running:
                    break

                self._aggregate_daily_running = True
                self._aggregate_cancel_event = asyncio.Event()
                logger.info("Starting daily aggregate update...")
                from aggregate_bootstrap import compute_daily_aggregate_from_mirror
                yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
                for resource in aggregate_resources:
                    if self._aggregate_cancel_event and self._aggregate_cancel_event.is_set():
                        logger.info("Daily aggregate cancelled")
                        break
                    try:
                        result = compute_daily_aggregate_from_mirror(resource, yesterday)
                        if result.get("ok"):
                            logger.info("Daily aggregate updated: %s rows=%s", resource, result.get("rows_affected"))
                        else:
                            logger.warning("Daily aggregate failed for %s: %s", resource, result.get("error"))
                    except Exception:
                        logger.exception("Daily aggregate error for %s", resource)
                    await asyncio.sleep(1)

                logger.info("Daily aggregate update complete")
                self._aggregate_daily_running = False

            except asyncio.CancelledError:
                self._aggregate_daily_running = False
                break
            except Exception:
                self._aggregate_daily_running = False
                logger.exception("Aggregate daily loop error")
                await asyncio.sleep(600)

    async def _do_reconcile(self) -> None:
        """执行夜间校准：对低频基础数据资源做全量刷新"""
        reconcile_resources = [
            "shop", "wms_partner", "company_user", "logistics_company",
            "sku", "item", "category", "combine_sku", "skumap",
            "supplier", "supplier_sku", "bom",
        ]
        for resource in reconcile_resources:
            if not self._running:
                break
            status = self._status.get(resource)
            if status and status.running:
                continue
            try:
                await self._run_sync_for_resource(resource)
            except Exception:
                logger.exception("Reconcile failed for %s", resource)
            await asyncio.sleep(5)  # 资源间短暂间隔

        logger.info("Nightly reconcile complete")


# ---- 便捷函数：直接启动调度器 ----

_scheduler: SyncScheduler | None = None


def get_scheduler() -> SyncScheduler:
    """获取全局调度器实例（单例）"""
    global _scheduler
    if _scheduler is None:
        _scheduler = SyncScheduler()
    return _scheduler


async def start_scheduler() -> None:
    """启动后台同步调度器"""
    sched = get_scheduler()
    if not sched.running:
        await sched.start()


async def stop_scheduler() -> None:
    """停止后台同步调度器"""
    sched = get_scheduler()
    if sched.running:
        await sched.stop()


def cancel_aggregate_operations() -> int:
    """取消所有正在运行的聚合操作（手动日聚合 + 聚合引导）"""
    sched = get_scheduler()
    return sched.cancel_aggregates()


def get_aggregate_operation_status() -> dict[str, bool]:
    """获取聚合操作的运行状态"""
    sched = get_scheduler()
    return sched.aggregate_status()


def pause_all_syncs() -> int:
    """暂停所有正在运行的同步"""
    sched = get_scheduler()
    return sched.pause_all_running()


def get_data_health_report() -> dict[str, Any]:
    """
    全局数据健康报告：聚合层 + 镜像层综合巡检。

    可在 app.py 中通过 /api/health/data 暴露。
    """
    from aggregate_query_service import get_all_aggregates_health
    from mirror_query_service import get_all_mirrors_health

    agg = get_all_aggregates_health()
    mir = get_all_mirrors_health()

    # 汇总判断
    agg_ok = agg.get("ok", False)
    mir_empty = bool(mir.get("empty_resources"))
    mir_stale = bool(mir.get("stale_resources"))

    if agg_ok and not mir_empty and not mir_stale:
        overall = "healthy"
    elif not agg_ok and mir_empty:
        overall = "bootstrapping"
    elif not agg_ok:
        overall = "degraded_aggregates"
    elif mir_stale:
        overall = "degraded_mirrors"
    else:
        overall = "degraded"

    return {
        "status": overall,
        "aggregates": agg,
        "mirrors": {
            "stale": mir.get("stale_resources", []),
            "empty": mir.get("empty_resources", []),
            "summary": mir.get("summary", ""),
        },
        "summary": f"aggregates={agg.get('status')}, mirrors={mir.get('summary')}",
    }
