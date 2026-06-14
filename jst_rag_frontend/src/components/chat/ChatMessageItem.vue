<script setup>
import { computed } from 'vue'
import { NButton } from 'naive-ui'
import { getChatModeLabel } from '../../utils/chat'
import AssistantWorkflowCard from './AssistantWorkflowCard.vue'

const props = defineProps({
  message: {
    type: Object,
    required: true,
  },
  isStreaming: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits([
  'copy-user',
  'delete-user',
  'select-api',
  'quote-result',
  'apply-mode-suggestion',
  'apply-mode-suggestion-send',
  'quick-prompt',
])

const isUser = computed(() => props.message.role === 'user')
const modeLabel = computed(() => getChatModeLabel(props.message.mode || 'auto'))

const assistantQuoteTarget = computed(() => {
  if (isUser.value) return null
  const workflow = props.message.workflow || null
  if (!workflow || typeof workflow !== 'object') return null
  const links = Array.isArray(workflow.resultLinks) ? workflow.resultLinks : []
  const primary = links.find((item) => item?.relation_type === 'primary') || links.find((item) => item?.api_result_id) || null
  const quotedApiResultId = workflow.linkedApiResultId
    || workflow.resultReference?.active_result_id
    || primary?.api_result_id
    || null
  if (!quotedApiResultId) return null
  return {
    quoted_message_id: workflow.backendMessageId || null,
    quoted_api_result_id: quotedApiResultId,
    api_path: primary?.api_path || workflow.resultReference?.api_path || '',
    tool_name: primary?.tool_name || workflow.resultReference?.tool_name || '',
    row_count: workflow.resultReference?.row_count || primary?.row_count || 0,
  }
})
</script>

<template>
  <div :class="['message', message.role]">
    <template v-if="isUser">
      <div class="bubble user-bubble">
        <div class="user-message-meta">
          <span class="user-mode-badge">{{ modeLabel }}</span>
          <span v-if="message.quotedReference?.api_result_id" class="user-mode-badge">
            #{{ message.quotedReference.api_result_id }}
          </span>
        </div>
        <div class="message-body">{{ message.text }}</div>
        <div class="msg-actions">
          <NButton size="tiny" quaternary @click="emit('copy-user', message.text)">复制</NButton>
          <NButton size="tiny" quaternary type="error" @click="emit('delete-user', message.id)">移除当前展示</NButton>
        </div>
      </div>
      <div class="avatar user-avatar">你</div>
    </template>

    <template v-else>
      <div class="avatar">AI</div>
      <div class="bubble assistant-bubble assistant-card">
        <div class="role">助手</div>
        <div v-if="assistantQuoteTarget" class="msg-actions">
          <NButton size="tiny" quaternary @click="emit('quote-result', assistantQuoteTarget)">基于这条结果追问</NButton>
        </div>
        <AssistantWorkflowCard
          :message-id="message.id"
          :workflow="message.workflow"
          :is-streaming="isStreaming"
          @select-api="(payload) => emit('select-api', payload)"
          @quote-result="(payload) => emit('quote-result', payload)"
          @apply-mode-suggestion="(mode, query) => emit('apply-mode-suggestion', mode, query)"
          @apply-mode-suggestion-send="(mode, query) => emit('apply-mode-suggestion-send', mode, query)"
          @quick-prompt="(prompt) => emit('quick-prompt', prompt)"
        />
      </div>
    </template>
  </div>
</template>
