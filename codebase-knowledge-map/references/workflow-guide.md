# 工作流细化

本文件补充 `SKILL.md` 的七步流程，覆盖数据流顺序、用户类型判定、分批阈值、写入确认、排除规则与失败处置。格式细节见 `output-contract.md`。

> 下文示例仅为演示，规则本身领域无关——换任何语言、任何项目结构、任何目录命名，流程步骤与判定规则不变。

## 数据流顺序（脚本 → 模型 → 脚本）

脚本出事实，模型出语义，脚本再验收。三步之间只通过落盘文件交接，不靠会话记忆。

1. `scan` → facts/facts-tree.json：目录树、模块候选分区、卡片粒度信号、未覆盖范围、未解析文件。
2. `deps` → facts/facts-deps.json：清单条目全集 + 引入频次；`entries` → facts/facts-entries.json：候选入口与各信号值（不排序、不下结论）。
3. 模型读三份事实 JSON + 抽读源码 → 写 overview.md、`cards/**/*.md`、learning-path.md。
4. `index` 读已落盘 md 解析全部事实 → 装配 index.json（闭包不通过则不写）；`check` 全量验收 → check-report.json。

事实 JSON 不含绝对路径与时间戳，因此既是幂等比对对象，也是模型回查的依据。

## 灰区的固定拆分

四类判断由模型裁决，脚本只给信号。硬约束：脚本不在任何灰区输出唯一结论。

| 灰区 | 脚本给的信号 | 模型裁决 |
|---|---|---|
| 候选入口排序 | `imported_by` / `is_top_level` / `has_shebang` / `build_config_hit` / `framework_entry` 五个信号值 | 定 1–5 个入口，写入「关键入口文件」并给依据 |
| 模块边界 | 按目录聚合的 `file_count` / `source_file_count` / `symbol_hits` / `coupling_in` / `coupling_out` | 定最终模块划分，写入「模块划分」 |
| 卡片粒度 | `card_density[].suggested_range` | 在单模块 3–10 张内定张数（总量 ≤60） |
| 主要依赖 | 清单解析出的全量条目 + `usage_hits` 频次 | 判定哪些属「主要依赖」并说明标准 |

## 用户类型判定

用户在请求中显式声明优先，模型依据「已修课程 / 技术栈」表述推断为兜底；两者冲突时以显式声明为准。脚本**不做**任何关键词判别，只读档案的 `kind` 字段，把结论写进索引 `project.user_kind`。

| 维度 | 学生档案（`kind=student`） | 工程师档案（`kind=engineer`） |
|---|---|---|
| 首要产出 | 学习路径与难点清单 | 项目总览与调用关系 |
| 卡片侧重 | 概念说明占比高 | 本项目应用位置占比高 |
| 学习路径 | 必须给，标注可迁移与待补 | 可压缩为上手顺序 |
| 可迁移课程 | 引用档案登记的课程名 | 允许整行写 `无` |
| 背景档案 | 运行时询问已修课程 | 运行时询问已掌握技术栈；技能包无内置档案 |

判定结果要体现在学习路径的粒度上：不给工程师用户硬套课程清单，也不给学生用户只给架构图不给学习顺序。

## 分批阈值与未覆盖声明

纳入扫描的双阈值：文件数 > 1200 **或** 总字节 > 8 MiB，任一命中即 `truncated=true`。批次粒度是顶层目录，单批不超过 400 个文件。

超阈值时**必须**在总览「目录结构」的 `未覆盖范围：` 行、以及索引 `coverage.uncovered` 中同时声明，绝不静默截断。分批处理时按顶层目录聚合，避免把同一模块的卡片拆到两批而产生断裂的调用关系。

阈值可用 `--max-files` / `--max-bytes` 覆盖（如 `--max-bytes 16M`），但覆盖后仍需声明未覆盖范围。

## 噪声目录排除规则

排除规则是固定可枚举的常量集合（`../scripts/kmap_lib.py` 的 `EXCLUDE_DIR_NAMES`），不做启发式猜测：

