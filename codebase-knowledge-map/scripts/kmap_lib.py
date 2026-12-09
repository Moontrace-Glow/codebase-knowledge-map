#!/usr/bin/env python3
"""kmap_lib.py — 共享层：技能根解析、路径安全、UTF-8 读写、错误码、JSON 输出。

技能根一律由本文件位置反推（Path(__file__).resolve().parent.parent），因此从任意
工作目录调用结果一致（无 cwd 依赖）。本模块不含任何业务判断，只提供确定性工具。
"""
import json
import os
import sys
from pathlib import Path

# ---- 技能根解析（唯一定义点，其他模块一律 import 使用，不各自反推） ----
SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
ASSETS_DIR = SKILL_ROOT / "assets"
# 内置档案已移除；该常量仅作哨兵，用于区分「未传 --profile」与「传了但路径错误」
DEFAULT_PROFILE_PATH = ASSETS_DIR / "background-profile.json"

# ---- 退出码（与蓝图第五章表格逐一对应） ----
EXIT_OK = 0          # 成功
EXIT_FAIL = 1        # 校验不通过 / 用例不符期望
EXIT_USAGE = 2       # 参数错误
EXIT_DATA = 3        # 数据不可用（路径不存在、编码不可读、运行时过旧）

# ---- 噪声目录排除规则：固定可枚举常量集合，不含任何猜测 ----
EXCLUDE_DIR_NAMES = frozenset({
    ".git", ".hg", ".svn",
    "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".venv", "venv", "env", ".tox",
    "dist", "build", "target", "out", ".next", ".nuxt",
    ".idea", ".vscode", ".vs",
    "vendor", "site-packages", "bower_components",
    ".eggs", "htmlcov", ".coverage",
    "coverage", "tmp", "temp", "logs",
    "miniprogram_npm", ".cache", "__MACOSX",
})

# ---- 视为「源文件」的扩展名集合（用于入口候选与源文件计数） ----
SOURCE_EXTENSIONS = frozenset({
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".vue", ".svelte",
    ".go", ".rs", ".java", ".kt", ".kts", ".scala", ".rb", ".php", ".cs",
    ".c", ".h", ".cc", ".cpp", ".hpp", ".m", ".mm", ".swift",
    ".sh", ".bash", ".zsh", ".ps1", ".lua", ".pl", ".r", ".jl", ".dart",
})

# ---- 二进制 / 非文本扩展名：不读内容，直接计入 unparsed_files ----
BINARY_EXTENSIONS = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".svg",
    ".pdf", ".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar", ".jar", ".whl",
    ".exe", ".dll", ".so", ".dylib", ".o", ".a", ".lib", ".pyc", ".pyo", ".class",
    ".mp3", ".mp4", ".avi", ".mov", ".wav", ".flac", ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".sqlite", ".db", ".bin", ".dat", ".pkl", ".pt", ".onnx",
})


class KmapError(Exception):
    """可预测失败：携带退出码与可操作修法，由 CLI 统一渲染为 stderr 单行。"""

    def __init__(self, code, message, fix, exit_code=EXIT_USAGE):
        super().__init__(message)
        self.code = code
        self.message = message
        self.fix = fix
        self.exit_code = exit_code

    def render(self):
        return f"{self.code}: {self.message}；修法：{self.fix}"


def die(err):
    """把 KmapError 渲染为 stderr 单行并返回退出码（不调用 sys.exit，便于 selftest 捕获）。"""
    sys.stderr.write(err.render() + "\n")
    return err.exit_code


def require_python():
    """运行时门槛：Python >= 3.11（tomllib 为依赖清单解析所需）。"""
    if sys.version_info < (3, 11):
        raise KmapError(
            "E-RUNTIME",
            f"需要 Python 3.11 及以上，当前 {sys.version.split()[0]}",
            "升级解释器或改用带新版 python3 的终端",
            EXIT_DATA,
        )


