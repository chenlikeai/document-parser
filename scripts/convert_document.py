#!/usr/bin/env python
"""统一文档 → Markdown 转换器（只依赖 MarkItDown）。

用法：
    python convert_document.py <原始文件>                    # 转换到 output/<同名>.md
    python convert_document.py <原始文件> --json             # 输出单行 JSON 结果（给 agent 解析）
    python convert_document.py <原始文件> --clean            # 顺便清洗书眉/页码/重复行
    python convert_document.py <原始文件> --clean --clean-pattern '^某书页眉'
    python convert_document.py <原始文件> --on-exists rename --min-chars 50 --timeout 600

流程：
    1 接收原始文件路径   2 识别文件格式   3 定位 MarkItDown   4 执行转换
    5 检查输出是否为空   6 统一保存 Markdown   7 记录解析引擎与处理结果

结果记录：
    output/<输出名>.json   每次转换的完整记录（成功、跳过、失败都写）
    output/index.jsonl     追加一行汇总，便于批量查看

退出码：0 成功/跳过，1 转换失败，2 环境或参数问题。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent    # 技能目录（含 SKILL.md）


def resolve_data_root() -> Path:
    """数据根目录：放 input/ 与 output/，与技能代码分开。

    优先级：
      1. 环境变量 DOCUMENT_PARSER_HOME
      2. 技能装在 <workspace>\\.dsh\\skills\\ 下时，用 <workspace>\\document-parser
      3. 兜底：当前工作目录下的 document-parser\\
    """
    env = os.environ.get("DOCUMENT_PARSER_HOME")
    if env:
        return Path(env).expanduser().resolve()
    for parent in SKILL_ROOT.parents:
        if parent.name == ".dsh":
            return (parent.parent / "document-parser").resolve()
    return (Path.cwd() / "document-parser").resolve()


ROOT = resolve_data_root()
OUTPUT = ROOT / "output"

DEFAULT_TIMEOUT = 300          # 秒
DEFAULT_MIN_CHARS = 1          # 输出至少多少字符才算成功
LOW_CONTENT_HINT = 200         # 低于这个字符数只提示、不判失败（多为扫描版 PDF）

# 扩展名 → 人类可读的格式名（实际识别交给 MarkItDown / magika）
FORMAT_LABELS = {
    ".pdf": "PDF",
    ".docx": "Word", ".doc": "Word(旧版)",
    ".pptx": "PowerPoint", ".ppt": "PowerPoint(旧版)",
    ".xlsx": "Excel", ".xls": "Excel(旧版)", ".csv": "CSV",
    ".html": "HTML", ".htm": "HTML", ".xml": "XML",
    ".json": "JSON", ".md": "Markdown", ".txt": "纯文本",
    ".epub": "EPUB", ".msg": "Outlook 邮件",
    ".zip": "压缩包", ".jpg": "图片", ".jpeg": "图片", ".png": "图片",
    ".mp3": "音频", ".wav": "音频", ".m4a": "音频",
}

# --clean 时默认剔除的页面装饰（书眉、页码、分隔线）。可用 --clean-pattern 追加。
CLEAN_DEFAULT_PATTERNS = (
    r"^第\s*\d+\s*页\s*共\s*\d+\s*页$",
    r".*第\s*\d+\s*页\s*共\s*\d+\s*页.*",   # 页眉里夹着书名/书店名等其他文字
    r"^第\s*\d+\s*页$",
    r"^[Pp]age\s+\d+(\s+of\s+\d+)?$",
    r".*[Pp]age\s+\d+\s+of\s+\d+.*",
    r"^\d+\s*/\s*\d+$",
    r"^[-—─━=*_·.。\s]{3,}$",
)


def clean_markdown(
    text: str,
    extra_patterns: list[str] | tuple[str, ...] = (),
    *,
    dedupe: bool = True,
) -> tuple[str, dict]:
    """清洗 MarkItDown 的输出，返回 (新文本, 统计)。

    处理四类噪声：行首 U+FFFD（原 PDF 的符号字体没有字符映射）、页面装饰行、
    连续重复行（源 PDF 常见描边/阴影造成的重复绘制）、连续空行。
    只合并**紧邻**的重复行，遇到空行就重置，避免误删表格里合法的相同行。
    """
    decoration = [re.compile(p) for p in CLEAN_DEFAULT_PATTERNS]
    decoration += [re.compile(p) for p in extra_patterns if p.strip()]

    stats = {"decoration": 0, "duplicate": 0, "garbage": 0, "blank": 0}
    out: list[str] = []
    previous: str | None = None
    previous_blank = False

    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = re.sub(r"^\ufffd+\s*", "", line)
        if stripped != line:
            stats["garbage"] += 1

        content = stripped.strip()
        if content and any(pattern.match(content) for pattern in decoration):
            stats["decoration"] += 1
            continue

        if not content:
            if previous_blank:
                stats["blank"] += 1
                continue
            out.append("")
            previous_blank = True
            previous = None          # 空行分割后不再跨段去重
            continue

        if dedupe and content == previous:
            stats["duplicate"] += 1
            continue

        out.append(stripped)
        previous = content
        previous_blank = False

    cleaned = "\n".join(out).strip("\n")
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip() + "\n"
    return cleaned, stats


def venv_bin(venv: Path) -> Path:
    """虚拟环境里可执行文件所在目录（Windows: Scripts，其他: bin）。"""
    return venv / ("Scripts" if os.name == "nt" else "bin")


def exe_name(name: str) -> str:
    return f"{name}.exe" if os.name == "nt" else name


def engine_candidates() -> list[Path]:
    """按优先级列出可能的 MarkItDown 可执行文件。"""
    name = exe_name("markitdown")
    candidates: list[Path | None] = [
        Path(os.environ["MARKITDOWN_BIN"]) if os.environ.get("MARKITDOWN_BIN") else None,
        venv_bin(SKILL_ROOT / ".venv-markitdown") / name,   # 技能目录自带虚拟环境
        venv_bin(SKILL_ROOT / ".venv") / name,              # 技能目录常规 venv
        venv_bin(ROOT / ".venv-markitdown") / name,         # 数据目录旁的虚拟环境
        Path(shutil.which("markitdown")) if shutil.which("markitdown") else None,
    ]
    return [c for c in candidates if c is not None]


def find_engine() -> Path:
    for candidate in engine_candidates():
        if candidate.is_file():
            return candidate
    tried = "\n  ".join(str(c) for c in engine_candidates())
    raise SystemExit(
        "找不到 MarkItDown 可执行文件。已尝试：\n  "
        + tried
        + "\n请安装：python -m pip install 'markitdown[all]'，"
        + "或用环境变量 MARKITDOWN_BIN 指向 markitdown 可执行文件。"
    )


def engine_version(exe: Path) -> str:
    """从 venv 的 dist-info 读版本，读不到就返回 unknown（不额外起进程）。"""
    for pattern in ("Lib/site-packages", "lib/python3.*/site-packages"):
        for dist in exe.parent.parent.glob(f"{pattern}/markitdown-*.dist-info"):
            return dist.name.removeprefix("markitdown-").removesuffix(".dist-info")
    return "unknown"


def detect_format(path: Path) -> str:
    return FORMAT_LABELS.get(path.suffix.lower(), path.suffix.lower() or "未知格式")


def unique_target(out_dir: Path, stem: str, extension: str = ".md", source_ext: str = "") -> Path:
    """同名的 md 已存在时，依次尝试 <stem>-<扩展名>.md、<stem>-2.md、<stem>-3.md …"""
    target = out_dir / f"{stem}{extension}"
    if not target.exists():
        return target
    if source_ext:
        tag = source_ext.lstrip(".").lower()
        target = out_dir / f"{stem}-{tag}{extension}"
        if not target.exists():
            return target
    index = 2
    while target.exists():
        suffix = f"-{index}" if not source_ext else f"-{source_ext.lstrip('.').lower()}-{index}"
        target = out_dir / f"{stem}{suffix}{extension}"
        index += 1
    return target


def record(out_dir: Path, entry: dict) -> None:
    """成功时写 sidecar JSON，并始终追加一行到 index.jsonl。

    失败/跳过的记录没有目标文件，只进 index，避免覆盖同名的成功记录。
    """
    if entry.get("status") == "success" and entry.get("md_path"):
        sidecar = out_dir / f"{Path(entry['md_path']).stem}.json"
        sidecar.write_text(json.dumps(entry, ensure_ascii=False, indent=2), encoding="utf-8")
    with (out_dir / "index.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def convert(
    source: Path,
    engine: Path,
    out_dir: Path,
    *,
    on_exists: str = "rename",
    min_chars: int = DEFAULT_MIN_CHARS,
    timeout: int = DEFAULT_TIMEOUT,
    clean: bool = False,
    clean_patterns: list[str] | tuple[str, ...] = (),
    dedupe: bool = True,
) -> dict:
    """执行一次转换，返回结果记录；失败时 status=failed 且 error 有值。"""
    started = datetime.now(timezone.utc).astimezone()
    clock = time.perf_counter()

    entry: dict = {
        "source": str(source),
        "source_bytes": source.stat().st_size,
        "format": detect_format(source),
        "engine": "markitdown",
        "engine_path": str(engine),
        "engine_version": engine_version(engine),
        "started": started.isoformat(timespec="seconds"),
        "stem": source.stem,
        "status": "failed",
        "md_path": None,
        "chars": 0,
        "warnings": [],
        "clean": None,
    }

    base = out_dir / f"{source.stem}.md"
    if on_exists == "skip" and base.exists():
        entry.update(status="skipped", error=None, duration_ms=0)
        return entry

    target = base if on_exists == "overwrite" else unique_target(
        out_dir, source.stem, source_ext=source.suffix
    )
    # 先写临时文件，成功后再原子替换，避免失败时破坏已存在的旧产物
    tmp = out_dir / f".{source.stem}.{os.getpid()}.tmp.md"
    tmp.unlink(missing_ok=True)

    try:
        result = subprocess.run(
            [str(engine), str(source), "-o", str(tmp)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        tmp.unlink(missing_ok=True)
        entry["error"] = f"转换超时（>{timeout}s）"
        entry["duration_ms"] = int((time.perf_counter() - clock) * 1000)
        return entry
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        entry["error"] = f"无法启动引擎：{exc}"
        entry["duration_ms"] = int((time.perf_counter() - clock) * 1000)
        return entry

    entry["duration_ms"] = int((time.perf_counter() - clock) * 1000)

    if result.returncode != 0:
        tmp.unlink(missing_ok=True)
        entry["error"] = f"引擎返回 {result.returncode}：{(result.stderr or result.stdout).strip()[:1000]}"
        return entry

    if not tmp.exists():
        entry["error"] = "引擎未生成输出文件"
        return entry

    text = tmp.read_text(encoding="utf-8", errors="replace")
    chars = len(text.strip())
    entry["chars_raw"] = chars

    if clean:
        text, clean_stats = clean_markdown(text, clean_patterns, dedupe=dedupe)
        chars = len(text.strip())
        entry["clean"] = {
            "enabled": True,
            "dedupe": dedupe,
            "patterns": list(clean_patterns),
            **clean_stats,
        }
        tmp.write_text(text, encoding="utf-8")
    else:
        entry["clean"] = {"enabled": False}

    if chars < min_chars:
        tmp.unlink(missing_ok=True)
        entry["error"] = f"输出内容过少（{chars} 字符 < 要求 {min_chars}），可能是扫描件或加密文件"
        return entry

    os.replace(tmp, target)
    entry.update(md_path=str(target), md_bytes=target.stat().st_size, chars=chars)

    if entry["format"] == "PDF" and chars < LOW_CONTENT_HINT:
        entry["warnings"].append(f"PDF 正文仅 {chars} 字符，疑似扫描版，建议先 OCR")

    entry["status"] = "success"
    entry["error"] = None
    return entry


def main() -> int:
    # 统一以 UTF-8 输出，避免在 GBK 控制台下把 JSON/中文写成乱码（被管道捕获时尤其重要）
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(description="统一文档 → Markdown（MarkItDown）")
    parser.add_argument("file", help="原始文件路径")
    parser.add_argument("--out-dir", default=str(OUTPUT), help=f"输出目录（默认 {OUTPUT}）")
    parser.add_argument(
        "--on-exists",
        choices=["rename", "overwrite", "skip"],
        default="rename",
        help="同名输出已存在时：rename 加序号（默认）、overwrite 覆盖、skip 跳过",
    )
    parser.add_argument("--min-chars", type=int, default=DEFAULT_MIN_CHARS, help="输出最少字符数，低于则判失败")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="单次转换超时秒数")
    parser.add_argument(
        "--clean",
        action="store_true",
        help="转换后清洗：去页眉页脚/页码、合并连续重复行、去行首乱码",
    )
    parser.add_argument(
        "--clean-pattern",
        action="append",
        default=[],
        metavar="REGEX",
        help="额外的页面装饰正则（书眉等），可重复指定",
    )
    parser.add_argument(
        "--no-clean-dedupe",
        action="store_true",
        help="配合 --clean：只去装饰行，不合并连续重复行（表格类文档建议加上）",
    )
    parser.add_argument("--json", action="store_true", help="stdout 输出单行 JSON（便于程序解析）")
    parser.add_argument("--quiet", action="store_true", help="成功时不打印过程信息")
    args = parser.parse_args()

    source = Path(args.file).expanduser()
    if not source.exists():
        print(f"文件不存在：{source}", file=sys.stderr)
        return 2
    source = source.resolve()
    if not source.is_file():
        print(f"不是文件：{source}", file=sys.stderr)
        return 2

    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        engine = find_engine()
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        return 2

    entry = convert(
        source,
        engine,
        out_dir,
        on_exists=args.on_exists,
        min_chars=args.min_chars,
        timeout=args.timeout,
        clean=args.clean,
        clean_patterns=args.clean_pattern,
        dedupe=not args.no_clean_dedupe,
    )
    record(out_dir, entry)

    if args.json:
        print(json.dumps(entry, ensure_ascii=False))
    elif entry["status"] == "success":
        if not args.quiet:
            print("转换成功")
            print(f"格式：{entry['format']}")
            print(f"解析引擎：{entry['engine']} {entry['engine_version']}")
            print(f"输出文件：{entry['md_path']}（{entry['chars']} 字符，{entry['duration_ms']} ms）")
            if entry.get("clean", {}).get("enabled"):
                info = entry["clean"]
                print(
                    f"清洗：页眉页脚 {info['decoration']} 行、重复 {info['duplicate']} 行、"
                    f"乱码前缀 {info['garbage']} 处；{entry['chars_raw']} → {entry['chars']} 字符"
                )
            for warning in entry["warnings"]:
                print(f"⚠ {warning}")
    elif entry["status"] == "skipped":
        if not args.quiet:
            print(f"已存在，跳过：{out_dir / (source.stem + '.md')}")
    else:
        print(f"转换失败：{entry['error']}", file=sys.stderr)

    return 0 if entry["status"] in ("success", "skipped") else 1


if __name__ == "__main__":
    sys.exit(main())
