#!/usr/bin/env python
"""快速校验本项目 Codex skills 和开源前整理结果。"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SKILLS_DIR = ROOT / ".agents" / "skills"
DEPLOY_ROOT = ROOT / "deploy" / "openclaw-zongce"
FORBIDDEN_AUDIT_TOKENS = ["pytesseract", "tesseract", "run_ocr", "extract_text_from_image", "--skip-ocr"]


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def validate_skill_dir(skill_dir: Path) -> list[str]:
    errors: list[str] = []
    skill_md = skill_dir / "SKILL.md"
    openai_yaml = skill_dir / "agents" / "openai.yaml"

    if not skill_md.exists():
        errors.append(f"{skill_dir.name}: 缺少 SKILL.md")
    else:
        content = read_text(skill_md)
        # SKILL.md 必须有前置元数据，便于 Codex 自动发现和触发。
        if not content.startswith("---"):
            errors.append(f"{skill_dir.name}: SKILL.md 缺少 YAML frontmatter")
        if not re.search(r"^name:\s*\S+", content, flags=re.MULTILINE):
            errors.append(f"{skill_dir.name}: SKILL.md 缺少 name")
        if not re.search(r"^description:\s*.+", content, flags=re.MULTILINE):
            errors.append(f"{skill_dir.name}: SKILL.md 缺少 description")

    if not openai_yaml.exists():
        errors.append(f"{skill_dir.name}: 缺少 agents/openai.yaml")
    else:
        yaml_content = read_text(openai_yaml)
        if "display_name:" not in yaml_content:
            errors.append(f"{skill_dir.name}: openai.yaml 缺少 display_name")
        if "default_prompt:" not in yaml_content:
            errors.append(f"{skill_dir.name}: openai.yaml 缺少 default_prompt")

    return errors


def validate_no_ocr() -> list[str]:
    audit_script = SKILLS_DIR / "zongce-human-audit" / "scripts" / "audit_materials.py"
    if not audit_script.exists():
        return [f"缺少审核脚本: {audit_script}"]

    content = read_text(audit_script).lower()
    errors: list[str] = []
    for token in FORBIDDEN_AUDIT_TOKENS:
        if token in content:
            errors.append(f"audit_materials.py 仍包含禁用 OCR 依赖或接口: {token}")
    return errors


def validate_consultation_rules() -> list[str]:
    agents_md = ROOT / "AGENTS.md"
    if not agents_md.exists():
        return [f"缺少规则文件: {agents_md}"]

    content = read_text(agents_md)
    errors: list[str] = []

    # 这里强制校验“奖状/证书是否在比赛名单中”属于综测相关咨询，
    # 避免以后同步或改写提示词时丢掉这条关键规则。
    required_phrases = [
        "这是否在比赛名单中",
        "不要回答“与综测无关”",
        "单项赛事/奖状咨询",
        "目前未在本地 B 类赛事名单中找到",
    ]
    for phrase in required_phrases:
        if phrase not in content:
            errors.append(f"AGENTS.md 缺少单项综测咨询规则关键字: {phrase}")
    return errors


def validate_deploy_assets() -> list[str]:
    errors: list[str] = []
    policy_guard_dir = DEPLOY_ROOT / "skills" / "zongce-policy-guard"
    policy_guard_script = policy_guard_dir / "scripts" / "policy_guard.py"
    policy_guard_yaml = policy_guard_dir / "agents" / "openai.yaml"
    identity_md = DEPLOY_ROOT / "workspace-bootstrap" / "IDENTITY.md"
    deploy_agents_md = DEPLOY_ROOT / "workspace-bootstrap" / "AGENTS.md"
    admins_example = DEPLOY_ROOT / "policy" / "admins.example.json"

    if not policy_guard_dir.exists():
        errors.append(f"缺少部署 skill 目录: {policy_guard_dir}")
    else:
        if not (policy_guard_dir / "SKILL.md").exists():
            errors.append("deploy/zongce-policy-guard: 缺少 SKILL.md")
        if not policy_guard_script.exists():
            errors.append("deploy/zongce-policy-guard: 缺少 scripts/policy_guard.py")
        if not policy_guard_yaml.exists():
            errors.append("deploy/zongce-policy-guard: 缺少 agents/openai.yaml")

    # 开源版 bootstrap 不应再保留真实用户 hash 或个人本机路径。
    if identity_md.exists():
        identity_text = read_text(identity_md)
        if re.search(r"/srv/openclaw-zongce/users/[0-9a-f]{8,}", identity_text):
            errors.append("deploy/workspace-bootstrap/IDENTITY.md 仍包含真实用户目录 hash")
    else:
        errors.append(f"缺少部署 bootstrap 文件: {identity_md}")

    if deploy_agents_md.exists():
        deploy_agents_text = read_text(deploy_agents_md)
        if r"C:\Users\xsb" in deploy_agents_text:
            errors.append("deploy/workspace-bootstrap/AGENTS.md 仍包含本机私有路径")
    else:
        errors.append(f"缺少部署 bootstrap 文件: {deploy_agents_md}")

    if admins_example.exists():
        try:
            payload = json.loads(read_text(admins_example))
        except json.JSONDecodeError as exc:
            errors.append(f"admins.example.json 不是合法 JSON: {exc}")
        else:
            if not isinstance(payload.get("admins"), list):
                errors.append("admins.example.json 缺少 admins 数组")
    else:
        errors.append(f"缺少管理员示例文件: {admins_example}")

    leftovers = sorted(DEPLOY_ROOT.rglob("*.bak-*")) + sorted(DEPLOY_ROOT.rglob("__pycache__"))
    for leftover in leftovers:
        errors.append(f"部署目录仍残留不应开源的文件: {leftover.relative_to(ROOT)}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="快速校验综测审核 skills。")
    parser.add_argument("skills", nargs="*", help="可选：只校验指定 skill 名称。")
    args = parser.parse_args()

    if args.skills:
        skill_dirs = [SKILLS_DIR / name for name in args.skills]
    else:
        skill_dirs = sorted(path for path in SKILLS_DIR.iterdir() if path.is_dir())

    errors: list[str] = []
    for skill_dir in skill_dirs:
        if not skill_dir.exists():
            errors.append(f"skill 不存在: {skill_dir.name}")
            continue
        errors.extend(validate_skill_dir(skill_dir))
    errors.extend(validate_no_ocr())
    errors.extend(validate_consultation_rules())
    errors.extend(validate_deploy_assets())

    if errors:
        for error in errors:
            print(f"FAIL {error}")
        return 1

    print(f"PASS 校验通过，skills 数量: {len(skill_dirs)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
