<script setup>
const props = defineProps({
  messageCount: {
    type: Number,
    default: 0,
  },
  sessionLabel: {
    type: String,
    default: '',
  },
  activeModeLabel: {
    type: String,
    default: '自动',
  },
  sessionOptions: {
    type: Array,
    default: () => [],
  },
  currentSessionId: {
    type: String,
    default: '',
  },
  sessionsLoading: {
    type: Boolean,
    default: false,
  },
  referenceState: {
    type: Object,
    default: null,
  },
})

const emit = defineEmits(['switch-session', 'refresh-sessions', 'delete-session', 'new-session'])

function onSessionChange(event) {
  emit('switch-session', event?.target?.value || '')
}
</script>

<template>
  <section class="hero-card glass-card">
    <div class="hero-copy">
      <h1>聚水潭 API 智能助手</h1>
      <p class="hero-lead">你可以直接像聊天一样提问，我会先理解你的意思，再决定是正常回复，还是帮你调用聚水潭 API。</p>
      <p class="hero-sub">支持闲聊、意图识别、参数补充、结果追问和结构化数据展示。</p>
      <div class="hero-meta">
        <span class="hero-chip">当前模式：{{ activeModeLabel }}</span>
        <span class="hero-chip">消息数：{{ messageCount }}</span>
        <span v-if="sessionLabel" class="hero-chip">会话：{{ sessionLabel }}</span>
        <span
          v-if="referenceState"
          class="hero-chip"
          :class="{
            'hero-chip--quoted': referenceState.type === 'quoted',
            'hero-chip--bound': referenceState.type === 'bound',
            'hero-chip--available': referenceState.type === 'available',
          }"
          :title="referenceState.hint"
        >
          {{ referenceState.label }}
        </span>
      </div>
      <div class="hero-session-tools">
        <select class="hero-session-select" :value="currentSessionId" @change="onSessionChange">
          <option value="">选择历史会话</option>
          <option v-for="item in sessionOptions" :key="item.value" :value="item.value">
            {{ item.label }}
          </option>
        </select>
        <button type="button" class="hero-action-btn" :disabled="sessionsLoading" @click="emit('refresh-sessions')">
          {{ sessionsLoading ? '刷新中...' : '刷新会话' }}
        </button>
        <button type="button" class="hero-action-btn danger" :disabled="!currentSessionId" @click="emit('delete-session', currentSessionId)">
          删除会话
        </button>
        <button type="button" class="hero-action-btn primary" @click="emit('new-session')">
          新会话
        </button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.hero-session-tools {
  display: flex;
  gap: 12px;
  align-items: center;
  flex-wrap: wrap;
  margin-top: 16px;
}

.hero-session-select {
  min-width: 280px;
  max-width: 420px;
  padding: 10px 12px;
  border-radius: 12px;
  border: 1px solid rgba(148, 163, 184, 0.35);
  background: rgba(15, 23, 42, 0.36);
  color: #e2e8f0;
}

.hero-action-btn {
  border: 1px solid rgba(148, 163, 184, 0.35);
  background: rgba(15, 23, 42, 0.36);
  color: #e2e8f0;
  border-radius: 12px;
  padding: 10px 14px;
  cursor: pointer;
}

.hero-action-btn.primary {
  background: rgba(59, 130, 246, 0.28);
  border-color: rgba(96, 165, 250, 0.45);
}

.hero-action-btn.danger {
  background: rgba(220, 38, 38, 0.22);
  border-color: rgba(248, 113, 113, 0.4);
}

.hero-action-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.hero-chip--quoted {
  background: rgba(59, 130, 246, 0.35);
  border-color: rgba(96, 165, 250, 0.6);
  color: #93c5fd;
}

.hero-chip--bound {
  background: rgba(16, 185, 129, 0.25);
  border-color: rgba(52, 211, 153, 0.5);
  color: #6ee7b7;
}

.hero-chip--available {
  background: rgba(245, 158, 11, 0.22);
  border-color: rgba(252, 211, 77, 0.45);
  color: #fcd34d;
}
</style>
