<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { NButton } from 'naive-ui'
import { DEFAULT_WELCOME_LINES } from '../../utils/constants'
import ChatMessageItem from './ChatMessageItem.vue'

const props = defineProps({
  messages: {
    type: Array,
    default: () => [],
  },
  isStreaming: {
    type: Boolean,
    default: false,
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
  'copy-user',
  'dismiss-history',
  'delete-user',
  'select-api',
  'quote-result',
  'apply-mode-suggestion',
  'apply-mode-suggestion-send',
  'quick-prompt',
])

const listRef = ref(null)
const hasAutoScrolledInitially = ref(false)

const restoredLabel = computed(() => {
  if (!props.restoredAt) return '刚刚'
  const delta = Date.now() - props.restoredAt
  if (delta < 60 * 1000) return '刚刚'
  if (delta < 60 * 60 * 1000) return `${Math.max(1, Math.round(delta / (60 * 1000)))} 分钟前`
  return `${Math.max(1, Math.round(delta / (60 * 60 * 1000)))} 小时前`
})

function isNearBottom() {
  const el = listRef.value
  if (!el) return true
  return el.scrollHeight - el.scrollTop - el.clientHeight < 60
}

async function scrollToBottom(force = false) {
  await nextTick()
  const el = listRef.value
  if (!el) return
  if (!force && !isNearBottom()) return
  el.scrollTop = el.scrollHeight
}

watch(
  () => props.messages,
  () => {
    const shouldStick = !hasAutoScrolledInitially.value || isNearBottom()
    const force = !hasAutoScrolledInitially.value
    if (shouldStick) {
      scrollToBottom(force)
    }
    if (force) {
      hasAutoScrolledInitially.value = true
    }
  },
  { deep: true, immediate: true },
)
</script>

<template>
  <div ref="listRef" class="chat-list">
    <div v-if="historyRestored && messages.length" class="history-restore-banner">
      <div>
        <div class="history-restore-title">已恢复本地会话</div>
        <div class="history-restore-desc">
          恢复了 {{ restoredMessageCount || messages.length }} 条消息，恢复时间 {{ restoredLabel }}。
        </div>
      </div>
      <NButton size="tiny" quaternary @click="emit('dismiss-history')">知道了</NButton>
    </div>

    <div v-if="!messages.length" class="message assistant">
      <div class="avatar">AI</div>
      <div class="bubble assistant-bubble">
        <div class="role">助手</div>
        <div class="message-body welcome-copy">
          <p v-for="line in DEFAULT_WELCOME_LINES" :key="line">{{ line }}</p>
        </div>
      </div>
    </div>

    <ChatMessageItem
      v-for="message in messages"
      :key="message.id"
      :message="message"
      :is-streaming="isStreaming && currentAssistantId === message.id"
      @copy-user="(text) => emit('copy-user', text)"
      @delete-user="(userId) => emit('delete-user', userId)"
      @select-api="(payload) => emit('select-api', payload)"
      @quote-result="(payload) => emit('quote-result', payload)"
      @apply-mode-suggestion="(mode, query) => emit('apply-mode-suggestion', mode, query)"
      @apply-mode-suggestion-send="(mode, query) => emit('apply-mode-suggestion-send', mode, query)"
      @quick-prompt="(prompt) => emit('quick-prompt', prompt)"
    />
  </div>
</template>
