#!/usr/bin/env python3
"""kmap_facts.py — 事实采集层：scan / deps / entries / profile 四个子命令。

设计边界（蓝图第七章 LLM/脚本分工矩阵）：
  * 本模块只做确定性枚举与解析，产出「候选信号」与「数值」；
  * 不输出任何排名、结论、归属裁决或重要性判断——那些归模型；
  * 事实 JSON 不含绝对路径、不含时间戳，保证跨机、跨 cwd、两次执行逐字节一致。
"""
import configparser
import json
import re
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

from kmap_lib import (
    BINARY_EXTENSIONS,
    DEFAULT_PROFILE_PATH,
    EXCLUDE_DIR_NAMES,
    EXIT_DATA,
    EXIT_OK,
    KmapError,
    SOURCE_EXTENSIONS,
    dump_json,
    _precheck_out_dir,
    posix_rel,
    prepare_facts_dir,
    read_text_utf8,
    resolve_dir,
    write_text_atomic,
)

# ---- 定义语句识别（格式层）：只数定义行，不判断它是「什么概念」 ----
DEF_PATTERNS = {
    ".py": re.compile(r"^(?:async\s+)?(?:def|class)\s+\w+", re.M),
    ".js": re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function|class)\s+\w+", re.M),
    ".mjs": re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function|class)\s+\w+", re.M),
    ".cjs": re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function|class)\s+\w+", re.M),
    ".ts": re.compile(r"^(?:export\s+)?(?:default\s+)?(?:abstract\s+)?(?:async\s+)?(?:function|class|interface|type)\s+\w+", re.M),
    ".tsx": re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function|class|interface|type)\s+\w+", re.M),
    ".jsx": re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function|class)\s+\w+", re.M),
    ".go": re.compile(r"^(?:func|type)\s+\w+", re.M),
    ".rs": re.compile(r"^(?:pub\s+)?(?:async\s+)?(?:fn|struct|enum|trait|impl)\s+\w+", re.M),
    ".java": re.compile(r"^(?:public|private|protected)?\s*(?:final\s+)?(?:abstract\s+)?(?:class|interface|enum|record)\s+\w+", re.M),
    ".rb": re.compile(r"^(?:def|class|module)\s+\w+", re.M),
    ".php": re.compile(r"^(?:abstract\s+|final\s+)?(?:class|interface|trait)\s+\w+", re.M),
    ".cs": re.compile(r"^(?:public|private|protected|internal)?\s*(?:sealed\s+|abstract\s+)?(?:class|interface|struct|enum|record)\s+\w+", re.M),
    ".c": re.compile(r"^(?:static\s+)?(?:struct|enum)\s+\w+", re.M),
    ".h": re.compile(r"^(?:static\s+)?(?:struct|enum)\s+\w+", re.M),
    ".cc": re.compile(r"^(?:class|struct)\s+\w+", re.M),
    ".cpp": re.compile(r"^(?:class|struct)\s+\w+", re.M),
    ".hpp": re.compile(r"^(?:class|struct)\s+\w+", re.M),
    ".swift": re.compile(r"^(?:public\s+|open\s+)?(?:final\s+)?(?:class|struct|enum|protocol)\s+\w+", re.M),
    ".kt": re.compile(r"^(?:data\s+|sealed\s+|open\s+)?(?:class|object|interface)\s+\w+", re.M),
    ".sh": re.compile(r"^\w+\s*\(\)\s*\{", re.M),
}

# ---- 导入语句识别（格式层）：只取出被引用的目标字符串 ----
IMPORT_PATTERNS = [
    (re.compile(r"^\s*from\s+([.\w]+)\s+import\s+", re.M), "py"),
    (re.compile(r"^\s*import\s+([.\w]+)", re.M), "py"),
    (re.compile(r"""(?:import|from)\s+['"]([^'"]+)['"]""", re.M), "es"),
    (re.compile(r"""require\(\s*['"]([^'"]+)['"]\s*\)""", re.M), "es"),
    (re.compile(r'^\s*#\s*include\s+[<"]([^>"]+)[>"]', re.M), "c"),
    (re.compile(r'^\s*import\s+"([^"]+)"', re.M), "go"),
    (re.compile(r"^\s*use\s+([\w:]+)", re.M), "rs"),
    (re.compile(r"^\s*import\s+([\w.]+)\s*;", re.M), "java"),
]

