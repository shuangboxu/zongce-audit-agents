from __future__ import annotations

import runpy
import sys
from pathlib import Path


def _has_option(args: list[str], option: str) -> bool:
    """判断命令行参数中是否已经显式传入某个选项。"""
    return option in args or any(arg.startswith(f"{option}=") for arg in args)


def _default_template(program_dir: Path) -> Path:
    """返回内置参考程序自带的默认表2模板。"""
    raw_dir = program_dir / "raw"
    candidates = sorted(raw_dir.glob("*表2*.xlsx"))
    if not candidates:
        raise FileNotFoundError(f"未找到内置表2模板: {raw_dir}")

    for candidate in candidates:
        if "张三" in candidate.name:
            return candidate
    return candidates[0]


def main() -> None:
    skill_scripts_dir = Path(__file__).resolve().parent
    program_dir = skill_scripts_dir / "reference_fill_table2"
    main_script = program_dir / "main_fill_table2.py"
    if not main_script.exists():
        raise FileNotFoundError(f"未找到内置参考程序入口: {main_script}")

    args = sys.argv[1:]

    # 用户只要求“根据表1生成表2”时，默认模板必须来自内置参考程序目录。
    if not _has_option(args, "--template"):
        args = ["--template", str(_default_template(program_dir)), *args]

    # 让复制进 skill 的参考程序包优先被 import，然后按原脚本入口执行。
    # 禁止写入 __pycache__，避免每次生成表2后污染 skill 目录。
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(program_dir))
    sys.argv = [str(main_script), *args]
    runpy.run_path(str(main_script), run_name="__main__")


if __name__ == "__main__":
    main()
