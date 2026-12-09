#!/usr/bin/env python3
"""kmap_index.py — 产出物格式契约解析器 + 索引装配（F1-⑤）。

本模块是「契约的唯一实现在脚本侧」：把 overview.md / cards / learning-path.md
按 references/output-contract.md 的逐字符固定标题解析成结构化事实，再装配
index.json 并做双向一致与引用闭包校验。

正则使用范围严格限定为：小节标题定位、字段分隔符切分、路径形状过滤、
取值域与行数句数计数。不出现任何用于判断模块归属、抽取概念名、判定用户类型、
判断依赖重要性的关键词表或语义正则。
"""
import re
from pathlib import Path

from kmap_lib import (
    EXIT_FAIL,
    EXIT_OK,
    EXIT_USAGE,
    KmapError,
    dump_json,
    json_text,
    load_json,
    write_text_atomic,
)

LAYERS = ("基础概念层", "项目实现层", "综合应用层")

OVERVIEW_BASE_TITLE = "生成基准"
OVERVIEW_SECTIONS = (
    "项目目标", "技术架构", "模块划分", "目录结构",
    "核心数据流", "模块间调用关系", "关键入口文件", "主要依赖",
)
EVIDENCE_SECTIONS = ("技术架构", "核心数据流", "模块间调用关系")
INFERRED_ANCHOR = "[推断]"

CARD_SECTIONS = ("概念说明", "本项目应用位置", "关联知识点", "难度", "先修项", "所属层级")
PATH_ITEMS = ("难度", "先修项", "可迁移课程", "待补空白")
ENTRY_BASIS = (
    "被主程序导入", "含框架启动调用", "被构建配置指定",
    "被脚本入口声明", "被配置文件引用",
)
SEP = "｜"
CARD_NAME_RE = re.compile(r"^(\d{2})-([a-z0-9-]+)\.md$")
H2_RE = re.compile(r"^##[ \t]+(.+?)[ \t]*$")
H1_RE = re.compile(r"^#[ \t]+(.+?)[ \t]*$")
PATH_ROW_RE = re.compile(r"^-\s+`([^`]+)`" + SEP + r"(.+)$")
ENTRY_ROW_RE = re.compile(r"^-\s+`([^`]+)`" + SEP + r"依据：(.+)$")
DEP_ROW_RE = re.compile(r"^-\s+(.+?)" + SEP + r"来源：`([^`]+)`$")
MODULE_ROW_RE = re.compile(r"^-\s+`(cards/[^`]+)/`" + SEP + r"(.+?)" + SEP + r"(.+)$")
PATH_ITEM_RE = re.compile(r"^###\s+(\d+)\.\s+(.+?)[ \t]*$")


def split_sections(text, level=2):
    """按指定级别标题切分。返回 [(title, body_lines)]，保持出现顺序。

    围栏代码块内的标题不计入（避免示例代码被误当结构）。
    """
    marker = "## " if level == 2 else "### "
    out, cur_title, cur_body = [], None, []
    in_fence = False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            cur_body.append(line)
            continue
        if not in_fence and line.startswith(marker) and not line.startswith(marker + "#"):
            if re.match(r"^\s*$", line[len(marker):]):
                cur_body.append(line)
                continue
            if cur_title is not None:
                out.append((cur_title, cur_body))
            matched = H2_RE.match(line) if level == 2 else PATH_ITEM_RE.match(line)
            cur_title = line[len(marker):].strip() if level == 2 else matched.group(2) if matched else line
            cur_body = []
            continue
        cur_body.append(line)
    if cur_title is not None:
        out.append((cur_title, cur_body))
    return out


def h1_titles(text):
    titles = []
    in_fence = False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = H1_RE.match(line)
        if m:
            titles.append(m.group(1).strip())
    return titles


def body_lines(lines):
    return [ln for ln in lines if ln.strip()]


def count_sentences(text):
    """句数口径：按 。！？ 切分后的非空片段数（契约 4.2）。"""
    return len([s for s in re.split(r"[。！？]", text) if s.strip()])


# ============================================== overview.md（契约 4.1） ==

