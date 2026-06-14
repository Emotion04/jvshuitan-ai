const API_BASE = (import.meta.env.VITE_API_BASE || '').replace(/\/$/, '')

function buildUrl(path) {
  return API_BASE ? `${API_BASE}${path}` : path
}

async function fetchJson(path) {
  const response = await fetch(buildUrl(path))
  if (!response.ok) throw new Error(`请求失败: ${response.status}`)
  return response.json()
}

async function postJson(path) {
  const response = await fetch(buildUrl(path), { method: 'POST' })
  if (!response.ok) throw new Error(`请求失败: ${response.status}`)
  return response.json()
}

// Sync control
export async function fetchSyncStatus() {
  const data = await fetchJson('/admin/scheduler/status')
  // API returns {running, started_at, resources: {name: {...}}}
  return data.resources || data
}

export async function pauseResource(resource) {
  return postJson(`/admin/scheduler/pause/${encodeURIComponent(resource)}`)
}

export async function resumeResource(resource) {
  return postJson(`/admin/scheduler/resume/${encodeURIComponent(resource)}`)
}

export async function triggerResource(resource) {
  return postJson(`/admin/scheduler/trigger/${encodeURIComponent(resource)}`)
}

export async function bootstrapResource(resource) {
  return postJson(`/admin/sync/bootstrap/${encodeURIComponent(resource)}`)
}

// Drift detection
export async function fetchDriftReport(resource) {
  return fetchJson(`/admin/sync/drift/${encodeURIComponent(resource)}`)
}

export async function fetchDriftAll() {
  const data = await fetchJson('/admin/sync/drift')
  // API returns {ok, items: [...], drift_any}
  return data.items || data
}

// Stats
export async function fetchDashboard() {
  return fetchJson('/admin/stats/dashboard')
}

export async function fetchReportList() {
  const data = await fetchJson('/admin/stats/reports')
  // API returns {reports: ["name1", "name2", ...]}
  // Convert list to object {name: {name, description}}
  const list = data.reports || []
  if (Array.isArray(list)) {
    const map = {}
    list.forEach(name => {
      map[name] = { name, description: name }
    })
    return { reports: map }
  }
  return data
}

export async function fetchReport(name) {
  return fetchJson(`/admin/stats/report/${encodeURIComponent(name)}`)
}

// Batch sync
export async function batchBootstrapAll() {
  return postJson('/admin/scheduler/bootstrap-all')
}

export async function batchSyncAll() {
  return postJson('/admin/scheduler/sync-all')
}

export async function fetchBatchStatus(batchId) {
  return fetchJson(`/admin/scheduler/batch-status/${encodeURIComponent(batchId)}`)
}

export async function fetchRunningBatches() {
  const data = await fetchJson('/admin/scheduler/batch-running')
  return data.batches || []
}

// Aggregate / Hot Window (三层数据策略)
export async function fetchHotWindowConfig() {
  return fetchJson('/admin/hot-window/config')
}

export async function fetchAggregateProgress() {
  const data = await fetchJson('/admin/aggregates/progress')
  return data.items || []
}

export async function bootstrapAggregateResource(resource) {
  return postJson(`/admin/aggregates/bootstrap/${encodeURIComponent(resource)}`)
}

export async function bootstrapAllAggregates() {
  return postJson('/admin/aggregates/bootstrap-all')
}

export async function triggerDailyAggregate(date) {
  const path = date ? `/admin/aggregates/daily?date=${encodeURIComponent(date)}` : '/admin/aggregates/daily'
  return postJson(path)
}

// SSE sync progress streaming
export function connectSyncStream(onEvent) {
  const url = buildUrl('/admin/sync/stream')
  const source = new EventSource(url)

  source.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data)
      onEvent(data)
    } catch (e) {
      // ignore parse errors (heartbeats, etc.)
    }
  }

  source.onerror = () => {
    // EventSource will auto-reconnect
  }

  return source
}

// Startup batch detection
export async function fetchStartupBatchId() {
  return fetchJson('/admin/sync/startup-batch-id')
}

// Pause / cancel
export async function pauseAllSyncs() {
  return postJson('/admin/scheduler/pause-all')
}

export async function pauseAggregates() {
  return postJson('/admin/aggregates/pause')
}

export async function fetchAggregateStatus() {
  return fetchJson('/admin/aggregates/status')
}

export async function fetchLiveProgress() {
  return fetchJson('/admin/sync/live')
}
