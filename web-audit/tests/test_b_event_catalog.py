from __future__ import annotations

import json
from pathlib import Path

from zongce_fill_table2.b_event_catalog import load_b_event_catalog

from backend.app.services.assistant_service import _attach_catalog_guidance

from .factories import build_b_event_catalog


def test_catalog_filters_invalid_rows_and_avoids_cross_domain_false_positive(tmp_path: Path) -> None:
    catalog = load_b_event_catalog(build_b_event_catalog(tmp_path / "catalog.json"))

    assert len(catalog.entries) == 5
    assert all("<text#" not in event.canonical_name for event in catalog.entries)
    recommendation = catalog.recommend("2025年全国大学生数学竞赛")
    assert recommendation.event is not None
    assert recommendation.event.canonical_name == "全国大学生数学竞赛"
    assert recommendation.confidence == "high"


def test_catalog_marks_conflicting_duplicate_levels_as_unknown(tmp_path: Path) -> None:
    catalog = load_b_event_catalog(build_b_event_catalog(tmp_path / "catalog.json"))
    event = next(event for event in catalog.entries if event.canonical_name == "冲突级别赛事")

    assert event.expected_b2_level is None
    assert event.level_policy == "unknown"


def test_audit_guidance_uses_catalog_level_policy_and_original_note(tmp_path: Path) -> None:
    catalog = load_b_event_catalog(build_b_event_catalog(tmp_path / "catalog.json"))
    items = [
        {
            "category_key": "b2",
            "event_reference": {
                "status": "matched",
                "catalog_event_name": "全国大学生创新实践赛",
            },
        }
    ]

    _attach_catalog_guidance(items, catalog)

    reference = items[0]["event_reference"]
    assert reference["catalog_note"] == "按证明材料认定"
    assert reference["allowed_b1_types"] == ("科创活动（10分/次）",)
    assert reference["level_policy"] == "proof_required"
    assert reference["expected_b2_level"] is None
    assert reference["guidance_catalog_version"] == catalog.version


def test_generic_project_title_does_not_receive_a_forced_recommendation(tmp_path: Path) -> None:
    catalog = load_b_event_catalog(build_b_event_catalog(tmp_path / "catalog.json"))

    recommendation = catalog.recommend("某某项目")

    assert recommendation.event is None
    assert recommendation.confidence in {"low", "none"}


def test_exact_catalog_match_ignores_layout_only_whitespace(tmp_path: Path) -> None:
    source = build_b_event_catalog(tmp_path / "catalog.json")
    payload = json.loads(source.read_text(encoding="utf-8"))
    payload["sheets"][0]["rows"][0][1] = "中国国际大学生创新大赛\n（原中国国际“互联网+”大学生创新创业大赛）"
    source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    catalog = load_b_event_catalog(source)

    event = catalog.exact("中国国际大学生创新大赛 （原中国国际“互联网+”大学生创新创业大赛）")

    assert event is not None
    assert event.canonical_name == "中国国际大学生创新大赛\n（原中国国际“互联网+”大学生创新创业大赛）"


def test_catalog_splits_semicolon_event_series_and_inherits_shared_prefix(tmp_path: Path) -> None:
    raw_name = "全国高校创新英语挑战活动\n英语综合能力赛；英语翻译赛；英语词汇赛"
    source = tmp_path / "catalog.json"
    source.write_text(
        json.dumps(
            {
                "title": "测试赛事名单",
                "sheets": [
                    {
                        "name": "动态赛事—竞赛",
                        "rows": [["1", raw_name, "外国语学院", "省部级"]],
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    aliases = tmp_path / "aliases.json"
    aliases.write_text(
        json.dumps(
            {
                raw_name: [
                    "全国高校创新英语挑战赛词汇赛",
                    "全国高校创新英语挑战赛综合赛",
                    "全国高校创新英语挑战赛综合能力赛",
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    catalog = load_b_event_catalog(source, aliases)

    assert {event.canonical_name for event in catalog.entries} == {
        "全国高校创新英语挑战活动 英语综合能力赛",
        "全国高校创新英语挑战活动 英语翻译赛",
        "全国高校创新英语挑战活动 英语词汇赛",
    }
    assert all(event.department == "外国语学院" for event in catalog.entries)
    assert all(event.expected_b2_level == "省部级" for event in catalog.entries)
    recommendation = catalog.recommend("全国高校英语创新活动英语综合能力赛")
    assert recommendation.event is not None
    assert recommendation.event.canonical_name == "全国高校创新英语挑战活动 英语综合能力赛"
    alias_recommendation = catalog.recommend("全国高校创新英语挑战赛词汇赛")
    assert alias_recommendation.event is not None
    assert alias_recommendation.event.canonical_name == "全国高校创新英语挑战活动 英语词汇赛"
