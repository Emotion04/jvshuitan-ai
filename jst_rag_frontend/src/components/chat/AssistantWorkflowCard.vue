<script setup>
import { computed, ref } from 'vue'
import { useMessage } from 'naive-ui'
import { useChatStore } from '../../stores/chat'
import { CHAT_ROUTE_TYPES, buildResultQueryTraceSummary, getChatModeLabel, isNonEmptyObject } from '../../utils/chat'
import { renderMarkdown } from '../../utils/markdown'
import ApiSelectionNotice from './notice/ApiSelectionNotice.vue'
import MissingParamsNotice from './notice/MissingParamsNotice.vue'
import ModeSuggestionNotice from './notice/ModeSuggestionNotice.vue'
import NoMatchNotice from './notice/NoMatchNotice.vue'
import ResultQueryTraceNotice from './notice/ResultQueryTraceNotice.vue'
import ResultCompareCard from './ResultCompareCard.vue'
import ResultReferencePanel from './ResultReferencePanel.vue'
import ResultTableCard from './table/ResultTableCard.vue'

const props = defineProps({
  messageId: {
    type: String,
    required: true,
  },
  workflow: {
    type: Object,
    required: true,
  },
  isStreaming: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['select-api', 'quote-result', 'apply-mode-suggestion', 'apply-mode-suggestion-send', 'quick-prompt'])
const store = useChatStore()
const metaExpanded = ref(false)
const message = useMessage()

const visibleStep = computed(() => props.workflow.viewStep || props.workflow.currentStep || 1)
const isChatRoute = computed(() => CHAT_ROUTE_TYPES.has(props.workflow.routeType))
const stepItems = computed(() => [1, 2, 3].map((step) => ({
  step,
  label: props.workflow.labels?.[step] || `步骤 ${step}`,
})))
const stepTitle = computed(() => props.workflow.labels?.[visibleStep.value] || `步骤 ${visibleStep.value}`)
const latestToolCall = computed(() => {
  const list = Array.isArray(props.workflow.toolCalls) ? props.workflow.toolCalls : []
  return list.length ? list[list.length - 1] : null
})
const primaryResultLink = computed(() => {
  const links = Array.isArray(props.workflow.resultLinks) ? props.workflow.resultLinks : []
  return links.find((item) => item?.relation_type === 'primary') || links.find((item) => item?.api_result_id) || null
})
const hasResultReference = computed(() => !!(props.workflow.resultReference && Object.keys(props.workflow.resultReference).length))
const hasResultCompare = computed(() => !!(props.workflow.resultCompare && Object.keys(props.workflow.resultCompare).length))
const resultQueryTrace = computed(() => {
  const payload = props.workflow.renderPayload
  if (payload?.kind === 'table' && isNonEmptyObject(payload.resultQueryTrace)) {
    return payload.resultQueryTrace
  }
  if (payload?.kind === 'result-trace' && isNonEmptyObject(payload.trace)) {
    return payload.trace
  }
  return null
})
const hasStepRenderZone = computed(() => (
  visibleStep.value === 3 || (isChatRoute.value && !!props.workflow.renderPayload)
) && (props.workflow.renderPayload || hasResultReference.value || hasResultCompare.value))
const quoteTarget = computed(() => ({
  quoted_message_id: props.workflow.backendMessageId || null,
  quoted_api_result_id:
    props.workflow.linkedApiResultId
    || props.workflow.resultReference?.active_result_id
    || primaryResultLink.value?.api_result_id
    || null,
  api_path: latestToolCall.value?.api_path || props.workflow.resultReference?.api_path || primaryResultLink.value?.api_path || '',
  tool_name: latestToolCall.value?.name || props.workflow.resultReference?.tool_name || primaryResultLink.value?.tool_name || '',
  row_count: props.workflow.resultReference?.row_count || primaryResultLink.value?.row_count || 0,
}))
const renderKindText = computed(() => {
  const kind = props.workflow.renderPayload?.kind || ''
  if (kind === 'table') return '结构化表格'
  if (kind === 'api-selection') return '候选接口'
  if (kind === 'missing-params') return '待补参数'
  if (kind === 'mode-suggestion') return '模式建议'
  if (kind === 'no-match') return '无匹配接口'
  if (kind === 'result-trace') return '结果追问 Trace'
  return ''
})
const metaRows = computed(() => {
  const rows = [
    { label: '请求模式', value: getChatModeLabel(props.workflow.requestChatMode || 'auto') },
    { label: '执行链路', value: props.workflow.routeType || 'api_query' },
  ]
  if (props.workflow.dataSource) {
    const isLocal = props.workflow.dataSource === 'local_mirror'
    rows.push({
      label: '数据来源',
      value: isLocal ? '本地镜像' : '实时API',
      badge: isLocal ? 'local' : 'remote',
    })
  }
  if (renderKindText.value) {
    rows.push({ label: '渲染结果', value: renderKindText.value })
  }
  if (props.workflow.renderPayload?.kind === 'table') {
    const tableData = props.workflow.renderPayload?.tableData || {}
    rows.push({ label: '表格规模', value: `${(tableData.rows || []).length || 0} 行 / ${(tableData.headers || []).length || 0} 列` })
  }
  if (props.workflow.renderPayload?.kind === 'api-selection') {
    rows.push({ label: '候选数量', value: String((props.workflow.renderPayload?.candidates || []).length || 0) })
  }
  if (props.workflow.renderPayload?.kind === 'missing-params') {
    rows.push({ label: '待补参数', value: (props.workflow.renderPayload?.missingParams || []).map((item) => item.name).filter(Boolean).join('、') || '无' })
  }
  if (resultQueryTrace.value) {
    rows.push({ label: '追问识别', value: buildResultQueryTraceSummary(resultQueryTrace.value) || '已生成追问 trace' })
  }
  if (latestToolCall.value) {
    rows.push({ label: '工具函数', value: latestToolCall.value.name || '未知工具' })
    rows.push({ label: '接口路径', value: latestToolCall.value.api_path || '未知接口' })
    rows.push({ label: '调用次数', value: String((props.workflow.toolCalls || []).length) })
    rows.push({ label: '入参', pre: formatJson(latestToolCall.value.args || {}) })
    rows.push({ label: '返回摘要', pre: formatJson(summarizeResult(latestToolCall.value.result || {})) })
  }
  return rows.filter((item) => item.value || item.pre)
})

function setViewStep(step) {
  const next = visibleStep.value === step ? null : step
  store.setAssistantViewStep(props.messageId, next)
}

function isDone(step) {
  return step < (props.workflow.currentStep || 1)
}

function isActive(step) {
  return step === visibleStep.value
}

function isRunning(step) {
  return props.isStreaming && step === (props.workflow.currentStep || 1)
}

function stepContent(step) {
  return String(props.workflow.steps?.[step] || '').trim()
}

function stepHtml(step) {
  return renderMarkdown(stepContent(step))
}

function stepBodyClass(step) {
  return {
    'is-typing': isRunning(step),
    'typewriter-output': true,
  }
}

function formatJson(value) {
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value || '')
  }
}

