export const STORAGE_KEYS = {
  history: 'jst-chat-history-v3',
  session: 'jst-chat-session-v2',
  mode: 'jst-chat-mode-v2',
}

export const LEGACY_STORAGE_KEYS = {
  session: ['jst-chat-session-v1'],
  mode: ['jst-chat-mode-v1'],
}

export const DEFAULT_WELCOME_LINES = [
  '你好，我可以陪你正常聊天，也可以帮你理解需求后去调用聚水潭 API。',
  '你可以试试这些问法：',
  '· 你能帮我做什么',
  '· 查询所有店铺',
  '· 查第 1 页店铺，每页 10 条',
  '· 刚才结果里第一个是什么',
]
