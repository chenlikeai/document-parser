#!/usr/bin/env python
"""批量把 input/ 下的所有文档转成 Markdown，已转换过的默认跳过。

用法：
    python batch_convert.py                     # 转换 input/ 下全部，已转的跳过
    python batch_convert.py --force             # 已存在的也重新转换（覆盖）
    python batch_convert.py --no-clean          # 不做清洗
    python batch_convert.py --json              # 输出机器可读汇总
    python batch_convert.py --clean-pattern '^书眉文字'

实现上直接复用 convert_document.py 的 convert()/record()，不重复逻辑。
退出码：0 全部成功或跳过，1 有文件失败，2 环境/参数问题。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import convert_document as cd

STATUS_LABELS = {"success": "成功", "skipped": "跳过", "failed": "失败"}


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(description="批量把 input/ 转成 Markdown")
    parser.add_argument("--input-dir", default=str(cd.ROOT / "input"), help="输入目录")
    parser.add_argument("--out-dir", default=str(cd.OUTPUT), help="输出目录")
    parser.add_argument("--force", action="store_true", help="已存在的输出也重新转换（覆盖）")
    parser.add_argument("--no-clean", action="store_true", help="不做清洗（默认清洗）")
    parser.add_argument("--clean-pattern", action="append", default=[], metavar="REGEX",
                        help="额外的页面装饰正则，可重复指定")
    parser.add_argument("--min-chars", type=int, default=cd.DEFAULT_MIN_CHARS)
    parser.add_argument("--timeout", type=int, default=600, help="单个文件的超时秒数")
    parser.add_argument("--json", action="store_true", help="输出单行 JSON 汇总")
    args = parser.parse_args()

    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    in_dir = Path(args.input_dir).expanduser().resolve()
    if not in_dir.is_dir():
        # 首次使用：建好目录并提示，而不是报错退出
        in_dir.mkdir(parents=True, exist_ok=True)
        message = f"输入目录原本不存在，已创建：{in_dir}\n把待转换的文件放进去后重跑本命令。"
        if args.json:
            print(json.dumps({
                "input_dir": str(in_dir), "out_dir": str(out_dir),
                "total": 0, "success": 0, "skipped": 0, "failed": 0,
                "entries": [], "note": message,
            }, ensure_ascii=False))
        else:
            print(message)
        return 0

    try:
        engine = cd.find_engine()
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        return 2

    files = sorted(f for f in in_dir.iterdir() if f.is_file() and not f.name.startswith("."))
    if not files:
        print(f"输入目录为空：{in_dir}")
        return 0

    entries: list[dict] = []
    for source in files:
        entry = cd.convert(
            source,
            engine,
            out_dir,
            on_exists="overwrite" if args.force else "skip",
            min_chars=args.min_chars,
            timeout=args.timeout,
            clean=not args.no_clean,
            clean_patterns=args.clean_pattern,
        )
        # 跳过不写记录，避免重复跑时把 index 刷满
        if entry["status"] != "skipped":
            cd.record(out_dir, entry)
        entries.append(entry)

    succeeded = [e for e in entries if e["status"] == "success"]
    skipped = [e for e in entries if e["status"] == "skipped"]
    failed = [e for e in entries if e["status"] == "failed"]

    if args.json:
        print(json.dumps({
            "input_dir": str(in_dir),
            "out_dir": str(out_dir),
            "total": len(entries),
            "success": len(succeeded),
            "skipped": len(skipped),
            "failed": len(failed),
            "entries": entries,
        }, ensure_ascii=False))
    else:
        print(f"{'状态':<5}{'文件':<24}{'字符':>10}{'耗时':>8}  输出")
        for entry in entries:
            name = Path(entry["source"]).name
            output = Path(entry["md_path"]).name if entry["md_path"] else (
                "（已存在）" if entry["status"] == "skipped" else "—"
            )
            print(f"{STATUS_LABELS[entry['status']]:<5}{name:<24}"
                  f"{entry['chars']:>10}{entry['duration_ms'] / 1000:>7.1f}s  {output}")
        print(f"\n合计 {len(entries)} 个：成功 {len(succeeded)}，跳过 {len(skipped)}，失败 {len(failed)}")
        for entry in failed:
            print(f"  ✗ {Path(entry['source']).name}: {entry['error']}")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
