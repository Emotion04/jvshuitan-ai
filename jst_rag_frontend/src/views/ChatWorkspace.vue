<script setup>
import { computed, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import { useRouter } from 'vue-router'
import { useChatStore } from '../stores/chat'
import { useChatController } from '../composables/useChatController'
import ChatHeaderCard from '../components/chat/ChatHeaderCard.vue'
import ChatPanel from '../components/chat/ChatPanel.vue'
import { getChatModeLabel } from '../utils/chat'

const router = useRouter()
const store = useChatStore()
const { messages, draft, activeChatMode, isStreaming, currentAssistantId, pendingQuote, historyRestored, restoredMessageCount, restoredAt, sessionId, sessionSummaries, sessionsLoading } = storeToRefs(store)
const {
  submitDraft,
  stopStreaming,
  selectApiCandidate,
  quoteResult,
  applyModeSuggestion,
  applyModeSuggestionAndSend,
  handleQuickPrompt,
  copyUserMessage,
  deleteUserMessage,
  clearMessages,
  restoreSession,
  refreshSessions,
  deleteSession,
} = useChatController()

const activeModeLabel = computed(() => getChatModeLabel(activeChatMode.value))
const messageCount = computed(() => messages.value.length)
const sessionLabel = computed(() => {
  const value = String(sessionId.value || '').trim()
  return value ? value.slice(0, 8) : ''
})
const sessionOptions = computed(() => (
  Array.isArray(sessionSummaries.value) ? sessionSummaries.value : []
).map((item) => ({
  value: item.session_id,
  label: `${item.title || item.current_topic || item.session_id} (${item.message_count || 0}条)`,
})))

const referenceState = computed(() => {
  // 检查是否存在待引用的结果
  if (pendingQuote.value) {
    return { label: '引用中', type: 'quoted', hint: '已引用结果，追问将基于此结果' }
  }
  // 检查最后一个助手消息的结果引用状态
  const lastAssistant = [...messages.value].reverse().find((m) => m.role === 'assistant')
  if (lastAssistant?.workflow?.resultReference) {
    const ref = lastAssistant.workflow.resultReference
    if (ref.reference_mode === 'explicit_result' || ref.is_explicit_reference) {
      return { label: '已绑定结果', type: 'bound', hint: '追问将基于显式绑定的历史结果' }
    }
  }
  if (lastAssistant?.workflow?.linkedApiResultId) {
    return { label: '可追问结果', type: 'available', hint: '存在上一轮结果，可继续追问' }
  }
  return null
})

onMounted(() => {
  store.initialize()
})
</script>

<template>
  <div class="workspace-page">
    <div class="workspace-top">
      <ChatHeaderCard
        :message-count="messageCount"
        :session-label="sessionLabel"
        :active-mode-label="activeModeLabel"
        :session-options="sessionOptions"
        :current-session-id="sessionId"
        :sessions-loading="sessionsLoading"
        :reference-state="referenceState"
        @switch-session="restoreSession"
        @refresh-sessions="refreshSessions"
        @delete-session="deleteSession"
        @new-session="store.startNewSession"
      />
      <router-link to="/admin" class="admin-nav-link">管理</router-link>
    </div>
    <ChatPanel
      :messages="messages"
      :draft="draft"
      :active-chat-mode="activeChatMode"
      :is-streaming="isStreaming"
      :pending-quote="pendingQuote"
      :current-assistant-id="currentAssistantId"
      :history-restored="historyRestored"
      :restored-message-count="restoredMessageCount"
      :restored-at="restoredAt"
      @update:draft="store.setDraft"
      @change-mode="store.setChatMode"
      @submit="submitDraft"
      @stop="stopStreaming"
      @clear="clearMessages"
      @dismiss-history="store.dismissHistoryNotice"
      @copy-user="copyUserMessage"
      @delete-user="deleteUserMessage"
      @select-api="selectApiCandidate"
      @quote-result="quoteResult"
      @clear-quote="store.clearPendingQuote"
      @apply-mode-suggestion="applyModeSuggestion"
      @apply-mode-suggestion-send="applyModeSuggestionAndSend"
      @quick-prompt="handleQuickPrompt"
    />
  </div>
</template>
