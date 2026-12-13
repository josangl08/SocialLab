# ABOUTME: Static scan of Studio TSX/CSS against guia.md rules (W9.2 d).

from collections.abc import Iterator
from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
STUDIO_DIR = REPO_ROOT / "frontend" / "src" / "components" / "studio"

FORBIDDEN_TSX_CLASSES: tuple[str, ...] = (
    "bg-light",
    "btn-outline-danger",
    "btn-outline-secondary",
    "text-uppercase",
)

FORBIDDEN_TSX_CLASS_RE = re.compile(
    r"(?<![\w-])(" + "|".join(re.escape(c) for c in FORBIDDEN_TSX_CLASSES) + r")(?![\w-])"
)
ROUNDED_PILL_RE = re.compile(r"(?<![\w-])rounded-pill(?![\w-])")
BTN_CLASS_RE = re.compile(r"(?<![\w-])btn(?:-[\w-]+)?(?![\w-])")
ROLE_BUTTON_RE = re.compile(r"\brole\s*=\s*(?:\{\s*)?['\"]button['\"]")
TAG_NAME_RE = re.compile(r"^<\s*([A-Za-z_][\w.-]*)")
CLASS_ATTR_RE = re.compile(r"\bclassName\s*=\s*")
STRING_LITERAL_RE = re.compile(r"""(['"`])((?:\\.|(?!\1).)*)\1""", re.S)

BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
LINE_COMMENT_RE = re.compile(r"(^|[^\S\r\n])//[^\n]*", re.M)

CSS_FONT_SIZE_RE = re.compile(r"font-size\s*:\s*([^;{}]+)", re.I)
INLINE_FONT_SIZE_RE = re.compile(r"\bfontSize\s*:\s*([^\n,}]+)")
UNIT_VALUE_RE = re.compile(r"(?<![\w.-])(\d*\.?\d+)\s*(px|rem|em)\b", re.I)
BARE_NUMBER_RE = re.compile(r"^(\d+(?:\.\d+)?|\.\d+)$")


def _is_test_file(path: Path) -> bool:
    return "__tests__" in path.parts or ".test." in path.name or ".spec." in path.name


def _strip_comments_preserving_lines(text: str, strip_line_comments: bool = False) -> str:
    cleaned = BLOCK_COMMENT_RE.sub(
        lambda m: "\n" * m.group(0).count("\n"),
        text,
    )
    if strip_line_comments:
        cleaned = LINE_COMMENT_RE.sub(lambda m: m.group(1), cleaned)
    return cleaned


def _iter_jsx_opening_tags(text: str) -> Iterator[tuple[int, str]]:
    """Yield (1-based line number, opening tag text) for JSX opening tags."""
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch != "<":
            i += 1
            continue
        if i + 1 >= n or not (text[i + 1].isalpha() or text[i + 1] in "_"):
            i += 1
            continue
        start = i
        line_no = text.count("\n", 0, start) + 1
        i += 1
        brace_depth = 0
        quote: str | None = None
        while i < n:
            c = text[i]
            if quote is not None:
                if c == "\\":
                    i += 2
                    continue
                if c == quote:
                    quote = None
                i += 1
                continue
            if c in ("'", '"', "`"):
                quote = c
                i += 1
                continue
            if c == "{":
                brace_depth += 1
                i += 1
                continue
            if c == "}":
                if brace_depth > 0:
                    brace_depth -= 1
                i += 1
                continue
            if c == ">" and brace_depth == 0:
                yield line_no, text[start : i + 1]
                i += 1
                break
            i += 1


def _is_button_tag(tag_text: str) -> bool:
    tag_match = TAG_NAME_RE.match(tag_text)
    if tag_match and tag_match.group(1) == "button":
        return True
    if ROLE_BUTTON_RE.search(tag_text):
        return True
    class_match = CLASS_ATTR_RE.search(tag_text)
    if class_match:
        attr_slice = tag_text[class_match.end() :]
        for _, lit in STRING_LITERAL_RE.findall(attr_slice):
            if BTN_CLASS_RE.search(lit):
                return True
    return False


