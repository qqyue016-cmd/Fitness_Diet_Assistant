# 健身饮食助手 Fitness Diet Assistant

围绕「**每日营养目标 → 实际摄入 → 缺口反馈**」闭环的健身饮食管理工具。支持**一句话自然语言记录**（LLM 解析 + 确定性护栏校验）、**AI 对话助手**（查营养、算缺口、直接帮记、答营养原理并标注出处），也保留传统表单录入。核心原则：**确定性计算全部交给代码，AI 只做意图理解、参数抽取与解释**。

## 功能

- **个性化营养计划**：Mifflin-St Jeor 公式算 BMR / TDEE，按目标（增肌 / 减脂 / 维持）调整每日热量与三大营养素分配
- **自然语言记录**：一句话描述饮食 → LLM 解析为结构化数据 → 护栏做库内匹配与范围校验 → 分级结果经用户确认后写库
- **AI 对话助手**：多轮对话、SSE 流式输出；模型自主调用 7 个工具完成「查营养 / 查摄入缺口 / 写记录 / 撤销记录 / 检索营养知识」
- **营养知识问答（RAG）**：9 篇中文营养学语料（35 个知识块），向量检索后基于材料作答，界面展示「参考资料」——文档、小节与原始出处
- **手动记录与缺口分析**：按日期选食物 + 克数，支持删除回退；实时计算「已摄入 vs 目标」差值
- **REST API**：10 个业务端点，确定性端点 8 个 + AI 端点 2 个（含 SSE 流式对话），另有运维端点 `/health`
- **容器化部署**：API / UI 两个镜像 + compose 编排，健康检查控制启动顺序；UI 镜像用白名单 `COPY`，物理上不含服务端模块
- **食物库**：内置 104 条常见食物（每 100g 的热量 / 蛋白质 / 脂肪 / 碳水）
- **可复现评测**：30 题标注集，检索层算 R@3 / R@1 / MRR

## 技术栈

Python 3 · SQLite · Streamlit · FastAPI · Pydantic · PyYAML · httpx · pytest · Docker / Docker Compose

**AI**：LangChain / LangGraph（`create_agent` 工具编排）· `langchain-openai` 接入通义千问（阿里百炼 OpenAI 兼容模式，`qwen-plus`）· 自建模型工厂（`llm/factory.py`：配置驱动 + 按角色分档 + 单例缓存）

**RAG**：Chroma（cosine）· 百炼 `text-embedding-v3`（1024 维）· 按 Markdown 标题的结构感知切分

## 项目架构

UI 与 API 是**两个独立进程**，UI 只通过 HTTP 访问后端，进程内不 import 任何服务端模块：

```
browser
   │
   ▼
app.py / pages/        Streamlit UI（:8501）
api_client.py          httpx 客户端 —— UI 侧唯一出口
   │  HTTP
   ▼
api/                   FastAPI REST 层（:8000）
   │
   ▼
service.py · ai/       业务编排 · 解析护栏 · 工具编排
   │
   ▼
rag/ · llm/            检索 · 模型工厂
   │
   ▼
db.py · calc.py        数据访问 · 纯计算
config/*.yaml · utils/
```

层内引用只能向下，不反向。这条约束的目的**不是**把 AI 做成可删除的插件（本项目 AI 与后端一体交付），而是**限制变更的传导范围**：换模型、换检索方案、重构 Agent 编排，都不需要动 `db` / `calc` / `service`；改造 UI 也不需要碰后端。

**进程边界与分层边界是两件不同的事**，各有各的判据：

| 边界 | 判据 | 怎么验 |
|---|---|---|
| 进程边界 | UI 进程加载的服务端模块为空 | `AppTest` 内查 `sys.modules`：`chromadb` / `langchain` / `openai` / `rag` / `ai` / `api` / `db` / `service` / `llm` 全为 `None` |
| 分层边界 | 依赖单向、变更不向下渗透 | `sys.modules['ai'] = None` 后再 `import rag` / `llm` 仍成功 |

UI 镜像把第一条边界固化成了物理事实：白名单 `COPY` 让 `/app` 里根本不存在 `db.py`、`ai/`、`rag/`、`api/`。手滑写一行 `from db import ...`，本地 `.venv` 可能跑得起来，容器启动立刻 `ModuleNotFoundError`。