# ---- 依赖清单类型（白名单；未识别类型进 notices，不静默跳过） ----
REQ_FILE_RE = re.compile(r"^requirements[\w.-]*\.txt$")
DEP_EXCLUDE_NAMES = frozenset({
    "LICENSE", "LICENCE", "README.md", "CHANGELOG.md", "NOTICE",
})

# ---- 构建配置文件名（入口信号 build_config_hit 的来源） ----
BUILD_CONFIG_NAMES = frozenset({
    "setup.py", "setup.cfg", "pyproject.toml", "package.json", "Makefile",
    "CMakeLists.txt", "Cargo.toml", "go.mod", "pom.xml", "build.gradle",
    "build.gradle.kts", "Dockerfile", "tox.ini", "noxfile.py", "justfile",
})


# =========================================================== scan（F1-①） ==

def _walk(project_dir):
    """遍历目录树：跳过噪声目录与符号链接目录，返回 (files, excluded_dirs)。

    files 元素为 dict(path, abs_path, size, ext)；excluded_dirs 元素为
    dict(path, reason)。遍历顺序在最后统一按 path 排序，保证可复现。
    """
    files, excluded = [], []
    stack = [(project_dir, 0)]
    while stack:
        cur, depth = stack.pop()
        try:
            entries = sorted(cur.iterdir(), key=lambda p: p.name)
        except OSError as e:
            raise KmapError("E-SCAN-READDIR", f"目录不可读：{cur}（{e}）",
                            "检查该目录权限；若为挂载点异常，先在文件管理器中确认可达",
                            EXIT_DATA)
        for entry in entries:
            rel = posix_rel(entry, project_dir)
            if entry.is_symlink():
                excluded.append({"path": rel, "reason": "symlink_not_followed"})
                continue
            if entry.is_dir():
                if entry.name in EXCLUDE_DIR_NAMES:
                    excluded.append({"path": rel, "reason": "noise_dir"})
                    continue
                stack.append((entry, depth + 1))
                continue
            if not entry.is_file():
                continue
            try:
                size = entry.stat().st_size
            except OSError:
                size = 0
            files.append({
                "path": rel,
                "abs_path": str(entry),
                "size": size,
                "ext": entry.suffix.lower(),
            })
    files.sort(key=lambda f: f["path"])
    excluded.sort(key=lambda e: e["path"])
    return files, excluded


def _select_batches(files, max_files, max_bytes):
    """超阈值时分批：粒度＝顶层目录，单批 ≤400 文件。返回 (covered, batches, uncovered, truncated)。"""
    total_bytes = sum(f["size"] for f in files)
    if len(files) <= max_files and total_bytes <= max_bytes:
        return files, [], [], False

    groups = {}
    for f in files:
        top = f["path"].split("/")[0] if "/" in f["path"] else "."
        groups.setdefault(top, []).append(f)

    batch_cap = min(400, max_files)
    covered, batches, uncovered = [], [], []
    used_files, used_bytes = 0, 0
    for top in sorted(groups):
        group = groups[top]
        if used_files >= max_files or used_bytes >= max_bytes:
            uncovered.append({"dir": top, "files": len(group)})
            continue
        room_files = max_files - used_files
        room_bytes = max_bytes - used_bytes
        take, taken_bytes = [], 0
        for f in group:
            if len(take) >= batch_cap or len(take) >= room_files:
                break
            if taken_bytes + f["size"] > room_bytes:
                break
            take.append(f)
            taken_bytes += f["size"]
        if not take:
            uncovered.append({"dir": top, "files": len(group)})
            continue
        batches.append({"dir": top, "files": len(take), "bytes": taken_bytes})
        covered.extend(take)
        used_files += len(take)
        used_bytes += taken_bytes
        rest = len(group) - len(take)
        if rest:
            uncovered.append({"dir": top, "files": rest, "partial": True})
    covered.sort(key=lambda f: f["path"])
    return covered, batches, uncovered, True


