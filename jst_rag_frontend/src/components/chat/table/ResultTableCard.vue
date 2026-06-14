<script setup>
import { computed, ref } from 'vue'
import { useMessage } from 'naive-ui'
import { NButton, NCard, NInput, NInputNumber } from 'naive-ui'
import { exportRowsToXlsx, exportTableRowsToImage } from '../../../utils/file'
import { buildResultQueryTraceSummary, formatStructuredJson, isNonEmptyObject } from '../../../utils/chat'

const props = defineProps({
  tableData: {
    type: Object,
    default: null,
  },
  apiResult: {
    type: Object,
    default: null,
  },
  quoteTarget: {
    type: Object,
    default: null,
  },
  resultQueryTrace: {
    type: Object,
    default: null,
  },
})
const emit = defineEmits(['quote-result', 'quick-prompt'])

const query = ref('')
const page = ref(1)
const pageSize = ref(10)
const pageSizeCustomDraft = ref('')
const analysisOpen = ref(true)
const collapsed = ref(false)
const message = useMessage()

const headers = computed(() => Array.isArray(props.tableData?.headers) ? props.tableData.headers : [])
const columnKeys = computed(() => {
  const keys = props.tableData?.column_keys
  if (Array.isArray(keys) && keys.length === headers.value.length) return keys
  return headers.value  // 兼容旧模式：headers 本身就是 key
})
const rows = computed(() => Array.isArray(props.tableData?.rows) ? props.tableData.rows : [])
const normalizedResultQueryTrace = computed(() => (isNonEmptyObject(props.resultQueryTrace) ? props.resultQueryTrace : null))
const resultQueryTraceSummary = computed(() => buildResultQueryTraceSummary(normalizedResultQueryTrace.value) || '已记录本次结果追问的识别 trace。')
const resultQueryTraceText = computed(() => formatStructuredJson(normalizedResultQueryTrace.value) || '')
const toolbarTitle = computed(() => normalizedResultQueryTrace.value ? '结果追问结果集' : '查询结果集')
const toolbarEmptyHint = computed(() => (!rows.value.length ? '当前结果为空，可尝试更换筛选条件或重新查询。' : ''))
const toolbarStatsText = computed(() => {
  if (!rows.value.length) return ''
  if (query.value.trim()) {
    return `筛选得 ${filteredRows.value.length} 条，当前展示 ${visibleStart.value}-${visibleEnd.value} 条。`
  }
  return `共 ${rows.value.length} 条记录，当前展示 ${visibleStart.value}-${visibleEnd.value} 条。`
})

const filteredRows = computed(() => {
  const keyword = query.value.trim().toLowerCase()
  if (!keyword) return rows.value
  return rows.value.filter((row) => Object.values(row || {}).some((value) => String(value || '').toLowerCase().includes(keyword)))
})

const totalPages = computed(() => Math.max(1, Math.ceil(filteredRows.value.length / pageSize.value)))
const visibleStart = computed(() => filteredRows.value.length ? (Math.min(page.value, totalPages.value) - 1) * pageSize.value + 1 : 0)
const visibleEnd = computed(() => filteredRows.value.length ? Math.min(visibleStart.value + pageSize.value - 1, filteredRows.value.length) : 0)
const pagedRows = computed(() => {
  const current = Math.min(page.value, totalPages.value)
  const start = (current - 1) * pageSize.value
  return filteredRows.value.slice(start, start + pageSize.value)
})
const imageExportHint = computed(() => filteredRows.value.length > 200
  ? `当前筛选结果共 ${filteredRows.value.length} 行，导出全部图片前会先二次确认。`
  : '图片导出会按当前筛选结果生成，可直接分享给业务同学查看。')
