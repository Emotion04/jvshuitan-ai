<script setup>
import { ref, onMounted, onUnmounted, computed } from 'vue'
import { useMessage } from 'naive-ui'
import { fetchSyncStatus, pauseResource, resumeResource, triggerResource, bootstrapResource, fetchDriftReport, fetchDriftAll, fetchDashboard, fetchReportList, fetchReport, batchBootstrapAll, batchSyncAll, fetchBatchStatus, fetchRunningBatches, fetchHotWindowConfig, fetchAggregateProgress, bootstrapAggregateResource, bootstrapAllAggregates, triggerDailyAggregate, pauseAllSyncs, pauseAggregates, fetchAggregateStatus, connectSyncStream, fetchStartupBatchId, fetchLiveProgress } from '../services/adminApi'
import { useRouter } from 'vue-router'

const router = useRouter()
const message = useMessage()

const activeTab = ref('sync')
const loading = ref(false)

// Sync state
const syncStatus = ref({})
const pauseLoading = ref({})
const triggerLoading = ref({})

// Drift state
const driftReport = ref(null)
const driftAll = ref([])
const driftLoading = ref(false)

// Stats state
const dashboard = ref(null)
const reportList = ref({})
const reportResult = ref(null)
const reportLoading = ref(false)

// Batch sync state
const batchRunning = ref(false)
const batchMode = ref('')       // 'bootstrap' | 'sync'
const batchProgress = ref(null) // { batch_id, mode, total, completed, results: [{resource, status, rows, error}], total_rows }
let _batchTimer = null
let _liveTimer = null
let _sseSource = null
const sseConnected = ref(false)
const startupBatchActive = ref(false)
const liveRows = ref(0)
const liveInfo = ref('等待首次同步...')
const liveSample = ref('')

// Aggregate / Hot Window state (三层数据策略)
const hotWindowConfig = ref(null)
const aggregateProgress = ref([])
const aggBootstrapLoading = ref({})
const aggBatchRunning = ref(false)
const aggTabLoaded = ref(false)

const loadAggregateData = async () => {
  aggTabLoaded.value = true
  try {
    const [cfg, prog] = await Promise.all([fetchHotWindowConfig(), fetchAggregateProgress()])
    hotWindowConfig.value = cfg
    aggregateProgress.value = prog
  } catch (e) {
    message.error('加载数据分层配置失败')
  }
}

const doBootstrapAggregate = async (resource) => {
  aggBootstrapLoading.value[resource] = true
  try {
    const res = await bootstrapAggregateResource(resource)
    message.success(`已触发 ${resource} 聚合引导`)
    setTimeout(() => loadAggregateData(), 2000)
  } catch (e) {
    message.error(`聚合引导失败: ${e.message}`)
  } finally {
    aggBootstrapLoading.value[resource] = false
  }
}

const doBootstrapAllAggregates = async () => {
  aggBatchRunning.value = true
  try {
    const res = await bootstrapAllAggregates()
    message.success(`已触发全部聚合引导`)
    setTimeout(() => { aggBatchRunning.value = false; loadAggregateData() }, 3000)
  } catch (e) {
    message.error(`全部聚合引导失败: ${e.message}`)
    aggBatchRunning.value = false
  }
}

const doDailyAggregate = async () => {
  try {
    const res = await triggerDailyAggregate()
    message.success('每日聚合更新已触发')
    loadAggregateData()
  } catch (e) {
    message.error(`每日聚合失败: ${e.message}`)
  }
}

const doPauseAllSyncs = async () => {
  try {
    const res = await pauseAllSyncs()
    message.success(`已暂停 ${res.paused} 个同步任务`)
    loadSyncStatus()
  } catch (e) {
    message.error(`暂停失败: ${e.message}`)
  }
}

const doPauseAggregates = async () => {
  try {
    const res = await pauseAggregates()
    message.success('聚合操作已取消')
    loadAggregateData()
  } catch (e) {
    message.error(`取消失败: ${e.message}`)
  }
}

const aggStatusTag = (s) => {
  if (s === 'completed') return { label: '已完成', cls: 'agg-ok' }
  if (s === 'running') return { label: '引导中', cls: 'agg-running' }
  if (s === 'pending') return { label: '待引导', cls: 'agg-pending' }
  if (s === 'failed') return { label: '失败', cls: 'agg-fail' }
  return { label: s || '--', cls: '' }
}

// Helpers
const syncResources = computed(() => {
  return Object.entries(syncStatus.value).map(([name, info]) => ({ name, ...info }))
})

const syncNow = async (resource) => {
  triggerLoading.value[resource] = true
  try {
    await triggerResource(resource)
    message.success(`已触发 ${resource} 同步`)
    await loadSyncStatus()
  } catch (e) {
    message.error(`触发失败: ${e.message}`)
  } finally {
    triggerLoading.value[resource] = false
  }
}

const togglePause = async (resource, paused) => {
  pauseLoading.value[resource] = true
  try {
    if (paused) {
      await resumeResource(resource)
    } else {
      await pauseResource(resource)
    }
    message.success(paused ? `已恢复 ${resource}` : `已暂停 ${resource}`)
    await loadSyncStatus()
  } catch (e) {
    message.error(`操作失败: ${e.message}`)
  } finally {
    pauseLoading.value[resource] = false
  }
}

const doBootstrap = async (resource) => {
  triggerLoading.value[resource] = true
  try {
    await bootstrapResource(resource)
    message.success(`已触发 ${resource} 全量同步`)
  } catch (e) {
    message.error(`全量同步失败: ${e.message}`)
  } finally {
    triggerLoading.value[resource] = false
  }
}