| 层 | 文件 | 职责 |
|---|---|---|
| 入口 | `api/` | 路由、请求响应模型、统一错误契约 |
| 入口 | `app.py` / `pages/*.py` | 页面渲染、交互、会话状态 |
| 入口 | `api_client.py` | HTTP 客户端，封装 12 个端点调用与错误转换 |
| 编排 | `service.py` | 组合数据与计算，输出结构化结果 |
| 编排 | `ai/` | 自然语言解析、护栏、工具编排、链路编排 |
| 能力 | `rag/` | 语料切片、向量建库、检索与上下文拼装、出处解析 |
| 能力 | `llm/` | 按角色构造 `ChatOpenAI` / `OpenAIEmbeddings` |
| 基础 | `db.py` · `calc.py` | 数据访问 / 纯计算 |
| 基础 | `config/*.yaml` · `utils/` | 配置、路径解析、日志、出处解析、门禁 |

### `ai/`

| 文件 | 职责 |
|---|---|
| `parser.py` | 口语 → 结构化 JSON（LCEL 管道：Prompt → Model → JsonOutputParser） |
| `guard.py` | 确定性护栏：库内匹配（精确 → 模糊 → 歧义）+ 克数校验 |
| `pipeline.py` | 串联 `parser → guard`，对 UI 暴露单一入口 |
| `tools.py` | 7 个工具（5 只读 + 2 写）+ `UserCtx` 上下文（`ToolRuntime` 注入） |
| `agent.py` | `create_agent` 构建 + `chat_stream` 流式事件流 |
| `error.py` | `AIServiceError`：AI 层对外唯一的异常类型，供 `agent` 与 `pipeline` 共用 |

**工具清单**：

| 工具 | 参数 | 用途 |
|---|---|---|
| `search_foods_tool` | `keyword` | 名称不完整时模糊搜索 |
| `query_food_tool` | `name` | 名称确定时精确查询 |
| `today_report` | 无 | 今天的摄入与缺口（含明细 id） |
| `report_by_date` | `date` | 指定日期 |
| `search_knowledge` | `query` | 检索营养知识库，返回带编号与出处的段落 |
| `add_meal` | `food`, `grams` | 写入记录（复用护栏 + 幂等检查） |
| `delete_meal` | `record_id` | 撤销记录（id 必须来自查询结果） |

分工原则：**数据类问题走数据库，知识类问题走向量库**。prompt 明确「用户自身的目标值、摄入量必须走数据工具，不得用知识库中的通用数值替代」——否则模型会拿语料里的 BMR 公式自己算，而不是查实际记录。

### `rag/`

| 文件 | 职责 |
|---|---|
| `vector_store.py` | 读 CSV 语料 → 按 `##` 二级标题切分 → 建 Chroma 索引 |
| `rag_service.py` | `search` 检索 → `build_context` 拼装编号上下文 → `parse_sources` 反解析出处 |

`parse_sources` 是纯正则函数，但 `rag_service.py` 在模块级构造 `VectorStoreService()`，会连带打开 chroma 目录并读取 embedding key。UI 只需要这个正则，所以把它抽到 `utils/rag_parse.py`（只 `import re`）—— UI 侧模块数从 2040 降到 117。`rag_service.py` 保留 re-export，调用方与测试零改动。

### `llm/` 模型工厂

`get_chat_model(role)` / `get_embedding_model()` 从 `config/llm.yaml` 取参数构造客户端，`lru_cache` 保证同角色单例。三点约束：**换模型只改 YAML**（模型名、地址、温度、重试次数只有一个来源）；**按角色分档**（`default` 服务对话与解析，`judge` 服务评测判分，避免自我偏袒）；**`api_key` 缺失在构造期报错**（否则拖到首次调用才返回 401，离根因太远）。

`check_embedding_ctx_length=False` 刻意不放进 YAML：它是「非 OpenAI 官方端点必须关闭」的服务约束，属代码不属配置。

## 快速开始

### 方式一：Docker（推荐）

```bash
cp .env.example .env          # 填入 DASHSCOPE_API_KEY
docker compose up -d --build
```

