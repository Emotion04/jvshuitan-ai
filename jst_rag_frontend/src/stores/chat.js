import { defineStore } from 'pinia'
import { LEGACY_STORAGE_KEYS, STORAGE_KEYS } from '../utils/constants'
import { deleteSession, fetchSessionDetail, fetchSessionList } from '../services/chatApi'
import {
  applyWorkflowRoute,
  buildStep2DetailsFromFinal,
  buildMessageId,
  buildRequestId,
  createWorkflowState,
  isNonEmptyObject,
  normalizeChatMode,
  resolveTableData,
} from '../utils/chat'

let activeAbortController = null

function getStoredString(primaryKey, legacyKeys = []) {
  const currentValue = localStorage.getItem(primaryKey)
  if (currentValue) return currentValue

  for (const legacyKey of legacyKeys) {
    const legacyValue = localStorage.getItem(legacyKey)
    if (legacyValue) {
      localStorage.setItem(primaryKey, legacyValue)
      return legacyValue
    }
  }

  return ''
}

function getStoredMessages() {
  try {
    const raw = localStorage.getItem(STORAGE_KEYS.history)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

function normalizeStoredMessages(messages) {
  return (Array.isArray(messages) ? messages : [])
    .filter((item) => item && typeof item === 'object' && item.role)
    .map((item) => {
      if (item.role === 'assistant') {
        return {
          id: item.id || buildMessageId(),
          role: 'assistant',
          createdAt: item.createdAt || Date.now(),
          workflow: {
            ...createWorkflowState(item.workflow?.requestChatMode || 'auto'),
            ...(item.workflow || {}),
            steps: {
              ...createWorkflowState(item.workflow?.requestChatMode || 'auto').steps,
              ...(item.workflow?.steps || {}),
            },
            toolCalls: Array.isArray(item.workflow?.toolCalls) ? item.workflow.toolCalls : [],
          },
        }
      }

      return {
        id: item.id || buildMessageId(),
        role: 'user',
        text: String(item.text || ''),
        mode: normalizeChatMode(item.mode || 'auto'),
        quotedReference: item.quotedReference || null,
        createdAt: item.createdAt || Date.now(),
      }
    })
}

function parseStoredAnalysis(value) {
  if (Array.isArray(value)) return value
  if (typeof value !== 'string') return value
  const text = value.trim()
  if (!text) return ''
  try {
    return JSON.parse(text)
  } catch {
    return text
  }
}

function buildAssistantMessageFromBackend(item) {
  const routeType = item.route_type || 'api_query'
  const workflow = createWorkflowState('auto')
  applyWorkflowRoute(workflow, routeType)
  workflow.receivedFinalEvent = true
  workflow.backendMessageId = item.id || null
  workflow.linkedApiResultId = item.linked_api_result_id || item.api_result?.id || null
  workflow.resultLinks = Array.isArray(item.result_links) ? item.result_links : []
  workflow.resultReference = item.api_result?.payload?.result_reference || null
  workflow.resultCompare = item.api_result?.payload?.result_compare || null

  const apiCall = item.api_call || null
  const rawApiResult = item.api_result || null
  const apiResult = rawApiResult?.payload || rawApiResult || null
  const resultQueryTrace = isNonEmptyObject(apiResult?.result_query_trace) ? apiResult.result_query_trace : null
  const toolCalls = apiCall
    ? [{
      name: apiCall.tool_name || '',
      api_path: apiCall.api_path || '',
      args: apiCall.args || {},
      result: apiCall.result_summary || {},
    }]
    : []
  workflow.toolCalls = toolCalls

  const restoredTable = apiResult?.sample_rows?.length ? { headers: apiResult.headers || [], rows: apiResult.sample_rows || [] } : null
  const tableData = resolveTableData(apiResult?.table_data || restoredTable || null, item.content || '')
  const restoredAnalysis = parseStoredAnalysis(apiResult?.summary?.analysis)
  if (tableData) {
    if (!tableData.analysis_text && typeof restoredAnalysis === 'string' && restoredAnalysis.trim()) {
      tableData.analysis_text = restoredAnalysis.trim()
    }
    if ((!Array.isArray(tableData.analysis_insights) || !tableData.analysis_insights.length) && Array.isArray(restoredAnalysis) && restoredAnalysis.length) {
      tableData.analysis_insights = restoredAnalysis.map((entry) => String(entry || '').trim()).filter(Boolean)
      tableData.analysis = tableData.analysis_insights
    }
  }
  if (tableData) {
    workflow.renderPayload = {
      kind: 'table',
      tableData,
      resultQueryTrace,
    }
  } else if (resultQueryTrace) {
    workflow.renderPayload = {
      kind: 'result-trace',
      trace: resultQueryTrace,
      promptText: String(item.content || '').trim(),
    }
  }

  if (routeType === 'general_chat' || routeType === 'context_chat' || routeType === 'recent_result_followup') {
    workflow.steps[1] = ''
    workflow.steps[2] = String(item.content || '').trim()
    workflow.steps[3] = workflow.defaults[3] || '本轮未调用 API。'
    workflow.currentStep = 2
  } else {
    workflow.steps[1] = String(item.route_reason || '').trim() || workflow.defaults[1] || ''
    workflow.steps[2] = toolCalls.length
      ? buildStep2DetailsFromFinal({
        route_type: routeType,
        tool_calls_made: toolCalls,
        api_url: apiCall?.api_path || '',
        tool_name: apiCall?.tool_name || '',
      })
      : ''
    workflow.steps[3] = String(item.content || '').trim() || '暂无可展示内容。'
    workflow.currentStep = 3
  }

  return {
    id: `db-msg-${item.id || buildMessageId()}`,
    role: 'assistant',
    createdAt: item.created_at ? new Date(item.created_at).getTime() : Date.now(),
    workflow,
  }
}

function normalizeSessionMessages(messages) {
  return (Array.isArray(messages) ? messages : []).map((item) => {
    if (item?.role === 'assistant') {
      return buildAssistantMessageFromBackend(item)
    }
    return {
      id: `db-msg-${item?.id || buildMessageId()}`,
      role: 'user',
      text: String(item?.content || ''),
      mode: 'auto',
      quotedReference: (Array.isArray(item?.result_links) ? item.result_links : []).find((link) => link?.relation_type === 'quoted') || null,
      createdAt: item?.created_at ? new Date(item.created_at).getTime() : Date.now(),
    }
  })
}

export const useChatStore = defineStore('chat', {
  state: () => ({
    initialized: false,
    messages: [],
    draft: '',
    activeChatMode: 'auto',
    sessionId: '',
    pendingQuote: null,
    historyRestored: false,
    restoredMessageCount: 0,
    restoredAt: 0,
    isStreaming: false,
    currentRequestId: '',
    currentAssistantId: '',
    sessionSummaries: [],
    sessionsLoaded: false,
    sessionsLoading: false,
  }),
  getters: {
    currentAssistant(state) {
      return state.messages.find((item) => item.id === state.currentAssistantId) || null
    },
  },
  actions: {
    async initialize() {
      if (this.initialized) return
      this.messages = normalizeStoredMessages(getStoredMessages())
      this.activeChatMode = normalizeChatMode(getStoredString(STORAGE_KEYS.mode, LEGACY_STORAGE_KEYS.mode) || 'auto')
      this.sessionId = getStoredString(STORAGE_KEYS.session, LEGACY_STORAGE_KEYS.session) || buildRequestId()
      this.historyRestored = this.messages.length > 0
      this.restoredMessageCount = this.messages.length
      this.restoredAt = this.historyRestored ? Date.now() : 0
      this.currentAssistantId = [...this.messages].reverse().find((item) => item.role === 'assistant')?.id || ''
      localStorage.setItem(STORAGE_KEYS.session, this.sessionId)
      this.initialized = true
      this.persist()
      await this.loadSessionList()
      await this.restoreSessionFromServer(this.sessionId, false)
    },
    persist() {
      localStorage.setItem(STORAGE_KEYS.history, JSON.stringify(this.messages))
      localStorage.setItem(STORAGE_KEYS.mode, this.activeChatMode)
      localStorage.setItem(STORAGE_KEYS.session, this.sessionId || buildRequestId())
    },
    setDraft(value) {
      this.draft = String(value || '')
    },
    setPendingQuote(value) {
      this.pendingQuote = value && typeof value === 'object' ? value : null
      this.persist()
    },
    clearPendingQuote() {
      this.pendingQuote = null
      this.persist()
    },
    setChatMode(mode) {
      this.activeChatMode = normalizeChatMode(mode)
      this.persist()
    },
    refreshSession() {
      this.sessionId = buildRequestId()
      this.currentAssistantId = ''
      this.persist()
    },
    clearMessages() {
      this.messages = []
      this.draft = ''
      this.pendingQuote = null
      this.historyRestored = false
      this.restoredMessageCount = 0
      this.restoredAt = 0
      this.refreshSession()
      this.persist()
    },
    dismissHistoryNotice() {
      this.historyRestored = false
    },
    startNewSession() {
      this.clearMessages()
    },
    async loadSessionList(limit = 50) {
      this.sessionsLoading = true
      try {
        const data = await fetchSessionList(limit)
        this.sessionSummaries = Array.isArray(data?.items) ? data.items : []
        this.sessionsLoaded = true
      } finally {
        this.sessionsLoading = false
      }
    },
    async restoreSessionFromServer(sessionId, replaceCurrent = true) {
      const targetSessionId = String(sessionId || '').trim()
      if (!targetSessionId) return false
      try {
        const data = await fetchSessionDetail(targetSessionId)
        const nextMessages = normalizeSessionMessages(data?.messages || [])
        if (!nextMessages.length) {
          return false
        }
        if (replaceCurrent) {
          this.messages = nextMessages
        } else {
          this.messages = nextMessages
        }
        this.sessionId = data?.session?.session_id || targetSessionId
        this.historyRestored = true
        this.restoredMessageCount = nextMessages.length
        this.restoredAt = Date.now()
        this.currentAssistantId = [...nextMessages].reverse().find((item) => item.role === 'assistant')?.id || ''
        this.persist()
        return true
      } catch {
        return false
      }
    },
    async deleteSessionById(sessionId) {
      const targetSessionId = String(sessionId || '').trim()
      if (!targetSessionId) return false
      await deleteSession(targetSessionId)
      this.sessionSummaries = this.sessionSummaries.filter((item) => item.session_id !== targetSessionId)
      if (this.sessionId === targetSessionId) {
        this.clearMessages()
      } else {
        this.persist()
      }
      return true
    },
    startTurn(displayText, chatMode, options = {}) {
      const normalizedMode = normalizeChatMode(chatMode || this.activeChatMode)
      const userId = buildMessageId()
      const assistantId = buildMessageId()
      this.messages.push({
        id: userId,
        role: 'user',
        text: displayText,
        mode: normalizedMode,
        quotedReference: options.quotedReference || null,
        createdAt: Date.now(),
      })
      this.messages.push({
        id: assistantId,
        role: 'assistant',
        createdAt: Date.now(),
        workflow: createWorkflowState(normalizedMode),
      })
      this.currentAssistantId = assistantId
      this.persist()
      return { userId, assistantId }
    },
    beginStreaming({ requestId, assistantId, abortController }) {
      this.isStreaming = true
      this.currentRequestId = requestId
      this.currentAssistantId = assistantId
      activeAbortController = abortController || null
    },
    endStreaming() {
      this.isStreaming = false
      this.currentRequestId = ''
      activeAbortController = null
      this.persist()
    },
    abortCurrentRequest() {
      if (!activeAbortController) return false
      activeAbortController.abort()
      return true
    },
    getMessageById(id) {
      return this.messages.find((item) => item.id === id) || null
    },
    updateAssistant(id, updater) {
      const target = this.messages.find((item) => item.id === id && item.role === 'assistant')
      if (!target?.workflow) return
      updater(target.workflow, target)
      this.persist()
    },
    setAssistantRoute(id, routeType) {
      this.updateAssistant(id, (workflow) => {
        applyWorkflowRoute(workflow, routeType)
      })
    },
    setAssistantStep(id, step) {
      this.updateAssistant(id, (workflow) => {
        workflow.currentStep = Number(step) || workflow.currentStep || 1
      })
    },
    setAssistantViewStep(id, step) {
      this.updateAssistant(id, (workflow) => {
        workflow.viewStep = step
      })
    },
    appendAssistantStepText(id, step, text, replace = false) {
      this.updateAssistant(id, (workflow) => {
        const key = Number(step) || 1
        const current = String(workflow.steps[key] || '')
        workflow.steps[key] = replace ? String(text || '') : current + String(text || '')
      })
    },
    setAssistantStepText(id, step, text) {
      this.appendAssistantStepText(id, step, text, true)
    },
    setAssistantRenderPayload(id, payload) {
      this.updateAssistant(id, (workflow) => {
        workflow.renderPayload = payload
      })
    },
    pushAssistantToolCall(id, call) {
      this.updateAssistant(id, (workflow) => {
        workflow.toolCalls.push(call)
      })
    },
    markAssistantFinal(id, receivedFinalEvent = true) {
      this.updateAssistant(id, (workflow) => {
        workflow.receivedFinalEvent = receivedFinalEvent
      })
    },
    markAssistantError(id, error = true) {
      this.updateAssistant(id, (workflow) => {
        workflow.hasTerminalError = error
      })
    },
    updateAssistantMeta(id, meta = {}) {
      this.updateAssistant(id, (workflow) => {
        if (Object.prototype.hasOwnProperty.call(meta, 'backendMessageId')) {
          workflow.backendMessageId = meta.backendMessageId || null
        }
        if (Object.prototype.hasOwnProperty.call(meta, 'linkedApiResultId')) {
          workflow.linkedApiResultId = meta.linkedApiResultId || null
        }
        if (Object.prototype.hasOwnProperty.call(meta, 'resultReference')) {
          workflow.resultReference = meta.resultReference || null
        }
        if (Object.prototype.hasOwnProperty.call(meta, 'resultCompare')) {
          workflow.resultCompare = meta.resultCompare || null
        }
        if (Array.isArray(meta.resultLinks)) {
          workflow.resultLinks = meta.resultLinks
        }
      })
    },
    replaceAssistantWorkflow(id, workflowSnapshot) {
      const target = this.messages.find((item) => item.id === id && item.role === 'assistant')
      if (!target) return
      target.workflow = workflowSnapshot
      this.persist()
    },
    removeUserMessagePair(userId) {
      const index = this.messages.findIndex((item) => item.id === userId && item.role === 'user')
      if (index < 0) return
      const next = this.messages[index + 1]
      const deleteCount = next?.role === 'assistant' ? 2 : 1
      this.messages.splice(index, deleteCount)
      this.persist()
    },
  },
})
