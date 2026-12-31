"""weekly_focus: {focus, matrix_role} se guarda como «[Rol] texto», nunca como repr."""

from mcp.supabase_server import _normalize_weekly_focus


def test_dict_value_keeps_role_as_prefix():
    raw = {"1": {"focus": "Arranque", "matrix_role": "story"}, "week_2": "Texto plano"}
    assert _normalize_weekly_focus(raw) == {"1": "[Story] Arranque", "2": "Texto plano"}


def test_dict_value_without_focus_is_empty_not_a_repr():
    out = _normalize_weekly_focus({"3": {"matrix_role": "post"}})
    assert "{" not in out.get("3", "")


def test_unknown_or_missing_role_leaves_plain_text():
    raw = {"1": {"focus": "Uno", "matrix_role": "otro"}, "2": {"focus": "Dos"}}
    assert _normalize_weekly_focus(raw) == {"1": "Uno", "2": "Dos"}


def test_role_is_not_duplicated_when_focus_already_has_prefix():
    raw = {"1": {"focus": "[Learning] Uno", "matrix_role": "learning"}}
    assert _normalize_weekly_focus(raw) == {"1": "[Learning] Uno"}
