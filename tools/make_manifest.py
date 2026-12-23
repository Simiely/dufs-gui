"""生成 app-releases schema 2 的 dufs-gui/latest.json。

用法：
    python tools/make_manifest.py --version 1.8.14 --zip DufsGui-1.8.14-win-x64.zip \
        --notes "更新说明" --out release/latest.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import APP_VERSION  # noqa: E402
from core.updater import UpdateError, make_manifest  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="生成 app-releases 更新清单")
    parser.add_argument("--version", default=APP_VERSION,
                        help="发布版本号（默认取 APP_VERSION）")
    parser.add_argument("--zip", required=True, help="更新包 zip 路径")
    parser.add_argument("--notes", default="", help="更新说明")
    parser.add_argument("--url", default="", help="覆盖下载地址（默认按版本拼 Release URL）")
    parser.add_argument("--pub-date", default="",
                        help="覆盖 pub_date（默认当前本地时间）")
    parser.add_argument("--out", default="", help="输出 JSON 路径；省略则打印到 stdout")
    args = parser.parse_args(argv)
    try:
        info = make_manifest(
            args.version, args.zip, notes=args.notes,
            pub_date=args.pub_date or None, url=args.url or None)
    except UpdateError as exc:
        print(f"[X] {exc}", file=sys.stderr)
        return 1
    text = json.dumps(info, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"[ok] {out}")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
