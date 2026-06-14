<script setup>
import { computed } from 'vue'
import { NCard, NTag } from 'naive-ui'

const props = defineProps({
  promptText: {
    type: String,
    default: '',
  },
  missingParams: {
    type: Array,
    default: () => [],
  },
})

const paramItems = computed(() => props.missingParams || [])
</script>

<template>
  <NCard class="notice-card missing-params-notice" :bordered="false">
    <div class="notice-stack">
      <NTag round type="warning">待补参数</NTag>
      <div v-if="promptText" class="summary-note">{{ promptText }}</div>
      <div class="missing-param-list">
        <div v-for="item in paramItems" :key="item.name" class="missing-param-card">
          <div class="missing-param-top">
            <div class="missing-param-name"><code>{{ item.name }}</code></div>
            <NTag size="small" round type="warning">{{ item.type || 'string' }}</NTag>
          </div>
          <div class="missing-param-desc">{{ item.description || item.name }}</div>
        </div>
      </div>
      <div class="missing-param-tip">请直接在下方输入这些必填参数；未明确说明的非必填参数会按默认值处理。</div>
    </div>
  </NCard>
</template>
