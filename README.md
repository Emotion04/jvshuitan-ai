# jvshuitan-ai

聚水潭 AI 智能助手 — 基于本地 Ollama 大模型 + 聚水潭 API 的聊天机器人，实现自然语言查询 ERP 数据，减少AI幻觉、数据安全。

## 功能

- **本地 LLM**：Ollama 运行模型做意图解析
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
```


## License

MIT
