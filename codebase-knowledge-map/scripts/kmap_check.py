#!/usr/bin/env python3
"""kmap_check.py — check / selftest 子命令：全量验收 + 负例自测（F1-④⑥ + 10.1-⑦ + F5）。

硬边界（蓝图第七章「硬禁止」）：本文件不含任何用于判断模块归属、抽取概念名、
判定用户类型、判断依赖重要性的正则或关键词表。正则只用于小节标题定位、
分隔符切分、路径形状过滤、取值域与行数句数计数——这些实现在 kmap_index.py。
"""
import json
import re
import sys
import tempfile
import traceback
from pathlib import Path

from kmap_lib import (
    EXIT_DATA,
    EXIT_FAIL,
    EXIT_OK,
    EXIT_USAGE,
    SKILL_ROOT,
    KmapError,
    dump_json,
    load_json,
    resolve_dir,
)
from kmap_facts import load_profile
from kmap_index import (
    LAYERS,
    check_closure,
    check_courses,
    check_deps,
    check_facts_integrity,
    check_index,
    check_key_difficulties,
    check_paths,
    check_topology,
    load_pack,
)

# check 的分组顺序（--only 的合法取值）
GROUPS = ("cards", "overview", "path", "index", "deps", "profile", "docs")


def _err(code, file, line, msg, fix):
    return {"code": code, "file": file, "line": line, "message": msg, "fix": fix,
            "severity": "error"}


def _collect(tuples, file, severity="error"):
    out = []
    for code, line, msg, fix in tuples:
        out.append({"code": code, "file": file, "line": line,
                    "message": msg, "fix": fix, "severity": severity})
    return out


# 路径形状过滤（仅形状，不判语义）：`cards/x/01-y.md: 说明` 这类前缀用于归位文件字段
_FILE_PREFIX_RE = re.compile(r"^([\w./-]+\.(?:md|json)):\s+")


def normalize_entries(items, default_file):
    """把 check_* 追加的 (code, line, msg, fix) 元组统一转为 report 条目 dict。

    条目可能由不同分组函数直接 append 进来，这里做一次集中归一化，避免
    report 里混入元组导致调用方无法按字段取值。
    """
    out = []
    for item in items:
        if isinstance(item, dict):
            item.setdefault("severity", "error")
            out.append(item)
            continue
        code, line, msg, fix = item
        file = default_file
        m = _FILE_PREFIX_RE.match(msg)
        if m:
            file = m.group(1)
            msg = msg[m.end():]
        out.append({"code": code, "file": file, "line": line,
                    "message": msg, "fix": fix, "severity": "error"})
    return out