function summarizeResult(result = {}) {
  if (!result || typeof result !== 'object') return result
  return {
    code: result.code,
    msg: result.msg || '',
    data: result.data || {},
  }
}

async function copyMetaBlock(value, label) {
  await navigator.clipboard.writeText(String(value || ''))
  message.success(`已复制${label}`)
}

function quoteThisResult() {
  if (!quoteTarget.value.quoted_api_result_id) return
  emit('quote-result', quoteTarget.value)
}
</script>

<template>
  <div class="workflow-card">
    <div class="progress-track">
      <template v-for="item in stepItems" :key="item.step">
        <button
          type="button"
          :class="['prog-step', { active: isActive(item.step), done: isDone(item.step), running: isRunning(item.step) }]"
          @click="setViewStep(item.step)"
        >
          <span class="prog-step-index">{{ item.step }}</span>
          <span>{{ item.label }}</span>
          <span v-if="isRunning(item.step)" class="typing-dots" aria-hidden="true">
            <span></span>
            <span></span>
            <span></span>
          </span>
        </button>
        <span v-if="item.step < 3" :class="['prog-arrow', { done: isDone(item.step + 1) || isRunning(item.step + 1) }]">→</span>
      </template>
      <div v-if="isStreaming" class="streaming-badge">
        输出中
        <span class="dot"></span>
        <span class="dot"></span>
        <span class="dot"></span>
      </div>
      <div v-if="workflow.dataSource" :class="['data-source-badge', workflow.dataSource === 'local_mirror' ? 'source-local' : 'source-remote']">
        <span class="source-dot"></span>
        {{ workflow.dataSource === 'local_mirror' ? '本地镜像' : '实时API' }}
      </div>
    </div>
    <div class="step-contents">
      <div class="step-content">
        <div class="step-content-head">
          <div class="step-content-title">
            <template v-if="workflow.renderPayload?.kind === 'table' && workflow.renderPayload.tableData?.analysis_overview?.total_rows">
              查询结果 · {{ workflow.renderPayload.tableData.analysis_overview.total_rows }} 条
              <span v-if="workflow.renderPayload.tableData.analysis_overview?.time_range" class="step-content-title-sub">
                · {{ workflow.renderPayload.tableData.analysis_overview.time_range }}
              </span>
            </template>
            <template v-else>当前查看：{{ stepTitle }}</template>
          </div>
          <div v-if="isRunning(visibleStep)" class="streaming-indicator">
            流式生成
            <span class="dot"></span>
            <span class="dot"></span>
            <span class="dot"></span>
          </div>
        </div>
        <!-- 表格结果：用 analysis_text 作为查询说明 -->
        <template v-if="workflow.renderPayload?.kind === 'table' && workflow.renderPayload.tableData?.analysis_text">
          <div class="query-desc">{{ workflow.renderPayload.tableData.analysis_text.split('\n\n')[0] }}</div>
        </template>
        <!-- 其他情况：展示原始步骤内容 -->
        <template v-else-if="visibleStep === 1 || visibleStep === 3 || isChatRoute">
          <div :class="['rich-content', stepBodyClass(visibleStep)]" v-html="stepHtml(visibleStep)"></div>
        </template>
        <template v-else>
          <div class="step-pre-shell">
            <pre :class="['step-pre', stepBodyClass(visibleStep)]">{{ stepContent(visibleStep) || workflow.defaults?.[visibleStep] }}</pre>
          </div>
        </template>
      </div>

      <div v-if="metaRows.length" data-role="meta-panel" class="step-meta-panel">
        <button type="button" :class="['meta-toggle', { open: metaExpanded }]" @click="metaExpanded = !metaExpanded">
          {{ metaExpanded ? '收起细节' : '展开细节' }}
        </button>
        <div v-if="metaExpanded" class="meta-body">
          <div v-for="item in metaRows" :key="`${item.label}-${item.value || item.pre}`" class="meta-row">
            <div class="meta-label-sm">{{ item.label }}</div>
            <div v-if="item.pre" class="meta-value">
                <div class="meta-code-card">
                  <div class="meta-code-toolbar">
                    <span class="meta-code-title">{{ item.label }}</span>
                    <button type="button" class="meta-copy-btn" @click="copyMetaBlock(item.pre, item.label)">复制</button>
                  </div>
                  <pre class="meta-pre">{{ item.pre }}</pre>
                </div>
            </div>
            <div v-else class="meta-value">
              <span v-if="item.badge" :class="['meta-badge', item.badge === 'local' ? 'badge-local' : 'badge-remote']">{{ item.value }}</span>
              <template v-else>{{ item.value }}</template>
            </div>
          </div>
        </div>
      </div>

      <div v-if="hasStepRenderZone" class="step-render-zone">
        <ResultReferencePanel
          v-if="hasResultReference"
          :reference-info="workflow.resultReference"
          :quote-target="quoteTarget"
          @quote-result="(payload) => emit('quote-result', payload)"
        />
        <ResultCompareCard
          v-if="hasResultCompare"
          :compare-info="workflow.resultCompare"
          :reference-info="workflow.resultReference"
        />
        <ResultTableCard
          v-if="workflow.renderPayload?.kind === 'table'"
          :table-data="workflow.renderPayload.tableData"
          :api-result="latestToolCall?.result || null"
          :quote-target="quoteTarget"
          :result-query-trace="workflow.renderPayload.resultQueryTrace || null"
          @quote-result="(payload) => emit('quote-result', payload)"
          @quick-prompt="(prompt) => emit('quick-prompt', prompt)"
        />
        <ResultQueryTraceNotice
          v-else-if="workflow.renderPayload?.kind === 'result-trace'"
          :trace="workflow.renderPayload.trace"
          :prompt-text="workflow.renderPayload.promptText"
        />
        <ApiSelectionNotice
          v-else-if="workflow.renderPayload?.kind === 'api-selection'"
          :prompt-text="workflow.renderPayload.promptText"
          :original-query="workflow.renderPayload.originalQuery"
          :candidates="workflow.renderPayload.candidates"
          @select-api="(payload) => emit('select-api', payload)"
        />
        <MissingParamsNotice
          v-else-if="workflow.renderPayload?.kind === 'missing-params'"
          :prompt-text="workflow.renderPayload.promptText"
          :missing-params="workflow.renderPayload.missingParams"
        />
        <ModeSuggestionNotice
          v-else-if="workflow.renderPayload?.kind === 'mode-suggestion'"
          :prompt-text="workflow.renderPayload.promptText"
          :original-query="workflow.renderPayload.originalQuery"
          :suggested-mode="workflow.renderPayload.suggestedMode"
          @apply-mode-suggestion="(mode, query) => emit('apply-mode-suggestion', mode, query)"
          @apply-mode-suggestion-send="(mode, query) => emit('apply-mode-suggestion-send', mode, query)"
        />
        <NoMatchNotice
          v-else-if="workflow.renderPayload?.kind === 'no-match'"
          :prompt-text="workflow.renderPayload.promptText"
        />
      </div>
    </div>
  </div>
</template>
