"""Tests adversariales para el servicio/comando idempotente de rotación de tokens."""

import base64
import runpy
import sys
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet

from tests.fake_supabase import FakeSupabase, _Query


def _make_key(seed: bytes) -> str:
    return base64.urlsafe_b64encode(seed * 32).decode("ascii")


def _encrypt_with(key_str: str, plaintext: str) -> str:
    return Fernet(key_str.encode("ascii")).encrypt(plaintext.encode("utf-8")).decode("utf-8")


def _decrypt_with(key_str: str, ciphertext: str) -> str:
    return Fernet(key_str.encode("ascii")).decrypt(ciphertext.encode("utf-8")).decode("utf-8")


def _run_cli(client, argv_extra: list[str], monkeypatch) -> int:
    import database.supabase_client as sc

    monkeypatch.setattr(sys, "argv", ["services.token_rotation", *argv_extra])
    monkeypatch.delitem(sys.modules, "services.token_rotation", raising=False)
    with patch.object(sc, "get_supabase_admin_client", return_value=client):
        try:
            runpy.run_module("services.token_rotation", run_name="__main__")
        except SystemExit as exc:
            return int(exc.code or 0) if not isinstance(exc.code, str) else 1
    return 0


def test_rotates_old_tokens_and_preserves_current_and_empty(monkeypatch):
    from services.token_rotation import rotate_all

    old_key = _make_key(b"1")
    new_key = _make_key(b"2")
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", new_key)
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", old_key)

    ig_old = _encrypt_with(old_key, "ig-secret-old")
    ig_new = _encrypt_with(new_key, "ig-secret-new")
    drv_acc_old = _encrypt_with(old_key, "drive-access-old")
    drv_ref_old = _encrypt_with(old_key, "drive-refresh-old")
    drv_acc_new = _encrypt_with(new_key, "drive-access-new")

    db = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": 1, "long_lived_access_token": ig_old},
                {"id": 2, "long_lived_access_token": ig_new},
                {"id": 3, "long_lived_access_token": ""},
                {"id": 4, "long_lived_access_token": None},
            ],
            "drive_tokens": [
                {"id": 10, "access_token": drv_acc_old, "refresh_token": drv_ref_old},
                {"id": 11, "access_token": drv_acc_new, "refresh_token": ""},
            ],
        }
    )

    result = rotate_all(db, check=False)

    assert result["instagram_accounts.long_lived_access_token"] == {
        "rotated": 1,
        "already_current": 1,
        "undecryptable": 0,
    }
    assert result["drive_tokens.access_token"] == {
        "rotated": 1,
        "already_current": 1,
        "undecryptable": 0,
    }
    assert result["drive_tokens.refresh_token"] == {
        "rotated": 1,
        "already_current": 0,
        "undecryptable": 0,
    }

    ig_rows = db.store["instagram_accounts"]
    assert ig_rows[0]["long_lived_access_token"] != ig_old
    assert _decrypt_with(new_key, ig_rows[0]["long_lived_access_token"]) == "ig-secret-old"
    assert ig_rows[1]["long_lived_access_token"] == ig_new
    assert ig_rows[2]["long_lived_access_token"] == ""
    assert ig_rows[3]["long_lived_access_token"] is None

    drv_rows = db.store["drive_tokens"]
    assert _decrypt_with(new_key, drv_rows[0]["access_token"]) == "drive-access-old"
    assert _decrypt_with(new_key, drv_rows[0]["refresh_token"]) == "drive-refresh-old"
    assert drv_rows[1]["access_token"] == drv_acc_new
    assert drv_rows[1]["refresh_token"] == ""


def test_reencryption_is_idempotent_on_second_run(monkeypatch):
    from services.token_rotation import rotate_all

    old_key = _make_key(b"1")
    new_key = _make_key(b"2")
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", new_key)
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", old_key)

    db = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": 1, "long_lived_access_token": _encrypt_with(old_key, "ig-1")},
            ],
            "drive_tokens": [
                {
                    "id": 1,
                    "access_token": _encrypt_with(old_key, "drv-a"),
                    "refresh_token": _encrypt_with(old_key, "drv-r"),
                },
            ],
        }
    )

    first = rotate_all(db, check=False)
    assert first["instagram_accounts.long_lived_access_token"]["rotated"] == 1
    snapshot_after_first = {
        "ig": db.store["instagram_accounts"][0]["long_lived_access_token"],
        "da": db.store["drive_tokens"][0]["access_token"],
        "dr": db.store["drive_tokens"][0]["refresh_token"],
    }

    second = rotate_all(db, check=False)
    for col_counts in second.values():
        assert col_counts["rotated"] == 0
        assert col_counts["undecryptable"] == 0

    assert (
        db.store["instagram_accounts"][0]["long_lived_access_token"] == snapshot_after_first["ig"]
    )
    assert db.store["drive_tokens"][0]["access_token"] == snapshot_after_first["da"]
    assert db.store["drive_tokens"][0]["refresh_token"] == snapshot_after_first["dr"]