def _module_candidates(files, contents):
    """按目录聚合给模块候选分区与耦合数值。不做归属裁决，只给数值。

    候选单位：含源文件的、深度 ≤ 2 的目录。耦合按已解析的导入边计数。
    """
    by_dir = {}
    for f in files:
        parent = f["path"].rsplit("/", 1)[0] if "/" in f["path"] else "."
        depth = 0 if parent == "." else parent.count("/") + 1
        if depth > 2:
            continue
        by_dir.setdefault(parent, []).append(f)

    dir_names = {d for d in by_dir if d != "."}
    name_to_dirs = {}
    for d in dir_names:
        name_to_dirs.setdefault(d.split("/")[-1], set()).add(d)

    coupling_in = {d: 0 for d in by_dir}
    coupling_out = {d: 0 for d in by_dir}

    for f in files:
        parent = f["path"].rsplit("/", 1)[0] if "/" in f["path"] else "."
        if parent not in by_dir:
            continue
        text = contents.get(f["path"])
        if not text:
            continue
        targets = set()
        for pattern, _lang in IMPORT_PATTERNS:
            for raw in pattern.findall(text):
                target = _resolve_import(raw, parent, name_to_dirs)
                if target and target != parent:
                    targets.add(target)
        for target in targets:
            coupling_out[parent] += 1
            if target in coupling_in:
                coupling_in[target] += 1

    candidates = []
    for d in sorted(by_dir):
        src = [f for f in by_dir[d] if f["ext"] in SOURCE_EXTENSIONS]
        hits = 0
        for f in src:
            text = contents.get(f["path"])
            if not text:
                continue
            pattern = DEF_PATTERNS.get(f["ext"])
            if pattern is not None:
                hits += len(pattern.findall(text))
        candidates.append({
            "dir": d,
            "file_count": len(by_dir[d]),
            "source_file_count": len(src),
            "symbol_hits": hits,
            "coupling_in": coupling_in.get(d, 0),
            "coupling_out": coupling_out.get(d, 0),
        })
    return candidates


def _resolve_import(raw, parent, name_to_dirs):
    """把导入目标字符串解析为项目内的目录；解析不到返回 None（不猜）。"""
    target = raw.strip()
    if not target:
        return None
    if target.startswith("."):
        base = parent.split("/") if parent != "." else []
        for part in target.split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                if base:
                    base.pop()
                continue
            base.append(part)
        for cut in range(len(base), 0, -1):
            cand = "/".join(base[:cut])
            if cand in name_to_dirs.get(cand.split("/")[-1], set()):
                return cand
        return None
    first = re.split(r"[/.:]", target, maxsplit=1)[0]
    if not first:
        return None
    found = name_to_dirs.get(first)
    if not found:
        return None
    return sorted(found)[0]


def _card_density(candidates):
    """卡片粒度信号：按源文件数与符号密度给建议区间，不替模型定张数。"""
    out = []
    for c in candidates:
        n = c["source_file_count"]
        if n == 0:
            continue
        if n <= 3:
            suggested = "3-3"
        elif n <= 10:
            suggested = "3-5"
        else:
            suggested = "5-10"
        out.append({"module_dir": c["dir"], "suggested_range": suggested})
    return out