const loadSyncStatus = async () => {
  loading.value = true
  try {
    syncStatus.value = await fetchSyncStatus()
  } catch (e) {
    message.error('加载同步状态失败')
  } finally {
    loading.value = false
  }
}

const resumeRunningBatch = async () => {
  // 恢复挂载前正在运行的批量任务，避免离开页面后回来进度丢失
  try {
    const batches = await fetchRunningBatches()
    if (batches.length > 0) {
      const b = batches[0]
      batchRunning.value = true
      batchMode.value = b.mode === 'bootstrap' ? '全量同步' : (b.mode === 'sync' ? '增量同步' : b.mode)
      batchProgress.value = {
        mode: batchMode.value,
        total: b.total,
        completed: b.completed,
        results: [],
      }
      _batchTimer = setInterval(() => pollBatchStatus(b.batch_id), 2000)
    }
  } catch (e) {
    // 静默失败，不影响主流程
  }
}

const startBatch = async (mode) => {
  if (batchRunning.value) return
  batchRunning.value = true
  batchMode.value = mode === 'bootstrap' ? '全量同步' : '增量同步'
  batchProgress.value = null
  try {
    const result = mode === 'bootstrap' ? await batchBootstrapAll() : await batchSyncAll()
    batchProgress.value = { mode: batchMode.value, total: 0, completed: 0, results: [] }
    if (result && result.batch_id) {
      _batchTimer = setInterval(() => pollBatchStatus(result.batch_id), 2000)
    }
  } catch (e) {
    message.error(`启动批量同步失败: ${e.message}`)
    batchRunning.value = false
    batchMode.value = ''
  }
}

const pollBatchStatus = async (batchId) => {
  try {
    const data = await fetchBatchStatus(batchId)
    batchProgress.value = {
      mode: batchMode.value,
      total: data.total,
      completed: data.completed,
      results: data.results || [],
      total_rows: data.total_rows || 0,
    }
    if (!data.running) {
      clearInterval(_batchTimer)
      _batchTimer = null
      batchRunning.value = false
      startupBatchActive.value = false
      message.success(`批量${batchMode.value}完成: ${data.completed}/${data.total}`)
      await loadSyncStatus()
    }
  } catch (e) {
    clearInterval(_batchTimer)
    _batchTimer = null
    batchRunning.value = false
    batchMode.value = ''
    startupBatchActive.value = false
    message.error(`查询批量状态失败: ${e.message}`)
  }
}

// ---- SSE 实时进度 ----

// 每个资源的实时状态: { resource: { status: 'pending'|'running'|'ok'|'error', rows: number } }
const resourceStatuses = ref({})
const resourceOrder = ref([])
const currentSyncing = ref('')
const completedCount = ref(0)
const totalCount = ref(0)
const totalRowsSynced = ref(0)
const batchLive = ref(false)  // true when showing the live SSE grid

function initResourceList(resources) {
  const map = {}
  resources.forEach(r => { map[r] = { status: 'pending', rows: 0 } })
  resourceStatuses.value = map
  resourceOrder.value = resources
}

function updateResourceStatus(resource, status, rows = 0) {
  const current = resourceStatuses.value[resource]
  if (current) {
    current.status = status
    if (rows > 0) current.rows = rows
  }
  resourceStatuses.value = { ...resourceStatuses.value } // trigger reactivity
}