def parse_overview(text):
    """解析 overview.md。返回 (data, errors)；errors 元素为 (code, line, msg, fix)。"""
    errors = []
    sections = split_sections(text, 2)
    titles = [t for t, _ in sections]

    base_idx = titles.index(OVERVIEW_BASE_TITLE) if OVERVIEW_BASE_TITLE in titles else -1
    if base_idx < 0:
        errors.append(("E-OV-BASE-MISSING", 0,
                       f"缺少『## {OVERVIEW_BASE_TITLE}』小节（必须在『## 项目目标』之前）",
                       f"在文件首部补写『## {OVERVIEW_BASE_TITLE}』并填三行基准信息"))
    elif OVERVIEW_SECTIONS[0] in titles and base_idx > titles.index(OVERVIEW_SECTIONS[0]):
        errors.append(("E-OV-ORDER", 0,
                       f"『## {OVERVIEW_BASE_TITLE}』必须出现在『## {OVERVIEW_SECTIONS[0]}』之前",
                       "把生成基准小节整体上移到文件首部"))

    for name in OVERVIEW_SECTIONS:
        n = titles.count(name)
        if n == 0:
            errors.append(("E-OV-SECTION-MISSING", 0,
                           f"缺少必备小节『## {name}』", f"补写『## {name}』小节并填非空正文"))
        elif n > 1:
            errors.append(("E-OV-SECTION-DUP", 0,
                           f"小节『## {name}』出现 {n} 次（须恰好一次）",
                           f"合并重复的『## {name}』小节"))

    present = [t for t in titles if t in OVERVIEW_SECTIONS]
    ordered = [t for t in OVERVIEW_SECTIONS if t in present]
    if present != ordered:
        errors.append(("E-OV-ORDER", 0,
                       f"8 个必备小节顺序错误：实际 {present}，期望 {ordered}",
                       "按 项目目标/技术架构/模块划分/目录结构/核心数据流/模块间调用关系/"
                       "关键入口文件/主要依赖 的顺序重排"))

    data = {"sections": {}}
    for title, lines in sections:
        if title not in OVERVIEW_SECTIONS:
            continue
        data["sections"][title] = body_lines(lines)

    for name in OVERVIEW_SECTIONS:
        lines = data["sections"].get(name)
        if lines is None:
            continue
        if not lines:
            errors.append(("E-OV-SECTION-EMPTY", 0, f"小节『## {name}』正文为空",
                           "补写该小节正文；无法确定的内容标 [推断] 并说明依据"))
            continue
        joined = "".join(lines).strip()
        if joined in ("暂无", "TODO", "TBD"):
            errors.append(("E-OV-SECTION-EMPTY", 0,
                           f"小节『## {name}』正文为占位词『{joined}』",
                           "写实内容；无法定位的结论标 [推断] 并给出推断依据"))
        if name != "目录结构" and name != "主要依赖" and len(lines) > 15:
            errors.append(("E-OV-SECTION-LINES", 0,
                           f"小节『## {name}』{len(lines)} 行 > 上限 15 行",
                           "拆成更短的结论条目，细节移入卡片"))

    base = {}
    if base_idx >= 0:
        for line in body_lines(sections[base_idx][1]):
            m = re.match(r"^-\s*([^：]+)：(.*)$", line)
            if m:
                base[m.group(1).strip()] = m.group(2).strip()
        for key in ("生成时间", "代码状态", "背景档案"):
            if not base.get(key):
                errors.append(("E-OV-BASE-FIELD", 0,
                               f"生成基准缺少『- {key}：』行或值为空",
                               f"补写『- {key}：<值>』；代码状态无版本控制信息时写"
                               "『- 代码状态：无版本控制信息』"))
        if base.get("生成时间") and not re.match(
                r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:[+-]\d{2}:\d{2}|Z)$",
                base["生成时间"]):
            errors.append(("E-OV-BASE-TIME", 0,
                           f"生成时间『{base['生成时间']}』不是带时区的 ISO 8601",
                           "改写为 2024-05-01T10:00:00+08:00 这类带偏移的格式"))
    data["base"] = base

    for name in EVIDENCE_SECTIONS:
        for line in data["sections"].get(name, []):
            if not line.startswith("- "):
                continue
            if f"{SEP}证据：" not in line:
                errors.append(("E-OV-CONCLUSION-NO-EVIDENCE", 0,
                               f"『## {name}』条目缺少『{SEP}证据：』：{line}",
                               f"在结论后补『{SEP}证据：`<相对路径或符号>`』，无法定位时写"
                               f"『{SEP}证据：{INFERRED_ANCHOR}』"))
                continue
            anchor = line.split(f"{SEP}证据：", 1)[1].strip()
            if not anchor:
                errors.append(("E-OV-CONCLUSION-ANCHOR-EMPTY", 0,
                               f"『## {name}』条目证据锚点为空：{line}",
                               f"补锚点：`<相对路径>` 或 {INFERRED_ANCHOR}"))
            elif anchor != INFERRED_ANCHOR and anchor.startswith("`") and not anchor.endswith("`"):
                errors.append(("E-OV-CONCLUSION-ANCHOR-EMPTY", 0,
                               f"『## {name}』证据锚点反引号未闭合：{line}",
                               "把锚点整体用一对反引号包裹"))

    data["modules"] = []
    for line in data["sections"].get("模块划分", []):
        if not line.startswith("- "):
            continue
        m = MODULE_ROW_RE.match(line)
        if not m:
            errors.append(("E-OV-MODULE-FORMAT", 0,
                           f"『## 模块划分』条目格式不符：{line}",
                           "改为『- `cards/<模块slug>/`" + SEP + "模块名" + SEP + "一句话职责』"))
            continue
        data["modules"].append({"dir": m.group(1), "name": m.group(2).strip(),
                                "duty": m.group(3).strip(), "id": m.group(1).split("/")[-1]})

    data["dir_entries"], data["uncovered"] = [], ""
    dir_lines = data["sections"].get("目录结构", [])
    for line in dir_lines:
        if line.startswith("未覆盖范围："):
            data["uncovered"] = line.split("：", 1)[1].strip()
            continue
        if not line.startswith("- "):
            continue
        m = re.match(r"^-\s+`([^`]+)`\s*$", line)
        if not m:
            errors.append(("E-OV-DIR-FORMAT", 0,
                           f"『## 目录结构』条目格式不符：{line}",
                           "改为『- `相对路径`』，目录以 / 结尾"))
            continue
        data["dir_entries"].append(m.group(1))
    if dir_lines and not data["uncovered"]:
        errors.append(("E-OV-DIR-UNCOVERED", 0,
                       "『## 目录结构』末行缺少『未覆盖范围：<逗号分隔路径 或 无>』",
                       "在目录列表后补一行『未覆盖范围：无』或列出未覆盖路径"))

    data["entries"] = []
    for line in data["sections"].get("关键入口文件", []):
        if not line.startswith("- "):
            continue
        m = ENTRY_ROW_RE.match(line)
        if not m:
            errors.append(("E-OV-ENTRY-FORMAT", 0,
                           f"『## 关键入口文件』条目格式不符：{line}",
                           "改为『- `相对路径`" + SEP + "依据：<依据类型>』"))
            continue
        basis = m.group(2).strip()
        if basis not in ENTRY_BASIS:
            errors.append(("E-OV-ENTRY-BASIS", 0,
                           f"入口依据『{basis}』不在可枚举依据集内",
                           "依据改用其一：" + "、".join(ENTRY_BASIS)))
        data["entries"].append({"path": m.group(1), "basis": basis})
    if data["sections"].get("关键入口文件") and not (1 <= len(data["entries"]) <= 5):
        errors.append(("E-OV-ENTRY-COUNT", 0,
                       f"关键入口文件条目数 {len(data['entries'])}，须在 1-5 之间",
                       "从 facts-entries.json 的候选里裁决 1-5 个入口，其余删除"))

    data["deps"], data["deps_missing"] = [], False
    dep_lines = data["sections"].get("主要依赖", [])
    if dep_lines and [ln.strip() for ln in dep_lines][0] == "未发现依赖清单文件":
        data["deps_missing"] = True
        if len([ln for ln in dep_lines if ln.strip() and not ln.startswith("未发现依赖清单文件")]) == 0:
            errors.append(("E-OV-DEP-NO-REASON", 0,
                           "『## 主要依赖』写『未发现依赖清单文件』但未说明推断依据",
                           "在该行后补一段说明：为何判定无清单、依据哪些文件推断"))
    else:
        for line in dep_lines:
            if not line.startswith("- "):
                continue
            m = DEP_ROW_RE.match(line)
            if not m:
                errors.append(("E-OV-DEP-FORMAT", 0,
                               f"『## 主要依赖』条目格式不符：{line}",
                               "改为『- <包名> <版本或范围>" + SEP + "来源：`<清单文件相对路径>`』"))
                continue
            data["deps"].append({"spec": m.group(1).strip(), "declared_in": m.group(2)})
    return data, errors