def cmd_scan(project, out, overwrite=False, max_files=1200, max_bytes=8 * 1024 * 1024,
             allow_inside=False):
    # 顺序要求（A4）：先做全部前置校验与目录遍历，确认目标可用后才创建输出目录，
    # 使「路径不存在 / 空目录 / 无源码」等失败情形不产生任何文件或空目录。
    project_dir = resolve_dir(project, "project")
    out_dir = Path(out).expanduser().resolve(strict=False)
    _precheck_out_dir(out_dir, project_dir, allow_inside)

    files, excluded = _walk(project_dir)
    if not files:
        raise KmapError(
            "E-EMPTY-PROJECT",
            f"目标目录没有任何文件：{project_dir}",
            "确认传入的是项目根而非空目录；空目录无法生成知识包，请提供含源码的本地副本",
            EXIT_DATA)
    covered, batches, uncovered, truncated = _select_batches(files, max_files, max_bytes)

    contents, unparsed = {}, []
    for f in covered:
        text, reason = read_text_utf8(f["abs_path"])
        if text is None:
            unparsed.append({"path": f["path"], "reason": reason})
            continue
        contents[f["path"]] = text

    source_files = [f for f in covered if f["ext"] in SOURCE_EXTENSIONS]
    if not source_files:
        raise KmapError(
            "E-NO-SOURCE",
            f"目标目录未发现任何可识别的源码文件：{project_dir}",
            "确认项目根路径正确（当前层级可能只是外层容器目录）；"
            "受支持扩展名见 references/workflow-guide.md 的排除规则一节",
            EXIT_DATA)

    prepare_facts_dir(out_dir, project_dir, allow_inside)

    tree = []
    for f in covered:
        tree.append({"path": f["path"], "type": "file", "size": f["size"], "ext": f["ext"]})
    dirs = sorted({f["path"].rsplit("/", 1)[0] for f in covered if "/" in f["path"]})
    for d in dirs:
        tree.append({"path": d, "type": "dir", "size": 0, "ext": ""})
    tree.sort(key=lambda n: (n["path"], n["type"]))

    candidates = _module_candidates(covered, contents)
    payload = {
        "schema_version": "1.0.0",
        "generator": "codebase-knowledge-map",
        "project": {
            "name": project_dir.name,
            "file_count": len(covered),
            "dir_count": len(dirs),
            "total_bytes": sum(f["size"] for f in covered),
            "discovered_files": len(files),
            "truncated": truncated,
            "batches": batches,
            "uncovered": uncovered,
        },
        "tree": tree,
        "module_candidates": candidates,
        "card_density": _card_density(candidates),
        "excluded": excluded,
        "unparsed_files": unparsed,
    }
    path = out_dir / "facts" / "facts-tree.json"
    dump_json(payload, path, overwrite=True)
    return EXIT_OK, {
        "out": str(path),
        "files": len(covered),
        "source_files": len(source_files),
        "modules": len(candidates),
        "truncated": truncated,
        "unparsed": len(unparsed),
        "excluded": len(excluded),
    }


# ========================================================== deps（F1-②） ==

class _ParserError(Exception):
    pass


def _clean_name(raw):
    name = raw.strip()
    name = re.split(r"[<>=!~\[;\s]", name, maxsplit=1)[0].strip()
    name = name.strip("()")
    return name


def _parse_requirements(text):
    entries = []
    for line in text.split("\n"):
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)$", line)
        if not m:
            continue
        entries.append({"name": _clean_name(m.group(1)),
                        "version": (m.group(3) or "").strip() or "未指定"})
    return entries


def _parse_pyproject(text):
    data = tomllib.loads(text)
    entries = []

    def add(spec):
        if not isinstance(spec, str):
            return
        name = _clean_name(spec)
        if not name:
            return
        ver = spec[len(name):] if spec.startswith(name) else ""
        entries.append({"name": name, "version": ver.strip() or "未指定"})

    project = data.get("project") or {}
    for spec in project.get("dependencies") or []:
        add(spec)
    for group in (project.get("optional-dependencies") or {}).values():
        for spec in group or []:
            add(spec)
    poetry = (data.get("tool") or {}).get("poetry") or {}
    for name, spec in (poetry.get("dependencies") or {}).items():
        if name.lower() == "python":
            continue
        ver = spec if isinstance(spec, str) else str(spec)
        entries.append({"name": name, "version": ver or "未指定"})
    return entries


def _parse_package_json(text):
    data = json.loads(text)
    entries = []
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        for name, ver in (data.get(key) or {}).items():
            entries.append({"name": name, "version": str(ver) or "未指定"})
    return entries


def _parse_pipfile(text):
    data = tomllib.loads(text)
    entries = []
    for key in ("packages", "dev-packages"):
        for name, spec in (data.get(key) or {}).items():
            ver = spec if isinstance(spec, str) else str(spec)
            entries.append({"name": name, "version": ver or "未指定"})
    return entries


def _parse_cargo(text):
    data = tomllib.loads(text)
    entries = []

    def add(block):
        for name, spec in (block or {}).items():
            ver = spec if isinstance(spec, str) else (
                spec.get("version", "未指定") if isinstance(spec, dict) else str(spec))
            entries.append({"name": name, "version": ver or "未指定"})

    add(data.get("dependencies"))
    add((data.get("workspace") or {}).get("dependencies"))
    return entries