const connectSSE = () => {
  if (_sseSource) return
  _sseSource = connectSyncStream((event) => {
    switch (event.type) {
      case 'scheduler_init':
        // 收到调度器全量状态，初始化资源网格
        if (event.resources && event.resources.length > 0 && resourceOrder.value.length === 0) {
          const resources = event.resources.map(r => r.resource)
          initResourceList(resources)
          totalCount.value = resources.length
          // 根据调度器状态设置初始状态（含行数）
          event.resources.forEach(r => {
            if (r.last_success) {
              updateResourceStatus(r.resource, 'ok', r.last_row_count || 0)
              completedCount.value++
              totalRowsSynced.value += (r.last_row_count || 0)
            } else if (r.running) {
              updateResourceStatus(r.resource, 'running', 0)
            }
          })
          batchLive.value = true
          batchRunning.value = true
        }
        break

      case 'scheduler_sync_done':
        // 单个资源同步完成
        updateResourceStatus(event.resource, event.status === 'ok' ? 'ok' : 'error', event.rows || 0)
        if (resourceStatuses.value[event.resource]?.status === 'ok') {
          completedCount.value = Object.values(resourceStatuses.value).filter(s => s.status === 'ok').length
        }
        totalRowsSynced.value += (event.rows || 0)
        // 检查是否全部完成
        if (completedCount.value >= totalCount.value && totalCount.value > 0) {
          batchRunning.value = false
          currentSyncing.value = ''
          message.success('全部同步完成: ' + completedCount.value + '/' + totalCount.value + '，共 ' + totalRowsSynced.value.toLocaleString() + ' 行')
          setTimeout(() => { batchLive.value = false; loadSyncStatus() }, 3000)
        }
        break

      case 'batch_start':
        batchRunning.value = true
        batchLive.value = true
        batchMode.value = event.mode === 'bootstrap' ? '全量同步' : '增量同步'
        startupBatchActive.value = true
        totalCount.value = event.total
        completedCount.value = 0
        totalRowsSynced.value = 0
        currentSyncing.value = ''
        initResourceList(event.resources || [])
        batchProgress.value = { mode: batchMode.value, total: event.total, completed: 0, total_rows: 0, results: [] }
        break

      case 'resource_start':
        currentSyncing.value = event.resource
        completedCount.value = event.completed
        totalRowsSynced.value = event.total_rows || 0
        updateResourceStatus(event.resource, 'running')
        if (!batchProgress.value) {
          batchProgress.value = { mode: batchMode.value || '增量同步', total: event.total, completed: event.completed, total_rows: 0, results: [] }
        } else {
          batchProgress.value.completed = event.completed
          batchProgress.value.total_rows = event.total_rows || 0
        }
        break

      case 'resource_done':
        completedCount.value = event.completed
        totalRowsSynced.value = event.total_rows || 0
        if (event.resource === currentSyncing.value) {
          currentSyncing.value = ''
        }
        updateResourceStatus(event.resource, event.status === 'ok' ? 'ok' : 'error', event.rows || 0)
        if (batchProgress.value) {
          batchProgress.value.completed = event.completed
          batchProgress.value.total_rows = event.total_rows || 0
          if (!batchProgress.value.results) batchProgress.value.results = []
          batchProgress.value.results.unshift({ resource: event.resource, status: event.status, rows: event.rows })
          if (batchProgress.value.results.length > 50) batchProgress.value.results = batchProgress.value.results.slice(0, 50)
        }
        break

      case 'batch_done':
        batchRunning.value = false
        startupBatchActive.value = false
        completedCount.value = event.completed
        totalRowsSynced.value = event.total_rows || 0
        currentSyncing.value = ''
        if (batchProgress.value) {
          batchProgress.value.completed = event.completed
          batchProgress.value.total_rows = event.total_rows || 0
        }
        message.success('同步完成: ' + event.completed + '/' + event.total + '，共 ' + (event.total_rows || 0).toLocaleString() + ' 行')
        setTimeout(() => { batchLive.value = false; loadSyncStatus() }, 3000)
        break

      case 'batch_resume':
        batchRunning.value = true
        batchLive.value = true
        batchMode.value = event.mode === 'bootstrap' ? '全量同步' : '增量同步'
        startupBatchActive.value = true
        totalCount.value = event.total
        completedCount.value = event.completed
        totalRowsSynced.value = event.total_rows || 0
        currentSyncing.value = event.current_resource || ''
        const results = event.results || []
        const map = {}
        results.forEach(r => {
          map[r.resource] = { status: r.status === 'ok' ? 'ok' : r.status === 'error' ? 'error' : 'running', rows: r.rows || 0 }
        })
        resourceStatuses.value = map
        resourceOrder.value = results.map(r => r.resource)
        batchProgress.value = { mode: batchMode.value, total: event.total, completed: event.completed, total_rows: event.total_rows || 0, results: [...results] }
        break
    }
  })
  sseConnected.value = true
}

// 定期轮询调度器状态，检测新的 "运行中" 资源
let _schedulerPollTimer = null
const startSchedulerPoll = () => {
  if (_schedulerPollTimer) return
  _schedulerPollTimer = setInterval(async () => {
    try {
      const data = await fetchSyncStatus()
      if (!data || resourceOrder.value.length === 0) return
      let hasRunning = false
      for (const [resName, resInfo] of Object.entries(data)) {
        const current = resourceStatuses.value[resName]
        if (!current) continue
        if (resInfo.running && current.status !== 'ok' && current.status !== 'error') {
          updateResourceStatus(resName, 'running', 0)
          currentSyncing.value = resName
          hasRunning = true
          batchRunning.value = true
          batchLive.value = true
        }
        if (resInfo.last_success && current.status === 'pending') {
          updateResourceStatus(resName, 'ok', current.rows || 0)
          completedCount.value = Object.values(resourceStatuses.value).filter(s => s.status === 'ok').length
        }
        // 也更新已有完成资源的行数（第一次 poll 时补数据）
        if (resInfo.last_success && current.status === 'ok' && (current.rows || 0) === 0) {
          // 行数未知，保持 0 即可（下次 scheduler_sync_done 会更新）
        }
      }
      if (!hasRunning && batchRunning.value && resourceOrder.value.length > 0) {
        // check if all are done
        const allDone = resourceOrder.value.every(r => {
          const s = resourceStatuses.value[r]?.status
          return s === 'ok' || s === 'error'
        })
        if (allDone && totalCount.value > 0) {
          batchRunning.value = false
          currentSyncing.value = ''
          message.success('全部同步完成: ' + completedCount.value + '/' + totalCount.value + '，共 ' + totalRowsSynced.value.toLocaleString() + ' 行')
          setTimeout(() => { batchLive.value = false; loadSyncStatus() }, 3000)
        }
      }
    } catch (e) {
      // silent
    }
  }, 2000)
}

const stopSchedulerPoll = () => {
  if (_schedulerPollTimer) {
    clearInterval(_schedulerPollTimer)
    _schedulerPollTimer = null
  }
}

const disconnectSSE = () => {
  if (_sseSource) {
    _sseSource.close()
    _sseSource = null
  }
  sseConnected.value = false
}

// 启动时检测是否有自动批量同步
const checkStartupBatch = async () => {
  try {
    const data = await fetchStartupBatchId()
    if (data.batch_id && data.running) {
      batchRunning.value = true
      batchMode.value = '增量同步'
      startupBatchActive.value = true
      totalCount.value = data.total || 0
      completedCount.value = data.completed || 0
    }
  } catch (e) {
    // 静默处理
  }
}