# ======================================= cards（契约 4.2，单卡解析） ==

def parse_card(text, rel_path):
    """解析单张卡片。返回 (data, errors)。"""
    errors = []
    lines = text.split("\n")
    if len([ln for ln in lines if ln.strip()]) > 40:
        errors.append(("E-CARD-LINES", 0,
                       f"{rel_path}: 卡片正文 {len([ln for ln in lines if ln.strip()])} 行 > 上限 40 行",
                       "压缩概念说明与说明文字；细节归学习路径的待补空白，不堆进卡片"))

    titles = h1_titles(text)
    concept = ""
    if not titles:
        errors.append(("E-CARD-HEADING", 0, f"{rel_path}: 缺少一级标题『# <概念名>』",
                       "在文件首行写『# <概念名>』，概念名不取自文件名"))
    elif len(titles) > 1:
        errors.append(("E-CARD-HEADING", 0,
                       f"{rel_path}: 一级标题出现 {len(titles)} 次（须恰好一次）",
                       "卡片只保留一个一级标题"))
    else:
        concept = titles[0]

    sections = split_sections(text, 2)
    present = [t for t, _ in sections if t in CARD_SECTIONS]
    for name in CARD_SECTIONS:
        n = present.count(name)
        if n == 0:
            near = [t for t in present if name[:2] in t or t in name]
            hint = f"（发现疑似写偏的标题『## {near[0]}』）" if near else ""
            errors.append(("E-CARD-SECTION-MISSING", 0,
                           f"{rel_path}: 缺少必备小节『## {name}』{hint}",
                           f"小节标题须逐字符等于『## {name}』，按 "
                           + " / ".join(f"『## {n2}』" for n2 in CARD_SECTIONS) + " 顺序排列"))
        elif n > 1:
            errors.append(("E-CARD-SECTION-DUP", 0,
                           f"{rel_path}: 小节『## {name}』出现 {n} 次（须恰好一次）",
                           "合并重复小节"))
    ordered = [t for t in CARD_SECTIONS if t in present]
    if present != ordered:
        errors.append(("E-CARD-SECTION-ORDER", 0,
                       f"{rel_path}: 小节顺序错误：实际 {present}，期望 {ordered}",
                       "按 " + " / ".join(CARD_SECTIONS) + " 的顺序重排小节"))

    bodies = {}
    for title, body in sections:
        if title in CARD_SECTIONS:
            bodies[title] = body

    data = {"concept": concept, "file": rel_path, "module_id": "",
            "layer": "", "difficulty": 0, "prerequisites": [], "related": [],
            "evidence": []}

    explain_body = bodies.get("概念说明")
    if explain_body is not None:
        explain = "\n".join(body_lines(explain_body)).strip()
        if not explain:
            errors.append(("E-CARD-FIELD-EMPTY", 0,
                           f"{rel_path}: 『## 概念说明』为空", "用不超过 5 句、8 行的文字说明概念"))
        else:
            if len(body_lines(explain_body)) > 8:
                errors.append(("E-CARD-EXPLAIN-LINES", 0,
                               f"{rel_path}: 概念说明 {len(body_lines(explain_body))} 行 > 上限 8 行",
                               "压缩到 8 行以内"))
            if count_sentences(explain) > 5:
                errors.append(("E-CARD-EXPLAIN-SENTENCES", 0,
                               f"{rel_path}: 概念说明 {count_sentences(explain)} 句 > 上限 5 句",
                               "合并句子，只保留定义、作用与关键机制各一句"))

    evidence_body = bodies.get("本项目应用位置")
    if evidence_body is not None:
        for line in body_lines(evidence_body):
            m = PATH_ROW_RE.match(line)
            if not m:
                errors.append(("E-CARD-EVIDENCE-FORMAT", 0,
                               f"{rel_path}: 『## 本项目应用位置』条目格式不符：{line}",
                               "改为『- `相对路径`" + SEP + "一句话说明』"))
                continue
            if not m.group(2).strip():
                errors.append(("E-CARD-EVIDENCE-FORMAT", 0,
                               f"{rel_path}: 应用位置条目说明为空：{line}",
                               "在" + SEP + "后补一句话说明"))
            data["evidence"].append(m.group(1))
        if not data["evidence"]:
            errors.append(("E-CARD-FIELD-EMPTY", 0,
                           f"{rel_path}: 『## 本项目应用位置』没有任何条目",
                           "至少写一条『- `真实相对路径`" + SEP + "说明』；"
                           "无法给出真实文件位置的卡片不得入库"))

    related_body = bodies.get("关联知识点")
    if related_body is not None:
        rows = body_lines(related_body)
        if not rows:
            errors.append(("E-CARD-FIELD-EMPTY", 0,
                           f"{rel_path}: 『## 关联知识点』为空（无内容须显式写『无』）",
                           "写『无』或列出关联点"))
        elif len(rows) == 1 and rows[0].strip() == "无":
            pass
        else:
            for line in rows:
                m = re.match(r"^-\s+(.+)$", line)
                if not m:
                    errors.append(("E-CARD-RELATED-FORMAT", 0,
                                   f"{rel_path}: 『## 关联知识点』条目格式不符：{line}",
                                   "改为『- <名称>』或『- <名称>" + SEP + "外部』"))
                    continue
                item = m.group(1).strip()
                external = False
                if SEP + "外部" in item:
                    item = item.split(SEP + "外部", 1)[0].strip()
                    external = True
                elif item.endswith("外部"):
                    external = True
                    item = item[:-2].strip()
                if not item:
                    errors.append(("E-CARD-RELATED-FORMAT", 0,
                                   f"{rel_path}: 关联知识点名称为空：{line}",
                                   "补名称，或标记为『- <名称>" + SEP + "外部』"))
                    continue
                data["related"].append({"name": item, "external": external})

    diff_body = bodies.get("难度")
    if diff_body is not None:
        value = "\n".join(body_lines(diff_body)).strip()
        if not value:
            errors.append(("E-CARD-FIELD-EMPTY", 0,
                           f"{rel_path}: 『## 难度』为空", "写 1-5 的整数"))
        elif not re.match(r"^[1-5]$", value):
            errors.append(("E-CARD-DIFFICULTY-RANGE", 0,
                           f"{rel_path}: 难度取值『{value}』越界（须为 1-5 的单个整数）",
                           "改为 1、2、3、4、5 之一，行内不要写解释"))
        else:
            data["difficulty"] = int(value)

    prereq_body = bodies.get("先修项")
    if prereq_body is not None:
        rows = body_lines(prereq_body)
        if not rows:
            errors.append(("E-CARD-FIELD-EMPTY", 0,
                           f"{rel_path}: 『## 先修项』为空（无先修须显式写『无』）",
                           "写『无』或列出先修概念名"))
        elif len(rows) == 1 and rows[0].strip() == "无":
            data["prerequisites"] = []
        else:
            for line in rows:
                m = re.match(r"^-\s+(.+)$", line)
                if not m or not m.group(1).strip():
                    errors.append(("E-CARD-PREREQ-FORMAT", 0,
                                   f"{rel_path}: 『## 先修项』条目格式不符：{line}",
                                   "改为『- <概念名>』，无先修时整节只写一行『无』"))
                    continue
                data["prerequisites"].append(m.group(1).strip())

    layer_body = bodies.get("所属层级")
    if layer_body is not None:
        value = "\n".join(body_lines(layer_body)).strip()
        if not value:
            errors.append(("E-CARD-FIELD-EMPTY", 0,
                           f"{rel_path}: 『## 所属层级』为空",
                           "写 " + " / ".join(LAYERS) + " 之一"))
        elif value not in LAYERS:
            errors.append(("E-CARD-LAYER-VALUE", 0,
                           f"{rel_path}: 所属层级『{value}』不在白名单内",
                           "改用 " + " / ".join(LAYERS) + " 之一，逐字符一致"))
        else:
            data["layer"] = value

    for token in ("可迁移课程", "待补空白"):
        if token in text:
            errors.append(("E-CARD-FORBIDDEN-FIELD", 0,
                           f"{rel_path}: 卡片内出现『{token}』（该字段只属学习路径文件）",
                           "把该内容移到 learning-path.md 的对应知识项，卡片内删除"))
    return data, errors