def run_check(pack_dir, project_dir, only=None, profile=None):
    """全量验收。返回 (exit_code, report_dict)。"""
    groups = set(only) if only else set(GROUPS)
    unknown = groups - set(GROUPS)
    if unknown:
        raise KmapError("E-ARG-ONLY", f"--only 含未知分组：{sorted(unknown)}",
                        "只使用这些分组：" + ", ".join(GROUPS))

    pack_path = resolve_dir(pack_dir, "pack")
    project_path = resolve_dir(project_dir, "project")

    pack, pack_errors = load_pack(pack_path)
    errors, warnings, passes = [], [], []
    errors.extend(_collect(pack_errors, "pack"))

    profile_data, _sha, _sha2, profile_source = load_profile(profile)
    missing_fields = [k for k in ("completed_courses", "tech_stack") if k not in profile_data]
    if missing_fields:
        warnings.append({"code": "W-PROFILE-MISSING", "file": "profile", "line": 0,
                         "message": f"背景档案缺字段 {missing_fields}，学习路径相关字段应写「未提供」（E3）",
                         "fix": "补齐档案字段，或保留占位并说明影响范围", "severity": "warning"})

    if "docs" in groups:
        docs_errors = _check_docs(pack_path)
        errors.extend(docs_errors)
        passes.append({"group": "docs", "detail": "知识包文档形态（md 数、总行数、标题层级）"})

    if "overview" in groups:
        before = len(errors)
        ov = pack["overview"]
        if ov["sections"].get("模块划分") is not None and not ov.get("modules"):
            errors.append(_err("E-OV-MODULE-EMPTY", "overview.md", 0,
                               "『## 模块划分』没有任何符合格式的模块行",
                               "按『- `cards/<slug>/`" + "｜模块名｜一句话职责』写至少一行"))
        path_tuples = []
        checked = check_paths(pack, project_path, path_tuples, [])
        errors.extend(_collect(path_tuples, "overview.md"))
        passes.append({"group": "overview",
                       "detail": f"总览 8 小节 + 生成基准 + {len(ov.get('modules', []))} 模块"
                                 f" + {len(ov.get('entries', []))} 入口 + {checked} 条路径解析"
                                 f"（新增 {len(errors) - before} 条 error）"})

    if "deps" in groups:
        before = len(errors)
        check_deps(pack, errors, warnings)
        passes.append({"group": "deps",
                       "detail": f"主要依赖回溯（新增 {len(errors) - before} 条 error）"})

    if "cards" in groups:
        before = len(errors)
        concept_set = check_closure(pack, errors)
        cards = pack["cards"]
        if not cards:
            errors.append(_err("E-CARD-NONE", "cards/", 0,
                               "cards/ 下没有任何卡片文件",
                               "按模块建子目录并写入 NN-<概念slug>.md 卡片"))
        layers = {c["layer"] for c in cards if c["layer"]}
        if cards and len(layers & set(LAYERS)) < 3:
            errors.append(_err("E-LAYER-COVERAGE", "cards/", 0,
                               f"卡片层级只覆盖 {sorted(layers)}，需覆盖三个层级（C6）",
                               "为 " + " / ".join(LAYERS) + " 各补至少一张卡片"))
        diffs = [c["difficulty"] for c in cards if c["difficulty"]]
        if cards and len(diffs) > 1 and len(set(diffs)) < 2:
            errors.append(_err("E-DIFFICULTY-DISTRIBUTION", "cards/", 0,
                               "全部卡片难度相同，至少需 2 个不同档位（C3）",
                               "按概念实际难度重新评估"))
        passes.append({"group": "cards",
                       "detail": f"{len(cards)} 张卡片 / {len(concept_set)} 个概念 / "
                                 f"{len(layers)} 个层级（新增 {len(errors) - before} 条 error）"})

    if "path" in groups:
        before = len(errors)
        check_topology(pack, errors)
        check_courses(pack, profile_data, errors, warnings)
        check_key_difficulties(pack, errors)
        passes.append({"group": "path",
                       "detail": f"{len(pack['learning_path'].get('items', []))} 个知识项、"
                                 f"拓扑与课程白名单（新增 {len(errors) - before} 条 error）"})

    idx = None
    if "index" in groups:
        before = len(errors)
        idx = check_index(pack, errors, warnings)
        check_facts_integrity(pack, idx, errors, warnings)
        passes.append({"group": "index",
                       "detail": "索引计数、双向可寻址、层级覆盖"
                                 f"（新增 {len(errors) - before} 条 error）"})

    if "profile" in groups:
        passes.append({"group": "profile",
                       "detail": f"档案来源 {profile_source}、kind={profile_data.get('kind')}"})

    status = "pass" if not errors else "fail"
    errors = normalize_entries(errors, "pack")
    reports_warnings = [w if isinstance(w, dict) else {
        "code": w[0], "file": "pack", "line": w[1], "message": w[2],
        "fix": w[3], "severity": "warning"} for w in warnings]
    report = {
        "schema_version": "1.0.0",
        "generator": "codebase-knowledge-map",
        "status": status,
        "pack": str(pack_path),
        "project": str(project_path),
        "groups": sorted(groups),
        "summary": {"errors": len(errors), "warnings": len(reports_warnings),
                    "cards": len(pack["cards"]),
                    "modules": len(pack["overview"].get("modules", [])),
                    "path_items": len(pack["learning_path"].get("items", []))},
        "errors": errors,
        "warnings": reports_warnings,
        "passes": passes,
    }
    return (EXIT_OK if status == "pass" else EXIT_FAIL), report