def parse_byte_size(text):
    """解析 --max-bytes 取值：接受整数或带 K/M/G 后缀（如 8M）。"""
    s = str(text).strip().upper()
    mult = 1
    if s.endswith("K"):
        mult, s = 1024, s[:-1]
    elif s.endswith("M"):
        mult, s = 1024 * 1024, s[:-1]
    elif s.endswith("G"):
        mult, s = 1024 * 1024 * 1024, s[:-1]
    try:
        value = int(float(s) * mult)
    except ValueError:
        raise KmapError(
            "E-ARG-BYTES",
            f"--max-bytes 取值无法解析：{text}",
            "改用整数或带 K/M/G 后缀的写法，如 8M 或 8388608",
        )
    if value <= 0:
        raise KmapError("E-ARG-BYTES", f"--max-bytes 必须为正数，当前 {text}",
                        "传入大于 0 的字节数，如 8M")
    return value


def resolve_dir(raw, label):
    """把路径参数解析为绝对目录；不存在 / 不是目录 / 不可读一律显式报错。"""
    if raw is None or str(raw).strip() == "":
        raise KmapError(f"E-ARG-{label.upper()}", f"{label} 未提供",
                        f"传入 {label} 的路径，如 --out <目标目录>")
    p = Path(raw).expanduser()
    try:
        p = p.resolve(strict=False)
    except OSError as e:
        raise KmapError(f"E-PATH-{label.upper()}", f"{label} 路径无法解析：{raw}（{e}）",
                        "检查路径拼写，确认磁盘可达后重试", EXIT_DATA)
    if not p.exists():
        raise KmapError(f"E-PATH-{label.upper()}", f"{label} 路径不存在：{p}",
                        "确认项目目录存在且拼写正确；本技能不联网 clone，需先准备本地副本",
                        EXIT_DATA)
    if not p.is_dir():
        raise KmapError(f"E-PATH-{label.upper()}", f"{label} 不是目录：{p}",
                        "传入一个目录而非文件；单文件目标不在本技能范围内", EXIT_DATA)
    if not os.access(p, os.R_OK):
        raise KmapError(f"E-PATH-{label.upper()}", f"{label} 目录不可读：{p}",
                        "检查文件系统权限后重试", EXIT_DATA)
    return p


