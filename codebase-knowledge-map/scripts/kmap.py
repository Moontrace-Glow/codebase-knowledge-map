#!/usr/bin/env python3
"""kmap.py — CLI 入口：子命令解析与调度，不含业务逻辑。

技能根一律以本脚本位置为基准解析（kmap_lib.SKILL_ROOT），因此从任意工作目录
调用结果一致；输出 JSON 不含绝对路径与时间戳，两次执行逐字节一致。

错误输出格式（单行 stderr）：CODE: 说明；修法：<可操作动作>
退出码：0 成功 / 1 校验不通过 / 2 参数错误 / 3 数据不可用
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kmap_lib import (  # noqa: E402
    EXIT_OK,
    EXIT_USAGE,
    KmapError,
    die,
    json_text,
    parse_byte_size,
    require_python,
)


def _emit(payload):
    sys.stdout.write(json_text(payload))


def _cmd_scan(args):
    from kmap_facts import cmd_scan

    code, payload = cmd_scan(
        args.project, args.out, overwrite=args.overwrite,
        max_files=args.max_files, max_bytes=parse_byte_size(args.max_bytes),
        allow_inside=args.allow_inside_project)
    _emit({"subcommand": "scan", **payload})
    return code


def _cmd_deps(args):
    from kmap_facts import cmd_deps

    code, payload = cmd_deps(args.project, args.out, overwrite=args.overwrite,
                             allow_inside=args.allow_inside_project)
    _emit({"subcommand": "deps", **payload})
    if not payload.get("found"):
        sys.stderr.write(
            "E-DEP-NO-MANIFEST: 未发现依赖清单文件（不判失败）；"
            "修法：总览『主要依赖』小节须写『未发现依赖清单文件』并说明推断依据\n")
    return code


def _cmd_entries(args):
    from kmap_facts import cmd_entries

    code, payload = cmd_entries(args.project, args.out, overwrite=args.overwrite,
                                allow_inside=args.allow_inside_project)
    _emit({"subcommand": "entries", **payload})
    return code


def _cmd_profile(args):
    from kmap_facts import cmd_profile

    code, payload = cmd_profile(args.profile)
    _emit({"subcommand": "profile", **payload})
    return code


def _cmd_index(args):
    from kmap_index import cmd_index

    code, payload = cmd_index(args.pack, overwrite=args.overwrite, out=args.out,
                              profile=args.profile)
    _emit({"subcommand": "index", **payload})
    if code != EXIT_OK:
        sys.stderr.write(
            "E-INDEX-REJECTED: 索引未写入（闭包悬空或计数不等）；"
            "修法：按上面 errors 的 fix 逐条修正 md 后重跑 index\n")
    return code


def _cmd_check(args):
    from kmap_check import main_check

    only = None
    if args.only:
        only = [x.strip() for x in args.only.split(",") if x.strip()]
    return main_check(args.pack, args.project, only=only, as_json=args.json,
                      profile=args.profile, report_path=args.report)


def _cmd_selftest(args):
    from kmap_check import render_selftest, run_selftest

    code, report = run_selftest(args.fixtures)
    print(render_selftest(report))
    if args.json:
        sys.stdout.write(json_text(report))
    return code


def build_parser():
    parser = argparse.ArgumentParser(
        prog="kmap.py",
        description="项目代码知识化：事实采集、索引装配与知识包验收。"
                    "技能根以本脚本位置解析，可从任意工作目录调用。",
        epilog="退出码：0 成功 / 1 校验不通过 / 2 参数错误 / 3 数据不可用。")
    sub = parser.add_subparsers(dest="subcommand", metavar="<子命令>")

    def add_common(p, need_project=True, need_out=True):
        if need_project:
            p.add_argument("project", help="目标项目根目录（只读，不会被写入）")
        if need_out:
            p.add_argument("--out", required=True,
                           help="知识包输出目录（默认应在目标项目之外）")
        p.add_argument("--overwrite", action="store_true",
                       help="覆盖已存在的输出文件（先写 .tmp 再原子替换）")
        if need_out:
            p.add_argument("--allow-inside-project", dest="allow_inside_project",
                           action="store_true",
                           help="允许把输出目录设在目标项目内部（默认拒绝）")

    p_scan = sub.add_parser("scan", help="扫描目录树，产出 facts/facts-tree.json")
    add_common(p_scan)
    p_scan.add_argument("--max-files", dest="max_files", type=int, default=1200,
                        help="纳入扫描的文件数上限（超出则分批并标 truncated）")
    p_scan.add_argument("--max-bytes", dest="max_bytes", default="8M",
                        help="纳入扫描的总字节上限，接受 8M 这类写法")
    p_scan.set_defaults(func=_cmd_scan)

    p_deps = sub.add_parser("deps", help="解析依赖清单，产出 facts/facts-deps.json")
    add_common(p_deps)
    p_deps.set_defaults(func=_cmd_deps)

    p_entries = sub.add_parser("entries", help="列举入口候选信号，产出 facts/facts-entries.json")
    add_common(p_entries)
    p_entries.set_defaults(func=_cmd_entries)

    p_profile = sub.add_parser("profile", help="加载背景档案并检查缺字段")
    p_profile.add_argument("--profile", default=None, help="用户背景档案 JSON 路径（临时文件，本轮使用）")
    p_profile.set_defaults(func=_cmd_profile)

    p_index = sub.add_parser("index", help="装配 index.json（闭包不通过则不写）")
    p_index.add_argument("pack", help="知识包目录")
    p_index.add_argument("--out", default=None, help="索引输出路径（默认 <pack>/index.json）")
    p_index.add_argument("--overwrite", action="store_true", help="覆盖已有索引")
    p_index.add_argument("--profile", default=None, help="用户背景档案临时 JSON（索引只记来源标签，不记路径）")
    p_index.set_defaults(func=_cmd_index)

    p_check = sub.add_parser("check", help="全量验收知识包，产出 check-report.json")
    p_check.add_argument("pack", help="知识包目录")
    p_check.add_argument("--project", required=True,
                         help="目标项目根目录（用于校验所有列出的路径真实存在）")
    p_check.add_argument("--only", default=None,
                         help="只跑指定分组，逗号分隔：cards,overview,path,index,deps,profile,docs")
    p_check.add_argument("--profile", default=None, help="用户背景档案临时 JSON（课程白名单来源）")
    p_check.add_argument("--report", default=None, help="check-report.json 的输出路径")
    p_check.add_argument("--json", action="store_true", help="stdout 输出机器可读 JSON")
    p_check.set_defaults(func=_cmd_check)

    p_self = sub.add_parser("selftest", help="跑负例自测（每个用例自带 --project 语义）")
    p_self.add_argument("--fixtures", default=None, help="夹具包或用例目录（默认 <skill>/tests/fixtures.json）")
    p_self.add_argument("--json", action="store_true", help="额外输出机器可读 JSON")
    p_self.set_defaults(func=_cmd_selftest)

    return parser


def main(argv=None):
    argv = list(sys.argv[1:]) if argv is None else list(argv)
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return EXIT_USAGE
    try:
        require_python()
        return args.func(args)
    except KmapError as e:
        return die(e)
    except BrokenPipeError:
        return EXIT_OK
    except OSError as e:
        sys.stderr.write(f"E-IO: 文件系统操作失败（{e}）；"
                         "修法：确认路径可读写、磁盘空间充足后重试\n")
        return 3


if __name__ == "__main__":
    sys.exit(main())
