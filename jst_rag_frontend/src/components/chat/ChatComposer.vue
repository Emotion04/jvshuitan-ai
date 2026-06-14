<script setup>
import { computed } from 'vue'
import { NButton, NInput } from 'naive-ui'
import { getChatModeHint } from '../../utils/chat'

const props = defineProps({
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
})

const emit = defineEmits(['update:draft', 'change-mode', 'submit', 'stop', 'clear-quote'])

const modeHint = computed(() => getChatModeHint(props.activeChatMode))
const submitDisabled = computed(() => !String(props.draft || '').trim() && !props.isStreaming)

function handleEnter(event) {
  if (event.shiftKey) return
  event.preventDefault()
  if (props.isStreaming) {
    emit('stop')
  } else {
    emit('submit')
  }
}
</script>

<template>
  <div class="composer-shell">
    <div class="composer-main">

      <div class="composer-input-row">
        <NInput
          class="composer-input"
        :value="draft"
        type="textarea"
        :autosize="{ minRows: 3, maxRows: 8 }"
        placeholder="输入你的问题，按 Enter 发送，Shift+Enter 换行"
        @update:value="(value) => emit('update:draft', value)"
        @keydown.enter="handleEnter"
        />
        <NButton :class="['composer-submit', { pause: isStreaming }]" type="primary" :disabled="submitDisabled" @click="isStreaming ? emit('stop') : emit('submit')">
          {{ isStreaming ? '暂停' : '发送' }}
        </NButton>
      </div>
      <div v-if="pendingQuote" class="composer-quote-bar">
        <div class="composer-quote-copy">
          正在引用结果
          <span v-if="pendingQuote.api_path">`{{ pendingQuote.api_path }}`</span>
          <span v-if="pendingQuote.row_count">，{{ pendingQuote.row_count }} 条</span>
        </div>
        <NButton size="tiny" quaternary @click="emit('clear-quote')">取消引用</NButton>
      </div>
    </div>
  </div>
</template>
