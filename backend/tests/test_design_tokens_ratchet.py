# ABOUTME: Design tokens ratchet and forbidden Bootstrap classes guard (AD-4 / AD-5).

from collections.abc import Sequence
import json
from pathlib import Path
import re

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FRONTEND_SRC = REPO_ROOT / "frontend" / "src"
BASELINE_PATH = REPO_ROOT / "docs" / "diseno" / "baseline-colores.json"

FORBIDDEN_BOOTSTRAP_CLASSES: tuple[str, ...] = (
    "bg-white",
    "bg-light",
    "btn-primary",
    "btn-outline-primary",
)

CHANGE_FILES: tuple[str, ...] = (
    "frontend/src/index.css",
    "frontend/src/components/studio/BillyAvatar.tsx",
    "frontend/src/components/studio/BillyAvatar.css",
    "frontend/src/components/studio/HermesStudioPage.tsx",
    "frontend/src/components/studio/HermesStudioPage.css",
    "frontend/src/components/studio/WorkshopsHub.tsx",
    "frontend/src/components/studio/WorkshopsHub.css",
    "frontend/src/components/studio/mind/FactoryMind.tsx",
    "frontend/src/components/studio/mind/FactoryMind.css",
    "frontend/src/components/studio/TelegramPanel.tsx",
    "frontend/src/components/studio/TelegramPanel.css",
    "frontend/src/components/studio/FactoryDrawer.tsx",
    "frontend/src/components/studio/FactoryDrawer.css",
    "frontend/src/components/studio/zones/ReviewRoom.tsx",
    "frontend/src/components/studio/zones/ReviewRoom.css",
    "frontend/src/components/calendar/CalendarView.css",
    "frontend/src/components/calendar/CalendarView.tsx",
    "frontend/src/components/calendar/DayMosaic.css",
    "frontend/src/components/calendar/DayMosaic.tsx",
    "frontend/src/components/calendar/FormatIcon.css",
    "frontend/src/components/calendar/FormatIcon.tsx",
    "frontend/src/components/calendar/PostPreview.css",
    "frontend/src/components/calendar/PostPreview.tsx",
    "frontend/src/components/calendar/RememberedDay.css",
    "frontend/src/components/calendar/RememberedDay.tsx",
    "frontend/src/components/common/CloseIcon.css",
    "frontend/src/components/common/CloseIcon.tsx",
    "frontend/src/components/media/AuthImage.css",
    "frontend/src/components/media/AuthImage.tsx",
    "frontend/src/components/media/MediaLightbox.css",
    "frontend/src/components/media/MediaLightbox.tsx",
    "frontend/src/components/planner/FeedView.css",
    "frontend/src/components/planner/FeedView.tsx",
    "frontend/src/components/planner/MonthlyCampaignBlock.css",
    "frontend/src/components/planner/MonthlyCampaignBlock.tsx",
    "frontend/src/components/planner/PhotoPlaceholder.css",
    "frontend/src/components/planner/PhotoPlaceholder.tsx",
    "frontend/src/components/planner/PlannerKeys.css",
    "frontend/src/components/planner/PlannerMonthBar.css",
    "frontend/src/components/planner/PlannerMonthBar.tsx",
    "frontend/src/components/planner/PlannerPage.css",
    "frontend/src/components/planner/PlannerPage.tsx",
    "frontend/src/components/planner/StoriesView.css",
    "frontend/src/components/planner/StoriesView.tsx",
    "frontend/src/components/planner/StorySequenceEditor.css",
    "frontend/src/components/planner/StorySequenceEditor.tsx",
    "frontend/src/components/planner/WeeklyProposalPanel.css",
    "frontend/src/components/planner/WeeklyProposalPanel.tsx",
    "frontend/src/components/posts/CreatePost.css",
    "frontend/src/components/posts/EditPostForm.css",
    "frontend/src/components/posts/EditPostForm.tsx",
    "frontend/src/components/posts/PostDetailModal.css",
    "frontend/src/components/posts/PostDetailModal.tsx",
    "frontend/src/components/posts/PostList.css",
    "frontend/src/components/posts/PostList.tsx",
    "frontend/src/components/posts/PostStatusGlyph.css",
    "frontend/src/components/posts/PostStatusGlyph.tsx",
    "frontend/src/components/studio/CommentTriage.css",
    "frontend/src/components/studio/CommentTriage.tsx",
    "frontend/src/components/studio/CommunityFold.css",
    "frontend/src/components/studio/DmFunnel.tsx",
    "frontend/src/components/studio/SafeZoneOverlay.css",
    "frontend/src/components/studio/SafeZoneOverlay.tsx",
)

HEX_LITERAL_RE = re.compile(r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})\b")
RGB_LITERAL_RE = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*[\d.]+%?)?\s*\)")
BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
FORBIDDEN_CLASS_RE = re.compile(
    r"(?<![\w-])(" + "|".join(re.escape(c) for c in FORBIDDEN_BOOTSTRAP_CLASSES) + r")(?![\w-])"
)

