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
# 语音输入（默认 ASR_PROVIDER=whisper）需要本机 Whisper；首次准备一次 base.pt 权重：
pip install -r requirements-whisper.txt
python -c "import whisper; whisper.load_model('base')"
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

### 语音会场部署说明

- 麦克风采集要求浏览器处于安全上下文：`https://` 或本机 `http://localhost` / `http://127.0.0.1`。
- 语音房间走 `/api/meetings/{id}/realtime` WebSocket；Vite 代理已启用 `ws: true`，`frontend/nginx.conf` 已配置 `Upgrade` / `Connection` 与长连接读取超时。若前置其他反向代理，需同样允许 WebSocket 升级。
- 房间在线状态与广播为单进程内存态，请用单个 API worker（默认 `VOICE_SINGLE_WORKER=true`）；需要横向扩容时应改用外置发布订阅。
- DashScope 密钥只放服务端环境变量，不要写入前端；声纹参考音频、合成缓存位于 `SUPERASPEN_DATA_DIR/private/`，不注册公共媒体、不暴露静态路径。真实语音合成/克隆/流式识别需要 `ffmpeg/ffprobe`、`DASHSCOPE_API_KEY`，声纹克隆还可能需要提供方可访问的 `VOICEPRINT_PUBLIC_AUDIO_URL`；`fake` 提供方仅在测试模式启用。
- 声纹授权可随时在“声纹”界面撤回；撤回立即阻止后续合成，本地删除及提供方删除待重试状态可由维护任务继续清理。

## 功能地图

| 模块 | 已实现能力 |
| --- | --- |
| 账号与所有权 | 注册/登录/Demo、JWT 会话、个人资料；模板、副本、会议、媒体、导出均做归属校验 |
| 版本化模板 | 3 场会议（无路可退、补给线、上线评审）× 3 组事实变体；角色卡含议程、公开/私有事实与披露条件、立场、语言约束、动作与音色；校验并给出字段级错误；草稿/发布/修订历史 |
| 个人副本 | 从模板生成个人副本，覆盖角色与配置；版本历史、恢复、删除、校验；会议创建时冻结快照与配置哈希 |
| 实时会场 | 会议创建/开始/事件流/回合/结束；主持人推进、角色独立状态、事实投影；发言后生成 AI 角色回复与会中追问卡；会中不显示分数；默认由本地规则生成回复 |
| 语音会议扩展 | WebSocket 成员邀请与坐席频道、实时字幕与增量事件、断线续传与补发；麦克风流式分段、松开提交与取消；角色声纹采集/版本化/撤销与绑定；AI 语音合成、缓存、冲突检测、播放进度上报与插话停播；声音资产与用量计量、导出、删除及清理任务 |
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
│  │  ├─ routers/      auth templates meetings growth media voice
│  │  └─ services/     ai（本地规则 + 可选 DashScope）、speech（ASR/TTS/声纹）、room（实时房间）、validation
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
- `VOICE_ENABLED`：语音会议扩展开关，默认 `true`（关闭后语音接口返回不可用）
- `ASR_PROVIDER` / `TTS_PROVIDER` / `VOICE_CLONE_PROVIDER`：`ASR_PROVIDER` 默认 `whisper`（本机离线转写，开麦说完后自动把中文语音变成会议发言）；`local` 表示显式关闭识别；配置 `DASHSCOPE_API_KEY` 并设为 `dashscope` 可启用云端实时识别。Windows 上 `TTS_PROVIDER` 默认 `sapi`（本机中文语音播报，无需外部密钥；可用 `TTS_SAPI_VOICE` / `TTS_SAPI_RATE` 调整声线和语速），其他平台默认 `local`；配置 `DASHSCOPE_API_KEY` 并设为 `dashscope` 可使用云端合成。`VOICE_CLONE_PROVIDER` 默认跟随 `TTS_PROVIDER`；`fake` 提供方仅用于测试环境（`SUPERASPEN_TESTING=1`）
- `VOICE_BROADCAST_DEFAULT` / `VOICE_AUTO_REPLY_DEFAULT`：进入语音会议时默认开启「语音播报」（发言和 AI 回复自动转成声音播放）和「自动接话」（成员开麦发言结束后由大模型针对前文回应）；两者都可在会议顶部实时开关。`LLM_RECENT_TURNS` 限制带给模型的近期真实对话条数，`LLM_SUMMARY_MAX_CHARS` 限制更早历史的摘要字符数，以控制上下文用量
- `ASR_MODEL` / `TTS_MODEL` / `DASHSCOPE_REGION`：语音模型与地域，默认 `base`（Whisper，可改为 `small` 等，越大越准但越慢）/ `cosyvoice-v3-flash` / `beijing`
- `WHISPER_DOWNLOAD_ROOT`：离线 Whisper 模型权重目录，默认 `~/.cache/whisper`，目录内需有 `base.pt`（或与 `ASR_MODEL` 同名的 `.pt`）；安装可选依赖：`pip install -r backend/requirements-whisper.txt`
- `DASHSCOPE_ASR_WS_URL`：实时转写 WebSocket 地址，默认阿里云 DashScope 实时端点
- `FFMPEG_BIN`：FFmpeg 可执行文件，用于音频格式探测与转码；未安装时依赖转码的云端链路不可用
- `VOICE_MAX_CAPTURE_SECONDS` / `VOICE_MAX_CAPTURE_BYTES`：单次麦克风采集上限，默认 120 秒 / 10 MiB
- `VOICE_SAMPLE_TTL_DAYS` / `VOICE_RETENTION_DAYS`：未使用声纹样本保留 7 天，语音资产保留 30 天
- `VOICE_TICKET_SECONDS` / `VOICE_SINGLE_WORKER`：WebSocket 票据有效期 60 秒；默认单 worker 内存房间（多 worker 需外置共享总线）