# ==================================== learning-path.md（契约 4.3） ==

def parse_learning_path(text):
    """解析 learning-path.md。返回 (data, errors)。"""
    errors = []
    data = {"items": [], "key_difficulties": [], "diff_note": ""}
    sections = split_sections(text, 2)
    titles = [t for t, _ in sections]
    if "学习顺序" not in titles:
        errors.append(("E-LP-MISSING-SECTION", 0,
                       "缺少『## 学习顺序』小节", "补写该小节并按 ### N. <概念名> 组织知识项"))
    if "重点难点清单" not in titles:
        errors.append(("E-LP-MISSING-SECTION", 0,
                       "缺少『## 重点难点清单』小节", "补写该小节，每条『- <概念名>：<一行理由>』"))

    order_body = []
    for title, body in sections:
        if title == "学习顺序":
            order_body = body
        elif title == "重点难点清单":
            for line in body_lines(body):
                m = re.match(r"^-\s+(.+?)(?:：(.*))?$", line)
                if not m:
                    errors.append(("E-LP-KEYDIFF-FORMAT", 0,
                                   f"『## 重点难点清单』条目格式不符：{line}",
                                   "改为『- <概念名>：<一行理由>』"))
                    continue
                data["key_difficulties"].append(m.group(1).strip())
        elif title == "差异说明":
            data["diff_note"] = "\n".join(body_lines(body)).strip()

    blocks, cur = [], None
    for line in order_body:
        m = PATH_ITEM_RE.match(line)
        if m:
            if cur is not None:
                blocks.append(cur)
            cur = {"order": int(m.group(1)), "concept": m.group(2).strip(), "lines": []}
            continue
        if cur is not None:
            if line.strip():
                cur["lines"].append(line.strip())
    if cur is not None:
        blocks.append(cur)

    seen_orders = set()
    for block in blocks:
        item = {"order": block["order"], "concept": block["concept"],
                "difficulty": 0, "prerequisites": [], "courses": [], "gap": ""}
        if not block["concept"]:
            errors.append(("E-LP-ITEM-CONCEPT", block["order"],
                           f"第 {block['order']} 项概念名为空",
                           "改写为『### <序号>. <概念名>』"))
        if block["order"] in seen_orders:
            errors.append(("E-LP-ORDER-DUP", block["order"],
                           f"学习顺序序号 {block['order']} 重复",
                           "序号从 1 连续递增，不重复"))
        seen_orders.add(block["order"])
        if len([ln for ln in block["lines"] if ln.strip()]) > 8:
            errors.append(("E-LP-ITEM-LINES", block["order"],
                           f"知识项『{block['concept']}』{len(block['lines'])} 行 > 上限 8 行",
                           "四项字段各一行，理由压到一行内"))

        values = {}
        for line in block["lines"]:
            m = re.match(r"^-\s*([^：]+)：(.*)$", line)
            if not m:
                errors.append(("E-LP-ITEM-FORMAT", block["order"],
                               f"知识项『{block['concept']}』出现无法解析的行：{line}",
                               "知识项只允许 难度/先修项/可迁移课程/待补空白 四行，"
                               "标签逐字符固定"))
                continue
            values[m.group(1).strip()] = m.group(2).strip()
        for key in PATH_ITEMS:
            if key not in values:
                errors.append(("E-LP-ITEM-FIELD-MISSING", block["order"],
                               f"知识项『{block['concept']}』缺少字段『- {key}：』（D2 要求 4 项齐全）",
                               f"补写『- {key}：<值>』；无内容时写『无』"))
                continue
            raw = values[key]
            if not raw:
                errors.append(("E-LP-ITEM-FIELD-EMPTY", block["order"],
                               f"知识项『{block['concept']}』字段『{key}』值为空",
                               "填内容，确实为空时显式写『无』"))
        d = values.get("难度", "")
        if d:
            if not re.match(r"^[1-5]$", d):
                errors.append(("E-LP-DIFFICULTY-RANGE", block["order"],
                               f"知识项『{block['concept']}』难度『{d}』越界",
                               "改为 1-5 的单个整数"))
            else:
                item["difficulty"] = int(d)
        pre = values.get("先修项", "")
        if pre and pre != "无":
            item["prerequisites"] = [x.strip() for x in pre.split("、") if x.strip()]
        courses = values.get("可迁移课程", "")
        if courses and courses != "无":
            item["courses"] = [x.strip() for x in re.split(r"[、，,]", courses) if x.strip()]
        item["gap"] = values.get("待补空白", "")
        data["items"].append(item)
    return data, errors