浏览器打开 `http://localhost:8501`。API 文档在 `http://localhost:8000/docs`。

首次构建约 3–5 分钟（API 镜像要装 `chromadb` → `onnxruntime`）。之后改源码需要 `--build`：

| 改动 | 命令 |
|---|---|
| `.env` 里的值、端口映射 | `docker compose up -d <service>` |
| `.py` 源码、`requirements*.txt`、`Dockerfile` | `docker compose up -d --build <service>` |

源码是通过 `COPY` 打进镜像的，不是挂载——不 `--build` 改不动容器里的代码。

### 方式二：本地进程

```bash
pip install -r requirements.txt
python scripts/init_db.py          # 建表并导入食物数据
python -m rag.vector_store         # 建向量索引（35 个知识块）
```

两个终端分别启动：

```bash
uvicorn api.main:app --reload      # REST API，默认 8000
streamlit run app.py               # UI，默认 8501
```

UI 通过 `API_BASE_URL`（默认 `http://127.0.0.1:8000`）访问后端。**必须先起 API**：UI 首屏会拉食物名称列表，拿不到就显示「后端服务不可用」并 `st.stop()`。

两个进程独立启动——Streamlit 的重跑模型会反复触发 FastAPI 启动，不要塞进同一个进程。

需要环境变量 `DASHSCOPE_API_KEY`（阿里百炼）。`ai/parser.py` 在模块级构造模型，缺该变量时应用无法启动。

## API