// 资源状态对应的 CSS class
function resourceStatusClass(status) {
  if (status === 'ok') return 'res-ok'
  if (status === 'running') return 'res-running'
  if (status === 'error') return 'res-error'
  return 'res-pending'
}

function resourceStatusLabel(status) {
  if (status === 'ok') return '完成'
  if (status === 'running') return '运行中'
  if (status === 'error') return '失败'
  return '等待中'
}

const loadDrift = async (resource) => {
  driftLoading.value = true
  try {
    if (resource) {
      driftReport.value = await fetchDriftReport(resource)
    } else {
      driftAll.value = await fetchDriftAll()
      driftReport.value = null
    }
  } catch (e) {
    message.error('加载漂移报告失败')
  } finally {
    driftLoading.value = false
  }
}

const loadDashboard = async () => {
  loading.value = true
  try {
    dashboard.value = await fetchDashboard()
  } catch (e) {
    message.error('加载面板数据失败')
  } finally {
    loading.value = false
  }
}

const loadReports = async () => {
  try {
    reportList.value = await fetchReportList()
  } catch (e) {
    message.error('加载报告列表失败')
  }
}

const runReport = async (name) => {
  reportLoading.value = true
  try {
    reportResult.value = await fetchReport(name)
  } catch (e) {
    message.error('运行报告失败')
  } finally {
    reportLoading.value = false
  }
}

const statusLabel = (s) => {
  if (s === 'ok') return '完成'
  if (s === 'running') return '运行中'
  if (s === 'failed') return '失败'
  if (s === 'error') return '错误'
  return s || '--'
}
const statusClass = (s) => {
  if (s === 'ok') return 'batch-ok'
  if (s === 'running') return 'batch-running'
  if (s === 'failed' || s === 'error') return 'batch-fail'
  return ''
}

const fmtTime = (t) => t || '--'
const fmtStatus = (s) => {
  if (s === null || s === undefined) return '--'
  if (s === true) return '🔴 有漂移'
  if (s === false) return '🟢 正常'
  return String(s)
}

onMounted(async () => {
  loadSyncStatus()
  loadReports()
  connectSSE()
  startSchedulerPoll()
  resumeRunningBatch()
  _liveTimer = setInterval(async () => {
    try {
      const d = await fetchLiveProgress()
      liveRows.value = d.total_rows || 0
      liveInfo.value = d.info || ''
      liveSample.value = d.sample || ''
    } catch(e) {}
  }, 1500)
})

onUnmounted(() => {
  if (_liveTimer) { clearInterval(_liveTimer); _liveTimer = null }
  if (_batchTimer) {
    clearInterval(_batchTimer)
    _batchTimer = null
  }
  disconnectSSE()
  stopSchedulerPoll()
})
</script>