# ================================================ pack 级聚合解析 ==

def load_pack(pack_dir):
    """读知识包目录，返回 (pack, errors)。缺 overview.md / cards/ 属参数级错误。"""
    pack_dir = Path(pack_dir).resolve()
    overview_path = pack_dir / "overview.md"
    cards_root = pack_dir / "cards"
    if not overview_path.exists():
        raise KmapError("E-PACK-NO-OVERVIEW", f"知识包缺少 overview.md：{pack_dir}",
                        "先按 SKILL.md 工作流程第 4 步写 overview.md，再运行本命令")
    if not cards_root.is_dir():
        raise KmapError("E-PACK-NO-CARDS", f"知识包缺少 cards/ 目录：{pack_dir}",
                        "先按工作流程第 4 步把卡片写入 cards/<模块slug>/，再运行本命令")

    errors = []
    overview, ov_errors = parse_overview(overview_path.read_text(encoding="utf-8"))
    errors.extend(ov_errors)

    card_files = sorted(cards_root.glob("*/*.md"))
    cards, card_files_by_module = [], {}
    for path in card_files:
        rel = path.relative_to(pack_dir).as_posix()
        parts = rel.split("/")
        module_id = parts[1] if len(parts) > 2 else ""
        name_m = CARD_NAME_RE.match(path.name)
        if not name_m:
            errors.append(("E-CARD-FILENAME", 0,
                           f"{rel}: 卡片文件名不符合『NN-<概念slug>.md』",
                           "重命名为两位序号 + 连字符 + 小写 slug，如 01-data-loading.md"))
        card, card_errors = parse_card(path.read_text(encoding="utf-8"), rel)
        card["module_id"] = module_id
        card_files_by_module.setdefault(module_id, []).append(rel)
        errors.extend(card_errors)
        cards.append(card)

    lp_path = pack_dir / "learning-path.md"
    learning_path = {"items": [], "key_difficulties": [], "diff_note": "", "exists": False}
    if lp_path.exists():
        lp, lp_errors = parse_learning_path(lp_path.read_text(encoding="utf-8"))
        lp["exists"] = True
        learning_path = lp
        errors.extend(lp_errors)
    else:
        errors.append(("E-LP-FILE-MISSING", 0,
                       "知识包缺少 learning-path.md",
                       "按工作流程第 5 步写学习路径文件"))

    facts = {}
    for key, name in (("tree", "facts-tree.json"), ("deps", "facts-deps.json"),
                      ("entries", "facts-entries.json")):
        p = pack_dir / "facts" / name
        facts[key] = None
        if p.exists():
            try:
                facts[key] = load_json(p, name)
            except KmapError as e:
                errors.append(("E-FACTS-JSON", 0, e.message, e.fix))

    pack = {
        "dir": pack_dir,
        "overview": overview,
        "cards": cards,
        "cards_by_module": card_files_by_module,
        "learning_path": learning_path,
        "facts": facts,
    }
    return pack, errors


# ======================================== 引用闭包 + 集合一致性 ==

def check_closure(pack, errors):
    """C5 关联知识点闭包 + 先修项闭包 + D1 集合一致 + C1 模块集合一致。"""
    concepts = [c["concept"] for c in pack["cards"] if c["concept"]]
    concept_set = set(concepts)
    for dup in sorted({x for x in concepts if concepts.count(x) > 1}):
        errors.append(("E-CARD-CONCEPT-DUP", 0,
                       f"概念名『{dup}』在多张卡片的一级标题中重复出现",
                       "概念名须全局唯一；把重复卡片的概念改成真正不同的知识点"))

    for card in pack["cards"]:
        for rel in card["related"]:
            if rel["external"]:
                continue
            if rel["name"] not in concept_set:
                errors.append(("E-CARD-REF-DANGLING", 0,
                               f"{card['file']}: 关联知识点『{rel['name']}』既不是已存在的卡片概念名，"
                               f"也未标记为『{SEP}外部』",
                               f"改成某张卡片的一级标题概念名，或写成『- {rel['name']}{SEP}外部』"))
        for pre in card["prerequisites"]:
            if pre not in concept_set:
                errors.append(("E-CARD-PREREQ-DANGLING", 0,
                               f"{card['file']}: 先修项『{pre}』不是任何卡片的概念名",
                               "改成某张卡片的一级标题概念名，或从先修项中删除"))

    modules = pack["overview"].get("modules", [])
    module_ids = [m["id"] for m in modules]
    card_module_ids = set(pack["cards_by_module"])
    listed = set(module_ids)
    if listed != card_module_ids:
        missing = sorted(card_module_ids - listed)
        extra = sorted(listed - card_module_ids)
        detail = []
        if missing:
            detail.append(f"总览未列出但存在卡片目录：{missing}")
        if extra:
            detail.append(f"总览列出但无卡片目录：{extra}")
        errors.append(("E-MODULE-SET-MISMATCH", 0,
                       "『## 模块划分』的模块集合与 cards/ 子目录集合不相等；" + "；".join(detail),
                       "删除无卡片的模块行，或为缺少的模块补写『## 模块划分』条目并建卡片目录"))

    lp = pack["learning_path"]
    if lp.get("exists"):
        item_concepts = [i["concept"] for i in lp["items"]]
        item_set = set(item_concepts)
        if item_set != concept_set:
            missing = sorted(concept_set - item_set)
            extra = sorted(item_set - concept_set)
            detail = []
            if missing:
                detail.append(f"卡片有但学习路径缺：{missing}")
            if extra:
                detail.append(f"学习路径有但卡片无：{extra}")
            errors.append(("E-LP-CONCEPT-MISMATCH", 0,
                           "学习路径知识项集合与卡片概念名集合不一致；" + "；".join(detail),
                           "为每张卡片补一个知识项，或删除无卡片对应的知识项（D1 要求一一对应）"))
        for dup in sorted({x for x in item_concepts if item_concepts.count(x) > 1}):
            errors.append(("E-LP-CONCEPT-DUP", 0,
                           f"学习路径中概念『{dup}』出现多次",
                           "每个概念只出现一次，用序号表达顺序"))
        for item in lp["items"]:
            for pre in item["prerequisites"]:
                if pre not in item_set:
                    errors.append(("E-LP-PREREQ-DANGLING", item["order"],
                                   f"知识项『{item['concept']}』的先修项『{pre}』不在学习路径知识项中",
                                   "把先修项改成学习路径里已有的概念名，或从先修项删除"))
    return concept_set


