# jvshuitan-ai

聚水潭 AI 智能助手 — 基于本地 Ollama 大模型 + 聚水潭 API 的飞书聊天机器人，实现自然语言查询 ERP 数据，全程零幻觉、数据安全。

## 功能

- **飞书机器人**：用户在飞书发送自然语言指令，即可查询聚水潭业务数据
- **本地 LLM**：Ollama 运行豆包模型，仅做意图解析，不接触密钥、不编造数据
- **聚水潭 API**：本地 Python 代码调用聚水潭开放接口，签名计算均在本地完成
- **防幻觉架构**：模型仅输出 `api + biz` 参数，结果由代码查询后固定格式返回
- **结果追问路由**：支持多轮对话，语义分析自动路由到对应查询服务
- **MySQL 持久化**：查询结果归档、对话记忆持久化存储
- **Web 前端**：提供可视化管理界面（Vite + Vue）

## 项目结构

```
├── jst_rag_bot/          # 后端核心（Flask + Ollama + 聚水潭 API）
│   ├── app.py            # 主应用入口
│   ├── llm_service.py    # LLM 意图解析服务
│   ├── jst_api.py        # 聚水潭 API 封装
│   ├── jst_sync_service.py  # 数据同步服务
│   ├── memory_service.py # 对话记忆管理
│   └── ...
├── jst_rag_frontend/     # Web 前端（Vite + Vue）
├── API_DOC/              # API 文档
└── docs/                 # 项目文档
    ├── 飞书机器人+本地Ollama+聚水潭API 核心开发文档.md
    ├── 结果追问路由与语义分析方案.md
    ├── MySQL持久化记忆与结果归档方案.md
    └── 聚水潭全域同步与本地镜像架构设计（含全量建表）.md
```

## 快速开始

### 环境要求

- Python 3.10+
- Node.js 18+
- MySQL 8.0+
- Ollama（本地部署）

### 后端

```bash
cd jst_rag_bot
pip install -r requirements.txt
cp .env.example .env   # 编辑 .env 填入配置
python app.py
```

### 前端

```bash
cd jst_rag_frontend
npm install
npm run dev
```

## 架构

```
飞书用户 → 飞书机器人 → Flask API → Ollama(意图解析)
                                    → 聚水潭 API(数据查询)
                                    → MySQL(结果归档/记忆)
                                    → 统一格式返回飞书
```

## 文档

详见项目根目录下的 `.md` 文档，涵盖核心开发、架构设计、改造计划等。

## License

MIT
