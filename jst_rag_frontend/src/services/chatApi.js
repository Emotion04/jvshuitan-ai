const API_BASE = (import.meta.env.VITE_API_BASE || '').replace(/\/$/, '')

function buildUrl(path) {
  return API_BASE ? `${API_BASE}${path}` : path
}

export async function streamChat({ payload, signal, onEvent }) {
  const response = await fetch(buildUrl('/chat'), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
    signal,
  })

  if (!response.ok || !response.body) {
    throw new Error('聊天请求失败')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  while (true) {
    const { value, done } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() || ''

    for (const line of lines) {
      const trimmed = line.trim()
      if (!trimmed) continue
      const event = JSON.parse(trimmed)
      onEvent?.(event)
    }
  }

  const tail = buffer.trim()
  if (tail) {
    onEvent?.(JSON.parse(tail))
  }
}

export async function cancelRequest(requestId) {
  if (!requestId) return
  await fetch(buildUrl('/cancel'), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ request_id: requestId }),
    keepalive: true,
  })
}

export async function fetchSessionList(limit = 50) {
  const response = await fetch(buildUrl(`/sessions?limit=${encodeURIComponent(limit)}`))
  if (!response.ok) {
    throw new Error('获取会话列表失败')
  }
  return response.json()
}

export async function fetchSessionDetail(sessionId) {
  const response = await fetch(buildUrl(`/sessions/${encodeURIComponent(sessionId)}`))
  if (!response.ok) {
    throw new Error('获取会话详情失败')
  }
  return response.json()
}

export async function deleteSession(sessionId) {
  const response = await fetch(buildUrl(`/sessions/${encodeURIComponent(sessionId)}`), {
    method: 'DELETE',
  })
  if (!response.ok) {
    throw new Error('删除会话失败')
  }
  return response.json()
}