<template>
  <div class="admin-dashboard">
    <div class="admin-header">
      <h2>管理后台</h2>
      <button class="back-btn" @click="router.push('/')">← 返回对话</button>
    </div>

    <div class="admin-tabs">
      <button :class="['tab-btn', { active: activeTab === 'sync' }]" @click="activeTab = 'sync'">同步状态</button>
      <button :class="['tab-btn', { active: activeTab === 'drift' }]" @click="activeTab = 'drift'; loadDrift()">漂移检测</button>
      <button :class="['tab-btn', { active: activeTab === 'stats' }]" @click="activeTab = 'stats'; loadDashboard(); loadReports()">数据报表</button>
      <button :class="['tab-btn', { active: activeTab === 'layer' }]" @click="activeTab = 'layer'; loadAggregateData()">数据分层</button>
    </div>

    <!-- Sync Status Tab -->
    <div v-if="activeTab === 'sync'" class="tab-content">
      <!-- 实时心跳 -->
      <div class="live-pulse">
        <span class="pulse-dot"></span>
        <span>总行数: <b>{{ liveRows.toLocaleString() }}</b></span>
        <span class="live-info">{{ liveInfo }}</span>
      </div>
      <div v-if="liveSample" class="live-sample">{{ liveSample }}</div>
      <div class="section-head">
        <h3>资源同步状态</h3>
        <div class="head-actions">
          <button class="batch-btn batch-full" @click="startBatch('bootstrap')" :disabled="loading || batchRunning">
            {{ batchRunning && batchMode === '全量同步' ? '全量同步中...' : '全部全量同步' }}
          </button>
          <button class="batch-btn batch-incr" @click="startBatch('sync')" :disabled="loading || batchRunning">
            {{ batchRunning && batchMode === '增量同步' ? '增量同步中...' : '全部增量同步' }}
          </button>
          <button class="batch-btn batch-pause" @click="doPauseAllSyncs">暂停全部</button>
          <button class="refresh-btn" @click="loadSyncStatus" :disabled="loading">刷新</button>
        </div>
      </div>

      <!-- Batch Progress - SSE real-time -->
      <div v-if="resourceOrder.length > 0 && batchLive" class="batch-panel batch-live">
        <!-- top summary bar -->
        <div class="batch-summary-bar">
          <span class="batch-summary-icon">🚀</span>
          <span class="batch-summary-text">{{ batchRunning ? '启动同步中' : '同步完成' }}</span>
          <span class="batch-summary-progress">{{ completedCount }} / {{ totalCount }}</span>
          <span class="batch-summary-current" v-if="currentSyncing && batchRunning">
            <span class="cur-dot"></span>当前: {{ currentSyncing }}
          </span>
          <span class="batch-summary-rows">{{ totalRowsSynced.toLocaleString() }} 行</span>
          <span v-if="batchRunning" class="batch-summary-spinner">⏳</span>
          <span v-else class="batch-summary-spinner">✅</span>
        </div>
        <!-- progress bar -->
        <div class="batch-bar-track">
          <div class="batch-bar-fill" :style="{ width: totalCount > 0 ? (completedCount / totalCount * 100) + '%' : '0%' }"></div>
        </div>
        <!-- per-resource status grid -->
        <div class="batch-resource-grid">
          <div
            v-for="res in resourceOrder"
            :key="res"
            class="batch-resource-row"
            :class="resourceStatusClass(resourceStatuses[res]?.status || 'pending')"
          >
            <span class="res-name">{{ res }}</span>
            <span class="res-status">{{ resourceStatusLabel(resourceStatuses[res]?.status || 'pending') }}</span>
            <span class="res-rows" v-if="(resourceStatuses[res]?.rows || 0) > 0">{{ (resourceStatuses[res]?.rows || 0).toLocaleString() }} 行</span>
          </div>
        </div>
      </div>

      <!-- Batch Progress - old (polling fallback when no SSE data) -->
      <div v-else-if="batchProgress" class="batch-panel" :class="{ 'batch-startup': startupBatchActive }">
        <div class="batch-header">
          <span class="batch-title">
            {{ startupBatchActive ? '🚀 启动同步中' : '批量' + batchProgress.mode + '进度' }}
          </span>
          <span class="batch-count">{{ batchProgress.completed }} / {{ batchProgress.total }}</span>
          <span class="batch-rows-total" v-if="batchProgress.total_rows > 0">{{ (batchProgress.total_rows || 0).toLocaleString() }} 行</span>
          <span class="batch-spinner" v-if="batchRunning">⏳</span>
          <span v-else class="batch-done">✅</span>
        </div>
        <div class="batch-bar-track">
          <div
            class="batch-bar-fill"
            :style="{ width: batchProgress.total > 0 ? (batchProgress.completed / batchProgress.total * 100) + '%' : '0%' }"
          ></div>
        </div>
        <div v-if="batchProgress.results && batchProgress.results.length" class="batch-results">
          <div
            v-for="r in batchProgress.results"
            :key="r.resource"
            class="batch-result-row"
          >
            <span class="batch-res-name">{{ r.resource }}</span>
            <span :class="['batch-res-status', statusClass(r.status)]">{{ statusLabel(r.status) }}</span>
            <span class="batch-res-rows" v-if="r.rows !== undefined && r.rows !== null">{{ r.rows }} 行</span>
            <span class="batch-res-error" v-if="r.error">{{ r.error }}</span>
          </div>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>资源</th>
              <th>状态</th>
              <th>间隔(s)</th>
              <th>上次运行</th>
              <th>上次成功</th>
              <th>连续失败</th>
              <th>最近错误</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in syncResources" :key="item.name">
              <td class="res-name">{{ item.name }}</td>
              <td>
                <span :class="['status-tag', item.running ? 'running' : (item.paused ? 'paused' : 'idle')]">
                  {{ item.running ? '运行中' : (item.paused ? '已暂停' : '空闲') }}
                </span>
              </td>
              <td>{{ item.interval }}</td>
              <td>{{ fmtTime(item.last_run) }}</td>
              <td>{{ fmtTime(item.last_success) }}</td>
              <td>
                <span :class="item.consecutive_failures > 0 ? 'text-danger' : ''">
                  {{ item.consecutive_failures }}
                </span>
              </td>
              <td class="err-cell">{{ (item.last_error || '').slice(0, 60) }}</td>
              <td class="action-cell">
                <button
                  class="mini-btn"
                  @click="syncNow(item.name)"
                  :disabled="triggerLoading[item.name] || item.running"
                >触发</button>
                <button
                  class="mini-btn"
                  @click="doBootstrap(item.name)"
                  :disabled="triggerLoading[item.name]"
                  title="全量同步"
                >全量</button>
                <button
                  :class="['mini-btn', item.paused ? 'btn-resume' : 'btn-pause']"
                  @click="togglePause(item.name, item.paused)"
                  :disabled="pauseLoading[item.name]"
                >{{ item.paused ? '恢复' : '暂停' }}</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Drift Tab -->
    <div v-if="activeTab === 'drift'" class="tab-content">
      <div class="section-head">
        <h3>数据漂移检测</h3>
        <div class="drift-actions">
          <button class="refresh-btn" @click="loadDrift()" :disabled="driftLoading">全部检测</button>
        </div>
      </div>

      <div v-if="driftLoading" class="loading-text">检测中...</div>

      <!-- Single resource drift -->
      <div v-if="driftReport" class="drift-card">
        <h4>{{ driftReport.resource }} 漂移报告</h4>
        <table class="drift-table">
          <tbody>
            <tr><td>表名</td><td>{{ driftReport.table }}</td></tr>
            <tr><td>本地行数</td><td>{{ driftReport.local_count }}</td></tr>
            <tr><td>远端总数</td><td>{{ driftReport.remote_total }}</td></tr>
            <tr><td>漂移比例</td><td>{{ driftReport.drift_ratio }}</td></tr>
            <tr><td>是否漂移</td><td>{{ fmtStatus(driftReport.drift_detected) }}</td></tr>
            <tr v-if="driftReport.bootstrap_result"><td>全量同步结果</td><td>{{ JSON.stringify(driftReport.bootstrap_result) }}</td></tr>
          </tbody>
        </table>
      </div>

      <!-- All resources drift -->
      <div v-if="driftAll.length" class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>资源</th>
              <th>本地行数</th>
              <th>远端总数</th>
              <th>漂移比例</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in driftAll" :key="item.resource">
              <td>{{ item.resource }}</td>
              <td>{{ item.local_count }}</td>
              <td>{{ item.remote_total }}</td>
              <td>{{ item.drift_ratio }}</td>
              <td>
                <span :class="item.drift_detected ? 'text-danger' : 'text-ok'">
                  {{ fmtStatus(item.drift_detected) }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Stats Tab -->
    <div v-if="activeTab === 'stats'" class="tab-content">
      <div class="stats-panels">
        <div class="stats-sidebar">
          <h4>预设报表</h4>
          <div v-if="reportList.reports" class="report-list">
            <button
              v-for="(info, name) in reportList.reports"
              :key="name"
              class="report-item"
              @click="runReport(name)"
              :title="info.description"
            >
              <span class="report-name">{{ info.name }}</span>
              <span class="report-desc">{{ info.description }}</span>
            </button>
          </div>
        </div>
        <div class="stats-main">
          <div v-if="dashboard" class="dashboard-card">
            <h4>业务概览</h4>
            <div class="dashboard-grid">
              <div v-for="(value, key) in dashboard.summary || dashboard" :key="key" class="dash-item">
                <span class="dash-value">{{ value }}</span>
                <span class="dash-label">{{ key }}</span>
              </div>
            </div>
          </div>

          <div v-if="reportResult" class="report-result">
            <h4>{{ reportResult.title || '报表结果' }}</h4>
            <p v-if="reportResult.summary" class="report-summary">{{ reportResult.summary }}</p>
            <div v-if="reportResult.data && reportResult.data.length" class="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th v-for="h in Object.keys(reportResult.data[0] || {})" :key="h">{{ h }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(row, i) in reportResult.data" :key="i">
                    <td v-for="h in Object.keys(reportResult.data[0] || {})" :key="h">{{ row[h] }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <div v-if="reportLoading" class="loading-text">运行中...</div>
        </div>
      </div>
    </div>
    <!-- 数据分层 Tab -->
    <div v-if="activeTab === 'layer'" class="tab-content">
      <div class="section-head">
        <h3>三层数据策略</h3>
        <div class="head-actions">
          <button class="batch-btn batch-incr" @click="doDailyAggregate">手动日聚合</button>
          <button class="batch-btn batch-full" @click="doBootstrapAllAggregates" :disabled="aggBatchRunning">
            {{ aggBatchRunning ? '引导中...' : '全部聚合引导' }}
          </button>
          <button class="batch-btn batch-pause" @click="doPauseAggregates">暂停</button>
        </div>
      </div>

      <!-- 热窗口配置 -->
      <div v-if="hotWindowConfig" class="hot-window-card">
        <h4>当前配置</h4>
        <div class="hot-window-grid">
          <div class="hw-item">
            <span class="hw-label">热窗口</span>
            <span class="hw-value">{{ hotWindowConfig.hot_window_days }} 天</span>
          </div>
          <div class="hw-item">
            <span class="hw-label">热数据起点</span>
            <span class="hw-value">{{ hotWindowConfig.hot_window_start }}</span>
          </div>
          <div class="hw-item">
            <span class="hw-label">聚合功能</span>
            <span class="hw-value">{{ hotWindowConfig.aggregate_enabled ? '已开启' : '已关闭' }}</span>
          </div>
          <div class="hw-item">
            <span class="hw-label">日聚合时间</span>
            <span class="hw-value">凌晨 {{ hotWindowConfig.aggregate_daily_hour }} 点</span>
          </div>
        </div>
        <div class="hw-divider">数据就绪状态</div>
        <div class="hw-ready-grid">
          <div v-for="(ready, res) in hotWindowConfig.aggregate_data_available" :key="res" class="hw-ready-item">
            <span class="hw-ready-name">{{ res }}</span>
            <span :class="ready ? 'hw-ready-ok' : 'hw-ready-no'">{{ ready ? '有数据' : '空' }}</span>
          </div>
        </div>
      </div>

      <!-- 聚合引导进度 -->
      <div class="section-head" style="margin-top: 20px;">
        <h4>聚合引导进度</h4>
      </div>
      <div v-if="!aggregateProgress.length" class="loading-text">
        {{ aggTabLoaded ? '暂无进度数据，点击"全部聚合引导"开始' : '加载中...' }}
      </div>
      <div v-else class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>资源</th>
              <th>状态</th>
              <th>进度</th>
              <th>最新日期</th>
              <th>聚合行数</th>
              <th>错误</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in aggregateProgress" :key="item.resource">
              <td class="res-name">{{ item.resource }}</td>
              <td>
                <span :class="['agg-tag', aggStatusTag(item.status).cls]">
                  {{ aggStatusTag(item.status).label }}
                </span>
              </td>
              <td>
                <div v-if="item.total_slices > 0" style="font-size:12px; color:#6b7280;">
                  {{ item.completed_slices }}/{{ item.total_slices }} 切片
                </div>
                <span v-else>--</span>
              </td>
              <td>{{ item.last_slice_date || '--' }}</td>
              <td>{{ item.total_rows || 0 }}</td>
              <td class="err-cell">{{ (item.error_msg || '').slice(0, 60) }}</td>
              <td>
                <button
                  class="mini-btn"
                  @click="doBootstrapAggregate(item.resource)"
                  :disabled="aggBootstrapLoading[item.resource] || item.status === 'running'"
                >{{ item.status === 'running' ? '进行中' : '引导' }}</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.admin-dashboard {
  max-width: 1200px;
  margin: 0 auto;
  padding: 24px;
}

.admin-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20px;
}

.admin-header h2 {
  margin: 0;
  font-size: 24px;
}

.back-btn {
  padding: 6px 16px;
  border: 1px solid #d1d5db;
  border-radius: 8px;
  background: #fff;
  cursor: pointer;
  font-size: 14px;
}

.admin-tabs {
  display: flex;
  gap: 4px;
  margin-bottom: 20px;
  border-bottom: 2px solid #e5e7eb;
}

.tab-btn {
  padding: 8px 20px;
  border: none;
  background: none;
  cursor: pointer;
  font-size: 14px;
  color: #6b7280;
  border-bottom: 2px solid transparent;
  margin-bottom: -2px;
}

.tab-btn.active {
  color: #2563eb;
  border-bottom-color: #2563eb;
  font-weight: 600;
}

.tab-content {
  min-height: 400px;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}

.section-head h3 {
  margin: 0;
}

.refresh-btn {
  padding: 6px 16px;
  border: 1px solid #d1d5db;
  border-radius: 8px;
  background: #fff;
  cursor: pointer;
  font-size: 13px;
}

.table-wrap {
  overflow-x: auto;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

th, td {
  padding: 8px 12px;
  text-align: left;
  border-bottom: 1px solid #f0f0f0;
}

th {
  background: #f9fafb;
  font-weight: 600;
  white-space: nowrap;
}

.res-name {
  font-weight: 600;
  color: #374151;
}

.status-tag {
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 11px;
  font-weight: 600;
}

.status-tag.running { background: #dbeafe; color: #1e40af; }
.status-tag.paused { background: #fee2e2; color: #991b1b; }
.status-tag.idle { background: #f3f4f6; color: #6b7280; }

.text-danger { color: #dc2626; font-weight: 600; }
.text-ok { color: #16a34a; }

.err-cell {
  max-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  color: #9ca3af;
}

.action-cell {
  display: flex;
  gap: 4px;
}

.mini-btn {
  padding: 3px 10px;
  border: 1px solid #d1d5db;
  border-radius: 6px;
  font-size: 12px;
  background: #fff;
  cursor: pointer;
  white-space: nowrap;
}

.mini-btn:hover:not(:disabled) { background: #f3f4f6; }
.mini-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-pause { color: #dc2626; }
.btn-resume { color: #16a34a; }

.drift-card {
  background: #f9fafb;
  padding: 16px;
  border-radius: 12px;
  margin-bottom: 20px;
}

.drift-table td { padding: 4px 12px; }
.drift-table td:first-child { font-weight: 600; }

.drift-actions { display: flex; gap: 8px; }

.loading-text {
  text-align: center;
  padding: 40px;
  color: #9ca3af;
}

.stats-panels {
  display: grid;
  grid-template-columns: 250px 1fr;
  gap: 24px;
}

.stats-sidebar {
  border-right: 1px solid #e5e7eb;
  padding-right: 16px;
}

.stats-sidebar h4 {
  margin: 0 0 12px 0;
}

.report-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.report-item {
  text-align: left;
  padding: 8px 12px;
  border: none;
  border-radius: 8px;
  background: none;
  cursor: pointer;
  font-size: 13px;
}

.report-item:hover { background: #f3f4f6; }

.report-name {
  display: block;
  font-weight: 600;
  color: #374151;
}

.report-desc {
  display: block;
  font-size: 12px;
  color: #9ca3af;
}

.dashboard-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 12px;
}

.dash-item {
  background: #f0f9ff;
  padding: 12px;
  border-radius: 12px;
  text-align: center;
}

.dash-value {
  display: block;
  font-size: 24px;
  font-weight: 700;
  color: #2563eb;
}

.dash-label {
  font-size: 12px;
  color: #6b7280;
}

.report-result { margin-top: 20px; }
.report-summary { color: #6b7280; margin: 8px 0; }

/* Batch sync */
.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.batch-btn {
  padding: 6px 14px;
  border: 1px solid #d1d5db;
  border-radius: 8px;
  cursor: pointer;
  font-size: 13px;
  font-weight: 500;
  white-space: nowrap;
  transition: all 0.15s;
}

.batch-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.batch-full {
  background: #fef3c7;
  color: #92400e;
  border-color: #fcd34d;
}

.batch-full:hover:not(:disabled) { background: #fde68a; }

.batch-incr {
  background: #dbeafe;
  color: #1e40af;
  border-color: #93c5fd;
}

.batch-incr:hover:not(:disabled) { background: #bfdbfe; }

.batch-pause {
  background: #fee2e2;
  color: #991b1b;
  border-color: #fecaca;
}
.batch-pause:hover:not(:disabled) { background: #fecaca; }

.batch-panel {
  background: #f9fafb;
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 16px;
  margin-bottom: 16px;
}

.batch-header {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 10px;
}

.batch-title {
  font-weight: 600;
  font-size: 14px;
  color: #374151;
}

.batch-count {
  font-size: 13px;
  color: #6b7280;
}

.batch-spinner {
  font-size: 16px;
}

.batch-done {
  font-size: 16px;
}

.batch-bar-track {
  height: 8px;
  background: #e5e7eb;
  border-radius: 4px;
  overflow: hidden;
  margin-bottom: 12px;
}

.batch-bar-fill {
  height: 100%;
  background: linear-gradient(90deg, #3b82f6, #2563eb);
  border-radius: 4px;
  transition: width 0.3s ease;
}

.batch-results {
  max-height: 240px;
  overflow-y: auto;
}

.batch-result-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 4px 0;
  font-size: 13px;
  border-bottom: 1px solid #f3f4f6;
}

.batch-result-row:last-child { border-bottom: none; }

.batch-res-name {
  font-weight: 500;
  min-width: 120px;
  color: #374151;
}

.batch-res-status {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 8px;
  font-size: 11px;
  font-weight: 600;
  min-width: 48px;
  text-align: center;
}

.batch-res-status.batch-ok { background: #dcfce7; color: #166534; }
.batch-res-status.batch-running { background: #dbeafe; color: #1e40af; }
.batch-res-status.batch-fail { background: #fee2e2; color: #991b1b; }

.batch-res-rows {
  color: #6b7280;
  font-size: 12px;
}

/* ── SSE live batch progress ── */
.batch-live {
  background: #f8fafc;
  border: 1px solid #d1d5db;
}

.batch-summary-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
  font-size: 14px;
}

.batch-summary-icon { font-size: 18px; }
.batch-summary-text { font-weight: 700; color: #1f2937; }
.batch-summary-progress {
  font-weight: 600; color: #3b82f6; background: #eff6ff;
  padding: 2px 10px; border-radius: 10px; font-size: 13px;
}
.batch-summary-current {
  color: #d97706; font-weight: 500; font-size: 13px;
  display: flex; align-items: center; gap: 4px;
}
.cur-dot {
  width: 8px; height: 8px; border-radius: 50%;
  background: #f59e0b; animation: pulse-dot 1s infinite;
}
@keyframes pulse-dot {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.3; }
}
.batch-summary-rows { font-weight: 600; color: #059669; margin-left: auto; }
.batch-summary-spinner { font-size: 18px; }

.batch-resource-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 4px;
  max-height: 400px;
  overflow-y: auto;
  margin-top: 8px;
}

.batch-resource-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 10px;
  border-radius: 6px;
  font-size: 13px;
  transition: background 0.2s;
}
.batch-resource-row.res-ok       { background: #f0fdf4; }
.batch-resource-row.res-running  { background: #fffbeb; }
.batch-resource-row.res-error    { background: #fef2f2; }
.batch-resource-row.res-pending  { background: #f9fafb; color: #9ca3af; }

.res-name {
  font-weight: 500; color: #374151; flex: 1;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.res-status {
  font-size: 11px; font-weight: 600; padding: 1px 6px; border-radius: 6px;
  white-space: nowrap;
}
.res-ok .res-status       { background: #bbf7d0; color: #166534; }
.res-running .res-status  { background: #fde68a; color: #92400e; }
.res-error .res-status    { background: #fecaca; color: #991b1b; }
.res-pending .res-status  { background: #e5e7eb; color: #6b7280; }

.res-rows {
  color: #6b7280; font-size: 11px; white-space: nowrap;
}
.res-ok .res-rows { color: #059669; font-weight: 500; }

.batch-res-error {
  color: #dc2626;
  font-size: 11px;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* Hot Window & Aggregate Layer */
.hot-window-card {
  background: linear-gradient(135deg, #eff6ff 0%, #f0f9ff 100%);
  border: 1px solid #bfdbfe;
  border-radius: 12px;
  padding: 20px;
  margin-bottom: 16px;
}

.hot-window-card h4 {
  margin: 0 0 12px 0;
  font-size: 15px;
  color: #1e40af;
}

.hot-window-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}

.hw-item {
  background: #fff;
  padding: 10px 14px;
  border-radius: 8px;
  border: 1px solid #e5e7eb;
}

.hw-label {
  display: block;
  font-size: 11px;
  color: #9ca3af;
  margin-bottom: 2px;
}

.hw-value {
  font-weight: 600;
  font-size: 14px;
  color: #374151;
}

.hw-divider {
  font-size: 12px;
  color: #6b7280;
  font-weight: 600;
  padding: 8px 0 6px;
  border-top: 1px solid #e5e7eb;
  margin-top: 4px;
}

.hw-ready-grid {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
}

.hw-ready-item {
  display: flex;
  align-items: center;
  gap: 6px;
  background: #fff;
  padding: 4px 12px;
  border-radius: 6px;
  border: 1px solid #e5e7eb;
}

.hw-ready-name {
  font-size: 13px;
  font-weight: 500;
  color: #374151;
}

.hw-ready-ok { color: #16a34a; font-weight: 600; font-size: 12px; }
.hw-ready-no { color: #9ca3af; font-size: 12px; }

.agg-tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 11px;
  font-weight: 600;
}

.agg-tag.agg-ok { background: #dcfce7; color: #166534; }
.agg-tag.agg-running { background: #dbeafe; color: #1e40af; }
.agg-tag.agg-pending { background: #f3f4f6; color: #6b7280; }
.agg-tag.agg-fail { background: #fee2e2; color: #991b1b; }

.live-pulse {
  display: flex; align-items: center; gap: 10px;
  padding: 8px 12px; margin-bottom: 8px;
  background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 8px;
  font-size: 12px; color: #374151;
}
.pulse-dot {
  width: 8px; height: 8px; border-radius: 50%; background: #22c55e;
  animation: pulse 1.5s ease infinite;
}
@keyframes pulse { 0%,100%{opacity:1} 50%{opacity:.3} }
.live-info { color: #6366f1; font-weight: 500; }
.live-sample {
  padding: 4px 12px; margin-bottom: 8px;
  font-size: 11px; color: #6b7280; font-family: monospace;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
</style>