语音开麦使用步骤：进入会议 → 确认底部出现「开麦说话」→ 点击并允许浏览器麦克风权限 → 说完后点击「结束开麦」→ 等待“正在识别”完成，发言会进入会议时间线。首次识别需要加载本地模型，可能等待二三十秒；没有安装 Whisper 依赖或模型权重时接口会明确返回不可用，不会静默失败。

## 测试与构建

```powershell
cd backend; python -m pytest -q
cd frontend; npm run build
```

验收证据、覆盖范围与未实测项统一记录在 [`docs/VERIFICATION.md`](docs/VERIFICATION.md)。

## 已知边界（请先读）

本项目交付的是**可本地运行的完整产品闭环**，不是所有云能力的生产部署：

- **AI 与语音**：角色文本回复、主持人推进与复盘默认由确定性本地规则驱动；语音会议的后端协议、房间广播、声纹/TTS 缓存、隐私清理与前端交互已实现，并在 `fake` 提供方 + 浏览器虚拟麦克风下端到端验收。DashScope ASR/TTS/声纹克隆适配器代码存在但未用真实密钥联调，不能宣称其质量、时延或克隆效果达标。
- **存储与数据库**：素材与导出保存在本地磁盘，尚未接入私有 OSS/Signed URL；数据库为 SQLite 自动建表，缺 PostgreSQL Alembic 迁移与连接实测。
- **传输协议**：文本会议仍兼容 HTTP 事件提交；语音扩展新增 FastAPI WebSocket 房间频道，支持事件/音频帧序号、断线后按序号补发与重连恢复，但房间状态为进程内内存态，未做多实例共享与云端重放；PixiJS 角色动画未接入，前端提供的是静态舞台退化呈现。
- **指标**：未在目标地域实测首响/字幕/插话停播 P90、ASR 错误率与单场费用。
- OpenSpec `tasks.md` 中未勾选的条目对应上述边界或尚缺完整验收的项目；已勾选项为有代码与验证证据覆盖的部分。

## License

当前仓库未声明许可证；如需对外分发，请先补充。PRD 与设计文档归原作者所有。
