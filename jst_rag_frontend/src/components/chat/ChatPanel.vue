<script setup>
import { computed } from 'vue'
import { NButton, NCard } from 'naive-ui'
import ChatComposer from './ChatComposer.vue'
import ChatMessageList from './ChatMessageList.vue'

const props = defineProps({
  messages: {
    type: Array,
    default: () => [],
  },
  draft: {
    type: String,
    default: '',
  },
  activeChatMode: {
    type: String,
    default: 'auto',
  },
  isStreaming: {
    type: Boolean,
    default: false,
  },
  pendingQuote: {
    type: Object,
    default: null,
  },
  currentAssistantId: {
    type: String,
    default: '',
  },
  historyRestored: {
    type: Boolean,
    default: false,
  },
  restoredMessageCount: {
    type: Number,
    default: 0,
  },
  restoredAt: {
    type: Number,
    default: 0,
  },
})

const emit = defineEmits([
  'update:draft',
  'change-mode',
  'submit',
  'stop',
  'clear',
  'dismiss-history',
  'copy-user',
  'delete-user',
  'select-api',
  'quote-result',
  'clear-quote',
  'apply-mode-suggestion',
  'apply-mode-suggestion-send',
  'quick-prompt',
])

const clearDisabled = computed(() => props.isStreaming || !props.messages.length)
</script>

<template>
  <NCard class="chat-panel glass-card" :bordered="false">
    <template #header>
      <div class="panel-head">
        <div>
          <div class="panel-title">对话窗口</div>
          <div class="panel-sub">单轮回复会按过程逐步流式展开</div>
        </div>
        <NButton quaternary type="default" :disabled="clearDisabled" @click="emit('clear')">
          清除对话
        </NButton>
      </div>
    </template>

    <ChatMessageList
      :messages="messages"
      :is-streaming="isStreaming"
      :current-assistant-id="currentAssistantId"
      :history-restored="historyRestored"
      :restored-message-count="restoredMessageCount"
      :restored-at="restoredAt"
      @copy-user="(text) => emit('copy-user', text)"
      @dismiss-history="emit('dismiss-history')"
      @delete-user="(userId) => emit('delete-user', userId)"
      @select-api="(payload) => emit('select-api', payload)"
      @quote-result="(payload) => emit('quote-result', payload)"
      @apply-mode-suggestion="(mode, query) => emit('apply-mode-suggestion', mode, query)"
      @apply-mode-suggestion-send="(mode, query) => emit('apply-mode-suggestion-send', mode, query)"
      @quick-prompt="(prompt) => emit('quick-prompt', prompt)"
    />

    <ChatComposer
      :draft="draft"
      :active-chat-mode="activeChatMode"
      :is-streaming="isStreaming"
      :pending-quote="pendingQuote"
      @update:draft="(value) => emit('update:draft', value)"
      @change-mode="(mode) => emit('change-mode', mode)"
      @submit="emit('submit')"
      @stop="emit('stop')"
      @clear-quote="emit('clear-quote')"
    />
  </NCard>
</template>