def is_inside(child, parent):
    """child 是否位于 parent 内部（含相等）。用于拒绝把输出写进目标项目。"""
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def prepare_out_dir(out_dir, project_dir, overwrite, allow_inside):
    """校验并创建输出目录。返回 (created, existing_entries)。

    重入行为：目录已存在且非空时默认拒绝并列出既有内容（exit 2）；
    显式 overwrite 时由调用方在写文件阶段做原子替换（tmp + replace）。
    """
    if is_inside(out_dir, project_dir) and not allow_inside:
        raise KmapError(
            "E-OUT-INSIDE-PROJECT",
            f"输出目录位于目标项目内部：{out_dir}",
            "改到项目同级目录（如 <项目父目录>/<项目名>-knowledge/），"
            "或确认要写进仓库后显式加 --allow-inside-project",
        )
    if out_dir.exists() and not out_dir.is_dir():
        raise KmapError("E-OUT-NOT-DIR", f"输出路径已存在且不是目录：{out_dir}",
                        "换一个输出目录名，或删除同名文件后重试")
    entries = []
    if out_dir.is_dir():
        entries = sorted(p.name for p in out_dir.iterdir())
    if entries and not overwrite:
        shown = ", ".join(entries[:10]) + (" ..." if len(entries) > 10 else "")
        raise KmapError(
            "E-OUT-NOT-EMPTY",
            f"输出目录已存在且非空：{out_dir}（现有：{shown}）",
            "改用一个空目录，或加 --overwrite 覆盖（覆盖时先写 .tmp 再原子替换）",
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir.exists(), entries


def _precheck_out_dir(out_dir, project_dir, allow_inside):
    """输出目录的前置校验：只判断可否写入，不创建任何东西（A4 要求失败不留痕）。"""
    out_dir = Path(out_dir)
    if is_inside(out_dir, project_dir) and not allow_inside:
        raise KmapError(
            "E-OUT-INSIDE-PROJECT",
            f"输出目录位于目标项目内部：{out_dir}",
            "改到项目同级目录（如 <项目父目录>/<项目名>-knowledge/），"
            "或确认要写进仓库后显式加 --allow-inside-project",
        )
    if out_dir.exists() and not out_dir.is_dir():
        raise KmapError("E-OUT-NOT-DIR", f"输出路径已存在且不是目录：{out_dir}",
                        "换一个输出目录名，或删除同名文件后重试")


def prepare_facts_dir(out_dir, project_dir, allow_inside):
    """准备事实采集的输出目录：只确保 <out>/facts/ 存在，不看 <out> 其他内容。

    与 prepare_out_dir 的区别：事实采集是流程第一步且会被重复调用，此时
    <out> 里可能已由模型写入 overview.md，因此不能按「目录非空」拒绝；
    冲突保护下沉到具体 facts 文件（由 write_text_atomic 的 overwrite 参数负责）。
    调用方必须先完成全部前置校验再调用本函数，使失败情形不产生空目录。
    """
    _precheck_out_dir(out_dir, project_dir, allow_inside)
    facts = Path(out_dir) / "facts"
    facts.mkdir(parents=True, exist_ok=True)
    return facts


def write_text_atomic(path, text, overwrite):
    """原子写入：先写 <path>.tmp 再 os.replace，保证不留半成品（F2 重入声明）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not overwrite:
        raise KmapError("E-FILE-EXISTS", f"文件已存在且未声明覆盖：{path}",
                        "加 --overwrite 覆盖该文件")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)
    return path


def dump_json(obj, path, overwrite):
    """统一 JSON 落盘：ensure_ascii=False、sort_keys=True、2 空格缩进、末尾换行。"""
    text = json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    return write_text_atomic(path, text, overwrite)


def json_text(obj):
    """与 dump_json 完全相同的序列化口径，供 stdout 直接输出。"""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def load_json(path, label, exit_code=EXIT_DATA):
    """读 JSON；不存在 / 非法 JSON 一律显式报错，不返回空对象伪装成功。"""
    p = Path(path)
    if not p.exists():
        raise KmapError(f"E-MISSING-{label.upper()}", f"找不到 {label}：{p}",
                        f"先生成 {p.name}（按 SKILL.md 工作流程执行前序步骤）", exit_code)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise KmapError(
            f"E-JSON-{label.upper()}",
            f"{label} 不是合法 JSON：{p}（{e.msg}，第 {e.lineno} 行）",
            f"修复 {p.name} 的 JSON 语法（常见原因：尾逗号、缺引号）后重试，"
            "或删除后重新生成", exit_code)
    except OSError as e:
        raise KmapError(f"E-READ-{label.upper()}", f"{label} 读取失败：{p}（{e}）",
                        "检查文件权限与编码后重试", exit_code)


def read_text_utf8(path):
    """按 UTF-8 读取；非 UTF-8 或二进制返回 (None, 原因)，由调用方计入 unparsed_files。"""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix in BINARY_EXTENSIONS:
        return None, "binary_extension"
    try:
        raw = p.read_bytes()
    except OSError as e:
        return None, f"read_error:{type(e).__name__}"
    if b"\x00" in raw[:8192]:
        return None, "binary_content"
    try:
        return raw.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "non_utf8"


def posix_rel(path, base):
    """把绝对路径转为相对 base 的 POSIX 字符串（事实 JSON 只存相对路径，保证跨机一致）。"""
    return Path(path).resolve().relative_to(Path(base).resolve()).as_posix()
