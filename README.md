# 智能文档协作（report-write）

对话驱动的长文档写作系统：用蓝本（样板）学习写法，按章节组织资料与要素，逐章检索、写作、检查，经人工确认后导出 Word / PDF。

面向述职报告、可研报告、安全评价、司法鉴定、考核材料等「有固定章节结构、需要大量引用项目资料」的长文档。总控「小墨」通过工具调用理解意图、补齐槽位、派发专员；学习 / 检索 / 写作 / 检查各管一段，不把整篇报告一次性塞给模型。

---

## 界面预览

**对话与写作准备**：左侧是会话历史与对话，右侧顶部「工作台」可进入写作准备台、全文预览。

![对话页](docs/screenshots/chat-session.jpg)

**写作准备台**：左边章节树、中间章节配置与写作要求、右边推荐片段 / 要素 / 图片，配置完成后直接开始写作。

![写作准备台](docs/screenshots/writing-prep.jpg)

**书写蓝本**：上传样板，解析目录与写法，配置资料槽后复用到写作任务。

![书写蓝本](docs/screenshots/blueprint.jpg)

**资料库**：按资料包管理文件，支持上传、解析、切片、缓存与入库。

![资料库](docs/screenshots/materials.jpg)

**资料切分**：查看单个文件的切片列表与关系图，核对每片类型与字数。

![资料切分](docs/screenshots/materials-segments.jpg)

**渲染模版与 Word 样式**：控制导出结构、页边距、字体字号、行距、缩进等版式。

![渲染模版](docs/screenshots/render.jpg)

![Word 样式](docs/screenshots/word-style.jpg)

**个人中心**：Token 用量统计、模型设置与账号管理。

![Token 统计](docs/screenshots/user.jpg)

**登录 / 注册**：账号隔离工作区，登录后进入对话。

![登录页](docs/screenshots/login.jpg)

---

## 主要功能

| 能力 | 说明 |
|------|------|
| 对话写文档 | 自然语言开写、选蓝本、分析章节、逐章或批量写作；界面点选与口语操作等价 |
| 蓝本库 | 上传 Word / PDF 样板，解析目录与写法，确认后可复用；支持配置资料槽 |
| 无蓝本路径 | 按用户描述自动生成章节目录，或从样本文件抽大纲 |
| 写作准备台 | 三栏一体化配置：章节树与章节配置、取文要素 / 引用片段、推荐片段与资料包；支持散点图与拖拽关联 |
| 要素与要素包 | 章节要点可关联键值、文件、资料片段、LLM、图片等要素；多个要素可打成要素包复用 |
| 变动要素 | 日期、编号、金额口径等每次写作都要更新的固定数据可勾成「变动要素」并置顶；写完记签名，下次开写前未改会拦下确认 |
| 资料库 / 资料包 | 按资料包管理文件；支持 MinerU 解析、按段打包切片（默认 3000 字）、LLM 标记与关系图；生成的事实库可缓存与手动清理 |
| 资料池检索 | 每章按检索词在任务资料中选片、通读归因；支持缺口定向补读与整池重读，候选片不做硬过滤 |
| 写作流水线 | 逐章「检索 → 写作 → 检查」；占位章按位置自动展开并续写；支持任务级暂停与继续（仅补未写章节） |
| 人工确认 | 章节草稿需确认后才成为正式正文；可改写、退回重写、跳过；删除内容采用「划掉标记」保留原文 |
| 全文预览 | 按大纲顺序查看已写章节、编辑正文并导出；支持 Word / PDF |
| 书写机器人 | 可配置写作风格、导出规则，绑定蓝本、资料与提示词 |
| 排版与样式 | 渲染模版控制文档骨架；Word 样式控制字体、字号、行距与页眉页脚；支持亮色 / 暗色主题 |
| 多用户 | 按账号隔离工作区、资料、要素与 Token 统计 |

---

## 技术架构

```
浏览器（Vue 3 + Ant Design Vue）
        │  HTTP / SSE
        ▼
FastAPI（report_writing.api）
        │
        ├── chat/          对话编排、总控 ReAct 工具循环、卡片与开写闸门
        ├── controller/    学习 / 大纲 / 写作 / 素材流程
        ├── agents/        总控 + Study / Search / Write / Check 专员
        ├── domain/        任务、大纲、要素、要点、章节规格等模型
        ├── services/      任务存储、资料池、流水线、渲染、用户与同步
        └── infra/         百炼 LLM、MinerU 解析、文档存储、配置与提示词
                │
                ├── MongoDB        任务 / 蓝本等文档型 JSON
                ├── MySQL          用户、蓝本目录、关联关系
                ├── Redis          会话热状态
                ├── 本地 data/     用户工作区、上传文件、资料 blob 与缓存
                └── 外部服务       阿里云百炼、MinerU 文档解析
```