`api/` 采用 `api → service / db / calc` 与 `api → ai` 的单向依赖。所有业务端点前缀 `/api/v1`。

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/api/v1/plan` | 由身体信息生成 BMR / TDEE / 宏量目标 |
| GET | `/api/v1/foods?name=` | 按名称精确查询单个食物 |
| GET | `/api/v1/foods/search?keyword=&limit=` | 关键词模糊搜索（下拉补全） |
| GET | `/api/v1/foods/names` | 全部食物名称（`list[str]`，UI 下拉框初始化） |
| POST | `/api/v1/intake` | 记录一笔摄入 |
| GET | `/api/v1/intake?date=` | 查某日摄入明细（`date` 缺省为今天） |
| DELETE | `/api/v1/intake/{id}` | 删除一笔摄入，成功返回 204 |
| POST | `/api/v1/summary` | 某日汇总：明细 / 已摄入 / 缺口 |
| POST | `/api/v1/parse` | 口语描述 → 结构化食物列表（调用 LLM，2~5s） |
| POST | `/api/v1/chat` | AI 对话，SSE 流式（调用 LLM） |
| GET | `/health` | 存活探针（不带版本前缀，供容器健康检查） |

`/foods/names` 单独存在而不是复用 `/foods/search`：`keyword` 有 `min_length=1`，而 `limit` 上限 50 小于食物总数 104。要一次拿全量，只能有一个不截断的端点。它返回 `list[str]` 而不是 `list[FoodOut]`——UI 下拉框只要名称，BFF 裁剪省掉 104 条 × 5 个数值字段。

`/health` 放根路径且不查库：它回答「进程活着吗」，业务端点回答「数据取得到吗」。混用会让探针每 10 秒往访问日志刷一行业务查询（一天 8640 行），且探针失败时分不清是进程死了还是库坏了。

### `/chat` 的 SSE 帧

`Content-Type: text/event-stream`，每帧一个 `data:` 行，事件类型放在 JSON 的 `type` 里：

| type | 字段 | 说明 |
|---|---|---|
| `text` | `content` | 模型输出的文字片段 |
| `tool` | `name`, `id` | 工具调用开始 |
| `tool_result` | `content`, `name`, `id` | 工具返回，`content` 是引用溯源的来源 |
| `done` | 无 | 正常结束哨兵 |
| `error` | `code`, `message` | 流内异常。**出错时不发 `done`**，客户端据此区分「说完」与「断了」 |

```bash
curl -N -X POST http://127.0.0.1:8000/api/v1/chat \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"鸡胸肉多少卡"}],"target":{"kcal":3010.2,"protein_g":126,"fat_g":63,"carb_g":484.8},"goal":"增肌"}'
```

### 错误契约

统一错误体，`code` 给机器分支，`message` 给人看：

```json
{"error": {"code": "FOOD_NOT_FOUND", "message": "食物不存在：榴莲", "detail": null}}
```

| HTTP | code | 场景 |
|---|---|---|
| 422 | `VALIDATION_ERROR` | 字段类型错 / 越界 / 枚举非法 / 日期格式非法 / 空白关键词 |
| 404 | `FOOD_NOT_FOUND` | 食物名不存在 |
| 404 | `INTAKE_NOT_FOUND` | 删除的 id 不存在 |
| 502 | `AI_UPSTREAM_ERROR` | AI 上游不可用（超时 / 限流） |
| 500 | `DATABASE_ERROR` | 数据访问失败 |
| 500 | `INTERNAL_ERROR` | 未预期异常 |

三个关键做法：

- **`response_model` 是白名单不是注解**：`db` 层 `SELECT *` 返回全部列，响应模型只声明对外字段，多出来的自动裁掉——表加列或加敏感字段都自动安全。
- **输入约束只放在请求模型**：响应模型加 `gt/le` 会让「库里有一条超范围的旧记录」变成「接口 500」。
- **端点用普通 `def`**：`db` 是同步 `sqlite3`、`ai` 是同步 LangChain，全程无 `await`。写成 `async def` 会让请求在事件循环里串行排队，`def` 由 FastAPI 自动丢进线程池。

## 容器化与部署

两个镜像，职责单一。

| 镜像 | 基础 | 依赖 | 内容大小 | 启动命令 |
|---|---|---|---|---|
| `diet-api` | `python:3.13-slim` | `requirements.txt`（全量） | 1.53 GB | `uvicorn api.main:app` |
| `diet-ui` | `python:3.13-slim` | `requirements-ui.txt`（3 个包） | 782 MB | `streamlit run app.py` |

三个决定镜像质量的做法：

**① `COPY` 用白名单，不用 `COPY . .`。** UI 镜像只拷 `app.py` / `api_client.py` / `pages/` / `utils/` / `config/`。这不是省体积——`ai/`、`rag/` 不 import 就不会加载。真正的作用是让「UI 不依赖服务端」变成**编译期约束**：`/app` 里不存在 `db.py`，写错 import 立刻报错。

**② `config/` 必须整目录拷。** `utils/config_tool.py` 在模块级加载全部 6 个 YAML，缺一个整个 UI 起不来。这类「模块级副作用」是白名单 `COPY` 最容易漏的地方。

**③ 时区用 POSIX 字符串而不是 tzdata。** UI 镜像写 `ENV TZ=CST-8`，glibc 内置解析，不需要 `/usr/share/zoneinfo/` 文件，省掉整个 apt 层。代码里没有用 `zoneinfo.ZoneInfo("Asia/Shanghai")`——它查文件不查环境变量，那样就必须装 tzdata。

`docker-compose.yml` 的关键配置：

| 配置 | 作用 |
|---|---|
| `healthcheck` + `depends_on: condition: service_healthy` | UI 等 API 真正能响应再启动，不是等容器创建 |
| `API_BASE_URL=http://api:8000` | compose 内建 DNS 按服务名解析，容器 IP 变化不影响 |
| `api` 用 `env_file: .env`，`ui` 用 `environment:` | UI 容器内**没有** `DASHSCOPE_API_KEY`——它是唯一对外暴露的服务，不该持有凭证 |
| 只挂 `./data:/app/data` | UI 零挂载；`logs/` 刻意不共享（见下） |
| exec 形式 `CMD` | PID 1 直接是 uvicorn / streamlit，`SIGTERM` 能转发，`docker stop` 干净退出 |

**探针必须用 `python -c`，不能用 `curl`。** `python:3.13-slim` 没有 `curl`，写了会让容器永远 `unhealthy`，然后 UI 永远起不来。`urllib.request` 在标准库，成功返回 0、抛异常返回非零，正好是探针语义。