def _parse_go_mod(text):
    entries = []
    in_block = False
    for line in text.split("\n"):
        s = line.split("//", 1)[0].strip()
        if s.startswith("require ("):
            in_block = True
            continue
        if in_block and s == ")":
            in_block = False
            continue
        if s.startswith("require ") and "(" not in s:
            parts = s[len("require "):].split()
            if parts:
                entries.append({"name": parts[0], "version": parts[1] if len(parts) > 1 else "未指定"})
            continue
        if in_block and s:
            parts = s.split()
            if parts:
                entries.append({"name": parts[0], "version": parts[1] if len(parts) > 1 else "未指定"})
    return entries


def _parse_pom(text):
    ns = ""
    m = re.match(r"^\s*<\?xml[^>]*\?>", text)
    body = text[m.end():] if m else text
    root = ET.fromstring(body)
    if root.tag.startswith("{"):
        ns = root.tag[1:root.tag.index("}")]
    prefix = "{" + ns + "}" if ns else ""
    entries = []
    for dep in root.findall(f".//{prefix}dependency"):
        gid = dep.findtext(f"{prefix}groupId") or ""
        aid = dep.findtext(f"{prefix}artifactId") or ""
        ver = dep.findtext(f"{prefix}version") or "未指定"
        if aid:
            entries.append({"name": f"{gid}:{aid}" if gid else aid, "version": ver})
    return entries


def _parse_setup_cfg(text):
    cfg = configparser.ConfigParser()
    cfg.read_string(text)
    entries = []
    raw = cfg.get("options", "install_requires", fallback="")
    for line in raw.split("\n"):
        line = line.strip()
        if line:
            entries.append({"name": _clean_name(line), "version": "未指定"})
    return entries


def _parse_no_manifest_build_configs(project_dir, files):
    """未在白名单内的构建脚本 → notices 提示，不猜内容。"""
    notices = []
    known = {"setup.py", "conftest.py"}
    for f in files:
        if f["path"].count("/") == 0 and f["path"] in known:
            notices.append(f"{f['path']} 是代码而非清单，未解析依赖条目；"
                           "如需纳入请改用 pyproject.toml 或 requirements.txt 声明")
    return notices


def cmd_deps(project, out, overwrite=False, allow_inside=False):
    project_dir = resolve_dir(project, "project")
    out_dir = Path(out).expanduser().resolve(strict=False)
    _precheck_out_dir(out_dir, project_dir, allow_inside)

    files, _excluded = _walk(project_dir)
    lists, notices = [], []
    parsers = {
        "pyproject.toml": ("toml", _parse_pyproject),
        "package.json": ("json", _parse_package_json),
        "Pipfile": ("toml", _parse_pipfile),
        "Cargo.toml": ("toml", _parse_cargo),
        "go.mod": ("gomod", _parse_go_mod),
        "pom.xml": ("pom", _parse_pom),
        "setup.cfg": ("setupcfg", _parse_setup_cfg),
    }
    seen = set()
    for f in files:
        base = f["path"].rsplit("/", 1)[-1]
        if f["path"] in seen:
            continue
        if REQ_FILE_RE.match(base):
            text, reason = read_text_utf8(f["abs_path"])
            if text is None:
                notices.append(f"{f['path']} 无法按 UTF-8 读取（{reason}），未解析")
                continue
            lists.append({"file": f["path"], "kind": "requirements",
                          "entries": _parse_requirements(text), "parser": "requirements"})
            seen.add(f["path"])
            continue
        if base not in parsers:
            continue
        text, reason = read_text_utf8(f["abs_path"])
        if text is None:
            notices.append(f"{f['path']} 无法按 UTF-8 读取（{reason}），未解析")
            continue
        kind, fn = parsers[base]
        try:
            entries = fn(text)
        except (tomllib.TOMLDecodeError, json.JSONDecodeError, ET.ParseError,
                configparser.Error) as e:
            notices.append(f"{f['path']} 解析失败（parser={kind}）：{e}")
            continue
        except Exception as e:  # 结构假设不成立时也要显式记录，不静默跳过
            notices.append(f"{f['path']} 解析失败（parser={kind}）：{type(e).__name__}: {e}")
            continue
        lists.append({"file": f["path"], "kind": kind, "entries": entries, "parser": kind})
        seen.add(f["path"])

    if not lists:
        notices.append("未发现依赖清单文件")

    names = sorted({e["name"] for lst in lists for e in lst["entries"]})
    searchable = [f for f in files if f["ext"] in SOURCE_EXTENSIONS]
    usage = []
    if names:
        texts = []
        for f in searchable:
            text, _r = read_text_utf8(f["abs_path"])
            if text:
                texts.append(text)
        blob = "\n".join(texts)
        for name in names:
            variants = {name, name.replace("-", "_"), name.replace("_", "-")}
            hits = 0
            for v in variants:
                hits += len(re.findall(re.escape(v), blob))
            usage.append({"name": name, "hits": hits})

    payload = {
        "schema_version": "1.0.0",
        "generator": "codebase-knowledge-map",
        "found": bool(lists),
        "lists": sorted(lists, key=lambda x: x["file"]),
        "usage_hits": usage,
        "notices": notices + _parse_no_manifest_build_configs(project_dir, files),
    }
    prepare_facts_dir(out_dir, project_dir, allow_inside)
    path = out_dir / "facts" / "facts-deps.json"
    dump_json(payload, path, overwrite=True)
    return EXIT_OK, {
        "out": str(path),
        "found": bool(lists),
        "lists": len(lists),
        "packages": len(names),
        "notices": len(payload["notices"]),
    }


