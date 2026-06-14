<script setup>
import { NButton, NCard } from 'naive-ui'
import { getChatModeLabel } from '../../../utils/chat'

const props = defineProps({
  promptText: {
    type: String,
    default: '',
  },
  originalQuery: {
    type: String,
    default: '',
  },
  suggestedMode: {
    type: String,
    default: 'api',
  },
})

const emit = defineEmits(['apply-mode-suggestion', 'apply-mode-suggestion-send'])
const tipText = `点击后会自动切换到底部的“${getChatModeLabel(props.suggestedMode)}”模式，并把这句原问题带回下方输入框。`
const selectionHint = props.suggestedMode === 'api'
  ? '如果随后还要选择接口，请优先从候选卡片中点击“选择这个接口”，这样会把选中的接口信息一并带回后端。'
  : ''
</script>

<template>
  <NCard class="notice-card mode-suggestion-notice" :bordered="false">
    <div class="notice-stack">
      <span class="notice-chip mode-suggestion-chip">建议切换模式</span>
      <div v-if="promptText" class="summary-note">{{ promptText }}</div>
      <div class="mode-suggestion-query notice-query-panel">当前问题：{{ originalQuery }}</div>
      <div class="mode-suggestion-actions">
        <NButton class="notice-action-btn primary" type="primary" @click="emit('apply-mode-suggestion', suggestedMode, originalQuery)">
          切换到 {{ getChatModeLabel(suggestedMode) }}
        </NButton>
        <NButton class="notice-action-btn secondary" secondary type="primary" @click="emit('apply-mode-suggestion-send', suggestedMode, originalQuery)">
          切换并发送
        </NButton>
      </div>
      <div class="mode-suggestion-tip">
        {{ tipText }}
        <template v-if="selectionHint"><br>{{ selectionHint }}</template>
      </div>
    </div>
  </NCard>
</template>