**`logs/` 为什么不挂卷。** `utils/logger_tool.py` 同时挂了 `StreamHandler` 和 `FileHandler`：日志走 stdout 就能被 `docker compose logs` 看到，挂卷纯属多余。而卷一旦共享，容器内进程和宿主机进程会写同一个 `Diet_Assistant_YYYYMMDD.log`——文件名不带进程区分，两个写者必然撞。Windows 上表现为写打开 `ERROR_ACCESS_DENIED`，且删除、改名、清属性全部失败，只有重启 Docker Desktop 才释放。**一个共享目录只给一个写者。**

### 可选：公网演示

`docker compose up -d` 加一条隧道即可对外：

```bash
cloudflared tunnel --url http://localhost:8501
```

Quick Tunnel 从本机主动向 Cloudflare 边缘建出站长连接，不需要公网 IP、不需要路由器端口映射。

**但页面是零认证的**，暴露前必须加门禁。`utils/auth_gate.py` 校验 URL 查询参数 `?k=<token>`，未配置 `DEMO_ACCESS_TOKEN` 时直接放行（本地开发不受影响）。启用方式：

```bash
# .env
DEMO_ACCESS_TOKEN=<随机串>
# docker-compose.yml 的 ui.environment
- DEMO_ACCESS_TOKEN=${DEMO_ACCESS_TOKEN}
```

门禁必须在 `app.py` 和 `pages/1_AI_Mode.py` **两处**都调用：Streamlit 把 `pages/` 下每个文件当独立脚本执行，只拦 `app.py` 等于给 AI 页面留后门。在 `app.py` 里，调用位置必须在 `st.set_page_config()` **之后**——它是全页第一条 Streamlit 命令。

URL 令牌的强度只够挡住随机扫到的人（令牌会进浏览器历史与 CDN 日志）。需要更强时上 nginx `auth_basic` 或 Cloudflare Access，代价是前者要正确处理 WebSocket 的 `Upgrade` / `Connection` 头，写漏了页面能加载但永远卡在 "Connecting..."。

## 目录结构

```
Fitness_Diet_Assistant/
├── app.py                  # Streamlit 应用入口（我的计划 / 今日记录）
├── api_client.py           # HTTP 客户端（12 个函数 + ApiCallError）
├── api/                    # REST 层
│   ├── main.py             # 应用装配 + 路由注册 + /health
│   ├── deps.py             # 依赖（日期参数）
│   ├── errors.py           # 统一错误契约 + 4 个处理器
│   ├── schemas.py          # 请求 / 响应模型
│   └── routes/
│       ├── plan.py         # POST /plan
│       ├── foods.py        # GET /foods · /foods/search · /foods/names
│       ├── intake.py       # POST / GET / DELETE /intake
│       ├── summary.py      # POST /summary
│       ├── ai_parse.py     # POST /parse
│       └── ai_chat.py      # POST /chat（SSE）
├── pages/
│   └── 1_AI_Mode.py        # AI 对话助手
├── service.py              # 业务编排层
├── db.py                   # 数据访问层（SQLite）
├── calc.py                 # 计算层（纯函数）
├── ai/                     # AI 能力层
│   ├── parser.py           # 口语 → 结构化
│   ├── guard.py            # 确定性护栏
│   ├── pipeline.py         # parser → guard 编排
│   ├── tools.py            # 工具定义 + UserCtx 上下文
│   ├── agent.py            # Agent 构建 + 流式事件流
│   └── error.py            # AIServiceError
├── rag/                    # 知识检索层
│   ├── vector_store.py     # 语料切分 + 向量建库 + 检索
│   └── rag_service.py      # 上下文拼装 + 出处解析（re-export）
├── llm/                    # 模型工厂
│   └── factory.py          # get_chat_model(role) / get_embedding_model()
├── evals/                  # 评测（不参与运行时）
│   ├── dataset.py          # 加载评测集 + 标注校验
│   ├── retrieval_eval.py   # 检索层：R@1 / R@3 / MRR
│   ├── generation_eval.py  # 生成层：faithfulness / correctness
│   ├── run_eval.py         # 串联、报告、落盘
│   └── results/            # 每次运行的明细 JSON
├── config/
│   ├── SQLite.yaml         # 数据库路径与表名
│   ├── calc.yaml           # 营养计算系数
│   ├── foods.yaml          # 食物数据源路径
│   ├── chroma.yaml         # 向量库参数
│   ├── llm.yaml            # 模型供应商、各角色模型与参数
│   └── evals.yaml          # 评测集路径
├── utils/                  # 配置加载 · 路径解析 · 日志 · 出处解析 · 访问门禁
│   ├── config_tool.py
│   ├── path_tool.py
│   ├── logger_tool.py
│   ├── rag_parse.py        # parse_sources（只依赖 re）
│   └── auth_gate.py        # ?k= 令牌校验
├── scripts/init_db.py      # 建表 + 导入食物数据
├── tests/                  # pytest
├── data/
│   ├── foods.csv           # 食物营养数据（104 条）
│   ├── foods.db            # SQLite 数据库
│   ├── knowledge/          # 营养知识语料（9 篇 CSV）
│   ├── eval_data/          # 评测集（30 题）
│   └── chroma/             # 向量索引（可由语料重建，不入版本库）
├── logs/
├── Dockerfile.api          # API 镜像（全量依赖）
├── Dockerfile.ui           # UI 镜像（白名单 COPY，3 个依赖）
├── docker-compose.yml      # 两服务编排 + 健康检查
├── .dockerignore
├── requirements.txt        # 全量
├── requirements-ui.txt     # UI 侧：streamlit / httpx / PyYAML
├── requirements-dev.txt
├── .env.example            # 占位符，真实 .env 不入库
└── DEVLOG.md               # 开发日志
```