PURPLE_HEX_SET: frozenset[str] = frozenset(
    {
        # Tailwind indigo scale
        "#eef2ff",
        "#e0e7ff",
        "#c7d2fe",
        "#a5b4fc",
        "#818cf8",
        "#6366f1",
        "#4f46e5",
        "#4338ca",
        "#3730a3",
        "#312e81",
        "#1e1b4b",
        # Tailwind violet scale
        "#f5f3ff",
        "#ede9fe",
        "#ddd6fe",
        "#c4b5fd",
        "#a78bfa",
        "#8b5cf6",
        "#7c3aed",
        "#6d28d9",
        "#5b21b6",
        "#4c1d95",
        "#2e1065",
        # Tailwind purple scale
        "#faf5ff",
        "#f3e8ff",
        "#e9d5ff",
        "#d8b4fe",
        "#c084fc",
        "#a855f7",
        "#9333ea",
        "#7e22ce",
        "#6b21a8",
        "#581c87",
        "#3b0764",
        # Legacy purple / indigo literals present in repo
        "#667eea",
        "#764ba2",
        "#6f42c1",
        "#646cff",
        "#646cffaa",
        "#833ab4",
    }
)

PURPLE_RGB_SET: frozenset[tuple[int, int, int]] = frozenset(
    {
        (139, 92, 246),
        (192, 132, 252),
        (167, 139, 250),
        (124, 58, 237),
        (109, 40, 217),
        (168, 85, 247),
        (129, 140, 248),
        (99, 102, 241),
        (79, 70, 229),
        (67, 56, 202),
        (165, 180, 252),
        (102, 126, 234),
        (118, 75, 162),
        (131, 58, 180),
    }
)


def _is_test_file(path: Path) -> bool:
    return "__tests__" in path.parts or ".test." in path.name or ".spec." in path.name


def _strip_block_comments(text: str) -> str:
    return BLOCK_COMMENT_RE.sub(
        lambda match: "\n" * match.group(0).count("\n"),
        text,
    )


def compute_color_counts(frontend_src: Path = FRONTEND_SRC) -> dict[str, int]:
    """Count hex literals and purple/indigo literals in CSS/TSX files outside index.css."""
    index_css = (frontend_src / "index.css").resolve()
    hex_count = 0
    purple_count = 0

    for file_path in sorted(frontend_src.rglob("*")):
        if not file_path.is_file():
            continue
        if file_path.suffix not in {".css", ".tsx"}:
            continue
        if file_path.resolve() == index_css:
            continue
        if _is_test_file(file_path):
            continue

        cleaned = _strip_block_comments(file_path.read_text(encoding="utf-8"))

        hex_matches = HEX_LITERAL_RE.findall(cleaned)
        hex_count += len(hex_matches)
        purple_count += sum(1 for h in hex_matches if h.lower() in PURPLE_HEX_SET)

        for r_str, g_str, b_str in RGB_LITERAL_RE.findall(cleaned):
            if (int(r_str), int(g_str), int(b_str)) in PURPLE_RGB_SET:
                purple_count += 1

    return {
        "hex_literals": hex_count,
        "purple_family_literals": purple_count,
    }


def assert_ratchet_counts(current: dict[str, int], baseline_path: Path) -> None:
    """Assert that color counts match the baseline exactly (neither increased nor unrecorded decrease)."""
    current_json = json.dumps(current, indent=2)
    assert baseline_path.is_file(), (
        f"Baseline file not found: {baseline_path}\n"
        f"Generate it with the current counts:\n{current_json}"
    )

    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    keys = ("hex_literals", "purple_family_literals")

    increased = [
        f"{k}: baseline={baseline[k]} < current={current[k]}"
        for k in keys
        if current[k] > baseline[k]
    ]
    if increased:
        raise AssertionError(
            "Design token ratchet failed — color literal count exceeded baseline "
            "(use var(--sl-*) tokens in frontend/src/index.css instead of raw literals):\n"
            + "\n".join(f"  - {item}" for item in increased)
        )

    decreased = [
        f"{k}: baseline={baseline[k]} > current={current[k]}"
        for k in keys
        if current[k] < baseline[k]
    ]
    if decreased:
        raise AssertionError(
            "Design token ratchet lowered — update docs/diseno/baseline-colores.json "
            "to lock in the new lower counts:\n"
            + "\n".join(f"  - {item}" for item in decreased)
            + f"\nNew baseline JSON:\n{current_json}"
        )


def find_forbidden_bootstrap_classes(
    repo_root: Path,
    rel_paths: Sequence[str],
) -> list[dict[str, object]]:
    """Find forbidden Bootstrap utility classes in existing files from rel_paths."""
    violations: list[dict[str, object]] = []
    for rel_path in rel_paths:
        file_path = repo_root / rel_path
        if not file_path.is_file():
            continue
        cleaned = _strip_block_comments(file_path.read_text(encoding="utf-8"))
        for line_no, line in enumerate(cleaned.splitlines(), 1):
            for match in FORBIDDEN_CLASS_RE.finditer(line):
                violations.append(
                    {
                        "file": rel_path,
                        "line": line_no,
                        "class_name": match.group(1),
                    }
                )
    return violations


