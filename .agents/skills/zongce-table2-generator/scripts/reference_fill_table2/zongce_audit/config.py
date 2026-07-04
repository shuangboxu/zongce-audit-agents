from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any


DEFAULT_CONFIG: dict[str, Any] = {
    "table1": {
        "sheet_name": "Sheet1",
        "markers": {
            "b1": "实践创新参与分B1",
            "b2": "创新成果分B2",
            "academic": "学术成果名称",
            "c1": "社会工作表现分数C1",
            "c2": "社会实践分数C2",
            "c3": "文体活动分数C3",
            "c4": "志愿服务分数C4",
        },
    },
    "table2": {
        "sheet_name": "Sheet1",
        "header_keywords": ["姓名", "学号", "统计学期"],
    },
    "matching": {
        "primary_key": "student_id",
        "fallback_key_fields": ["name", "class_name"],
    },
    "comparison": {
        "profile_fields": ["term", "name", "student_id", "grade", "class_name", "major"],
        "score_fields": [
            "b1_total",
            "b2_total",
            "b_total",
            "c1_total",
            "c2_total",
            "c3_total",
            "c4_total",
            "c_total",
        ],
        "detail_fields": ["b1_items", "b2_items", "c1_items", "c2_items", "c3_items", "c4_items"],
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    config = copy.deepcopy(DEFAULT_CONFIG)

    if config_path is None:
        return config

    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    with path.open("r", encoding="utf-8") as f:
        override = json.load(f)

    return _deep_merge(config, override)
