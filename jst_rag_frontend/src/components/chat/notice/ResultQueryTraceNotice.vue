<script setup>
import { computed } from 'vue'
import { buildResultQueryTraceSummary, formatStructuredJson, isNonEmptyObject } from '../../../utils/chat'

const props = defineProps({
  trace: {
    type: Object,
    default: null,
  },
  promptText: {
    type: String,
    default: '',
  },
})

const normalizedTrace = computed(() => (isNonEmptyObject(props.trace) ? props.trace : null))
const traceSummary = computed(() => buildResultQueryTraceSummary(normalizedTrace.value) || '已识别当前追问的字段、筛选和引用结果。')
const traceText = computed(() => formatStructuredJson(normalizedTrace.value) || '')
const compactSummary = computed(() => {
  if (!normalizedTrace.value) return ''
  const parts = []
  if (normalizedTrace.value.operation) {
    parts.push(`操作：${normalizedTrace.value.operation}`)
  }
  if (normalizedTrace.value.matched_field) {
    parts.push(`字段：${normalizedTrace.value.matched_field}`)
  }
  if (typeof normalizedTrace.value.filtered_rows === 'number' && normalizedTrace.value.filtered_rows >= 0) {
    parts.push(`命中 ${normalizedTrace.value.filtered_rows} 行`)
  }
  return parts.join(' · ')
})
</script>

<template>
  <div v-if="normalizedTrace" class="notice-stack">
    <div class="trace-note">
      <div class="trace-head">
        <span class="trace-chip">追问识别</span>
        <div v-if="compactSummary" class="trace-inline-meta">{{ compactSummary }}</div>
      </div>
      <div v-if="normalizedTrace.query" class="trace-text">问题：{{ normalizedTrace.query }}</div>
      <div class="trace-subtle">{{ traceSummary }}</div>
      <details v-if="traceText" class="schema-viewer">
        <summary>查看明细</summary>
        <pre class="meta-pre">{{ traceText }}</pre>
      </details>
    </div>
  </div>
</template>