def test_undecryptable_token_untouched_and_cli_exits_nonzero(monkeypatch):
    old_key = _make_key(b"1")
    new_key = _make_key(b"2")
    unknown_key = _make_key(b"9")
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", new_key)
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", old_key)

    bad_cipher = _encrypt_with(unknown_key, "lost-token")
    bad_plain = "plaintext-garbage-token"

    db = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": 1, "long_lived_access_token": bad_cipher},
                {"id": 2, "long_lived_access_token": _encrypt_with(old_key, "rotatable")},
            ],
            "drive_tokens": [
                {"id": 1, "access_token": bad_plain, "refresh_token": ""},
            ],
        }
    )

    exit_code = _run_cli(db, [], monkeypatch)

    assert exit_code != 0
    assert db.store["instagram_accounts"][0]["long_lived_access_token"] == bad_cipher
    assert db.store["drive_tokens"][0]["access_token"] == bad_plain
    # El token válido sí se rotó
    assert (
        _decrypt_with(new_key, db.store["instagram_accounts"][1]["long_lived_access_token"])
        == "rotatable"
    )


def test_check_mode_never_writes_and_reflects_pending_state(monkeypatch):
    old_key = _make_key(b"1")
    new_key = _make_key(b"2")
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", new_key)
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", old_key)

    old_cipher = _encrypt_with(old_key, "pending-rotation")
    db_pending = FakeSupabase(
        {
            "instagram_accounts": [{"id": 1, "long_lived_access_token": old_cipher}],
            "drive_tokens": [],
        }
    )

    assert _run_cli(db_pending, ["--check"], monkeypatch) != 0
    assert db_pending.store["instagram_accounts"][0]["long_lived_access_token"] == old_cipher

    db_broken = FakeSupabase(
        {
            "instagram_accounts": [{"id": 1, "long_lived_access_token": "corrupted-value"}],
            "drive_tokens": [],
        }
    )
    assert _run_cli(db_broken, ["--check"], monkeypatch) != 0
    assert db_broken.store["instagram_accounts"][0]["long_lived_access_token"] == "corrupted-value"

    db_clean = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": 1, "long_lived_access_token": _encrypt_with(new_key, "clean")}
            ],
            "drive_tokens": [{"id": 2, "access_token": "", "refresh_token": None}],
        }
    )
    assert _run_cli(db_clean, ["--check"], monkeypatch) == 0


def test_cli_output_never_prints_tokens_or_ciphertexts(monkeypatch, capsys):
    old_key = _make_key(b"1")
    new_key = _make_key(b"2")
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", new_key)
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", old_key)

    secrets_plain = ["super-secret-ig-plain", "super-secret-drive-plain"]
    old_ig = _encrypt_with(old_key, secrets_plain[0])
    old_drv = _encrypt_with(old_key, secrets_plain[1])
    bad_val = "broken-raw-secret-never-print"

    db = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": 1, "long_lived_access_token": old_ig},
                {"id": 2, "long_lived_access_token": bad_val},
            ],
            "drive_tokens": [
                {"id": 1, "access_token": old_drv, "refresh_token": ""},
            ],
        }
    )

    _run_cli(db, [], monkeypatch)
    captured = capsys.readouterr()
    combined_output = captured.out + "\n" + captured.err

    for sensitive in [*secrets_plain, old_ig, old_drv, bad_val]:
        assert sensitive not in combined_output
    new_ig = db.store["instagram_accounts"][0]["long_lived_access_token"]
    new_drv = db.store["drive_tokens"][0]["access_token"]
    assert new_ig not in combined_output
    assert new_drv not in combined_output
    assert "instagram_accounts" in combined_output
    assert "drive_tokens" in combined_output


def test_conditional_update_does_not_overwrite_concurrent_change(monkeypatch):
    from services.token_rotation import rotate_all

    old_key = _make_key(b"1")
    new_key = _make_key(b"2")
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY", new_key)
    monkeypatch.setenv("TOKENS_ENCRYPTION_KEY_PREVIOUS", old_key)

    old_cipher = _encrypt_with(old_key, "before-concurrent-edit")
    concurrent_cipher = _encrypt_with(new_key, "written-by-concurrent-oauth")

    class _ConcurrentQuery(_Query):
        def execute(self):
            if self.op == "update" and self.table == "instagram_accounts":
                # Simula otra petición que renovó el token entre la lectura y este UPDATE
                self.store["instagram_accounts"][0]["long_lived_access_token"] = concurrent_cipher
            return super().execute()

    class _ConcurrentFakeSupabase(FakeSupabase):
        def table(self, name: str) -> _Query:
            return _ConcurrentQuery(self.store, name)

    db = _ConcurrentFakeSupabase(
        {
            "instagram_accounts": [{"id": 1, "long_lived_access_token": old_cipher}],
            "drive_tokens": [],
        }
    )

    rotate_all(db, check=False)

    assert db.store["instagram_accounts"][0]["long_lived_access_token"] == concurrent_cipher