# ======================================== entries（F1-③，只出候选不裁决） ==

SHEBANG_RE = re.compile(r"^#!.*\b(?:python|node|bash|sh|zsh|ruby|perl|deno|bun)\b")
FRAMEWORK_ENTRY_PATTERNS = [
    (re.compile(r"""__name__\s*==\s*['"]__main__['"]"""), "python_main_guard"),
    (re.compile(r"^\s*if\s+__name__\s*==\s*['\"]__main__['\"]", re.M), "python_main_guard"),
    (re.compile(r"""app\.listen\s*\("""), "server_listen_call"),
    (re.compile(r"""createServer\s*\("""), "server_listen_call"),
    (re.compile(r"^\s*func\s+main\s*\(\s*\)", re.M), "go_main_func"),
    (re.compile(r"^\s*def\s+main\s*\(", re.M), "main_function"),
    (re.compile(r"^\s*fn\s+main\s*\(", re.M), "rust_main_func"),
    (re.compile(r"^\s*public\s+static\s+void\s+main\s*\(", re.M), "java_main_method"),
]


def cmd_entries(project, out, overwrite=False, allow_inside=False):
    project_dir = resolve_dir(project, "project")
    out_dir = Path(out).expanduser().resolve(strict=False)
    _precheck_out_dir(out_dir, project_dir, allow_inside)

    tree_path = out_dir / "facts" / "facts-tree.json"
    if tree_path.exists():
        tree_data = json.loads(tree_path.read_text(encoding="utf-8"))
        files = []
        for node in tree_data.get("tree", []):
            if node.get("type") != "file":
                continue
            rel = node["path"]
            p = project_dir / rel
            if p.is_file():
                files.append({"path": rel, "abs_path": str(p),
                              "size": node.get("size", p.stat().st_size),
                              "ext": node.get("ext") or p.suffix.lower()})
        file_set_source = "facts-tree.json"
    else:
        files, _excluded = _walk(project_dir)
        file_set_source = "internal-scan"

    source = [f for f in files if f["ext"] in SOURCE_EXTENSIONS]
    if not source:
        raise KmapError(
            "E-NO-SOURCE",
            f"目标目录未发现任何可识别的源码文件：{project_dir}",
            "确认项目根路径正确；受支持扩展名见 references/workflow-guide.md 的排除规则一节",
            EXIT_DATA)

    contents = {}
    for f in source:
        text, _r = read_text_utf8(f["abs_path"])
        if text:
            contents[f["path"]] = text

    build_configs = [f["path"] for f in files
                     if f["path"].rsplit("/", 1)[-1] in BUILD_CONFIG_NAMES]
    build_blob = ""
    for rel in build_configs:
        text, _r = read_text_utf8(project_dir / rel)
        if text:
            build_blob += "\n" + text

    candidates = []
    for f in source:
        text = contents.get(f["path"], "")
        stem = Path(f["path"]).stem
        imported_by = 0
        if stem:
            needle = re.compile(r"\b" + re.escape(stem) + r"\b")
            for other, other_text in contents.items():
                if other == f["path"]:
                    continue
                if needle.search(other_text):
                    imported_by += 1
        framework = []
        for pattern, label in FRAMEWORK_ENTRY_PATTERNS:
            if pattern.search(text) and label not in framework:
                framework.append(label)
        candidates.append({
            "path": f["path"],
            "signals": {
                "imported_by": imported_by,
                "is_top_level": "/" not in f["path"],
                "has_shebang": bool(SHEBANG_RE.match(text)),
                "build_config_hit": bool(stem) and stem in build_blob,
                "framework_entry": framework,
            },
        })
    candidates.sort(key=lambda c: c["path"])

    payload = {
        "schema_version": "1.0.0",
        "generator": "codebase-knowledge-map",
        "file_set_source": file_set_source,
        "candidates": candidates,
        "build_configs": sorted(build_configs),
        "notices": [
            "本文件只提供候选入口与可枚举信号值，不含排名与最终裁决；"
            "最终 1-5 个入口由模型裁决并写入总览『关键入口文件』小节"
        ],
    }
    prepare_facts_dir(out_dir, project_dir, allow_inside)
    path = out_dir / "facts" / "facts-entries.json"
    dump_json(payload, path, overwrite=True)
    return EXIT_OK, {"out": str(path), "candidates": len(candidates),
                     "build_configs": len(build_configs)}


