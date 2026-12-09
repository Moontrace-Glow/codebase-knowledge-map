---
name: codebase-knowledge-map
description: "Convert a local multi-file code project into a structured knowledge pack: project overview, per-module knowledge cards, a learning path with prerequisites plus a key-difficulty list, and a machine-readable index JSON. Trigger when the user points at a readable local multi-file project directory and asks to understand its overall framework, get an onboarding map, turn it into reviewable knowledge cards, or asks which gaps to fill first. Do not trigger for: explaining or fixing a code snippet, writing README or API docs, code review or security audit, performance tuning or refactoring, generic API or concept Q&A, plain file or LOC counting, or a single-file target."
description_zh: "把本地多文件代码项目转化为结构化知识包：项目总览、按模块组织的知识卡片、含先修顺序与重点难点的学习路径、机器可读索引 JSON。触发：用户指向一个可读的本地多文件项目目录，要求梳理整体框架、要一份上手地图、整理成可复习的知识卡片，或问先补哪些空白。不触发：局部代码讲解或修 bug、写 README 或接口文档、代码审查与安全审计、性能优化与重构、通用接口或概念问答、单纯统计文件数或行数、目标是单个文件。"
description_en: "Convert a local multi-file code project into a structured knowledge pack: project overview, per-module knowledge cards, a learning path with prerequisites plus a key-difficulty list, and a machine-readable index JSON. Trigger when the user points at a readable local multi-file project directory and asks to understand its overall framework, get an onboarding map, turn it into reviewable knowledge cards, or asks which gaps to fill first. Do not trigger for: explaining or fixing a code snippet, writing README or API docs, code review or security audit, performance tuning or refactoring, generic API or concept Q&A, plain file or LOC counting, or a single-file target."
display_name: 项目代码知识化
display_name_en: Codebase Knowledge Map
version: 1.0.0
author: anonymous
---

# 项目代码知识化

把用户指定的本地代码项目变成一套可寻址、可复习、按学习难度排序的知识包：项目总览一份、按模块组织的知识卡片若干、学习路径与重点难点清单一份、机器可读索引 JSON 一份。目标是让读者建立项目心智模型，并知道自己接下来该先学什么。

四项产出物按「总览 → 卡片 → 学习路径 → 索引」的顺序阅读，索引仅作辅助。

## 触发条件

**何时用**（与 frontmatter 的触发句一致，且更具体）：

- 「帮我把这个项目梳理一下，我想快速搞懂它的整体框架」
- 「我要接手这个仓库，先看什么？给我一份上手地图」
- 「把项目里的知识点整理成知识卡片，方便我以后复习」
- 「结合我学过的课程，告诉我学这个项目要先补哪些空白」
- 「生成这个项目的知识包 / 学习路径 / 项目总览文档」
- 用户指向一个本地目录并表达「理解 / 梳理 / 学习 / 知识化 / 上手」意图

两个条件同时成立才触发：对象是**多文件的本地项目**，且意图是**建立整体理解或形成可复习的知识体系**。缺一即不触发。

**何时不用**（与 frontmatter 的「不触发」条款逐条对应，结论必须一致）：

- 解释某个函数或几行代码在做什么 —— 局部讲解，对象是片段；本技能不替代逐行讲解。
- 修某个报错或改某个 bug —— 产出是代码改动，不是知识包。
- 写 README 或补接口文档 —— 面向外部使用者的文档，目标不同。
- 做代码审查或安全审计 —— 本技能不做审计，也不评价代码质量。
- 问某个库的接口怎么用、某参数是什么 —— 通用问答，无项目锚点。
- 统计文件数或代码行数 —— 纯度量，脚本即可完成。
- 问性能怎么优化、怎么重构 —— 需要改变代码，本技能全程只读。
- 问某个框架是什么、讲讲某个抽象概念 —— 概念问答，无项目锚点；除非用户明确要求「放进本项目语境做成卡片」。
- 目标路径不存在、不可读或为空目录 —— 前置校验失败，走报错路径而不是硬生成。
- 目标是单个文件或单个脚本 —— 不满足多文件条件，建议改为局部讲解。

**混合请求**（「先修 bug，再整理项目」）：只承担知识包部分，并在输出中显式声明其余部分不在本技能范围；同时提示知识包应基于稳定代码状态生成，建议先完成代码改动，否则知识包会立即过期。一次请求内不把代码修改建议混进知识包正文。

## 背景档案（触发后先询问）

技能包**不内置任何用户背景**，也不存在默认档案。触发后、落盘任何产出物之前，先向用户询问背景档案；未获得前不得从上一次会话或技能包示例推断，也不得填入占位值冒充已知信息。

询问项（一次问清，不重复问已知信息）：