def _rel_display(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def find_forbidden_tsx_classes(
    studio_dir: Path, root: Path | None = None
) -> list[dict[str, object]]:
    """Scan TSX files under studio_dir for forbidden classes and rounded-pill on buttons."""
    display_root = root or REPO_ROOT
    violations: list[dict[str, object]] = []
    seen_pill_lines: set[tuple[str, int]] = set()

    for file_path in sorted(studio_dir.rglob("*.tsx")):
        if not file_path.is_file() or _is_test_file(file_path):
            continue
        rel = _rel_display(file_path, display_root)
        cleaned = _strip_comments_preserving_lines(
            file_path.read_text(encoding="utf-8"),
            strip_line_comments=True,
        )

        for line_no, line in enumerate(cleaned.splitlines(), 1):
            for match in FORBIDDEN_TSX_CLASS_RE.finditer(line):
                violations.append(
                    {
                        "file": rel,
                        "line": line_no,
                        "token": match.group(1),
                    }
                )
            for _, lit in STRING_LITERAL_RE.findall(line):
                if ROUNDED_PILL_RE.search(lit) and BTN_CLASS_RE.search(lit):
                    key = (rel, line_no)
                    if key not in seen_pill_lines:
                        seen_pill_lines.add(key)
                        violations.append(
                            {
                                "file": rel,
                                "line": line_no,
                                "token": "rounded-pill (botón)",
                            }
                        )

        for tag_line, tag_text in _iter_jsx_opening_tags(cleaned):
            if not ROUNDED_PILL_RE.search(tag_text):
                continue
            if not _is_button_tag(tag_text):
                continue
            for rel_line, line in enumerate(tag_text.splitlines()):
                if ROUNDED_PILL_RE.search(line):
                    abs_line = tag_line + rel_line
                    key = (rel, abs_line)
                    if key not in seen_pill_lines:
                        seen_pill_lines.add(key)
                        violations.append(
                            {
                                "file": rel,
                                "line": abs_line,
                                "token": "rounded-pill (botón)",
                            }
                        )

    return violations


def _is_below_12px(value_num: float, unit: str) -> bool:
    unit_lower = unit.lower()
    if unit_lower == "px":
        return value_num < 12.0
    if unit_lower in ("rem", "em"):
        return value_num < 0.75
    return False


def find_small_font_sizes_in_css(
    studio_dir: Path, root: Path | None = None
) -> list[dict[str, object]]:
    """Scan CSS files under studio_dir for font-size declarations smaller than 12px."""
    display_root = root or REPO_ROOT
    violations: list[dict[str, object]] = []

    for file_path in sorted(studio_dir.rglob("*.css")):
        if not file_path.is_file() or _is_test_file(file_path):
            continue
        rel = _rel_display(file_path, display_root)
        cleaned = _strip_comments_preserving_lines(file_path.read_text(encoding="utf-8"))

        for match in CSS_FONT_SIZE_RE.finditer(cleaned):
            expr = match.group(1).strip()
            if "calc(" in expr.lower():
                continue
            for num_str, unit in UNIT_VALUE_RE.findall(expr):
                val = float(num_str)
                if _is_below_12px(val, unit):
                    line_no = cleaned.count("\n", 0, match.start()) + 1
                    violations.append(
                        {
                            "file": rel,
                            "line": line_no,
                            "value": f"{num_str}{unit}",
                        }
                    )

    return violations


def _extract_small_inline_values(expr: str) -> list[str]:
    found: list[str] = []
    if "calc(" not in expr.lower():
        for _, lit in STRING_LITERAL_RE.findall(expr):
            for num_str, unit in UNIT_VALUE_RE.findall(lit):
                if _is_below_12px(float(num_str), unit):
                    found.append(f"{num_str}{unit}")

    # Check bare numeric literals (or ternary branches) without matching arithmetic like `size * 0.26`
    expr_no_strings = STRING_LITERAL_RE.sub("", expr)
    for part in re.split(r"[?:]", expr_no_strings):
        candidate = part.strip()
        num_match = BARE_NUMBER_RE.match(candidate)
        if num_match:
            val = float(num_match.group(1))
            if val < 12.0:
                found.append(f"{num_match.group(1)} (px)")
    return found


def find_small_inline_font_sizes_in_tsx(
    studio_dir: Path, root: Path | None = None
) -> list[dict[str, object]]:
    """Scan TSX files under studio_dir for inline fontSize values smaller than 12px."""
    display_root = root or REPO_ROOT
    violations: list[dict[str, object]] = []

    for file_path in sorted(studio_dir.rglob("*.tsx")):
        if not file_path.is_file() or _is_test_file(file_path):
            continue
        rel = _rel_display(file_path, display_root)
        cleaned = _strip_comments_preserving_lines(
            file_path.read_text(encoding="utf-8"),
            strip_line_comments=True,
        )

        for match in INLINE_FONT_SIZE_RE.finditer(cleaned):
            expr = match.group(1).strip()
            for small_val in _extract_small_inline_values(expr):
                line_no = cleaned.count("\n", 0, match.start()) + 1
                violations.append(
                    {
                        "file": rel,
                        "line": line_no,
                        "value": small_val,
                    }
                )

    return violations


def test_tsx_scanner_flags_forbidden_classes_and_pill_buttons_but_allows_status_pills(
    tmp_path: Path,
) -> None:
    """Scanner must flag forbidden Bootstrap classes and pill buttons while allowing status pills."""
    studio = tmp_path / "studio"
    studio.mkdir()
    (studio / "Sample.tsx").write_text(
        "export const Sample = () => (\n"
        '  <div className="bg-light text-uppercase">\n'
        '    <span className="badge rounded-pill">Estado</span>\n'
        '    <button type="button" className="btn btn-sm btn-outline-danger rounded-pill">Borrar</button>\n'
        '    <button type="button" className="btn btn-outline-secondary">Volver</button>\n'
        '    <a role="button" className="rounded-pill">Abrir</a>\n'
        "  </div>\n"
        ");\n",
        encoding="utf-8",
    )

    violations = find_forbidden_tsx_classes(studio, root=tmp_path)
    assert violations == [
        {"file": "studio/Sample.tsx", "line": 2, "token": "bg-light"},
        {"file": "studio/Sample.tsx", "line": 2, "token": "text-uppercase"},
        {"file": "studio/Sample.tsx", "line": 4, "token": "btn-outline-danger"},
        {"file": "studio/Sample.tsx", "line": 4, "token": "rounded-pill (botón)"},
        {"file": "studio/Sample.tsx", "line": 5, "token": "btn-outline-secondary"},
        {"file": "studio/Sample.tsx", "line": 6, "token": "rounded-pill (botón)"},
    ]


def test_font_size_scanner_flags_below_12px_and_allows_exact_minimum(tmp_path: Path) -> None:
    """Scanner must flag font sizes below 12px / 0.75rem / 0.75em and allow >= 12px or computed ratios."""
    studio = tmp_path / "studio"
    studio.mkdir()
    (studio / "Sample.css").write_text(
        "/* font-size: 9px; */\n"
        ".ok { font-size: 12px; padding: 4px; }\n"
        ".ok-rem { font-size: 0.75rem; }\n"
        ".ok-em { font-size: 0.75em; }\n"
        ".bad-px { font-size: 11px; }\n"
        ".bad-rem { font-size: 0.7rem; }\n"
        ".bad-em { font-size: 0.68em; }\n",
        encoding="utf-8",
    )
    (studio / "Sample.tsx").write_text(
        "export const Sample = ({ size, compact }: { size: number; compact: boolean }) => (\n"
        "  <div>\n"
        "    <span style={{ fontSize: size * 0.26 }} />\n"
        "    <span style={{ fontSize: '0.75rem' }} />\n"
        "    <span style={{ fontSize: 12 }} />\n"
        "    <span style={{ fontSize: '0.7rem' }} />\n"
        "    <span style={{ fontSize: compact ? 10 : 12 }} />\n"
        "  </div>\n"
        ");\n",
        encoding="utf-8",
    )

    css_violations = find_small_font_sizes_in_css(studio, root=tmp_path)
    tsx_violations = find_small_inline_font_sizes_in_tsx(studio, root=tmp_path)

    assert css_violations == [
        {"file": "studio/Sample.css", "line": 5, "value": "11px"},
        {"file": "studio/Sample.css", "line": 6, "value": "0.7rem"},
        {"file": "studio/Sample.css", "line": 7, "value": "0.68em"},
    ]
    assert tsx_violations == [
        {"file": "studio/Sample.tsx", "line": 6, "value": "0.7rem"},
        {"file": "studio/Sample.tsx", "line": 7, "value": "10 (px)"},
    ]


def test_studio_tsx_has_no_forbidden_classes_or_pill_buttons() -> None:
    """Studio TSX files must not use bg-light, btn-outline-danger, btn-outline-secondary, text-uppercase or rounded-pill on buttons."""
    assert STUDIO_DIR.is_dir(), f"Studio directory not found: {STUDIO_DIR}"
    violations = find_forbidden_tsx_classes(STUDIO_DIR)
    assert not violations, (
        "Clases Bootstrap prohibidas o botones en píldora en Studio (guía §5, §7, §8):\n"
        + "\n".join(f"  - {v['file']}:{v['line']} -> {v['token']}" for v in violations)
    )


def test_studio_css_and_inline_font_sizes_at_least_12px() -> None:
    """Studio CSS and inline TSX font sizes must be at least 12px (0.75rem / 0.75em)."""
    assert STUDIO_DIR.is_dir(), f"Studio directory not found: {STUDIO_DIR}"
    css_violations = find_small_font_sizes_in_css(STUDIO_DIR)
    tsx_violations = find_small_inline_font_sizes_in_tsx(STUDIO_DIR)
    all_violations = [
        f"  - {v['file']}:{v['line']} -> {v['value']}" for v in (*css_violations, *tsx_violations)
    ]
    assert not all_violations, (
        "Tamaños de letra por debajo de 12 px en Studio (guía §7):\n" + "\n".join(all_violations)
    )
