<script setup>
import { NCard } from 'naive-ui'

defineProps({
  promptText: {
    type: String,
    default: '',
  },
})
</script>

<template>
  <NCard class="notice-card no-match-notice" :bordered="false">
    <div class="notice-stack">
      <span class="notice-chip no-match-chip">暂未命中接口</span>
      <div class="no-match-desc">{{ promptText }}</div>
    </div>
  </NCard>
</template>