def _check_docs(pack_path):
    """文档形态（G3 / G4 的包级口径）：md 数、总行数、标题层级。

    注意：G3 的「技能目录 md ≤10 / ≤1200 行」是对本技能自身的要求，由
    validate_skill.py 校验；此处校验的是生成出来的知识包，故意不设上限，
    只校验标题层级 ≤3 与单文件可解析性，避免把技能自身预算错套到用户产物上。
    """
    errors = []
    md_files = sorted(Path(pack_path).rglob("*.md"))
    if not md_files:
        return [_err("E-DOC-NONE", "pack", 0, "知识包内没有任何 md 文件",
                     "至少产出 overview.md、cards/**/*.md、learning-path.md")]
    for p in md_files:
        rel = p.relative_to(pack_path).as_posix()
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            errors.append(_err("E-DOC-ENCODING", rel, 0,
                               f"{rel} 不是 UTF-8 编码",
                               "另存为 UTF-8 后重试；本技能不猜测非 UTF-8 内容"))
            continue
        for lineno, line in enumerate(text.split("\n"), 1):
            if line.startswith("####"):
                errors.append(_err("E-DOC-HEADING", rel, lineno,
                                   f"{rel}:{lineno} 标题层级 > 3 级",
                                   "改用 ### 或更高层级；四层标题在解析契约中不受支持"))
    return errors


# ================================================ selftest（F5） ==

def _materialize(root, files):
    """把用例文件写进临时目录。files: {rel: text 或 {b64: ...}}。"""
    import base64

    root = Path(root)
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, dict) and "b64" in content:
            p.write_bytes(base64.b64decode(content["b64"]))
        else:
            p.write_text(content, encoding="utf-8", newline="\n")


