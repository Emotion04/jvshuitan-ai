<script setup>
import { computed, ref } from 'vue'
import { NTag } from 'naive-ui'

const props = defineProps({
  referenceInfo: { type: Object, default: null },
  quoteTarget: { type: Object, default: null },
})
defineEmits(['quote-result'])
const expanded = ref(false)

const info = computed(() => props.referenceInfo || {})

const summary = computed(() => {
  const parts = []
  if (info.value.active_result_id) parts.push(`结果 #${info.value.active_result_id}`)
  if (info.value.api_path) {
    const path = String(info.value.api_path).replace(/\n/g, ' ').slice(0, 80)
    parts.push(path)
  }
  if (Number.isFinite(info.value.row_count) && info.value.row_count > 0) parts.push(`${info.value.row_count} 条`)
  return parts.join(' · ')
})

const tags = computed(() => {
  const result = []
  const i = info.value
  if (i.active_result_id) result.push({ v: `结果 #${i.active_result_id}`, t: 'success' })
  if (i.quoted_api_result_id) result.push({ v: `引用 #${i.quoted_api_result_id}`, t: 'warning' })
  if (i.comparison_result_id) result.push({ v: `对比 #${i.comparison_result_id}`, t: 'error' })
  if (i.reference_mode === 'quoted' || i.reference_mode === 'explicit_result') result.push({ v: '已引用', t: 'info' })
  return result
})
</script>

<template>
  <div v-if="referenceInfo || quoteTarget" class="ref-mini-bar" @click="expanded = !expanded">
    <span class="ref-mini-text">{{ summary }}</span>
    <span class="ref-mini-arrow">{{ expanded ? '▲' : '▼' }}</span>
    <div v-if="expanded" class="ref-mini-popup" @click.stop>
      <NTag v-for="t in tags" :key="t.v" size="tiny" :type="t.type" round>{{ t.v }}</NTag>
    </div>
  </div>
</template>

<style scoped>
.ref-mini-bar {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 2px 10px; border-radius: 6px;
  background: #f1f5f9; font-size: 11px; color: #64748b;
  cursor: pointer; user-select: none; position: relative;
}
.ref-mini-bar:hover { background: #e2e8f0; }
.ref-mini-arrow { font-size: 8px; }
.ref-mini-popup {
  position: absolute; top: 100%; left: 0; margin-top: 4px;
  display: flex; gap: 4px; padding: 6px 8px;
  background: #fff; border-radius: 8px; box-shadow: 0 4px 16px rgba(0,0,0,.1);
  z-index: 10; white-space: nowrap;
}
</style>