1. 用户类型：学生 / 工程师。用户已明确声明的不再问。
2. 学生：已修课程名列表；可附学校 / 专业 / 年级，仅作可读元信息，不参与校验。工程师：已掌握技术栈列表。
3. 用户拒绝提供或答「不知道」时不再追问；按缺字段路径处理，学习路径相关行写「未提供」并说明影响范围。

获得后：

- 组装 JSON：`{"schema_version":"1.0.0","kind":"student|engineer","completed_courses":[...],"tech_stack":[...]}`，可选附带 `school` / `major` / `grade`。列表长度与内容完全由用户当场提供，不设默认值，也不要求固定项数。
- 写入系统临时目录下的 JSON 文件（**不得**写进技能包、目标项目或知识包），仅用于本轮 `--profile`；`index` 与 `check` 传同一路径。
- 本轮 `check` 通过并交付后删除该临时文件。后续若用户要求重新校验，重新询问，不复用旧答案。
- 临时档案不进入 `index.json` / `facts/*.json`：索引只记录来源标签 `user`，不记录路径。

## 工作流程

七步，每步写明读什么、产出什么、失败怎么办。

1. **预检**：读用户给出的目标目录，确认它是可读的本地多文件项目目录。产出：无文件落盘。失败怎么办：路径不存在 / 不可读 / 不是目录 / 空目录 / 无可识别源码时，不落任何文件，按 `scan` 的 stderr 报错码告知用户缺什么（需提供本地可读副本、项目根层级是否正确），本技能不联网 clone。
2. **采集事实**：读目标项目目录（只读），运行 `scripts/kmap.py scan`、`deps`、`entries` 三个子命令，并在写入前与用户确认输出目录。产出：`<知识包>/facts/facts-tree.json`、facts-deps.json、facts-entries.json。失败怎么办：参数错（exit 2）按提示改参数；项目为空或无源码（exit 3）回到第 1 步；输出目录非空且未加 `--overwrite` 时脚本会列出现有内容并拒绝写入，此时换空目录或显式加 `--overwrite`。
3. **读取事实与抽读源码**：读三份事实 JSON，并按需抽读目标项目中的真实文件（facts-tree.json 的 `tree` 列出全部相对路径）。产出：头脑中的模块候选与入口候选，不落盘。失败怎么办：缺某份事实 JSON 时补跑对应子命令，不要凭印象填内容。
4. **写总览与卡片**：读三份事实 JSON 与抽读到的源码，按 `references/output-contract.md` 的格式契约写 overview.md 与 `cards/<模块slug>/NN-<概念slug>.md`。产出：总览一份 + 每模块 3 至 10 张卡片（卡片总数不超过 60）。失败怎么办：写完后立刻用 `scripts/kmap.py check <知识包> --project <项目根> --only overview,cards` 自查，按报错里的「期望标题 / 实际标题」修正；小节标题必须逐字符等于契约。
5. **写学习路径**：读已落盘的卡片集合与上一节询问得到的临时档案（`scripts/kmap.py profile --profile <临时档案>` 输出的 `courses` / `missing_fields`），写 learning-path.md。产出：学习顺序（先修项须排在更早的序号）+ 重点难点清单 + 必要的差异说明。失败怎么办：档案缺字段时相关项写「未提供」并说明影响范围，不得套用默认值；拓扑成环时 `check` 会报出环上节点，需打断环上任一先修关系。
6. **装配索引**：运行 `scripts/kmap.py index <知识包> --profile <临时档案>`。产出：index.json。失败怎么办：引用闭包悬空或集合不一致时脚本拒绝写索引并打印每条 fix，按 fix 修正 md 后重跑；已有 index.json 损坏时脚本报错不覆盖，需删除后重跑。
7. **全量验收**：运行 `scripts/kmap.py check <知识包> --project <项目根> --profile <临时档案>`。产出：stdout 人读报告 + `<知识包>/check-report.json`。失败怎么办：exit 1 表示存在 error 级条目，逐条按 `fix` 修正后重跑；exit 3 表示目标项目不可用，回到第 1 步。只有 exit 0 才可交付。

## 输出规范

四项产出物全部位于**知识包目录**内，格式契约见 `references/output-contract.md`（小节标题、字段分隔符、索引 schema 均逐字符固定）：

- 项目总览：overview.md —— 首部 `## 生成基准`，随后 8 个固定小节。
- 模块知识卡片：`cards/<模块slug>/NN-<概念slug>.md` —— 一模块一目录，每张卡 6 个固定小节。
- 学习路径与难点清单：learning-path.md —— `## 学习顺序` + `## 重点难点清单` + 按需 `## 差异说明`。
- 索引 JSON：index.json —— 由 `index` 子命令装配，不手写。

