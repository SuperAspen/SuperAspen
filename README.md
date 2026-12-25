# SuperAspen · AI 会议表达训练场

在真实感的会议里，把话说到点上。SuperAspen 是一个 **本地优先、可运行的开源会议表达教练**：配置一场会议、选择身份并阅读权限化简报、在多位 AI 参会者之间推进讨论、结束后独立复盘，再把薄弱点带入专项练习和分支重练。

- 前端：React 18 + TypeScript + Vite（单页应用，自研设计系统）
- 后端：Python 3.11 + FastAPI + SQLAlchemy 2（本地 SQLite，可切 PostgreSQL）
- 默认 **本地规则驱动**：不依赖任何外部 API Key，数据全部留在本机
- OpenSpec 规格与验收记录：`docs/requirements/`、`docs/VERIFICATION.md`

## 快速开始

环境要求：Python 3.11+、Node.js 20+（开发时使用 Node 24 / npm 11）。

```powershell
# 1) 后端（终端 A）
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item ..\.env.example .\.env
python -m uvicorn app.main:app --reload --port 8000

# 2) 前端（终端 B）
cd frontend
npm install
npm run dev
```

打开 <http://127.0.0.1:5173>。API 文档位于 <http://127.0.0.1:8000/docs>，健康检查 `GET /api/health`。

### 演示账号

- 邮箱：`demo@superaspen.app`，密码：`SuperAspen2026!`（可由 `SUPERASPEN_DEMO_EMAIL` / `SUPERASPEN_DEMO_PASSWORD` 覆盖）
- 登录页“一键体验”也可直接进入；首次启动会自动建表、写入 3 场内置会议（每场 3 组事实变体）和演示用户。

### 容器方式（可选）

```powershell
docker compose up --build
# 打开 http://localhost:8080
```

容器内默认使用 SQLite，数据持久化在命名卷 `aspen_data`。若需 PostgreSQL，请安装 `psycopg[binary]` 并在 `backend/.env` 设置 `DATABASE_URL=postgresql+psycopg://...`；当前仓库尚未包含 Alembic 迁移脚本，生产化前需补齐（见“已知边界”）。

## 功能地图

| 模块 | 已实现能力 |
| --- | --- |
| 账号与所有权 | 注册/登录/Demo、JWT 会话、个人资料；模板、副本、会议、媒体、导出均做归属校验 |
| 版本化模板 | 3 场会议（无路可退、补给线、上线评审）× 3 组事实变体；角色卡含议程、公开/私有事实与披露条件、立场、语言约束、动作与音色；校验并给出字段级错误；草稿/发布/修订历史 |
| 个人副本 | 从模板生成个人副本，覆盖角色与配置；版本历史、恢复、删除、校验；会议创建时冻结快照与配置哈希 |
| 实时会场 | 会议创建/开始/事件流/回合/结束；主持人推进、角色独立状态、事实投影；发言后生成 AI 角色回复与会中追问卡；会中不显示分数；浏览器语音识别与朗读可用（本地规则回复） |
| 总结与复盘 | 冻结纪要、玩家先自评、重点原话证据、八项能力复盘与下一行动建议；事件时间轴、当时可见证据窗口、逐字稿；转写纠错触发依赖分析失效重算 |
| 分支重练 | 对关键发言创建同身份分支，继承原配置与当时信息，父场次只读；支持分支对比与再练 |
| 专项练习 | 四类表达框架（PREP/SCQA/金字塔/FFC）及多类专项训练，提交/跳过/重练与历史 |
| 成长与记录 | 八项能力视图与可回溯证据；用量账本；同意开关（原声保存）、规则设置；Markdown/JSON/TXT 导出、单场删除、账号数据导出与注销 |
| 媒体 | 本地素材上传、读取、删除与类型/大小校验；个人原声开关控制是否保留 |

## 目录结构

```
SuperAspen/
├─ backend/            FastAPI 模块化单体
│  ├─ app/             config/database/models/schemas/seeds/main
│  │  ├─ routers/      auth templates meetings growth media
│  │  └─ services/     ai（本地规则 + 可选 DashScope）、validation
│  ├─ tests/           pytest 端到端 API 冒烟
│  └─ requirements.txt
├─ frontend/           React + Vite SPA
│  └─ src/             api.ts、views/（Login Hall Templates Editor Meeting Review Practice Growth Records Settings）
├─ docs/               PRD、OpenSpec 变更与验收记录
├─ docker-compose.yml  Dockerfile×2、nginx 反向代理
└─ .env.example        本地配置样例
```

## 配置项

见 [`.env.example`](.env.example)。后端启动时读取 `backend/.env`：

- `SUPERASPEN_JWT_SECRET`：JWT 签名密钥，生产必须替换
- `DATABASE_URL`：默认 `sqlite:///backend/data/superaspen.db`
- `SUPERASPEN_DATA_DIR`：覆盖数据目录（数据库、上传、导出）
- `SUPERASPEN_CORS_ORIGINS`：允许的前端来源，逗号分隔
- `LLM_PROVIDER`：默认 `local`；显式 `SUPERASPEN_PROVIDER=dashscope` + `DASHSCOPE_API_KEY` 可走 DashScope 兼容接口（代码存在但未在本次交付中实测）
- `SUPERASPEN_DEMO_EMAIL` / `SUPERASPEN_DEMO_PASSWORD`：演示账号

## 测试与构建

```powershell
cd backend; python -m pytest -q
cd frontend; npm run build
```

验收证据、覆盖范围与未实测项统一记录在 [`docs/VERIFICATION.md`](docs/VERIFICATION.md)。

## 已知边界（请先读）

本项目交付的是**可本地运行的完整产品闭环**，不是所有云能力的生产部署：

- **AI 与语音**：默认由确定性本地规则驱动角色回复、主持人推进与复盘，不等同于真实 Qwen/CosyVoice/Fun-ASR 模型；真实云端 LLM/ASR/TTS 未接入验收，不能宣称其质量或时延达标。
- **存储与数据库**：素材与导出保存在本地磁盘，尚未接入私有 OSS/Signed URL；数据库为 SQLite 自动建表，缺 PostgreSQL Alembic 迁移与连接实测。
- **传输协议**：会议事件经 HTTP 提交，未实现 WebSocket/断线云端重放；PixiJS 角色动画未接入，前端提供的是静态舞台退化呈现。
- **指标**：未在目标地域实测首响/字幕/插话停播 P90、ASR 错误率与单场费用。
- OpenSpec `tasks.md` 中未勾选的条目对应上述边界或尚缺完整验收的项目；已勾选项为有代码与验证证据覆盖的部分。

## License

当前仓库未声明许可证；如需对外分发，请先补充。PRD 与设计文档归原作者所有。