def check_topology(pack, errors):
    """D3 先修拓扑：序号递增即学习顺序；先修须出现在更小序号；成环须报出环上节点。"""
    lp = pack["learning_path"]
    if not lp.get("exists"):
        return
    items = lp["items"]
    order = {}
    for item in items:
        order.setdefault(item["concept"], item["order"])
    graph = {i["concept"]: [p for p in i["prerequisites"] if p in order] for i in items}

    for item in items:
        for pre in item["prerequisites"]:
            if pre in order and order[pre] >= item["order"]:
                errors.append(("E-LP-PREREQ-ORDER", item["order"],
                               f"知识项『{item['concept']}』(序号 {item['order']}) 的先修项『{pre}』"
                               f"出现在序号 {order[pre]}，违反先修须更早出现（D3）",
                               "调整序号让先修项排在前面，或重新判定先修关系"))

    state, stack, cycles = {}, [], []

    def visit(node):
        state[node] = 1
        stack.append(node)
        for nxt in graph.get(node, []):
            if state.get(nxt, 0) == 1:
                idx = stack.index(nxt)
                cycles.append(stack[idx:] + [nxt])
            elif state.get(nxt, 0) == 0:
                visit(nxt)
        stack.pop()
        state[node] = 2

    for node in sorted(graph):
        if state.get(node, 0) == 0:
            visit(node)
    for cycle in cycles:
        errors.append(("E-LP-CYCLE", 0,
                       "先修项成环：" + " -> ".join(cycle),
                       "打断环上任一先修关系；先修关系必须能排成线性顺序"))


def check_courses(pack, profile, errors, warnings):
    """D4 课程白名单 + E3 缺字段降级。"""
    lp = pack["learning_path"]
    if not lp.get("exists"):
        return
    missing_fields = [k for k in ("completed_courses", "tech_stack") if k not in profile]
    whitelist = set(profile.get("completed_courses") or [])
    for item in lp["items"]:
        for course in item["courses"]:
            if course == "未提供":
                warnings.append({"code": "W-LP-COURSE-UNPROVIDED", "file": "learning-path.md",
                                 "line": item["order"],
                                 "message": f"知识项『{item['concept']}』可迁移课程为『未提供』"
                                            "（档案缺字段时的降级写法，E3）",
                                 "fix": "补充档案字段后重新生成，或保留占位并说明影响范围"})
                continue
            if course in whitelist:
                continue
            if missing_fields:
                warnings.append({"code": "W-LP-COURSE-UNVERIFIED", "file": "learning-path.md",
                                 "line": item["order"],
                                 "message": f"知识项『{item['concept']}』可迁移课程『{course}』"
                                            "无法用档案白名单校验（档案缺字段）",
                                 "fix": "补齐档案 completed_courses 后重新校验"})
                continue
            errors.append(("E-LP-COURSE-WHITELIST", item["order"],
                           f"知识项『{item['concept']}』可迁移课程『{course}』不在背景档案的"
                           f"已修课程白名单内（D4）",
                           "改用档案中已登记的课程名；工程师档案不映射课程时写『无』"))


def check_key_difficulties(pack, errors):
    """D5 重点难点清单与「难度 ≥4 或 先修项数 ≥2」集合交叉核对。"""
    lp = pack["learning_path"]
    if not lp.get("exists"):
        return
    expected = {i["concept"] for i in lp["items"]
                if i["difficulty"] >= 4 or len(i["prerequisites"]) >= 2}
    actual = set(lp["key_difficulties"])
    if expected == actual:
        return
    if lp["diff_note"]:
        return
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)
    detail = []
    if missing:
        detail.append(f"应入清单但缺：{missing}")
    if extra:
        detail.append(f"入清单但不在规则集内：{extra}")
    errors.append(("E-LP-KEYDIFF-MISMATCH", 0,
                   "『## 重点难点清单』与『难度 ≥4 或 先修项数 ≥2』集合不一致且未写差异说明；"
                   + "；".join(detail),
                   "补齐清单条目，或写『## 差异说明』逐条说明增减理由（D5 允许增减但须说明）"))


def check_paths(pack, project_dir, errors, warnings):
    """B2 / C4 / H1：全部列出的路径必须在目标项目根下解析成功。"""
    project_dir = Path(project_dir).resolve()
    ov = pack["overview"]
    checked = 0
    for rel in ov.get("dir_entries", []):
        checked += 1
        candidate = project_dir / rel.rstrip("/")
        if not candidate.exists():
            errors.append(("E-PATH-NOT-FOUND", 0,
                           f"『## 目录结构』路径在目标项目根下不存在：{rel}",
                           "删除该行或改成真实存在的路径；虚构路径 0 例是硬要求（B2 / H1）"))
    for entry in ov.get("entries", []):
        checked += 1
        if not (project_dir / entry["path"]).exists():
            errors.append(("E-PATH-NOT-FOUND", 0,
                           f"『## 关键入口文件』路径不存在：{entry['path']}",
                           "改成目标项目内真实存在的文件路径"))
    for dep in ov.get("deps", []):
        checked += 1
        if not (project_dir / dep["declared_in"]).exists():
            errors.append(("E-PATH-NOT-FOUND", 0,
                           f"『## 主要依赖』来源清单文件不存在：{dep['declared_in']}",
                           "来源必须是目标项目内真实的清单文件相对路径"))
    for card in pack["cards"]:
        for rel in card["evidence"]:
            checked += 1
            if not (project_dir / rel).exists():
                errors.append(("E-CARD-EVIDENCE-PATH", 0,
                               f"{card['file']}: 本项目应用位置路径在目标项目根下不存在：{rel}",
                               "改成目标项目内真实存在的文件路径；无真实位置的卡片不得入库（C4）"))
    return checked