const pageSizeOptions = [10, 20, 50, 100]
const analysisText = computed(() => {
  const raw = props.tableData?.analysis_text
  if (typeof raw === 'string' && raw.trim()) return raw.trim()
  if (typeof props.tableData?.analysis === 'string' && props.tableData.analysis.trim()) {
    return props.tableData.analysis.trim()
  }
  return ''
})
const analysisItems = computed(() => {
  const primary = Array.isArray(props.tableData?.analysis_insights) ? props.tableData.analysis_insights : []
  const legacy = Array.isArray(props.tableData?.analysis) ? props.tableData.analysis : []
  const items = primary.length ? primary : legacy
  return items
    .map((item) => String(item || '').trim())
    .filter(Boolean)
    .filter((item, index, list) => list.indexOf(item) === index)
})
const analysisParagraphs = computed(() => analysisText.value
  .split(/\n{2,}/)
  .map((item) => item.trim())
  .filter(Boolean))
const hasAnalysis = computed(() => Boolean(analysisParagraphs.value.length || analysisItems.value.length))
const analysisOverview = computed(() => props.tableData?.analysis_overview || null)
const analysisAmount = computed(() => props.tableData?.analysis_amount || null)
const analysisSuggestions = computed(() => Array.isArray(props.tableData?.analysis_suggestions) ? props.tableData.analysis_suggestions : [])

function sendSuggestion(prompt) {
  if (!prompt) return
  emit('quick-prompt', prompt)
}

function highlightInsight(text) {
  // 用 <strong> 包裹数字和关键值
  return String(text || '')
    .replace(/(\d[\d,.]*\s*(?:条|笔|元|%|倍|家|万))/g, '<em class="hl-num">$1</em>')
    .replace(/「([^」]+)」/g, '<b class="hl-key">$1</b>')
    .replace(/(\d+\.\d+倍)/g, '<em class="hl-num">$1</em>')
}