**默认存放位置**：`<目标项目父目录>/<项目目录名>-knowledge/`，即项目同级目录、不进仓库。写入前必须与用户确认；用 `--out` 显式指定视为确认。脚本拒绝把输出目录设在目标项目内部，除非显式加 `--allow-inside-project`。

**时间戳唯一落点**：overview.md 的 `- 生成时间：` 一行（由模型写入，带时区的 ISO 8601）。index.json 与 `facts/*.json` 一律不含时间戳与绝对路径，因此同一输入两次执行逐字节一致。事实 JSON 中 project.name 只存目录名，保证跨机器、跨工作目录复跑一致。

**覆盖与拒绝行为**：`index` / `check` 的输出文件（index.json、check-report.json）为派生文件，重跑即覆盖（先写 `.tmp` 再原子替换，不留半成品）。`scan` / `deps` / `entries` 写 `facts/` 下的文件，同样先写 `.tmp` 再原子替换。模式文件（overview.md、`cards/**/*.md`、learning-path.md）由模型书写，脚本**永不修改**；`index` 检测到已有 index.json 不是合法 JSON 时报错并拒绝覆盖，需人工删除。

## 目录

| 路径 | 用途 |
|------|------|
| `references/output-contract.md` | 产出物格式契约：小节标题、字段分隔符、索引 schema、空卡片骨架 |
| `references/workflow-guide.md` | 工作流细化：数据流顺序、用户类型判定、分批阈值、写入确认、排除规则、失败处置 |
| `references/profile-spec.md` | 档案 schema、替换方式、缺字段占位规则 |
| `scripts/kmap.py` | CLI 入口：子命令解析与调度（不含业务逻辑） |
| `scripts/kmap_lib.py` | 共享层：技能根解析、路径安全、UTF-8 读写、错误码、JSON 输出、排除规则常量 |
| `scripts/kmap_facts.py` | `scan` / `deps` / `entries` / `profile` 四个事实采集子命令 |
| `scripts/kmap_index.py` | 格式契约解析器 + `index` 子命令（索引装配与双向一致校验） |
| `scripts/kmap_check.py` | `check` / `selftest` 子命令（全量验收 + 负例自测） |
| `tests/fixtures/manifest.json` | 自测用例清单，每个用例显式声明 `project` 项目根 |
| `tests/fixtures/negative-cases.json` | 负例的定点破坏定义（不占 md 文档预算） |
| `tests/fixtures/profile.json` | 自测专用档案（通用课程名），非运行时默认档案 |

## 注意事项

- **背景档案不内置**：档案由触发时询问用户获得，临时 JSON 本轮结束即删；无 `--profile` 时 `profile` 子命令返回缺字段状态而非报错，也不套用任何示例值。
- **目标项目全程只读**：脚本不向目标项目写入任何文件；输出目录默认落在项目之外，写进项目内部需显式放行。
- **零第三方依赖**：只用标准库（`json` / `pathlib` / `re` / `argparse` / `hashlib` / `tempfile` / `tomllib` / `configparser`）。不建 requirements.txt，档案与索引统一用 JSON，从根上避免「有 / 无 PyYAML 双解析路径」分叉。解析 pyproject.toml / Pipfile / Cargo.toml 依赖标准库 `tomllib`。
- **Python ≥ 3.11 为硬前提**：低于此版本启动即报 `E-RUNTIME` 并非零退出（`tomllib` 是 3.11 起进入标准库的）。降级运行不受支持，也不做静默降级。
- **路径以脚本自身位置解析**：技能根由 `scripts/kmap_lib.py` 的 `SKILL_ROOT` 单点反推，其余模块一律 import 使用，因此从任意工作目录调用结果一致。用户传入的路径参数接受相对或绝对，内部统一 `resolve()`。
- **禁止语义正则**：脚本侧的正则只用于小节标题定位、字段分隔符切分、路径形状过滤、取值域与行数句数计数。判断模块归属、抽取概念名、判定用户类型、判断依赖重要性一律由模型完成；脚本只输出候选信号与数值，不输出排名或结论。
- **失败即报错，不静默**：所有失败路径写 stderr 单行 `CODE: 说明；修法：<可操作动作>` 并非零退出。四类可预测失败（路径不存在、无依赖清单文件、索引 JSON 损坏、非 UTF-8 文件）各有明确错误码与修法。非 UTF-8 与二进制文件不猜内容，进 `unparsed_files`；超规模阈值不静默截断，写 `truncated` 与 `uncovered`。
- **不执行目标项目代码**：不跑构建、不跑测试、不联网，因此运行时行为类结论只能标 `[推断]` 并给出推断依据。
- **不臆造**：卡片「本项目应用位置」必须指向目标项目内真实存在的相对路径（`check` 全量校验，虚构 0 例）；依赖条目必须能回溯到真实清单文件；无法定位的结论标 `[推断]`，宁缺不编。