### 运行时分层

| 层 | 路径 | 职责 |
|----|------|------|
| 前端 | `frontend/` | 对话、写作准备台、蓝本 / 要素 / 资料库、机器人、渲染与样式 |
| HTTP API | `backend/src/report_writing/api/` | FastAPI 路由；静态资源来自前端构建产物 |
| 对话编排 | `backend/src/report_writing/chat/` | 卡片、ReAct 总控、SSE 流式事件、工具分发 |
| 总控与专员 | `backend/src/report_writing/agents/` | LangChain 工具循环；无密钥时可用脚本模型离线跑通 |
| 领域模型 | `backend/src/report_writing/domain/` | `WritingTask`、大纲、`point_items`、要素、资料片段与章节规格 |
| 服务与存储 | `services/`、`infra/` | 任务真源、资料池与事实缓存、渲染导出、账号与 Token 统计 |
| 提示词 | `config/prompts.yml` | 所有提示词统一 YAML 管理，代码只负责加载与变量注入 |

### 核心技术栈

- **后端**：Python 3.11+、FastAPI、Pydantic v2、LangChain / LangGraph
- **前端**：Vue 3、Vite、Ant Design Vue、Vue Flow
- **模型**：阿里云百炼 OpenAI 兼容接口（主模型 / 总控模型可分开配置）
- **数据**：MongoDB（文档 JSON）、MySQL 8（关联与账号）、Redis（会话）；`REPORT_WRITING_DATABASE=file` 可纯文件运行
- **解析与导出**：MinerU 精准解析（可降级本地抽文本）；python-docx 导出 Word，WeasyPrint 导出 PDF

---

## 设计思路

**1. 总控调度专员，而不是一条死流水线。**  
总控通过工具循环决定何时调用学习、检索、写作、检查；章级流程由专员执行，按需补资料、补要素、退回重写。

**2. 蓝本是写法真源，写作任务是一次副本。**  
样板学习结果（语气、排版、章节要点）确认后进蓝本库。开写时克隆为写作任务，改要点、关联要素、出草稿都落在任务上，不改库里的蓝本。

**3. 对话是入口，写作准备台与全文预览是真源编辑器。**  
用户在对话里选路、确认、开写；工作台里改目录、要点、要素与推荐片段。开写 / 重试前以磁盘与数据库中的最新配置为准，避免缓存覆盖刚保存的关联。

**4. 资料只取命中片段，不整份硬塞。**  
资料按段落打包切片并标记；检索阶段按章节查找项选片、通读归因并写入事实库，写作只使用已采纳的依据。缺口词来自本章配置，不引入模型自造的新词。

**5. 人在回路。**  
学习结果、章节草稿都需确认。检查给出 `accept` / `revise` / `needs_human`；退回重写有上限，达到上限转人工。导出只包含已确认章节。

**6. 固定数据靠机制确认，不靠记忆。**  
日期、编号这类每次写作都要人工更新的值，勾成「变动要素」后置顶显示。写完记录数据签名；下次开写前若数据没改，就拦下并要求「确认沿用」或「去修改」。

**7. 可降级、可离线验证。**  
没有数据库时可用文件模式；没有模型密钥时用脚本模型把流程跑通；资料解析支持降级；提示词与参数都放在配置文件，便于调整与测试。

---

## 实现路径

```mermaid
flowchart TD
  A["用户：写一份××报告"] --> B{"有没有可用蓝本"}
  B -->|有| C["匹配 / 选用蓝本"]
  B -->|无| D["模版向导 / 自动生成目录 / 从样本抽大纲"]
  C --> E["确认目录与写作要点"]
  D --> E
  E --> F["写作准备台：配置要素、资料包与推荐片段"]
  F --> G["把日期、编号等勾成变动要素（置顶）"]
  G --> H{"开写前检查"}
  H -->|"要点未关联要素"| F
  H -->|"变动要素未修改"| I["确认沿用或去修改"]
  I -->|"确认沿用"| J["按章检索：选片 → 通读归因 → 事实入库"]
  I -->|"去修改"| F
  H -->|通过| J
  J --> K["Write：只用已采纳事实 + 要点 + 要素"]
  K --> L["Check：跑题 / 引用 / 要点覆盖"]
  L -->|revise| K
  L -->|accept| M["人工确认章节"]
  M -->|退回重写| K
  M -->|确认| N["正式正文"]
  N -->|继续写下一章| H
  N --> O["全文预览 → 导出 Word / PDF"]
```

