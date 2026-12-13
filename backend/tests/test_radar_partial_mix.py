"""
Tests desde spec ("Aprobar una recomendación", AD-18) con adversarial-tests (tarea 6.13):
- Aprobar una recomendación de estrategia con un patch parcial de `content_type_mix`
  (p. ej. `{"reel": 3}` sobre una cuenta con `{"post": 1, "reel": 2, "carousel": 2}`)
  conserva los formatos que el patch no incluye, sin borrarlos ni ponerlos a 0.
- `previous_value` guarda la mezcla completa previa de la cuenta y `revert-auto-tuning`
  restaura la mezcla completa exacta.
- Si la cuenta cambió después de aplicar el patch parcial, `revert-auto-tuning` devuelve 409.
"""

from datetime import timedelta

from tests.test_radar_recommendations import NOW, client, db  # noqa: F401 (fixtures)


def test_approve_partial_content_type_mix_patch_preserves_unmentioned_formats_and_reverts_full_mix(
    client,  # noqa: F811
    db,  # noqa: F811
) -> None:
    original_mix = {"post": 1, "reel": 2, "carousel": 2}
    db.store["instagram_accounts"][0]["content_type_mix"] = dict(original_mix)

    db.store["account_performance_insights"].append(
        {
            "id": 613,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "subir-reels-a-3-parcial",
            "title": "Subir Reels a 3 por semana",
            "status": "pending",
            "category": "formatos",
            "action": {"type": "strategy", "patch": {"content_type_mix": {"reel": 3}}},
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )

    # 1. Aprobar el patch parcial {"reel": 3}
    resp = client.post("/api/workshops/radar/recommendations/613/approve")
    assert resp.status_code == 200

    # Debe conservar post: 1 y carousel: 2 además de actualizar reel: 3
    expected_merged_mix = {"post": 1, "reel": 3, "carousel": 2}
    assert db.store["instagram_accounts"][0]["content_type_mix"] == expected_merged_mix

    # La decisión registrada debe guardar la mezcla completa previa y el valor efectivo aplicado
    decision = next(
        d
        for d in db.store["agent_decisions"]
        if d.get("account_id") == 1 and d.get("status") == "auto_applied"
    )
    assert decision["previous_value"] == {"content_type_mix": original_mix}

    # 2. Revertir restaura la mezcla completa original {"post": 1, "reel": 2, "carousel": 2}
    rev_resp = client.post(f"/api/agent/decisions/{decision['id']}/revert-auto-tuning")
    assert rev_resp.status_code == 200
    assert rev_resp.json()["reverted"] is True
    assert rev_resp.json()["restored_value"] == original_mix
    assert db.store["instagram_accounts"][0]["content_type_mix"] == original_mix
    assert decision["status"] == "overridden"


def test_approve_partial_content_type_mix_with_two_formats_preserves_remaining_formats(
    client,  # noqa: F811
    db,  # noqa: F811
) -> None:
    original_mix = {"post": 1, "reel": 2, "carousel": 2, "story": 1}
    db.store["instagram_accounts"][0]["content_type_mix"] = dict(original_mix)

    db.store["account_performance_insights"].append(
        {
            "id": 614,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "ajustar-reel-y-carousel-parcial",
            "title": "Priorizar Reels y Carruseles",
            "status": "pending",
            "category": "formatos",
            "action": {
                "type": "strategy",
                "patch": {"content_type_mix": {"reel": 4, "carousel": 3}},
            },
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )

    resp = client.post("/api/workshops/radar/recommendations/614/approve")
    assert resp.status_code == 200

    assert db.store["instagram_accounts"][0]["content_type_mix"] == {
        "post": 1,
        "reel": 4,
        "carousel": 3,
        "story": 1,
    }


def test_revert_partial_content_type_mix_returns_409_if_account_mix_changed_afterwards(
    client,  # noqa: F811
    db,  # noqa: F811
) -> None:
    original_mix = {"post": 1, "reel": 2, "carousel": 2}
    db.store["instagram_accounts"][0]["content_type_mix"] = dict(original_mix)

    db.store["account_performance_insights"].append(
        {
            "id": 615,
            "account_id": 1,
            "insight_type": "algorithm_directive",
            "insight_key": "subir-reels-conflicto-posterior",
            "title": "Subir Reels a 3",
            "status": "pending",
            "category": "formatos",
            "action": {"type": "strategy", "patch": {"content_type_mix": {"reel": 3}}},
            "expires_at": (NOW + timedelta(days=14)).isoformat(),
        }
    )

    resp = client.post("/api/workshops/radar/recommendations/615/approve")
    assert resp.status_code == 200
    assert db.store["instagram_accounts"][0]["content_type_mix"] == {
        "post": 1,
        "reel": 3,
        "carousel": 2,
    }
    decision = next(
        d
        for d in db.store["agent_decisions"]
        if d.get("account_id") == 1 and d.get("status") == "auto_applied"
    )

    # El usuario cambia post manualmente después del ajuste
    db.store["instagram_accounts"][0]["content_type_mix"] = {"post": 2, "reel": 3, "carousel": 2}

    rev_resp = client.post(f"/api/agent/decisions/{decision['id']}/revert-auto-tuning")
    assert rev_resp.status_code == 409
    assert db.store["instagram_accounts"][0]["content_type_mix"] == {
        "post": 2,
        "reel": 3,
        "carousel": 2,
    }