## 测试

```bash
pip install -r requirements-dev.txt
pytest          # 104 passed
```

| 文件 | 条数 | 覆盖 |
|---|---|---|
| `test_calc.py` | 24 | 计算公式的正常值与边界值（如碳水的负值保护） |
| `test_db.py` | 23 | 增删查、日期规范化、越界输入、`LIKE` 通配符字面化 |
| `test_guard.py` | 13 | 护栏的分级匹配、边界输入、规范名替换 |
| `test_tools.py` | 7 | 工具写入前置校验、幂等、删除与回显字段 |
| `test_service.py` | 6 | 服务层编排结果的结构与字段完整性 |
| `test_rag_service.py` | 1 | `build_context` 与 `parse_sources` 的契约往返 |
| `test_api.py` | 30 | 10 个业务端点 + `/health`：状态码、错误码、数值、状态变更、SSE 帧序列 |

`test_api.py` 里 `/parse` 与 `/chat` 全部 `monkeypatch` 掉模型调用，零真实 LLM 请求——不是为了快，是为了**不烧额度、不受网络抖动、不往 `intake` 塞脏数据**。patch 的目标是路由模块的命名空间（`api.routes.ai_parse.parse_and_validate`），不是 `ai.pipeline` 里的原函数：`from ... import` 之后名字已经绑定在引用方。

测试经过**变异测试**验证：故意在实现中植入缺陷（改公式系数、注释路由注册、改字段名），确认对应用例会失败。只断言 `status_code == 200` 的测试通不过这一关——它拦不住任何实现变化。

变异也有判据：**先确认这个变异是否改变可观测行为**。把 `yield done` 从 `try` 外挪到 `try` 内的末尾，测试不红是正常的——`for` 已被异常跳出，那行根本走不到，属等价变异。真正拦住「出错后继续发 done」的是 `except` 里的 `return`。等价变异抓不到，不等于测试无效。

## 评测

RAG 效果不能靠「读起来还行」判断。项目内置双层评测：**检索层**衡量「该召回的资料有没有召回」，**生成层**衡量「回答是否被材料支持、是否与标准答案一致」。评测代码不参与运行时，删掉不影响应用。

评测集 `data/eval_data/eval_set_v1.json`，30 题，每题标注 `gold_chunk` 与 `ground_truth`。题型分布：事实型 11 · 误区判断型 7 · 应用型 6 · 换算型 2 · 对比型 2；难度 easy 11 / medium 14 / hard 5。`check_dataset()` 运行前三项校验：必填字段、`id` 唯一、`gold_chunk` 必须真实存在于向量库。