def check_deps(pack, errors, warnings):
    """B3 / H2：主要依赖条目须能回溯到清单文件，且 ⊆ 清单解析集合。"""
    ov = pack["overview"]
    facts = pack["facts"].get("deps")
    declared = {}
    for dep in ov.get("deps", []):
        declared.setdefault(dep["declared_in"], set())
        declared[dep["declared_in"]].add(dep["spec"].split()[0] if dep["spec"].split() else "")
    if ov.get("deps_missing"):
        if facts is not None and facts.get("found"):
            errors.append(("E-OV-DEP-MISSING-WRONG", 0,
                           "总览写『未发现依赖清单文件』，但 facts-deps.json 发现了清单文件",
                           "按 facts-deps.json 的 lists 字段把依赖条目写进『## 主要依赖』"))
        return
    if facts is None:
        warnings.append({"code": "W-DEPS-FACTS-MISSING", "file": "overview.md", "line": 0,
                         "message": "缺少 facts/facts-deps.json，主要依赖无法与清单解析结果比对",
                         "fix": "先运行 scripts/kmap.py deps 采集依赖事实后重跑 check"})
        return
    manifest_entries = {}
    for lst in facts.get("lists", []):
        manifest_entries.setdefault(lst["file"], set())
        for e in lst.get("entries", []):
            manifest_entries[lst["file"]].add(e["name"])
    for file, names in declared.items():
        allowed = manifest_entries.get(file)
        if allowed is None:
            errors.append(("E-OV-DEP-UNKNOWN-LIST", 0,
                           f"『## 主要依赖』引用的清单文件未被 deps 解析：{file}",
                           "只引用 facts-deps.json 中 lists[].file 列出的清单文件"))
            continue
        unknown = sorted(n for n in names if n and n not in allowed)
        if unknown:
            errors.append(("E-OV-DEP-UNKNOWN", 0,
                           f"『## 主要依赖』条目 {unknown} 不在 {file} 的解析结果内（B3 / H2）",
                           "删除清单外的条目，或补进清单文件后重新运行 deps"))


def check_index(pack, errors, warnings, index_path=None):
    """C7 / C6 / 双向可寻址：index.json 与实际文件互为全集，计数一致。"""
    pack_dir = pack["dir"]
    idx_path = Path(index_path) if index_path else pack_dir / "index.json"
    if not idx_path.exists():
        errors.append(("E-INDEX-MISSING", 0,
                       f"缺少索引文件：{idx_path.name}",
                       "运行 scripts/kmap.py index <知识包目录> 生成索引"))
        return None
    try:
        idx = load_json(idx_path, "index", EXIT_FAIL)
    except KmapError as e:
        errors.append(("E-INDEX-INVALID", 0, e.message, e.fix))
        return None

    cards = pack["cards"]
    module_ids = [m["id"] for m in pack["overview"].get("modules", [])]
    counts = idx.get("counts") or {}
    if counts.get("cards") != len(cards):
        errors.append(("E-INDEX-CARD-COUNT", 0,
                       f"index.json counts.cards={counts.get('cards')}，实际卡片文件 {len(cards)}",
                       "重新运行 index 装配索引"))
    if counts.get("modules") != len(module_ids):
        errors.append(("E-INDEX-MODULE-COUNT", 0,
                       f"index.json counts.modules={counts.get('modules')}，"
                       f"总览模块数 {len(module_ids)}",
                       "重新运行 index 装配索引"))
    by_module = counts.get("cards_by_module") or {}
    for mid in module_ids:
        actual = len(pack["cards_by_module"].get(mid, []))
        if by_module.get(mid) != actual:
            errors.append(("E-INDEX-MODULE-COUNT", 0,
                           f"index.json cards_by_module['{mid}']={by_module.get(mid)}，"
                           f"实际 {actual}",
                           "重新运行 index 装配索引"))
        if actual < 3:
            errors.append(("E-INDEX-MIN-PER-MODULE", 0,
                           f"模块『{mid}』只有 {actual} 张卡片（下限 3）",
                           "为该模块补卡片至 3 张以上，或把该目录并入相邻模块（C7）"))
    total = len(cards)
    trim = idx.get("trim") or {}
    if total > 60:
        if not trim.get("applied"):
            errors.append(("E-INDEX-MAX-CARDS", 0,
                           f"卡片总数 {total} > 上限 60 且未声明裁剪",
                           "在 index.json 的 trim 中声明 applied=true、dropped_cards 与被丢模块"))
        if not trim.get("dropped_modules") and not trim.get("dropped_cards"):
            errors.append(("E-INDEX-TRIM-UNDECLARED", 0,
                           "超出上限时必须在 trim 中声明裁剪策略与未覆盖模块（C7）",
                           "填 trim.applied / trim.dropped_cards / trim.dropped_modules"))

    layers = set(idx.get("layers") or [])
    covered = {c["layer"] for c in cards if c["layer"]}
    if len(covered & set(LAYERS)) < 3:
        errors.append(("E-LAYER-COVERAGE", 0,
                       f"卡片只覆盖 {sorted(covered)}，少于 3 个层级（C6）",
                       "为 " + " / ".join(LAYERS) + " 各补至少一张卡片"))
    if layers != set(LAYERS):
        errors.append(("E-LAYER-COVERAGE-LIST", 0,
                       f"index.json layers={sorted(layers)}，须为三档全集",
                       "重新运行 index 装配索引"))
    for c in cards:
        if c["layer"] and (counts.get("cards_by_layer") or {}).get(c["layer"]) is None:
            errors.append(("E-LAYER-COVERAGE-LIST", 0,
                           f"index.json counts.cards_by_layer 缺少层级『{c['layer']}』",
                           "重新运行 index 装配索引"))
            break

    indexed_files = {c.get("file") for c in idx.get("cards") or []}
    actual_files = {c["file"] for c in cards}
    orphan = sorted(actual_files - indexed_files)
    ghost = sorted(f for f in indexed_files if f not in actual_files)
    if orphan:
        errors.append(("E-INDEX-CARD-ORPHAN", 0,
                       f"这些卡片文件在 index.json 中无条目：{orphan}",
                       "重新运行 index 装配索引，使 cards[].file 与实际文件互为全集"))
    if ghost:
        errors.append(("E-INDEX-CARD-GHOST", 0,
                       f"index.json 记录的这些卡片文件不存在：{ghost}",
                       "删除失效条目或补写对应卡片文件"))

    diffs = [c["difficulty"] for c in cards if c["difficulty"]]
    if len(set(diffs)) < 2:
        errors.append(("E-DIFFICULTY-DISTRIBUTION", 0,
                       f"全部卡片难度取值只覆盖 {sorted(set(diffs))}，至少需 2 个不同档位（C3）",
                       "按概念实际难度重新评估，避免全填同一个值"))
    return idx