```
版本控制   .git  .hg  .svn
依赖安装   node_modules  vendor  site-packages  bower_components  miniprogram_npm
虚拟环境   .venv  venv  env  .tox
构建产物   dist  build  target  out  .next  .nuxt  .cache
缓存       __pycache__  .pytest_cache  .mypy_cache  .ruff_cache  .eggs  htmlcov
IDE/编辑器 .idea  .vscode  .vs
其他       coverage  tmp  temp  logs  __MACOSX
```

被排除的目录会以 `excluded[{path, reason}]` 记入事实 JSON 并附 `reason`（`noise_dir` 或 `symlink_not_followed`）。符号链接不跟随，避免环路与越界读取。

**二进制与非 UTF-8 文件**：不读内容、不猜内容，逐个记入 `unparsed_files` 并附 `reason`（`binary_extension` / `binary_content` / `non_utf8` / `read_error`）。它们不会导致流程失败，但必须出现在事实 JSON 与索引 `coverage.unparsed_files` 中，不得静默丢弃。

## 写入确认与目录选择

默认输出目录是 `<目标项目父目录>/<项目目录名>-knowledge/`：与项目同级，不进仓库，这是唯一同时满足「不污染仓库」且不需要额外写入权限假设的方案。

- 写入前必须与用户确认；用户用 `--out` 显式指定路径即视为确认。
- 脚本拒绝把输出目录设在目标项目内部，除非显式加 `--allow-inside-project`。
- 输出目录已存在且非空时，`scan` / `deps` / `entries` 只确保 `<out>/facts/` 存在，不因目录非空而拒绝（此时模型可能已写入 overview.md）；冲突保护下沉到具体 facts 文件。`index` / `check` 的派生文件重跑即覆盖。
- 所有写文件操作先写 `<file>.tmp` 再原子替换，保证中断时不留半成品。

## 失败处置

四类可预测失败各有独立错误码与非空修法，全部写 stderr 且非零退出：

| 情形 | 错误码 | 修法要点 |
|---|---|---|
| 路径不存在 / 不可读 / 非目录 / 空目录 | `E-PATH-PROJECT` / `E-EMPTY-PROJECT` | 确认项目根层级与权限；本技能不联网 clone，需先准备本地副本 |
| 无可识别源码 | `E-NO-SOURCE` | 当前层级可能只是外层容器目录，指到真正的项目根 |
| 无依赖清单文件 | `E-DEP-NO-MANIFEST`（提示，不判失败） | 总览「主要依赖」写 `未发现依赖清单文件` 并说明推断依据 |
| 索引 JSON 损坏 | `E-INDEX-CORRUPT` | 删除该文件后重跑 `index`；脚本不覆盖损坏索引 |
| 非 UTF-8 文件 | 记入 `unparsed_files`（不失败） | 不猜内容；需要纳入时由用户转成 UTF-8 后重跑 |
| 运行时过旧 | `E-RUNTIME` | 升级到 Python 3.11 及以上 |
| 输出目录在项目内 | `E-OUT-INSIDE-PROJECT` | 改到项目同级目录，或显式加 `--allow-inside-project` |

`check` 的 exit 1 表示存在 error 级条目，此时**不得交付**：逐条读 check-report.json 的 `fix` 字段修正后重跑。只有 exit 0 才可交付。

## 代码状态与时效

总览「生成基准」的 `- 代码状态：` 记录可用的代码状态标识（存在版本控制信息时取提交标识，不存在时显式写 `无版本控制信息`）。知识包已存在且代码已变更时**不自动复用旧包**：须重新生成全部事实与卡片，更新基准信息。1.0.0 版本只做全量重生成，不做增量更新。

## 示例：最小可行项目

一个含两个包的 Python 项目，main.py 做串联、`pkg_alpha/` 管配置、`pkg_beta/` 管执行。`scan` 给出三个模块候选（`.`、`pkg_alpha`、`pkg_beta`），模型裁决为两个模块（`.` 作为入口不单独成模块），每个模块 3 张卡片，共 6 张、覆盖三个层级，学习路径 6 项。这是满足全部下限的最小规模。

示例仅为演示，规则本身领域无关——模块数量、卡片张数、卡片概念都由模型按项目实际结构裁决，契约只约束「单模块 3–10、总量 ≤60、覆盖三层级」这些区间与下限。