| 层 | 指标 | 定义 |
|---|---|---|
| 检索 | Recall@3 | top-3 中包含 `gold_chunk` 的题目占比 |
| 检索 | Recall@1 | `gold_chunk` 排在首位的题目占比 |
| 检索 | MRR | 命中排名倒数的均值，未命中记 0 |
| 生成 | faithfulness | 回答中的事实性断言被检索材料支持的比例 |
| 生成 | correctness | 与 `ground_truth` 结论是否一致 |

两层分开测的原因：**召回成功不等于答对**——存在「忠实于检索材料、但与标准答案不一致」的样本，问题出在 top-3 里的干扰块。

检索层结果（30 题，k=3，cosine）：

| 指标 | 值 |
|---|---|
| Recall@3 | **96.7%**（29/30） |
| Recall@1 | 90.0%（27/30） |
| MRR | 0.9333 |

检索层零波动：三次重复运行，R@3 / R@1 / MRR 逐位相同。miss 固定为 `id=6`（`02_s2`）。

**生成层基线暂不公布。** 判分器出现过两次方向相反的失效：示例里带具体断言 → 模型照抄 → 假阳性；去掉示例只留格式占位 → 30 题全部 1.0、无据可判 → 假阴性。当前用聚合指标观察，不对外声称基线。参考区间（三轮均值，不作基线）：faithfulness 0.8929 / correctness 0.7444，含 3 题已知污染。

实测噪声地板远小于早期估计：faithfulness 极差 0.012、correctness 极差 0.033。**单题分数不可信**——30 题中有 8 题三次不一致，5 题的 correctness 直接翻转，只用聚合值。

复现：

```bash
python -m evals.retrieval_eval     # 只跑检索层：30 次 embedding，不消耗生成额度
python -m evals.run_eval           # 全量：每题 1 次生成 + 2 次判分
python -m evals.run_eval 5         # 只跑前 5 题，调 prompt 时用
```

结果落到 `evals/results/eval_YYYYMMDD_HHMM.json`，`meta` 记录模型、embedding、k、阈值。

## 关键约定

1. **模型只负责转录，代码负责校验**。prompt 明确「只按原话转录，不判断数值是否合理」，所有权值与存在性判断交给 `guard.py`——模型没有数据源的访问权。
2. **护栏输出分级结果**。`ok` / `ambiguous` / `not_found` / `invalid` 四级，任何不确定状态都**不静默写入**。
3. **写操作必须由动作触发**。Streamlit 的 rerun 模型下，副作用不能放在渲染路径上，否则每次交互都会重放。同理，`st.rerun()` 只能放在 `else` 分支里——放进 `try` 会让刚弹给用户的错误提示被重跑抹掉，且 `pop` 掉的数据再也拿不回来。
4. **引用出处由系统附带，不依赖模型标注**。实测在 prompt 要求「标注 `[1]`」后模型一次都没写；改为从工具返回值反解析 `parse_sources`，UI 独立展示「参考资料」，确定性 100%。
5. **metadata 不参与 embedding**。想让标题影响检索必须拼进 `page_content`；实测带前缀使 R@1 从 86.7% 提升到 96.7%。语料有 `##` 二级标题时按结构切（35 块），不用按长度兜底切（会切出 79 块，其中 15 处数字被切断）。
6. **一个共享目录只给一个写者**。容器与宿主机不共用日志目录；UI 容器不挂数据卷也不持有 API key。容器该拿到什么，由 `COPY` 白名单和 `environment` 两层共同约束。

## 版本

| 版本 | 主要内容 |
|---|---|
| **V1** | 确定性内核：食物库 · 营养计算 · 摄入记录 · 缺口分析 · Streamlit |
| **V2** | 自然语言解析 · 确定性护栏 · 分级确认 UI · Tool Calling（7 个工具）· 流式多轮对话 · 对话式写库 · 营养知识 RAG（含引用溯源）· 双层评测框架 · 模型工厂 |
| **V1.5** | REST 层：10 个业务端点（含 SSE 流式对话）· Pydantic 校验 · 统一错误契约 · `/foods/names` · UI 全面改走 HTTP（UI 进程零服务端模块）· 双镜像 + compose 编排 · 健康检查控制启动顺序 · 公网演示与访问门禁 · 104 条测试 |

设计思路：先用确定性代码把领域逻辑固化好，再让 LLM 承担调度层——比直接堆 prompt 更可控、可测试。
