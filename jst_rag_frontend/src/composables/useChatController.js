import { computed } from 'vue'
import { useDialog, useMessage } from 'naive-ui'
import { useChatStore } from '../stores/chat'
import { cancelRequest, streamChat } from '../services/chatApi'
import {
  CHAT_ROUTE_TYPES,
  applyWorkflowRoute,
  buildEmergencyChatFallback,
  buildStep2DetailsFromFinal,
  buildStep2Fallback,
  buildRequestId,
  clearStepPlaceholder,
  createWorkflowState,
  ensureStepPlaceholder,
  getChatModeLabel,
  isNonEmptyObject,
  normalizeChatMode,
  resolveTableData,
} from '../utils/chat'

function cloneToolCalls(toolCalls = []) {
  return toolCalls.map((call) => ({
    name: call.name || '',
    api_path: call.api_path || '',
    args: call.args ? JSON.parse(JSON.stringify(call.args)) : {},
    result: call.result ? JSON.parse(JSON.stringify(call.result)) : {},
  }))
}

function cloneSerializable(value, fallback = {}) {
  try {
    return JSON.parse(JSON.stringify(value))
  } catch {
    return fallback
  }
}

export function useChatController() {
  const store = useChatStore()
  const message = useMessage()
  const dialog = useDialog()

  const currentModeLabel = computed(() => getChatModeLabel(store.activeChatMode))

  function getAssistantMessage(assistantId) {
    return store.getMessageById(assistantId)
  }

  function getWorkflow(assistantId) {
    return getAssistantMessage(assistantId)?.workflow || null
  }

  function buildResultLinks(data = {}) {
    const links = []
    if (data.api_result_id) {
      links.push({
        api_result_id: data.api_result_id,
        relation_type: 'primary',
        api_path: data.result_reference?.api_path || '',
        tool_name: data.result_reference?.tool_name || '',
        row_count: data.result_reference?.row_count || 0,
      })
    }
    if (data.result_reference?.quoted_api_result_id && data.result_reference?.quoted_api_result_id !== data.api_result_id) {
      links.push({
        api_result_id: data.result_reference.quoted_api_result_id,
        relation_type: 'context',
        api_path: data.result_reference.api_path || '',
        tool_name: data.result_reference.tool_name || '',
        row_count: data.result_reference.row_count || 0,
      })
    }
    return links
  }

  function setRenderPayloadFromFinal(assistantId, data = {}) {
    const tableData = resolveTableData(data.table_data || data.table || null, data.analysis || '')
    const resultQueryTrace = isNonEmptyObject(data.result_query_trace) ? data.result_query_trace : null
    if (tableData) {
      store.setAssistantRenderPayload(assistantId, {
        kind: 'table',
        tableData,
        resultQueryTrace,
      })
      return
    }
    if (data.route_type === 'api_mode_suggestion' && data.user_input) {
      store.setAssistantRenderPayload(assistantId, {
        kind: 'mode-suggestion',
        promptText: data.analysis || '',
        originalQuery: data.user_input || '',
        suggestedMode: data.suggested_mode || 'api',
      })
      return
    }
    if (data.no_match_found) {
      store.setAssistantRenderPayload(assistantId, {
        kind: 'no-match',
        promptText: data.analysis || '',
      })
      return
    }
    if (data.requires_user_input && Array.isArray(data.missing_required_params) && data.missing_required_params.length) {
      store.setAssistantRenderPayload(assistantId, {
        kind: 'missing-params',
        promptText: data.analysis || '',
        missingParams: data.missing_required_params,
      })
      return
    }
    if (data.requires_api_selection && Array.isArray(data.api_candidates) && data.api_candidates.length) {
      store.setAssistantRenderPayload(assistantId, {
        kind: 'api-selection',
        promptText: data.analysis || '',
        originalQuery: data.user_input || '',
        candidates: data.api_candidates,
      })
      return
    }
    if (resultQueryTrace) {
      store.setAssistantRenderPayload(assistantId, {
        kind: 'result-trace',
        trace: resultQueryTrace,
        promptText: data.analysis || '',
      })
      return
    }
    store.setAssistantRenderPayload(assistantId, null)
  }

  function hydrateAssistantFromFinal(assistantId, data = {}) {
    const assistant = getAssistantMessage(assistantId)
    if (!assistant?.workflow) return

    const workflow = cloneSerializable(assistant.workflow, createWorkflowState('auto'))
    const routeType = data.route_type || workflow.routeType || 'api_query'
    applyWorkflowRoute(workflow, routeType)
    setRenderPayloadFromFinal(assistantId, data)

    const currentAfterPayload = getWorkflow(assistantId) || workflow
    const toolCalls = Array.isArray(data.tool_calls_made) && data.tool_calls_made.length
      ? data.tool_calls_made
      : cloneToolCalls(currentAfterPayload.toolCalls || workflow.toolCalls || [])

    const nextWorkflow = createWorkflowState(workflow.requestChatMode)
    Object.assign(nextWorkflow, workflow)
    nextWorkflow.toolCalls = toolCalls
    nextWorkflow.renderPayload = currentAfterPayload.renderPayload || null
    nextWorkflow.resultReference = data.result_reference || nextWorkflow.resultReference || null
    nextWorkflow.resultCompare = data.result_compare || nextWorkflow.resultCompare || null
    nextWorkflow.receivedFinalEvent = true

    const thinkingText = String(data.thinking_raw || '').trim() || String(nextWorkflow.steps[1] || '').trim() || data.analysis || nextWorkflow.defaults[1] || ''
    const analysisText = String(data.analysis || '').trim()
    const step2Text = buildStep2DetailsFromFinal({ ...data, tool_calls_made: toolCalls })

    if (CHAT_ROUTE_TYPES.has(routeType)) {
      nextWorkflow.steps[1] = thinkingText || nextWorkflow.defaults[1] || ''
      nextWorkflow.steps[2] = analysisText || String(data.thinking_raw || '').trim() || '我这边暂时没生成出有效回复，你把问题再发一次试试。'
      nextWorkflow.steps[3] = nextWorkflow.defaults[3] || '本轮未调用 API。'
      nextWorkflow.currentStep = 2
      store.replaceAssistantWorkflow(assistantId, nextWorkflow)
      return
    }

    if (routeType === 'api_mode_suggestion') {
      nextWorkflow.steps[1] = thinkingText || nextWorkflow.defaults[1] || ''
      nextWorkflow.steps[2] = step2Text || nextWorkflow.defaults[2] || ''
      nextWorkflow.steps[3] = analysisText || nextWorkflow.defaults[3] || ''
      nextWorkflow.currentStep = 3
      store.replaceAssistantWorkflow(assistantId, nextWorkflow)
      return
    }

    nextWorkflow.steps[1] = thinkingText || nextWorkflow.defaults[1] || ''
    nextWorkflow.steps[2] = step2Text || nextWorkflow.defaults[2] || ''
    nextWorkflow.steps[3] = analysisText || '暂无可展示内容。'
    nextWorkflow.currentStep = 3
    store.replaceAssistantWorkflow(assistantId, nextWorkflow)
  }

  function ensureCompletedStepContent(assistantId, finalData = {}) {
    store.updateAssistant(assistantId, (workflow) => {
      const routeType = finalData.route_type || workflow.routeType || 'api_query'
      if (!String(workflow.steps[1] || '').trim()) {
        workflow.steps[1] = finalData.thinking_raw || finalData.analysis_raw || finalData.analysis || workflow.defaults[1] || ''
      }
      if (!String(workflow.steps[2] || '').trim()) {
        workflow.steps[2] = CHAT_ROUTE_TYPES.has(routeType)
          ? finalData.analysis || finalData.thinking_raw || workflow.defaults[2] || '我这边暂时没生成出有效回复，你把问题再发一次试试。'
          : buildStep2Fallback(finalData, routeType)
      }
      if (!String(workflow.steps[3] || '').trim()) {
        workflow.steps[3] = CHAT_ROUTE_TYPES.has(routeType)
          ? workflow.defaults[3] || '本轮未调用 API。'
          : finalData.error
            ? `错误：${finalData.error}`
            : finalData.analysis || '暂无可展示内容。'
      }
    })
  }

  function ensureFallbackAfterStream(assistantId, originalMessage = '') {
    store.updateAssistant(assistantId, (workflow) => {
      if (workflow.receivedFinalEvent || workflow.hasTerminalError) {
        return
      }
      const step1 = String(workflow.steps[1] || '').trim()
      const step2 = String(workflow.steps[2] || '').trim()
      const step3 = String(workflow.steps[3] || '').trim()
      if (step1 || step2 || step3) {
        return
      }
      const routeType = normalizeChatMode(workflow.requestChatMode) === 'api' ? 'api_query' : 'general_chat'
      applyWorkflowRoute(workflow, routeType)
      if (routeType === 'api_query') {
        workflow.steps[2] = '这轮请求在展示 API 结果前中断了，暂时还没收到完整返回。'
        workflow.steps[3] = '你可以先重试一次；如果仍然复现，我再继续帮你排查是流式传输中断，还是后端执行链路没有走完。'
        workflow.currentStep = 3
      } else {
        workflow.steps[2] = buildEmergencyChatFallback(originalMessage)
        workflow.currentStep = 2
      }
    })
  }

  function handleEvent(assistantId, event) {
    const eventRouteType = event.route_type || event.response?.route_type || ''
    if (eventRouteType) {
      store.setAssistantRoute(assistantId, eventRouteType)
    }

    if (event.type === 'status') {
      const stageMap = { intent: 1, api: 2, analysis: 3 }
      const step = stageMap[event.stage] || 0
      if (step) {
        store.updateAssistant(assistantId, (workflow) => {
          ensureStepPlaceholder(workflow, step, event.message)
          workflow.currentStep = step
        })
      }
      return
    }

    if (event.type === 'step_change') {
      store.setAssistantStep(assistantId, event.step)
      return
    }

    if (event.type === 'llm_chunk') {
      if (event.stage === 'intent') {
        store.updateAssistant(assistantId, (workflow) => clearStepPlaceholder(workflow, 1))
        store.appendAssistantStepText(assistantId, 1, event.chunk || '')
      }
      if (event.stage === 'api_info') {
        store.updateAssistant(assistantId, (workflow) => clearStepPlaceholder(workflow, 2))
        const chunk = String(event.chunk || '').trim()
        store.appendAssistantStepText(assistantId, 2, `${store.getMessageById(assistantId)?.workflow?.steps?.[2] ? '\n\n' : ''}${chunk}`)
      }
      if (event.stage === 'api_args') {
        store.updateAssistant(assistantId, (workflow) => clearStepPlaceholder(workflow, 2))
        store.appendAssistantStepText(assistantId, 2, `\n\n入参:\n${event.chunk || ''}`)
      }
      if (event.stage === 'api_raw_result') {
        store.updateAssistant(assistantId, (workflow) => clearStepPlaceholder(workflow, 2))
        store.appendAssistantStepText(assistantId, 2, `\n\n返回 JSON:\n${event.chunk || ''}`)
      }
      if (event.stage === 'analysis') {
        store.updateAssistant(assistantId, (workflow) => clearStepPlaceholder(workflow, 3))
        store.appendAssistantStepText(assistantId, 3, event.chunk || '')
      }
      return
    }

    if (event.type === 'api_result') {
      store.setAssistantStep(assistantId, 2)
      store.pushAssistantToolCall(assistantId, {
        name: event.tool_name || '',
        api_path: event.api_url || '',
        args: event.args || {},
        result: event.result || {},
      })
      if (event.data_source) {
        store.updateAssistant(assistantId, (workflow) => {
          workflow.dataSource = event.data_source
        })
      }
      const currentStep2 = String(getWorkflow(assistantId)?.steps?.[2] || '').trim()
      if (!currentStep2) {
        const apiLabel = event.api_url || event.tool_name || '未知接口'
        store.setAssistantStepText(assistantId, 2, `API 路径: ${apiLabel}`)
      }
      if (!String(getWorkflow(assistantId)?.steps?.[3] || '').trim()) {
        store.setAssistantStepText(assistantId, 3, event.progress_text || '已获取接口结果，正在继续汇总数据...')
      }
      if (event.table) {
        store.setAssistantRenderPayload(assistantId, {
          kind: 'table',
          tableData: event.table,
        })
      }
      return
    }

    if (event.type === 'analysis_done') {
      const routeType = event.route_type || getWorkflow(assistantId)?.routeType || 'api_query'
      if (CHAT_ROUTE_TYPES.has(routeType)) {
        store.updateAssistant(assistantId, (workflow) => {
          workflow.currentStep = 2
          if (!String(workflow.steps[1] || '').trim() && String(event.thinking_raw || '').trim()) {
            workflow.steps[1] = String(event.thinking_raw || '').trim()
          }
          workflow.steps[2] = String(event.analysis || '').trim() || String(event.thinking_raw || '').trim() || '我这边暂时没生成出有效回复，你把问题再发一次试试。'
          workflow.steps[3] = workflow.defaults[3] || '本轮未调用 API。'
        })
        ensureCompletedStepContent(assistantId, {
          analysis: event.analysis || '',
          thinking_raw: event.thinking_raw || '',
          route_type: routeType,
          error: '',
        })
        return
      }

      store.setAssistantStep(assistantId, 3)
      setRenderPayloadFromFinal(assistantId, event)
      if (event.no_match_found) {
        store.setAssistantStepText(assistantId, 3, event.analysis || '当前文档中未找到匹配接口。')
      } else if (event.requires_user_input && Array.isArray(event.missing_required_params) && event.missing_required_params.length) {
        store.setAssistantStepText(assistantId, 3, event.analysis || '缺少必填参数，请补充。')
      } else if (event.requires_api_selection && Array.isArray(event.api_candidates) && event.api_candidates.length) {
        store.setAssistantStepText(assistantId, 3, event.analysis || '匹配到相关接口，请选择一个继续。')
      } else {
        store.setAssistantStepText(assistantId, 3, event.analysis || '暂无可展示内容。')
      }
      ensureCompletedStepContent(assistantId, {
        analysis: event.analysis || '',
        error: '',
        route_type: routeType,
      })
      return
    }

    if (event.type === 'error') {
      store.markAssistantError(assistantId, true)
      const step = getWorkflow(assistantId)?.currentStep || 1
      store.appendAssistantStepText(assistantId, step, `\n\n❌ ${event.message || '出现错误'}`)
      ensureCompletedStepContent(assistantId, { error: event.message || '出现错误' })
      return
    }

    if (event.type === 'final') {
      store.markAssistantFinal(assistantId, true)
      const data = event.response || {}
      if (data.data_source) {
        store.updateAssistant(assistantId, (workflow) => {
          workflow.dataSource = data.data_source
        })
      }
      if (data.error) {
        store.markAssistantError(assistantId, true)
        const step = getWorkflow(assistantId)?.currentStep || 1
        store.appendAssistantStepText(assistantId, step, `\n\n❌ ${data.error}`)
      } else {
        const workflow = getWorkflow(assistantId)
        if ((!Array.isArray(data.tool_calls_made) || !data.tool_calls_made.length) && Array.isArray(workflow?.toolCalls) && workflow.toolCalls.length) {
          data.tool_calls_made = cloneToolCalls(workflow.toolCalls)
        }
        hydrateAssistantFromFinal(assistantId, data)
      }
      ensureCompletedStepContent(assistantId, data)
      return
    }

    if (event.type === 'persisted') {
      store.updateAssistantMeta(assistantId, {
        backendMessageId: event.assistant_message_id || null,
        linkedApiResultId: event.api_result_id || null,
        resultReference: event.result_reference || null,
        resultCompare: event.result_compare || null,
        resultLinks: buildResultLinks(event),
      })
    }
  }

  async function submitMessage(text, options = {}) {
    const content = String(text || '').trim()
    if (!content || store.isStreaming) return

    const chatMode = normalizeChatMode(options.chatMode || store.activeChatMode)
    store.setChatMode(chatMode)
    const quotedReference = options.quotedReference || store.pendingQuote || null
    const { assistantId } = store.startTurn(options.displayText || content, chatMode, { quotedReference })
    store.setDraft('')
    if (quotedReference) {
      store.clearPendingQuote()
    }

    const requestId = buildRequestId()
    const abortController = new AbortController()
    store.beginStreaming({ requestId, assistantId, abortController })

    const payload = {
      ...(options.payload || { message: content }),
      chat_mode: chatMode,
      request_id: requestId,
      session_id: store.sessionId,
    }
    if (quotedReference?.quoted_api_result_id) {
      payload.quoted_api_result_id = quotedReference.quoted_api_result_id
    }
    if (quotedReference?.quoted_message_id) {
      payload.quoted_message_id = quotedReference.quoted_message_id
    }
    if (quotedReference && typeof quotedReference === 'object') {
      payload.quoted_reference = {
        quoted_message_id: quotedReference.quoted_message_id || null,
        quoted_api_result_id: quotedReference.quoted_api_result_id || null,
        api_path: quotedReference.api_path || '',
        tool_name: quotedReference.tool_name || '',
        row_count: quotedReference.row_count || 0,
      }
    }

    try {
      await streamChat({
        payload,
        signal: abortController.signal,
        onEvent: (event) => handleEvent(assistantId, event),
      })
      ensureFallbackAfterStream(assistantId, content)
    } catch (error) {
      if (error.name === 'AbortError') {
        const step = getWorkflow(assistantId)?.currentStep || 1
        store.appendAssistantStepText(assistantId, step, '\n\n已暂停')
      } else {
        store.markAssistantError(assistantId, true)
        const step = getWorkflow(assistantId)?.currentStep || 1
        store.appendAssistantStepText(assistantId, step, `\n\n❌ ${error.message || '请求失败'}`)
        message.error(error.message || '请求失败')
      }
      ensureCompletedStepContent(assistantId, { error: error.message || '请求失败' })
    } finally {
      store.endStreaming()
      store.loadSessionList().catch(() => {})
    }
  }

  async function submitDraft() {
    await submitMessage(store.draft)
  }

  async function stopStreaming(reasonText = '已暂停') {
    if (!store.abortCurrentRequest()) return
    const assistantId = store.currentAssistantId
    const requestId = store.currentRequestId
    try {
      await cancelRequest(requestId)
    } catch {
      // ignore
    }
    if (assistantId) {
      const step = getWorkflow(assistantId)?.currentStep || 1
      store.appendAssistantStepText(assistantId, step, `\n\n${reasonText}`)
    }
    store.endStreaming()
  }

  async function selectApiCandidate(candidate) {
    const apiName = candidate?.name || ''
    const apiPath = candidate?.api_path || ''
    const apiDesc = candidate?.description || apiName || apiPath || '已选接口'
    const originalQuery = String(candidate?.originalQuery || '').trim()
    const displayText = originalQuery || `已选择接口：${apiDesc}`
    await submitMessage(displayText, {
      chatMode: 'api',
      displayText,
      payload: {
        message: displayText,
        api_selection: {
          name: apiName,
          api_path: apiPath,
          description: apiDesc,
        },
        force_api_selection: true,
      },
    })
  }

  function quoteResult(target) {
    if (!target?.quoted_api_result_id || store.isStreaming) return
    store.setPendingQuote(target)
    message.success(`已引用结果 #${target.quoted_api_result_id}，你现在输入追问即可`)
  }

  function applyModeSuggestion(mode, query = '') {
    store.setChatMode(mode)
    store.setDraft(query)
    message.info(`已切换到${getChatModeLabel(mode)}模式`)
  }

  async function applyModeSuggestionAndSend(mode, query = '') {
    const nextText = String(query || '').trim()
    applyModeSuggestion(mode, nextText)
    if (!nextText || store.isStreaming) return
    await submitMessage(nextText, { chatMode: mode })
  }

  async function handleQuickPrompt(prompt) {
    const text = String(prompt || '').trim()
    if (!text || store.isStreaming) return
    await submitMessage(text)
  }

  async function copyUserMessage(text) {
    await navigator.clipboard.writeText(String(text || ''))
    message.success('已复制')
  }

  function deleteUserMessage(userId) {
    if (store.isStreaming) return
    dialog.warning({
      title: '确认移除当前展示',
      content: '这只会移除当前界面里的这组用户/助手消息，不会删除服务器里的整段历史会话。',
      positiveText: '确认移除',
      negativeText: '取消',
      onPositiveClick: () => {
        store.removeUserMessagePair(userId)
        message.success('已移除当前展示')
      },
    })
  }

  function clearMessages() {
    if (store.isStreaming) return
    dialog.warning({
      title: '确认清除对话',
      content: '这会清空当前界面里的对话内容，并切换到一个新会话。',
      positiveText: '确认清除',
      negativeText: '取消',
      onPositiveClick: () => {
        store.clearMessages()
        message.success('已清空对话')
      },
    })
  }

  async function restoreSession(sessionId) {
    if (store.isStreaming) return
    const ok = await store.restoreSessionFromServer(sessionId)
    if (!ok) {
      message.warning('未找到对应会话，或该会话暂时没有可恢复的消息')
      return
    }
    await store.loadSessionList().catch(() => {})
    message.success('已恢复历史会话')
  }

  async function refreshSessions() {
    await store.loadSessionList()
  }

  async function deleteSession(sessionId) {
    if (store.isStreaming) return
    const targetSessionId = String(sessionId || store.sessionId || '').trim()
    if (!targetSessionId) {
      message.warning('当前没有可删除的会话')
      return
    }
    dialog.warning({
      title: '确认删除会话',
      content: '这会删除当前整段历史会话及其关联结果，删除后不可恢复。',
      positiveText: '确认删除',
      negativeText: '取消',
      onPositiveClick: async () => {
        try {
          await store.deleteSessionById(targetSessionId)
          await store.loadSessionList().catch(() => {})
          message.success('已删除会话')
        } catch {
          message.error('删除会话失败')
        }
      },
    })
  }

  return {
    currentModeLabel,
    submitDraft,
    submitMessage,
    stopStreaming,
    selectApiCandidate,
    applyModeSuggestion,
    applyModeSuggestionAndSend,
    handleQuickPrompt,
    copyUserMessage,
    deleteUserMessage,
    clearMessages,
    quoteResult,
    restoreSession,
    refreshSessions,
    deleteSession,
  }
}