1. **学习（Study）**  
   解析样板目录与正文，抽出章节序号、标题、层级、要点与排版要求，写入蓝本库；用户可修改后确认。

2. **配置要素**  
   在写作准备台把固定值、键值对、文件、资料槽 / 资料片段、LLM 生成项、图片挂到章节要点。每次写作都要更新的值勾成「变动要素」。

3. **开写前检查**  
   检查要点是否关联到任务中的真实要素，以及变动要素自上次写作后是否更新；未通过时给出清单，由用户确认沿用或去修改。

4. **检索与通读（Search）**  
   按章查找项在任务资料池中选片，逐片通读归因、抽取事实；零引用项做定向补读。检索词只来自本章配置与正文占位符。

5. **写作（Write）**  
   按块组织已归因事实 + 要点 + 要素写正文；占位章运行到对应位置时由模型展开章节结构并续写。

6. **检查（Check）**  
   核对是否跑题、引用是否落在证据上、要点是否覆盖，要求删除的内容以结构化字段返回；`revise` 时自动重写再检，同一章默认最多重试 3 轮。

7. **确认与导出**  
   用户在全文预览中确认章节；渲染套用机器人、渲染模版与 Word 样式，导出 Word / PDF。

命令行也可脱离 UI 跑通同一条流水线：`report-writing run` → `confirm` → `export`。

---

## 目录结构

```
report-write/
├── backend/src/report_writing/
│   ├── api/          # FastAPI 路由（对话、任务、蓝本、资料、要素、渲染、用户）
│   ├── chat/         # 会话编排、工具分发、卡片与闸门
│   ├── agents/       # 总控与 Study / Search / Write / Check
│   ├── controller/   # 学习 / 大纲 / 写作流程控制
│   ├── domain/       # 模型与纯函数（大纲、要素、资料片段、章节规格）
│   ├── infra/        # LLM、MinerU、Mongo/MySQL/Redis、配置与提示词
│   ├── services/     # 任务存储、资料池、事实缓存、渲染、用户
│   └── static/       # 前端构建产物
├── frontend/         # Vue 3 源码（pages / components）
├── config/           # application.yml / bailian.yml / prompts.yml
├── scripts/          # dev-serve、dev-all、MySQL / Redis 脚本
├── docs/screenshots/ # README 截图
├── examples/         # CLI 示例模版与资料
├── tests/
├── data/             # 运行时用户工作区（不提交 Git）
└── pyproject.toml
```

业务代码请从 `report_writing.domain` / `infra` / `services` 导入；包根只保留 `cli`、`api`、`controller`、`chat`、`agents` 等入口。

---

## 安装部署

### 环境要求

- Python **3.11+**（推荐 3.12 / 3.13）
- Node.js **18+**（改前端或首次构建静态页）
- MongoDB、MySQL、Redis（可本地或 Docker；离线验证可跳过）
- 可选：阿里云百炼 API Key；MinerU 文档解析 Token

PDF 导出依赖 WeasyPrint 的系统库（Pango / Cairo）。macOS 示例：

```bash
brew install pango cairo gdk-pixbuf libffi
```

未安装时 Word 导出仍可用，PDF 接口会报库缺失。

### 1. 克隆与 Python 依赖

```bash
git clone https://github.com/coco-dark/report-write.git
cd report-write

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
pip install pytest                 # 跑测试时需要
```

### 2. 本地配置（不要提交）

```bash
cp config/bailian.local.yml.example config/bailian.local.yml
cp config/application.local.yml.example config/application.local.yml
```

| 文件 | 填写内容 |
|------|----------|
| `config/bailian.local.yml` | 百炼 `api-key`；可选 `model-name` / `control-model-name` |
| `config/application.local.yml` | MySQL、MongoDB、Redis、MinerU Token |

不连库时可退回文件模式；无密钥时可用脚本模型：

```bash
export REPORT_WRITING_DATABASE=file
export REPORT_WRITING_LLM=scripted
```

### 3. 前端静态资源

生产模式由后端直接托管已构建页面：

```bash
cd frontend
npm install
npm run build      # 输出到 backend/src/report_writing/static
```

仓库若已包含 `static/` 构建产物，可先跳过，改 UI 后再构建。

### 4. 启动

**仅后端**（默认 `--no-reload`）：

```bash
export PYTHONPATH=backend/src
.venv/bin/python -m report_writing serve --host 0.0.0.0 --port 8090 --no-reload
# 浏览器打开 http://127.0.0.1:8090/
```

**开发脚本**（带异常拉起，锁文件防重复启动）：

```bash
./scripts/dev-serve.sh
```

