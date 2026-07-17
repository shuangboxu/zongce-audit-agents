from __future__ import annotations

import argparse
import shutil
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="在目录中查找并复制表2文件。")
    parser.add_argument("source")
    parser.add_argument("target")
    parser.add_argument("--max-depth", type=int, default=3)
    args = parser.parse_args()
    source, target = Path(args.source), Path(args.target)
    target.mkdir(parents=True, exist_ok=True)
    for path in source.rglob("*"):
        if not path.is_file() or len(path.relative_to(source).parts) - 1 > args.max_depth:
            continue
        if "表2" in path.name or "表二" in path.name:
            shutil.copy2(path, target / path.name)
            print(f"复制: {path}")


if __name__ == "__main__":
    main()