function formatCell(value) {
  if (value === null || value === undefined) return ''
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

function resetPage() {
  page.value = 1
}

function handlePageSizeUpdate(value) {
  pageSize.value = value
  pageSizeCustomDraft.value = pageSizeOptions.includes(value) ? '' : String(value)
  resetPage()
}

function toggleCollapsed() {
  collapsed.value = !collapsed.value
}

function setPresetPageSize(value) {
  handlePageSizeUpdate(Number(value) || 10)
}

function applyCustomPageSize() {
  const nextValue = Math.max(1, Number(pageSizeCustomDraft.value) || pageSize.value)
  handlePageSizeUpdate(nextValue)
}

function goPrevPage() {
  if (page.value <= 1) return
  page.value -= 1
}

function goNextPage() {
  if (page.value >= totalPages.value) return
  page.value += 1
}

function exportCurrentXlsx() {
  exportRowsToXlsx(headers.value, pagedRows.value, 'current_page', columnKeys.value)
  message.success('已导出当前页 XLSX')
}

function exportAllXlsx() {
  exportRowsToXlsx(headers.value, filteredRows.value, 'all_data', columnKeys.value)
  message.success('已导出全部 XLSX')
}

async function exportImage(scope = 'current_page') {
  const exportingAll = scope === 'all_data'
  const exportRows = exportingAll ? filteredRows.value : pagedRows.value
  if (exportingAll && filteredRows.value.length > 200) {
    const ok = window.confirm(`当前共有 ${filteredRows.value.length} 行，导出图片可能较慢。仍继续吗？`)
    if (!ok) return
  }
  try {
    await exportTableRowsToImage(headers.value, exportRows, scope, columnKeys.value)
    message.success(exportingAll ? '已开始导出全部图片' : '已开始导出当前页图片')
  } catch {
    message.error('导出图片失败，请重试')
  }
}
</script>

<template>
  <NCard class="notice-card table-card" :bordered="false">
    <div class="table-card-inner">
      <div v-if="normalizedResultQueryTrace" class="trace-note">
        <span class="trace-chip">result_query_trace</span>
        <div v-if="normalizedResultQueryTrace.query" class="trace-text">追问内容：{{ normalizedResultQueryTrace.query }}</div>
        <div class="trace-text">{{ resultQueryTraceSummary }}</div>
        <details v-if="resultQueryTraceText" class="schema-viewer">
          <summary>查看追问 trace 明细</summary>
          <pre class="meta-pre">{{ resultQueryTraceText }}</pre>
        </details>
      </div>

      <div class="table-toolbar">
        <div class="table-toolbar-main">
          <div class="table-toolbar-copy">
            <div class="table-toolbar-title-row">
              <div class="table-toolbar-title">{{ toolbarTitle }}</div>
              <div class="table-toolbar-title-right">
                <span class="table-pill emphasis">第 {{ page }} / {{ totalPages }} 页</span>
                <span v-if="toolbarStatsText" class="table-pill">{{ toolbarStatsText }}</span>
              </div>
            </div>
            <div v-if="toolbarEmptyHint" class="table-toolbar-subtitle">{{ toolbarEmptyHint }}</div>
          </div>
        </div>
        <div class="table-toolbar-search-row">
          <NButton class="table-collapse-btn" size="small" quaternary @click="toggleCollapsed">
            {{ collapsed ? '展开结果区' : '折叠结果区' }}
          </NButton>
          <div class="table-search-wrap">
            <NInput
              v-model:value="query"
              class="table-search"
              placeholder="按任意字段筛选当前结果..."
              clearable
              @update:value="resetPage"
            />
          </div>
          <div class="table-toolbar-meta">
            <span class="table-pill">当前 {{ pagedRows.length }} 行</span>
            <span v-if="query" class="table-pill highlight">筛选得 {{ filteredRows.length }} 行</span>
            <span class="table-pill">共 {{ rows.length }} 行</span>
          </div>
        </div>
      </div>

      <div v-show="!collapsed" class="table-shell">
        <div class="table-wrap">
          <table class="result-table">
            <thead>
              <tr>
                <th class="row-number">#</th>
                <th v-for="header in headers" :key="header">{{ header }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, rowIndex) in pagedRows" :key="row.__row_key || rowIndex">
                <td class="row-number">{{ (page - 1) * pageSize + rowIndex + 1 }}</td>
                <td v-for="(header, colIdx) in headers" :key="header">
                  <span class="cell-text" :title="formatCell(row?.[columnKeys[colIdx]])">{{ formatCell(row?.[columnKeys[colIdx]]) }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <div v-show="!collapsed" class="table-footer">
      <div class="table-footer-left table-footer-panel table-footer-actions-panel">
        <span class="table-footer-label">结果操作</span>
        <div class="table-action-group table-action-column">
          <NButton class="table-tool-btn tool-primary" size="small" @click="exportCurrentXlsx">导出当前页到 Excel</NButton>
          <NButton class="table-tool-btn tool-secondary" size="small" @click="exportImage('current_page')">导出当前页为图片</NButton>
          <NButton class="table-tool-btn tool-primary" size="small" @click="exportAllXlsx">导出全部数据到 Excel</NButton>
          <NButton class="table-tool-btn tool-secondary" size="small" @click="exportImage('all_data')">导出全部数据为图片</NButton>
        </div>
      </div>

      <div class="table-footer-right table-footer-panel table-footer-pagination-panel">
        <div class="pagination">
          <div class="pagination-summary">
            <div class="pagination-meta">第 {{ page }} / {{ totalPages }} 页</div>
            <span class="table-footer-badge pagination-range-badge">显示 {{ visibleStart }}-{{ visibleEnd }} / {{ filteredRows.length }} 条</span>
          </div>
          <div class="pagination-actions">
            <span class="table-footer-label">分页设置</span>
            <div class="table-pager-group">
              <div class="page-size-presets">
                <NButton
                  v-for="size in pageSizeOptions"
                  :key="size"
                  :class="['page-btn', { active: pageSize === size }]"
                  size="tiny"
                  :type="pageSize === size ? 'primary' : 'default'"
                  quaternary
                  @click="setPresetPageSize(size)"
                >
                  {{ size }}/页
                </NButton>
              </div>
              <div class="page-size-custom-wrap">
                <NInputNumber
                  v-model:value="pageSizeCustomDraft"
                  class="page-size page-size-custom"
                  :min="1"
                  placeholder="自定义条数"
                />
                <NButton class="page-btn table-inline-btn" size="small" quaternary @click="applyCustomPageSize">设置</NButton>
              </div>
              <div class="pager-nav">
                <NButton class="page-btn" size="small" quaternary :disabled="page <= 1" @click="goPrevPage">上一页</NButton>
                <NButton class="page-btn" size="small" quaternary :disabled="page >= totalPages" @click="goNextPage">下一页</NButton>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
    <div class="table-export-hint">{{ imageExportHint }}</div>

    <!-- ═══════ 分析卡片（全新设计）═══════ -->
    <div v-if="hasAnalysis" class="analysis-card">
      <div class="analysis-title" @click="analysisOpen = !analysisOpen">
        <div class="analysis-title-left">
          <svg class="analysis-title-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20V10"/><path d="M18 20V4"/><path d="M6 20v-4"/></svg>
          <div class="analysis-title-copy">
            <span class="analysis-title-text">结果分析</span>
            <span v-if="analysisOverview" class="analysis-title-sub">
              {{ analysisOverview.total_rows }} 条记录
              <template v-if="analysisOverview.time_range"> · {{ analysisOverview.time_range }}</template>
              <template v-if="analysisAmount"> · 合计 {{ analysisAmount.total }}</template>
            </span>
          </div>
        </div>
        <span class="analysis-toggle">{{ analysisOpen ? '收起 ▲' : '展开分析 ▼' }}</span>
      </div>

      <div v-if="analysisOpen" class="analysis-body">
        <!-- 金额概览条 -->
        <div v-if="analysisAmount" class="amount-bar">
          <div class="amount-item">
            <span class="amount-label">合计金额</span>
            <span class="amount-value primary">{{ analysisAmount.total }}</span>
          </div>
          <div class="amount-divider"></div>
          <div class="amount-item">
            <span class="amount-label">均价</span>
            <span class="amount-value">{{ analysisAmount.avg }}</span>
          </div>
          <div class="amount-divider"></div>
          <div class="amount-item">
            <span class="amount-label">最高单笔</span>
            <span class="amount-value">{{ analysisAmount.max }}</span>
          </div>
        </div>

        <!-- 洞察列表 -->
        <div v-if="analysisItems.length" class="insight-list">
          <div
            v-for="(line, idx) in analysisItems"
            :key="idx"
            class="insight-item"
            :class="`insight-color-${(idx % 5) + 1}`"
          >
            <div class="insight-marker">
              <span class="insight-num">{{ idx + 1 }}</span>
            </div>
            <div class="insight-content">
              <span class="insight-text" v-html="highlightInsight(line)"></span>
            </div>
          </div>
        </div>

        <!-- 建议操作 -->
        <div v-if="analysisSuggestions.length" class="suggestion-bar">
          <span class="suggestion-label">你可以继续：</span>
          <button
            v-for="(s, idx) in analysisSuggestions"
            :key="idx"
            class="suggestion-chip"
            @click="sendSuggestion(s.prompt)"
          >
            {{ s.label }}
          </button>
        </div>
      </div>
    </div>
  </NCard>
</template>

<style scoped>
/* ═══════ 分析卡片 ═══════ */
.analysis-card {
  margin-top: 16px;
  border: 1px solid #e2e8f0;
  border-radius: 14px;
  background: #fff;
  overflow: hidden;
  box-shadow: 0 1px 3px rgba(0,0,0,.04);
}

.analysis-title {
  padding: 14px 20px;
  cursor: pointer;
  user-select: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border-bottom: 1px solid #f1f5f9;
  background: linear-gradient(135deg, #fafbff 0%, #f8fafc 100%);
}
.analysis-title:hover { background: #f1f5f9; }
.analysis-title-left {
  display: flex;
  align-items: center;
  gap: 10px;
}
.analysis-title-icon {
  width: 20px;
  height: 20px;
  color: #6366f1;
  flex-shrink: 0;
}
.analysis-title-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.analysis-title-text {
  font-size: 15px;
  font-weight: 700;
  color: #1e293b;
}
.analysis-title-sub {
  font-size: 12px;
  font-weight: 500;
  color: #94a3b8;
}
.analysis-toggle {
  font-size: 12px;
  font-weight: 500;
  color: #6366f1;
  white-space: nowrap;
}

.analysis-body {
  padding: 16px 20px 20px;
}

/* ── 金额概览条 ── */
.amount-bar {
  display: flex;
  align-items: center;
  gap: 0;
  padding: 14px 18px;
  background: linear-gradient(135deg, #eef2ff 0%, #faf5ff 100%);
  border-radius: 12px;
  margin-bottom: 16px;
}
.amount-item {
  flex: 1;
  text-align: center;
}
.amount-label {
  display: block;
  font-size: 11px;
  color: #94a3b8;
  font-weight: 500;
  margin-bottom: 2px;
}
.amount-value {
  font-size: 18px;
  font-weight: 700;
  color: #334155;
  font-variant-numeric: tabular-nums;
}
.amount-value.primary {
  color: #6366f1;
  font-size: 20px;
}
.amount-divider {
  width: 1px;
  height: 36px;
  background: #e2e8f0;
}

/* ── 洞察列表 ── */
.insight-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 16px;
}

.insight-item {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 12px 14px;
  border-radius: 10px;
  background: #f8fafc;
  transition: background .15s;
}
.insight-item:hover { background: #f1f5f9; }

.insight-color-1 { border-left: 3px solid #6366f1; }
.insight-color-2 { border-left: 3px solid #f59e0b; }
.insight-color-3 { border-left: 3px solid #10b981; }
.insight-color-4 { border-left: 3px solid #ef4444; }
.insight-color-5 { border-left: 3px solid #8b5cf6; }

.insight-marker {
  flex-shrink: 0;
  width: 26px;
  height: 26px;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-top: 1px;
}
.insight-color-1 .insight-marker { background: #eef2ff; }
.insight-color-2 .insight-marker { background: #fffbeb; }
.insight-color-3 .insight-marker { background: #ecfdf5; }
.insight-color-4 .insight-marker { background: #fef2f2; }
.insight-color-5 .insight-marker { background: #f5f3ff; }

.insight-num {
  font-size: 12px;
  font-weight: 700;
  color: inherit;
}
.insight-color-1 .insight-num { color: #6366f1; }
.insight-color-2 .insight-num { color: #d97706; }
.insight-color-3 .insight-num { color: #059669; }
.insight-color-4 .insight-num { color: #dc2626; }
.insight-color-5 .insight-num { color: #7c3aed; }

.insight-content {
  flex: 1;
  min-width: 0;
}
.insight-text {
  font-size: 13px;
  line-height: 1.65;
  color: #475569;
}
/* 高亮数字 */
.insight-text :deep(.hl-num) {
  font-weight: 700;
  color: #1e293b;
  font-style: normal;
  background: #f1f5f9;
  padding: 1px 5px;
  border-radius: 4px;
}
/* 高亮关键名称 */
.insight-text :deep(.hl-key) {
  font-weight: 600;
  color: #6366f1;
}

/* ── 建议操作 ── */
.suggestion-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 12px 0 0;
  border-top: 1px solid #f1f5f9;
}
.suggestion-label {
  font-size: 12px;
  font-weight: 600;
  color: #94a3b8;
  margin-right: 4px;
}
.suggestion-chip {
  padding: 5px 14px;
  border: 1px solid #e2e8f0;
  border-radius: 20px;
  background: #fff;
  font-size: 12px;
  font-weight: 500;
  color: #475569;
  cursor: pointer;
  transition: all .15s;
  white-space: nowrap;
}
.suggestion-chip:hover {
  border-color: #6366f1;
  color: #6366f1;
  background: #eef2ff;
}
</style>