# ====================================================== profile（E1-E3） ==

PROFILE_REQUIRED = ("schema_version", "kind", "completed_courses", "tech_stack")


def load_profile(path=None):
    """加载档案：返回 (payload, sha_before, sha_after, source_label)。

    技能包不内置默认档案；未传 --profile 时返回空档案，由上层按缺字段降级（E3）。
    传入的档案在本轮内只读：加载前后 sha256 必须相等（E2 的实现口径）。
    """
    import hashlib

    target = Path(path).expanduser().resolve(strict=False) if path else DEFAULT_PROFILE_PATH
    if not target.exists():
        if path:
            raise KmapError("E-PROFILE-MISSING", f"档案文件不存在：{target}",
                            "检查临时档案路径；本技能须先询问用户生成档案后传 --profile", EXIT_DATA)
        # 无内置默认档案：返回空档案，由上层按缺字段降级处理
        return {"schema_version": "1.0.0"}, "", "", "unprovided"
    raw = target.read_bytes()
    sha_before = hashlib.sha256(raw).hexdigest()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise KmapError("E-PROFILE-JSON", f"档案不是合法 UTF-8 JSON：{target}（{e}）",
                        "修正 JSON 语法并确保 UTF-8 编码后重试", EXIT_DATA)
    if not isinstance(data, dict):
        raise KmapError("E-PROFILE-SCHEMA", f"档案必须是 JSON 对象：{target}",
                        "按 references/profile-spec.md 的 schema 改写为对象形式", EXIT_DATA)
    if not data.get("schema_version"):
        raise KmapError("E-PROFILE-SCHEMA", f"档案缺少 schema_version：{target}",
                        "补写 schema_version（当前契约值 1.0.0）", EXIT_DATA)
    raw_after = target.read_bytes()
    sha_after = hashlib.sha256(raw_after).hexdigest()
    if sha_before != sha_after:
        raise KmapError("E-PROFILE-MUTATED", f"档案在加载过程中被改动：{target}",
                        "确认没有其他进程同时写入该档案后重试", EXIT_DATA)
    source = "default" if target == DEFAULT_PROFILE_PATH.resolve() else "user"
    return data, sha_before, sha_after, source


def cmd_profile(profile=None):
    data, sha, _sha2, source = load_profile(profile)
    missing = [k for k in PROFILE_REQUIRED if k not in data]
    courses = data.get("completed_courses")
    tech = data.get("tech_stack")
    if not isinstance(courses, list):
        missing.append("completed_courses")
        courses = []
    if not isinstance(tech, list):
        missing.append("tech_stack")
        tech = []
    kind = data.get("kind") or ""
    if kind not in ("student", "engineer"):
        missing.append("kind")
    return EXIT_OK, {
        "source": source,
        "kind": kind,
        "missing_fields": sorted(set(missing)),
        "sha256": sha,
        "courses": courses,
        "tech_stack": tech,
        "note": ("缺失字段须在学习路径界面写「未提供」并说明影响范围，不得套用默认值（E3）"
                 if missing else "档案字段齐全"),
    }
