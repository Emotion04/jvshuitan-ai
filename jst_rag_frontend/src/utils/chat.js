export const CHAT_ROUTE_TYPES = new Set(['general_chat', 'context_chat', 'recent_result_followup'])

export function normalizeChatMode(mode) {
  const normalized = String(mode || 'auto').trim().toLowerCase()
  if (!['auto', 'api', 'chat'].includes(normalized)) {
    return 'auto'
  }
  return normalized
}

export function getChatModeLabel(mode) {
  const normalized = normalizeChatMode(mode)
  if (normalized === 'api') return 'API调用'
  if (normalized === 'chat') return '正常聊天'
  return '自动'
}

export function getChatModeHint(mode) {
  const normalized = normalizeChatMode(mode)
  if (normalized === 'api') return '优先按 API 查询链路处理当前问题'
  if (normalized === 'chat') return '只按普通对话方式回复，不主动触发 API'
  return '自动判断是否调用 API'
}

export function buildRequestId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `req-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

export function buildMessageId() {
  return `msg-${buildRequestId()}`
}

export function getWorkflowConfig(routeType = 'api_query') {
  const normalChatConfig = {
    labels: { 1: '理解问题', 2: '助手回复', 3: '完成' },
    defaults: {
      1: '我先理解一下你这句话想表达什么...',
      2: '我先直接回答你的问题。',
      3: '已经整理好回复内容。',
    },
    placeholders: {
      1: ['我先理解一下你这句话想表达什么...', '正在分析...'],
      2: ['我先直接回答你的问题。', '正在整理表达...'],
      3: ['已经整理好回复内容。'],
    },
  }

  const configs = {
    api_query: {
      labels: { 1: 'AI 思考', 2: 'API 调用', 3: '结果' },
      defaults: {
        1: '正在识别您的意图并分析 API 文档...',
        2: '等待执行 API 调用或需要用户补充信息...',
        3: '正在准备最终的数据展示表格...',
      },
      placeholders: {
        1: ['正在思考并识别您的意图...', '正在分析...', '正在识别您的意图并分析 API 文档...'],
        2: ['正在准备 API 调用信息...', '正在调用', '等待 API 调用...', '等待执行 API 调用或需要用户补充信息...'],
        3: ['正在整理最终结果...', '正在准备最终的数据展示表格...'],
      },
    },
    general_chat: normalChatConfig,
    context_chat: normalChatConfig,
    recent_result_followup: {
      labels: { 1: '识别追问', 2: '结果处理', 3: '回复' },
      defaults: {
        1: '我先结合上一轮结果，判断您这次是要分析、查找、解释还是对比...',
        2: '正在根据追问类型处理结果数据...',
        3: '已经整理好追问回复内容。',
      },
      placeholders: {
        1: ['我先结合上一轮结果，判断您这次是要分析、查找、解释还是对比...',
            '正在分析追问意图...', '正在理解您这次追问的内容...'],
        2: ['正在根据追问类型处理结果数据...', '正在查询/分析/对比结果...'],
        3: ['已经整理好追问回复内容。'],
      },
    },
    api_mode_suggestion: {
      labels: { 1: '理解需求', 2: '模式建议', 3: '回复' },
      defaults: {
        1: '我先判断这句更适合直接聊天回复，还是更适合走 API 查询。',
        2: '当前处于“正常聊天”模式，暂不会直接调用 API。',
        3: '建议切换到“API调用”后再发一次，我就能继续帮你查。',
      },
      placeholders: {
        1: ['我先判断这句更适合直接聊天回复，还是更适合走 API 查询。', '正在分析...'],
        2: ['当前处于“正常聊天”模式，暂不会直接调用 API。'],
        3: ['建议切换到“API调用”后再发一次，我就能继续帮你查。'],
      },
    },
    api_selection: {
      labels: { 1: '理解需求', 2: '候选接口', 3: '等待选择' },
      defaults: {
        1: '正在理解你的需求...',
        2: '正在整理可能相关的接口...',
        3: '请从候选接口中选择一个继续。',
      },
      placeholders: {
        1: ['正在理解你的需求...', '正在分析...'],
        2: ['正在整理可能相关的接口...'],
        3: ['请从候选接口中选择一个继续。'],
      },
    },
    param_fill: {
      labels: { 1: '理解需求', 2: '待补参数', 3: '继续执行' },
      defaults: {
        1: '正在理解你的需求...',
        2: '正在检查当前还缺哪些参数...',
        3: '补充参数后即可继续执行查询。',
      },
      placeholders: {
        1: ['正在理解你的需求...', '正在分析...'],
        2: ['正在检查当前还缺哪些参数...'],
        3: ['补充参数后即可继续执行查询。'],
      },
    },
    no_match: {
      labels: { 1: '理解需求', 2: '检索范围', 3: '下一步建议' },
      defaults: {
        1: '我先把你的需求拆清楚，再看看文档里有没有对应能力...',
        2: '我正在核对当前已加载的接口文档范围...',
        3: '这次还没命中明确接口，我来告诉你接下来怎么问会更容易查到。',
      },
      placeholders: {
        1: ['我先把你的需求拆清楚，再看看文档里有没有对应能力...', '正在分析...'],
        2: ['我正在核对当前已加载的接口文档范围...'],
        3: ['这次还没命中明确接口，我来告诉你接下来怎么问会更容易查到。'],
      },
    },
  }

  return configs[routeType] || configs.api_query
}

export function getInitialWorkflowRoute(chatMode = 'auto') {
  return normalizeChatMode(chatMode) === 'chat' ? 'general_chat' : 'api_query'
}

export function createWorkflowState(chatMode = 'auto') {
  const routeType = getInitialWorkflowRoute(chatMode)
  const config = getWorkflowConfig(routeType)
  return {
    routeType,
    currentStep: 1,
    viewStep: null,
    requestChatMode: normalizeChatMode(chatMode),
    labels: config.labels,
    defaults: config.defaults,
    placeholders: config.placeholders,
    steps: { 1: '', 2: '', 3: '' },
    renderPayload: null,
    toolCalls: [],
    backendMessageId: null,
    linkedApiResultId: null,
    resultReference: null,
    resultCompare: null,
    resultLinks: [],
    hasTerminalError: false,
    receivedFinalEvent: false,
    dataSource: '',
  }
}

export function applyWorkflowRoute(workflow, routeType) {
  const nextRouteType = routeType || 'api_query'
  const config = getWorkflowConfig(nextRouteType)
  workflow.routeType = nextRouteType
  workflow.labels = config.labels
  workflow.defaults = config.defaults
  workflow.placeholders = config.placeholders
}

export function isPlaceholderText(text, step, workflow) {
  const normalized = String(text || '').trim()
  if (!normalized || !workflow) return false
  const placeholders = workflow.placeholders?.[step] || []
  return placeholders.some((item) => normalized === item || normalized.startsWith(item))
}

export function ensureStepPlaceholder(workflow, step, message = '') {
  const existing = String(workflow.steps?.[step] || '').trim()
  if (existing && !isPlaceholderText(existing, step, workflow)) {
    return
  }
  const nextText = String(message || workflow.defaults?.[step] || '').trim()
  if (nextText) {
    workflow.steps[step] = nextText
  }
}

export function clearStepPlaceholder(workflow, step) {
  const existing = String(workflow.steps?.[step] || '').trim()
  if (existing && isPlaceholderText(existing, step, workflow)) {
    workflow.steps[step] = ''
  }
}

export function buildEmergencyChatFallback(userInput = '') {
  const text = String(userInput || '').trim()
  if (!text) {
    return '我在呢，你想问什么？'
  }
  if (/^(请问)+$/.test(text)) {
    return '我在呢。你想问聚水潭哪块？比如查订单、库存、商品还是店铺？'
  }
  if (/^[A-Za-z0-9_-]{4,32}$/.test(text)) {
    return `收到“${text}”。这看起来像一个编码，你是想查商品、订单还是其他信息？`
  }
  return `收到“${text}”。你可以再说具体一点，我就能继续帮你。`
}

export function buildStep2Fallback(data = {}, routeType = 'api_query') {
  const currentRouteType = data.route_type || routeType || 'api_query'
  if (CHAT_ROUTE_TYPES.has(currentRouteType)) {
    return '本轮无需调用 API，我会直接按聊天方式回复你。'
  }
  if (currentRouteType === 'api_mode_suggestion') {
    return '你当前在“正常聊天”模式，这句更适合切到“API调用”后继续查询。'
  }
  if (currentRouteType === 'api_selection') {
    return '我找到了多个可能相关的接口，等待你确认最匹配的一个。'
  }
  if (currentRouteType === 'param_fill') {
    const missing = Array.isArray(data.missing_required_params)
      ? data.missing_required_params.map((item) => item.name).filter(Boolean).join('、')
      : '必要参数'
    return `我这边还缺少这些关键参数：${missing}。你直接把值发给我，我继续往下执行。`
  }
  if (currentRouteType === 'no_match') {
    return '我已经帮你检查过当前已加载的 API 文档范围，这次需求暂时还没命中明确可调用的接口。'
  }

  const apiLabel = data.api_url || data.tool_name || '未触发接口调用'
  const lines = [`API 路径: ${apiLabel}`]

  if (data.biz && Object.keys(data.biz).length) {
    lines.push('', '入参:', JSON.stringify(data.biz, null, 2))
  } else if (data.requires_api_selection) {
    lines.push('', '当前需要先选择最匹配的接口，暂未执行 API 调用。')
  } else if (data.requires_user_input) {
    const missing = Array.isArray(data.missing_required_params)
      ? data.missing_required_params.map((item) => item.name).filter(Boolean).join('、')
      : '必要参数'
    lines.push('', `当前缺少必填参数：${missing}，暂未执行 API 调用。`)
  }

  return lines.join('\n')
}

export function buildStep2DetailsFromFinal(data = {}) {
  const calls = Array.isArray(data.tool_calls_made) ? data.tool_calls_made : []
  if (!calls.length) {
    return buildStep2Fallback(data, data.route_type || 'api_query')
  }

  return calls
    .map((call, index) => {
      const rawResult = call && typeof call.result === 'object' ? call.result : {}
      const rawSummary = {
        code: rawResult.code,
        msg: rawResult.msg || '',
        data: rawResult.data || {},
      }
      return [
        `第 ${index + 1} 次调用`,
        `API 路径: ${call.api_path || call.name || data.api_url || '未知接口'}`,
        `工具函数: ${call.name || data.tool_name || '未知工具'}`,
        '',
        '入参:',
        JSON.stringify(call.args || {}, null, 2),
        '',
        '返回 JSON:',
        JSON.stringify(rawSummary, null, 2),
      ].join('\n')
    })
    .join('\n\n--------------------\n\n')
}

export function parseMarkdownTable(text) {
  const cleaned = String(text || '').trim()
  if (!cleaned) return null

  const lines = cleaned.split(/\r?\n/)
  const tableLines = []
  const extraLines = []
  let started = false

  for (const rawLine of lines) {
    const line = rawLine.trim()
    if (!line) {
      if (started) extraLines.push('')
      continue
    }
    if (line.startsWith('|') && line.endsWith('|')) {
      tableLines.push(line)
      started = true
      continue
    }
    if (started) {
      extraLines.push(rawLine)
    }
  }

  if (tableLines.length < 2) return null

  const headers = tableLines[0].split('|').slice(1, -1).map((cell) => cell.trim())
  const rows = tableLines.slice(2)
    .map((line) => line.split('|').slice(1, -1).map((cell) => cell.trim()))
    .filter((cells) => cells.some(Boolean))
    .map((cells) => {
      const item = {}
      headers.forEach((header, index) => {
        item[header || `列${index + 1}`] = cells[index] || ''
      })
      return item
    })

  if (!rows.length) return null

  return {
    headers,
    rows,
    summaryText: extraLines.join('\n').trim(),
  }
}

export function resolveTableData(tableData = null, fallbackText = '') {
  if (tableData && Array.isArray(tableData.headers) && Array.isArray(tableData.rows) && tableData.rows.length) {
    return tableData
  }
  const parsed = parseMarkdownTable(fallbackText)
  if (parsed && Array.isArray(parsed.headers) && Array.isArray(parsed.rows) && parsed.rows.length) {
    return parsed
  }
  return null
}

export function isNonEmptyObject(value) {
  return !!(value && typeof value === 'object' && !Array.isArray(value) && Object.keys(value).length)
}

export function formatStructuredJson(value) {
  if (!isNonEmptyObject(value) && !Array.isArray(value)) {
    return ''
  }
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return ''
  }
}

function normalizeSchemaFieldType(rawType) {
  const normalized = String(rawType || '').trim().toLowerCase()
  if (['integer', 'int'].includes(normalized)) return 'integer'
  if (['number', 'float', 'double'].includes(normalized)) return 'number'
  if (['boolean', 'bool'].includes(normalized)) return 'boolean'
  if (['array', 'list'].includes(normalized)) return 'array'
  if (['object', 'map', 'dict'].includes(normalized)) return 'object'
  return 'string'                           
}

export function buildCandidateInputSchema(candidate = {}) {
  if (isNonEmptyObject(candidate.input_schema)) {
    return candidate.input_schema
  }

  const params = Array.isArray(candidate.params) ? candidate.params : []
  if (!params.length) {
    return null
  }

  const properties = {}
  const required = []
  const paramOrder = []

  params.forEach((param) => {
    if (!param || typeof param !== 'object') return
    const name = String(param.name || '').trim()
    if (!name) return

    const fieldSchema = {
      type: normalizeSchemaFieldType(param.type),
      description: String(param.description || name).trim(),
      required: Boolean(param.required),
    }

    if (param.default !== undefined && param.default !== null && param.default !== '') {
      fieldSchema.default = param.default
    }
    if (param.example !== undefined && param.example !== null && param.example !== '') {
      fieldSchema.example = param.example
    }

    properties[name] = fieldSchema
    paramOrder.push(name)
    if (param.required) {
      required.push(name)
    }
  })

  if (!Object.keys(properties).length) {
    return null
  }

  return {
    type: 'object',
    required,
    properties,
    param_order: paramOrder,
  }
}

export function buildResultQueryTraceSummary(trace = null) {
  if (!isNonEmptyObject(trace)) {
    return ''
  }
  const parts = []
  if (trace.query) {
    parts.push(`追问：${trace.query}`)
  }
  if (trace.operation) {
    parts.push(`操作：${trace.operation}`)
  }
  if (trace.matched_field) {
    parts.push(`字段：${trace.matched_field}`)
  }
  if (Array.isArray(trace.filters) && trace.filters.length) {
    const filterText = trace.filters
      .map((item) => {
        if (item && item.field && item.value) {
          return `${item.field}=${item.value}`
        }
        if (item && item.keyword) {
          return String(item.keyword)
        }
        return ''
      })
      .filter(Boolean)
      .join('；')
    if (filterText) {
      parts.push(`筛选：${filterText}`)
    }
  }
  if (trace.requested_row_index) {
    parts.push(`记录：第 ${trace.requested_row_index} 条`)
  }
  if (trace.sort?.field) {
    parts.push(`排序：${trace.sort.field}${trace.sort.descending ? '降序' : '升序'}`)
  }
  if (trace.aggregate?.field) {
    parts.push(`聚合：${trace.aggregate.field}`)
  }
  if (trace.range?.start) {
    parts.push(`范围：${trace.range.start}-${trace.range.end || trace.range.start}`)
  }
  if (typeof trace.filtered_rows === 'number' && trace.filtered_rows >= 0) {
    parts.push(`命中：${trace.filtered_rows} 行`)
  }
  if (typeof trace.total_rows === 'number' && trace.total_rows > 0) {
    parts.push(`总计：${trace.total_rows} 行`)
  }
  if (trace.active_result_id) {
    parts.push(`结果ID：${trace.active_result_id}`)
  }
  return parts.join('；')
}