def check_facts_integrity(pack, idx, errors, warnings):
    """事实 JSON 被改动时给 warning（蓝图风险表：要求重新采集）。"""
    if idx is None:
        return
    facts_ref = idx.get("facts") or {}
    pack_dir = pack["dir"]
    for key, rel in facts_ref.items():
        if not rel:
            continue
        p = pack_dir / rel
        if not p.exists():
            warnings.append({"code": "W-FACTS-MISSING", "file": rel, "line": 0,
                             "message": f"index.json 引用的 {rel} 不存在",
                             "fix": "重新运行 scan/deps/entries 采集事实"})
            continue
        if pack["facts"].get(key) is None:
            warnings.append({"code": "W-FACTS-UNREADABLE", "file": rel, "line": 0,
                             "message": f"{rel} 无法读取或不是合法 JSON",
                             "fix": "删除后重新运行对应采集子命令"})


# ==================================================== index 装配 ==

def build_index(pack, profile, profile_source):
    """从已落盘 md 装配 index.json。不含时间戳、不含绝对路径。"""
    ov = pack["overview"]
    modules = ov.get("modules", [])
    cards = pack["cards"]
    by_module = {m["id"]: 0 for m in modules}
    by_layer = {layer: 0 for layer in LAYERS}
    index_cards = []
    for card in cards:
        if card["module_id"] in by_module:
            by_module[card["module_id"]] += 1
        if card["layer"] in by_layer:
            by_layer[card["layer"]] += 1
        index_cards.append({
            "concept": card["concept"],
            "file": card["file"],
            "module_id": card["module_id"],
            "layer": card["layer"],
            "difficulty": card["difficulty"],
            "prerequisites": card["prerequisites"],
            "related": card["related"],
            "evidence": card["evidence"],
        })
    lp = pack["learning_path"]
    items = [{"order": i["order"], "concept": i["concept"],
              "difficulty": i["difficulty"], "prerequisites": i["prerequisites"],
              "courses": i["courses"], "gap": i["gap"]} for i in lp.get("items", [])]

    tree = pack["facts"].get("tree") or {}
    project_facts = tree.get("project") or {}
    coverage = {
        "scanned_files": project_facts.get("file_count", 0),
        "scanned_bytes": project_facts.get("total_bytes", 0),
        "discovered_files": project_facts.get("discovered_files", 0),
        "truncated": bool(project_facts.get("truncated", False)),
        "batches": project_facts.get("batches", []),
        "uncovered": project_facts.get("uncovered", []),
        "unparsed_files": tree.get("unparsed_files", []),
        "excluded": tree.get("excluded", []),
    }
    base = ov.get("base", {})
    profile_label = base.get("背景档案", "")
    kind = profile.get("kind") or ""
    payload = {
        "schema_version": "1.0.0",
        "generator": "codebase-knowledge-map",
        "project": {
            "name": project_facts.get("name", ""),
            "profile": profile_source,
            "profile_label": profile_label,
            "user_kind": kind,
        },
        "counts": {
            "modules": len(modules),
            "cards": len(cards),
            "layers": len({c["layer"] for c in cards if c["layer"]}),
            "path_items": len(items),
            "cards_by_module": by_module,
            "cards_by_layer": by_layer,
        },
        "layers": list(LAYERS),
        "modules": [{"id": m["id"], "name": m["name"], "dir": m["dir"],
                     "card_count": by_module.get(m["id"], 0)} for m in modules],
        "cards": index_cards,
        "learning_path": {
            "file": "learning-path.md" if lp.get("exists") else "",
            "key_difficulties": lp.get("key_difficulties", []),
            "items": items,
        },
        "entry_points": ov.get("entries", []),
        "dependencies": [{"name": d["spec"].split()[0] if d["spec"].split() else "",
                          "spec": d["spec"], "declared_in": d["declared_in"]}
                         for d in ov.get("deps", [])],
        "dependencies_missing_manifest": bool(ov.get("deps_missing")),
        "coverage": coverage,
        "trim": {"applied": False, "cap": 60, "dropped_cards": 0, "dropped_modules": []},
        "facts": {
            "tree": "facts/facts-tree.json" if pack["facts"].get("tree") else None,
            "deps": "facts/facts-deps.json" if pack["facts"].get("deps") else None,
            "entries": "facts/facts-entries.json" if pack["facts"].get("entries") else None,
        },
    }
    return payload


def cmd_index(pack_dir, overwrite=False, out=None, profile=None, profile_source_hint=None):
    from kmap_facts import load_profile

    out_dir = Path(pack_dir).resolve()
    if not out_dir.exists():
        raise KmapError("E-PACK-MISSING", f"知识包目录不存在：{out_dir}",
                        "先按工作流程生成 overview.md 与 cards/，再运行 index")
    pack, parse_errors = load_pack(out_dir)
    errors = list(parse_errors)

    idx_target = Path(out).expanduser().resolve(strict=False) if out else out_dir / "index.json"
    if idx_target.exists():
        try:
            load_json(idx_target, "index")
        except KmapError as e:
            if "E-JSON-INDEX" in e.message or "不是合法 JSON" in e.message:
                raise KmapError("E-INDEX-CORRUPT",
                                f"已有 index.json 不是合法 JSON：{idx_target}",
                                "删除该文件后重新运行 index；脚本不会覆盖损坏的索引",
                                EXIT_FAIL)
            raise

    if errors:
        return EXIT_FAIL, {"status": "fail", "errors": _fmt(errors),
                           "note": "解析失败，未写 index.json"}

    profile_data, _sha, _sha2, source = load_profile(profile)
    if profile_source_hint:
        source = profile_source_hint
    check_closure(pack, errors)
    if errors:
        return EXIT_FAIL, {"status": "fail", "errors": _fmt(errors),
                           "note": "引用闭包或集合一致性不通过，未写 index.json（拒绝产出不一致的索引）"}

    payload = build_index(pack, profile_data, source)
    dump_json(payload, idx_target, overwrite=True)
    return EXIT_OK, {
        "status": "ok",
        "out": str(idx_target),
        "modules": payload["counts"]["modules"],
        "cards": payload["counts"]["cards"],
        "path_items": payload["counts"]["path_items"],
        "layers": payload["counts"]["cards_by_layer"],
    }


def _fmt(errors):
    """把 (code, line, msg, fix) 元组列表转为可序列化结构。"""
    out = []
    for item in errors:
        if isinstance(item, dict):
            out.append(item)
            continue
        code, line, msg, fix = item
        out.append({"code": code, "line": line, "message": msg, "fix": fix})
    return out