def run_selftest(fixtures_dir=None):
    """跑自测夹具的全部用例；夹具默认收在 tests/fixtures.json 单文件包中。

    解包后每个用例必须显式携带 project 字段（项目根相对路径），由本函数解析
    为绝对路径后传给 check —— good-pack 的卡片路径因此能被真实解析。
    兼容旧的 tests/fixtures/ 目录布局。
    """
    fx = Path(fixtures_dir).expanduser().resolve() if fixtures_dir else SKILL_ROOT / "tests"
    bundle_path = None
    if not (fx / "manifest.json").exists():
        bundle = fx / "fixtures.json"
        legacy = fx / "fixtures"
        if bundle.exists():
            bundle_path = bundle
        elif (legacy / "manifest.json").exists():
            fx = legacy
        else:
            raise KmapError("E-FIXTURES-MISSING", f"找不到夹具包或用例清单：{fx}",
                            "确认 --fixtures 指向含 fixtures.json 或 manifest.json 的目录", EXIT_DATA)
    fx_label = str(bundle_path or fx)

    results, failures = [], []
    with tempfile.TemporaryDirectory(prefix="kmap-selftest-") as td:
        workspace = Path(td)
        if bundle_path:
            fx = _unpack_fixtures(bundle_path, workspace / "fixtures")
        manifest_path = fx / "manifest.json"
        manifest = load_json(manifest_path, "manifest")
        profile_path = fx / "profile.json"
        if not profile_path.exists():
            raise KmapError("E-FIXTURES-PROFILE", f"找不到自测档案：{profile_path}",
                            "补写夹具包中的 profile.json（仅自测用，非运行时默认档案）", EXIT_DATA)
        cases = manifest.get("cases")
        if not isinstance(cases, list) or not cases:
            raise KmapError("E-FIXTURES-SCHEMA", f"{manifest_path} 的 cases 为空或不是数组",
                            "每个用例至少含 id / type / pack / project / expect_exit / expect_codes",
                            EXIT_DATA)
        negatives = {}
        negatives_path = fx / "negative-cases.json"
        if negatives_path.exists():
            for item in load_json(negatives_path, "negative-cases").get("cases", []):
                negatives[item["id"]] = item
        # 先物化所有基线包（good-pack 与 mini-project 由 disk 提供 → 复制到临时区，
        # 使负例可以在副本上做定点破坏，不污染仓库内 fixtures）
        for case in cases:
            case_id = case.get("id", "?")
            row = {"id": case_id, "expect_exit": case.get("expect_exit"),
                   "expect_codes": case.get("expect_codes", [])}
            try:
                if "manifest" in case and case["manifest"] not in (None, "manifest.json"):
                    raise KmapError("E-FIXTURES-SCHEMA",
                                    f"用例 {case_id} 的 manifest 字段非法：{case.get('manifest')}",
                                    "用例不需要 manifest 字段；项目根由 project 字段给出")
                project_rel = case.get("project") or "mini-project"
                project_root = (fx / project_rel).resolve()
                if not project_root.is_dir():
                    raise KmapError("E-FIXTURES-PROJECT",
                                    f"用例 {case_id} 的 project 不存在：{project_root}",
                                    "修正 manifest.json 中该用例的 project 字段", EXIT_DATA)

                pack_src_id = case.get("pack") or case.get("target")
                if not pack_src_id:
                    raise KmapError("E-FIXTURES-SCHEMA",
                                    f"用例 {case_id} 缺少 pack 字段",
                                    "补 pack：基线包 id（good-pack 等）", EXIT_DATA)

                case_dir = workspace / case_id
                case_dir.mkdir(parents=True, exist_ok=True)
                pack_dst = case_dir / "pack"

                if pack_src_id in negatives:
                    base_id = negatives[pack_src_id].get("base", "good-pack")
                    _copy_tree(fx / base_id, pack_dst)
                    _apply_mutation(pack_dst, negatives[pack_src_id])
                    row["base"] = base_id
                else:
                    src = fx / pack_src_id
                    if not src.is_dir():
                        raise KmapError("E-FIXTURES-PACK",
                                        f"用例 {case_id} 的基线包不存在：{src}",
                                        "补写夹具包中的 <基线包>/ 或修正 pack 字段",
                                        EXIT_DATA)
                    _copy_tree(src, pack_dst)
                    row["base"] = pack_src_id

                exit_code, report = run_check(
                    pack_dst, project_root,
                    only=case.get("only"), profile=str(profile_path))
                codes = [e["code"] for e in report["errors"]]
                row["actual_exit"] = exit_code
                row["actual_codes"] = sorted(set(codes))
                expect_exit = case.get("expect_exit", 0)
                ok = exit_code == expect_exit
                if ok and expect_exit != 0:
                    expect_codes = set(case.get("expect_codes", []))
                    missing = sorted(expect_codes - set(codes))
                    if missing:
                        ok = False
                        row["missing_codes"] = missing
                row["ok"] = ok
                if not ok:
                    failures.append(row)
            except KmapError as e:
                row["ok"] = False
                row["actual_exit"] = e.exit_code
                row["error"] = e.render()
                failures.append(row)
            except Exception as e:  # 用例自身异常也必须暴露，不静默吞掉
                row["ok"] = False
                row["error"] = f"{type(e).__name__}: {e}"
                row["traceback"] = traceback.format_exc(limit=3)
                failures.append(row)
            results.append(row)

    total = len(results)
    passed = total - len(failures)
    report = {
        "fixtures": fx_label,
        "total": total,
        "passed": passed,
        "failed": len(failures),
        "cases": results,
    }
    return (EXIT_OK if not failures else EXIT_FAIL), report


def _unpack_fixtures(bundle_path, target_dir):
    """把 tests/fixtures.json 单文件夹具包解包到临时目录，返回解包根目录。"""
    import base64

    data = load_json(bundle_path, "fixtures-bundle")
    files = data.get("files")
    if not isinstance(files, dict) or not files:
        raise KmapError("E-FIXTURES-BUNDLE", f"夹具包缺少 files：{bundle_path}",
                        "重新生成 tests/fixtures.json", EXIT_DATA)
    target_dir.mkdir(parents=True, exist_ok=True)
    for rel, encoded in files.items():
        rel_path = Path(rel)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            raise KmapError("E-FIXTURES-BUNDLE", f"夹具路径非法：{rel}",
                            "夹具包内路径必须是相对 POSIX 路径", EXIT_DATA)
        dest = target_dir / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            dest.write_bytes(base64.b64decode(encoded, validate=True))
        except Exception as e:
            raise KmapError("E-FIXTURES-BUNDLE", f"夹具 {rel} 解码失败：{e}",
                            "重新生成 tests/fixtures.json", EXIT_DATA)
    return target_dir