def test_ratchet_fails_when_counts_increase(tmp_path: Path) -> None:
    """Ratchet must fail if either hex or purple count rises above the baseline."""
    src_dir = tmp_path / "frontend" / "src"
    src_dir.mkdir(parents=True)
    (src_dir / "Card.css").write_text(
        ".card { color: #8b5cf6; border-color: #ffffff; }\n", encoding="utf-8"
    )

    baseline_file = tmp_path / "baseline-colores.json"
    baseline_file.write_text(
        json.dumps({"hex_literals": 1, "purple_family_literals": 1}),
        encoding="utf-8",
    )

    counts = compute_color_counts(src_dir)
    assert counts == {"hex_literals": 2, "purple_family_literals": 1}

    with pytest.raises(AssertionError, match="exceeded baseline"):
        assert_ratchet_counts(counts, baseline_file)


def test_ratchet_fails_when_counts_decrease_without_updating_baseline(tmp_path: Path) -> None:
    """Ratchet must fail when counts drop until baseline-colores.json is updated."""
    src_dir = tmp_path / "frontend" / "src"
    src_dir.mkdir(parents=True)
    (src_dir / "Card.css").write_text(".card { color: var(--sl-card); }\n", encoding="utf-8")

    baseline_file = tmp_path / "baseline-colores.json"
    baseline_file.write_text(
        json.dumps({"hex_literals": 3, "purple_family_literals": 1}),
        encoding="utf-8",
    )

    counts = compute_color_counts(src_dir)
    assert counts == {"hex_literals": 0, "purple_family_literals": 0}

    with pytest.raises(AssertionError, match="update docs/diseno/baseline-colores.json"):
        assert_ratchet_counts(counts, baseline_file)


def test_ratchet_ignores_index_css_and_test_files(tmp_path: Path) -> None:
    """Hex and purple literals in index.css, comments, and tests must not be counted."""
    src_dir = tmp_path / "frontend" / "src"
    tests_dir = src_dir / "__tests__"
    tests_dir.mkdir(parents=True)

    (src_dir / "index.css").write_text(
        ":root { --sl-purple: #8b5cf6; --sl-bg: #080c18; }\n",
        encoding="utf-8",
    )
    (tests_dir / "Card.test.tsx").write_text(
        "const color = '#8b5cf6';\n",
        encoding="utf-8",
    )
    (src_dir / "Card.tsx").write_text(
        "/* #c084fc legacy comment */\nexport const Card = () => <div style={{ color: '#f0f2f8' }} />;\n",
        encoding="utf-8",
    )

    baseline_file = tmp_path / "baseline-colores.json"
    baseline_file.write_text(
        json.dumps({"hex_literals": 1, "purple_family_literals": 0}),
        encoding="utf-8",
    )

    counts = compute_color_counts(src_dir)
    assert counts == {"hex_literals": 1, "purple_family_literals": 0}
    assert_ratchet_counts(counts, baseline_file)


def test_forbidden_bootstrap_classes_detector(tmp_path: Path) -> None:
    """Detector must flag exact forbidden Bootstrap classes and ignore allowed/missing ones."""
    comp_dir = tmp_path / "frontend" / "src" / "components"
    comp_dir.mkdir(parents=True)
    target_rel = "frontend/src/components/Sample.tsx"
    missing_rel = "frontend/src/components/Missing.tsx"

    (tmp_path / target_rel).write_text(
        '<div className="d-flex bg-white bg-light">\n'
        '  <button className="btn btn-sm btn-primary btn-outline-primary btn-outline-secondary" />\n'
        "</div>\n",
        encoding="utf-8",
    )

    violations = find_forbidden_bootstrap_classes(tmp_path, [target_rel, missing_rel])
    assert violations == [
        {"file": target_rel, "line": 1, "class_name": "bg-white"},
        {"file": target_rel, "line": 1, "class_name": "bg-light"},
        {"file": target_rel, "line": 2, "class_name": "btn-primary"},
        {"file": target_rel, "line": 2, "class_name": "btn-outline-primary"},
    ]


def test_design_tokens_baseline_ratchet() -> None:
    """Repository color literals outside index.css must match docs/diseno/baseline-colores.json."""
    assert FRONTEND_SRC.is_dir(), f"Frontend src directory not found: {FRONTEND_SRC}"
    counts = compute_color_counts(FRONTEND_SRC)
    assert_ratchet_counts(counts, BASELINE_PATH)


def test_no_forbidden_bootstrap_classes_in_change_files() -> None:
    """Files created or migrated by guia-estilo-billy and interfaz-planner must not use forbidden Bootstrap classes."""
    violations = find_forbidden_bootstrap_classes(REPO_ROOT, CHANGE_FILES)
    if violations:
        details = "\n".join(
            f"  - {v['file']}:{v['line']} uses forbidden '{v['class_name']}'" for v in violations
        )
        raise AssertionError(
            "Forbidden Bootstrap classes detected in migrated files "
            "(use --sl-* tokens and component CSS instead):\n" + details
        )
