<script setup>
import { computed } from 'vue'
import { NCard, NTag } from 'naive-ui'

const props = defineProps({
  compareInfo: {
    type: Object,
    default: null,
  },
  referenceInfo: {
    type: Object,
    default: null,
  },
})

const changedPreview = computed(() => (Array.isArray(props.compareInfo?.changed) ? props.compareInfo.changed.slice(0, 3) : []))
const addedPreview = computed(() => (Array.isArray(props.compareInfo?.added) ? props.compareInfo.added.slice(0, 5) : []))
const removedPreview = computed(() => (Array.isArray(props.compareInfo?.removed) ? props.compareInfo.removed.slice(0, 5) : []))
const compareStats = computed(() => {
  const info = props.compareInfo || {}
  return [
    Number.isFinite(props.referenceInfo?.comparison_result_id)
      ? { label: '对比基线', value: `#${props.referenceInfo.comparison_result_id}`, type: 'warning' }
      : null,
    Number.isFinite(info.previous_count) ? { label: '上一个结果', value: `${info.previous_count} 条`, type: 'default' } : null,
    Number.isFinite(info.current_count) ? { label: '当前结果', value: `${info.current_count} 条`, type: 'info' } : null,
    Number.isFinite(info.added_count) ? { label: '新增', value: `${info.added_count} 条`, type: 'success' } : null,
    Number.isFinite(info.removed_count) ? { label: '减少', value: `${info.removed_count} 条`, type: 'error' } : null,
    Number.isFinite(info.changed_count) ? { label: '变化', value: `${info.changed_count} 条`, type: 'warning' } : null,
  ].filter(Boolean)
})
</script>

<template>
  <NCard v-if="compareInfo && compareInfo.summary" size="small" class="notice-card compare-panel" :bordered="false">
    <div class="panel-title-row">
      <div>
        <div class="panel-title-text">对比</div>
      </div>
      <NTag v-if="compareInfo.key_field" size="small" type="warning" round>按 {{ compareInfo.key_field }} 比对</NTag>
    </div>
    <div v-if="compareStats.length" class="compare-stat-row">
      <NTag
        v-for="item in compareStats"
        :key="`${item.label}-${item.value}`"
        size="small"
        round
        :type="item.type || 'default'"
      >
        {{ item.label }} {{ item.value }}
      </NTag>
    </div>
    <div class="panel-summary">{{ compareInfo.summary }}</div>
    <div v-if="changedPreview.length" class="panel-section">
      <div class="panel-section-title">变更示例</div>
      <div v-for="item in changedPreview" :key="`changed-${item.key}`" class="panel-change-card">
        <div class="panel-change-title">{{ item.display_name || (compareInfo.key_field + '=' + item.key) }}</div>
        <div v-for="change in item.changes || []" :key="`${item.key}-${change.field}`" class="panel-change-line">
          {{ change.field }}: {{ change.previous || '空' }} -> {{ change.current || '空' }}
        </div>
      </div>
    </div>
    <div v-if="addedPreview.length" class="panel-section">
      <div class="panel-section-title">新增</div>
      <div class="panel-chip-row">
        <span v-for="item in addedPreview" :key="`added-${item.key}`" class="panel-chip" :title="`${compareInfo.key_field}=${item.key}`">{{ item.display_name || item.key }}</span>
      </div>
    </div>
    <div v-if="removedPreview.length" class="panel-section">
      <div class="panel-section-title">减少</div>
      <div class="panel-chip-row">
        <span v-for="item in removedPreview" :key="`removed-${item.key}`" class="panel-chip" :title="`${compareInfo.key_field}=${item.key}`">{{ item.display_name || item.key }}</span>
      </div>
    </div>
  </NCard>
</template>