**前后端同时开发**（Vite 代理 `/api` → 8090；热更新需 `REPORT_WRITING_RELOAD=1`）：

```bash
./scripts/dev-all.sh
# 前端 http://127.0.0.1:5173/  后端 http://127.0.0.1:8090/
```

首次启动会把 `data/` 里的机器人、蓝本、任务目录同步到数据库（若已配置）。也可手动：

```bash
.venv/bin/report-writing sync-data
```

### 5. 本地 MySQL / Redis

```bash
./scripts/mysql-dev.sh start    # 127.0.0.1:13306 / 库 anyuan
./scripts/redis-dev.sh start    # 127.0.0.1:6379
```

`application.local.yml` 中的连接串与脚本默认端口、库名对齐即可；MongoDB 默认 `mongodb://127.0.0.1:27017`，库名 `report_writing`。

### 6. 测试

```bash
.venv/bin/python -m pytest tests -q
```

### 7. 公网临时访问（SSH 反向隧道）

本地 8090 服务可通过服务器反向隧道临时对外访问，服务器 `8090` 转发到本机 `127.0.0.1:8090`：

```bash
ssh -fN -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
  -R 0.0.0.0:8090:127.0.0.1:8090 root@8.156.85.179
# 浏览器打开 http://8.156.85.179:8090/
```

前提：服务器 firewalld 已放行 `8090/tcp`，sshd 已配置 `GatewayPorts clientspecified`；本机 8090 服务停止或隧道进程退出后公网即不可访问。

---

## 命令行流水线

适合批处理或无 UI 验证：

```bash
.venv/bin/report-writing run \
  --template examples/template.json \
  --dataset examples/dataset \
  --biz-type 002 \
  --task runs/demo \
  --cache cache

.venv/bin/report-writing confirm \
  --task runs/demo \
  --template examples/template.json \
  --dataset examples/dataset \
  --chapter overview \
  --decision approve

.venv/bin/report-writing export --task runs/demo
```

其他子命令：`status` 查看状态、`rerun` 重跑、`serve` 启动 Web 服务、`sync-data` 同步数据、`repair-user-data` 修复用户目录。

确认决策：`approve` 通过；`edit` 改字后通过（加 `--text`）；`return` 退回重写；`skip` 跳过本章。

---

## 配置与环境变量

配置均在 **`config/`**：`application.yml`（运行参数）、`bailian.yml`（模型）、`prompts.yml`（提示词）。密钥只放 `*.local.yml`（已 gitignore）。

| 变量 | 作用 |
|------|------|
| `REPORT_WRITING_LLM=scripted` | 离线脚本模型，不调百炼 |
| `REPORT_WRITING_DATABASE=file` | 不连 MySQL，目录对象走本地 JSON |
| `REPORT_WRITING_DATABASE_URL` | 覆盖 JDBC |
| `REPORT_WRITING_PARSE=local` | 不用 MinerU，本地抽文本 |
| `REPORT_WRITING_REDIS_URL` | 会话 Redis，默认 `redis://127.0.0.1:6379/0` |
| `REPORT_WRITING_RELOAD=1` | uvicorn 热更新 |
| `REPORT_WRITING_HOME` | 数据根目录，默认 `data/` |
| `REPORT_WRITING_SEG_CHARS` | 资料切片字数，默认 3000 |
| `REPORT_WRITING_READ_WINDOW_CHARS` | 单次通读送模字数，默认 3000 |
| `REPORT_WRITING_MAX_REVISIONS` | 章节检查退回重写上限，默认 3 |
| `REPORT_WRITING_MAX_ADOPTED` | 每章最多采纳事实数，默认 8 |

写作侧与检查侧的上下文预算、并发数、块大小等参数均在 `config/application.yml` 的 `materials` / `writing` / `check` 段，支持配置文件与环境变量覆盖。

---

## 使用提示

1. 浏览器打开服务地址，注册 / 登录后进入对话。
2. 说「写一份××报告」，或从蓝本库选用已有样板；没有样板可直接说「不用蓝本」。
3. 打开工作台进入「写作准备」，确认目录与要点，把待补项关联到要素、资料包或推荐片段；给每次都要改的数据勾上「变动要素」。
4. 「开始写作」后按章检索 → 归因 → 起草 → 检查；变动要素未更新会先弹确认。可随时暂停任务，继续时只补没写过的章节。
5. 在「全文预览」确认章节，确认后导出 Word / PDF。若 PDF 失败，先装 Pango / Cairo，或只用 Word。

运行时数据在 `data/users/<userId>/workspace/`，上传文件与缓存不要提交到 Git。