def _copy_tree(src, dst):
    import shutil

    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def _apply_mutation(pack_dir, spec):
    """在包副本上做定点破坏。支持：
      delete   —— 删文件
      replace  —— 全文替换（old/new）
      append   —— 追加内容
      mkdir    —— 建目录
      write    —— 写新文件
    """
    import shutil

    pack_dir = Path(pack_dir)
    for op in spec.get("mutations", []):
        kind = op.get("op")
        target = pack_dir / op["file"] if op.get("file") else pack_dir
        if kind == "delete":
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
        elif kind == "replace":
            text = target.read_text(encoding="utf-8")
            old, new = op["old"], op["new"]
            if old not in text:
                raise KmapError("E-FIXTURES-MUTATION",
                                f"负例 {spec['id']} 的 replace 目标串未命中（{op['file']}）：{old}",
                                "修正 negative-cases.json 里的 old 字段使其与基线包一致",
                                EXIT_DATA)
            target.write_text(text.replace(old, new, op.get("count", 1)),
                              encoding="utf-8", newline="\n")
        elif kind == "append":
            with target.open("a", encoding="utf-8", newline="\n") as f:
                f.write(op["text"])
        elif kind == "mkdir":
            target.mkdir(parents=True, exist_ok=True)
        elif kind == "write":
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(op["text"], encoding="utf-8", newline="\n")
        else:
            raise KmapError("E-FIXTURES-MUTATION",
                            f"负例 {spec['id']} 含未知 op：{kind}",
                            "op 只用 delete / replace / append / mkdir / write", EXIT_DATA)


def render_selftest(report):
    lines = [f"selftest: {report['fixtures']}"]
    for case in report["cases"]:
        mark = "PASS" if case.get("ok") else "FAIL"
        detail = ""
        if case.get("ok"):
            detail = f"exit={case.get('actual_exit')}"
            if case.get("expect_codes"):
                detail += " codes=" + ",".join(case["expect_codes"])
        else:
            detail = f"expect_exit={case.get('expect_exit')} actual_exit={case.get('actual_exit')}"
            if case.get("actual_codes"):
                detail += " actual_codes=" + ",".join(case["actual_codes"][:6])
            if case.get("missing_codes"):
                detail += " missing=" + ",".join(case["missing_codes"])
            if case.get("error"):
                detail += " error=" + case["error"].split("\n")[0][:200]
        lines.append(f"  [{mark}] {case['id']}  {detail}")
    lines.append(f"summary: {report['passed']}/{report['total']} PASS, {report['failed']} FAIL")
    return "\n".join(lines)


def render_report(report, as_json):
    if as_json:
        return json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2)
    out = []
    ok = report["status"] == "pass"
    out.append(("PASS" if ok else "FAIL") + f": {report['pack']}")
    out.append(f"  project: {report['project']}")
    out.append(f"  分组: {', '.join(report['groups'])}")
    s = report["summary"]
    out.append(f"  卡片 {s['cards']} / 模块 {s['modules']} / 知识项 {s['path_items']} / "
               f"error {s['errors']} / warning {s['warnings']}")
    for p in report["passes"]:
        out.append(f"  · [{p['group']}] {p['detail']}")
    if report["errors"]:
        out.append("  errors:")
        for e in report["errors"]:
            loc = f"{e['file']}:{e['line']}" if e.get("line") else e["file"]
            out.append(f"   • [{e['code']}] {loc} {e['message']}")
            out.append(f"     修法：{e['fix']}")
    if report["warnings"]:
        out.append("  warnings:")
        for w in report["warnings"]:
            out.append(f"   ⚠ [{w['code']}] {w['message']}")
    return "\n".join(out)


def main_check(pack_dir, project, only=None, as_json=False, profile=None,
               report_path=None):
    exit_code, report = run_check(pack_dir, project, only=only, profile=profile)
    print(render_report(report, as_json))
    target = Path(report_path) if report_path else Path(pack_dir).resolve() / "check-report.json"
    try:
        dump_json(report, target, overwrite=True)
    except OSError as e:
        sys.stderr.write(f"E-REPORT-WRITE: 无法写 check-report.json（{e}）；"
                         "修法：确认知识包目录可写，或用 --report 指定其他可写路径\n")
    return exit_code
