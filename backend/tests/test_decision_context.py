"""Tests adversariales para el registro de contexto exacto de decisiones (bloque K / spec decision-context).

Cubre los puntos (a), (b), (c), (d), (e) e (i) de la tarea K1:
- (a) `record_agent_decision(context=[...])`: guarda `context_refs` solo con los bloques
  declarados; deriva `applied_rule_ids`/`applied_rule_labels` y `tool_args.influences` solo
  de lo declarado; `context=[]` no guarda reglas ni influencias; `context=None` conserva el
  comportamiento actual y deja `context_refs` en NULL.
- (b) Deduplicación e inmutabilidad en `decision_context_blocks` por `(account_id, group, text_hash)`.
- (c) `confidence_source='none'` no llama a Gemini y guarda `confidence_score=None`;
  `measured` y `model` conservan la confianza.
- (d) Matriz de la sección 5 de `mente-auditoria.md` paso a paso.
- (e) Bloque de voz de marca (`prompts.build_brand_voice_context`) e inyección en los prompts de
  `rapid_reaction.step_piece`, `stories.step_story` y `repurposing.step_repurpose`.
- (i) `thumbnail_path` al registrar decisiones con imagen vs sin imagen.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import io
import json
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

from PIL import Image
import pytest

import database.supabase_client as supabase_client_module
from services.hermes.workshops.base_workshop import WorkshopContext
from tests.fake_supabase import FakeSupabase, _Query


class _FlexQuery(_Query):
    """Query compatible con comparaciones str/int en tests con FakeSupabase."""

    def eq(self, col, val):
        if "->>" in col:
            return super().eq(col, val)

        def _match(row: Dict[str, Any]) -> bool:
            curr = row.get(col)
            if curr == val:
                return True
            if not isinstance(curr, bool) and not isinstance(val, bool):
                return str(curr) == str(val)
            return False

        self.filters.append(_match)
        return self

    def neq(self, col, val):
        def _match(row: Dict[str, Any]) -> bool:
            curr = row.get(col)
            if curr == val:
                return False
            if not isinstance(curr, bool) and not isinstance(val, bool):
                return str(curr) != str(val)
            return True

        self.filters.append(_match)
        return self


class _FakeStorageBucket:
    def __init__(self, bucket_name: str, files: Dict[str, bytes]) -> None:
        self.bucket_name = bucket_name
        self.files = files

    def upload(
        self, path: str, data: bytes, _opts: Optional[Dict[str, Any]] = None
    ) -> Dict[str, str]:
        self.files[path] = data
        return {"Key": f"{self.bucket_name}/{path}"}

    def get_public_url(self, path: str) -> str:
        return f"https://mock.storage.test/storage/v1/object/public/{self.bucket_name}/{path}"

    def create_signed_url(self, path: str, _expires_in: int = 3600) -> Dict[str, str]:
        return {
            "signedURL": f"https://mock.storage.test/storage/v1/object/sign/{self.bucket_name}/{path}"
        }

    def list(self, _path: str = "", _opts: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        return []

    def remove(self, paths: List[str]) -> None:
        for p in paths:
            self.files.pop(p, None)


class _FakeStorage:
    def __init__(self) -> None:
        self.buckets: Dict[str, Dict[str, bytes]] = {}

    def from_(self, bucket_name: str) -> _FakeStorageBucket:
        return _FakeStorageBucket(bucket_name, self.buckets.setdefault(bucket_name, {}))


class DecisionContextFakeSupabase(FakeSupabase):
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__(tables)
        self.storage = _FakeStorage()

    def table(self, name: str) -> _FlexQuery:
        return _FlexQuery(self.store, name)


def _sample_account(account_id: int = 1) -> Dict[str, Any]:
    return {
        "id": account_id,
        "user_id": "user-1",
        "username": "estudio_norte",
        "account_type": "personal",
        "caption_voice": "professional",
        "default_tone": "cercano_unico",
        "default_language": "es",
        "sector": "Arquitectura sostenible",
        "purpose": "Atraer clientes de reforma integral",
        "target_audience": "dueños de locales y viviendas urbanas",
        "style_guide": "frases directas y concretas sin tecnicismos",
        "content_pillars": ["Pilar Reforma Passivhaus", "Pilar Materiales Naturales"],
        "content_type_mix": {"post": 2, "reel": 4, "carousel": 3, "story": 1},
        "preferred_days": ["Tuesday", "Thursday"],
        "best_times": ["07:45", "21:15"],
        "hashtag_strategy": "maximum",
        "banned_phrases": ["game_changer_vetado", "sumergete_vetado"],
        "timezone": "Europe/Madrid",
        "studio_autorun": {},
    }


def _seed_db(account_id: int = 1) -> DecisionContextFakeSupabase:
    now = datetime.now(timezone.utc)
    month_start = now.date().replace(day=1).isoformat()
    return DecisionContextFakeSupabase(
        {
            "instagram_accounts": [_sample_account(account_id)],
            "monthly_campaigns": [
                {
                    "id": "camp-1",
                    "account_id": account_id,
                    "month_date": month_start,
                    "strategy_mode": "commercial_campaign",
                    "title": "Campaña Otoño Sostenible",
                    "description": "Casos de obra terminada",
                    "weekly_focus": {
                        "1": "Prueba social",
                        "2": "Materiales",
                        "3": "Ahorro térmico",
                        "4": "Cierre",
                    },
                    "milestones": [{"date": now.date().isoformat(), "event": "Puertas abiertas"}],
                    "status": "approved",
                }
            ],
            "account_brand_rules": [
                {
                    "id": 10,
                    "account_id": account_id,
                    "rule_type": "tone",
                    "rule_text": "Regla 10: usa cifras reales de obra",
                    "workshop_type": None,
                    "is_active": True,
                },
                {
                    "id": 20,
                    "account_id": account_id,
                    "rule_type": "format",
                    "rule_text": "Regla 20: carrusel de 6 láminas máximo",
                    "workshop_type": "rapid_reaction",
                    "is_active": True,
                },
            ],
            "account_performance_insights": [
                {
                    "id": 30,
                    "account_id": account_id,
                    "insight_type": "format_traction",
                    "insight_key": "reel_short",
                    "title": "Lección 30: reels cortos retienen +30%",
                    "summary": "Los reels bajo 20s obtienen mayor retención",
                    "confidence_score": 0.88,
                    "status": "approved",
                    "generated_at": now.isoformat(),
                    "expires_at": (now + timedelta(days=10)).isoformat(),
                },
                {
                    "id": 40,
                    "account_id": account_id,
                    "insight_type": "algorithm_directive",
                    "insight_key": "dir_saves",
                    "title": "Investigación 40: priorizar guardados en carruseles",
                    "summary": "Los guardados pesan el doble en alcance",
                    "action": {"type": "context"},
                    "confidence_score": 0.85,
                    "status": "approved",
                    "generated_at": now.isoformat(),
                    "expires_at": (now + timedelta(days=10)).isoformat(),
                },
            ],
            "agent_decisions": [],
            "decision_context_blocks": [],
            "workshop_sessions": [],
            "workshop_substeps": [],
            "workshop_review_comments": [],
            "content_proposals": [],
            "posts": [],
            "agent_memory": [],
        }
    )


@contextmanager
def _use_fake_supabase(db: DecisionContextFakeSupabase):
    targets = [
        "services.hermes.memory.get_supabase_admin_client",
        "services.analytics.performance_insights.get_supabase_admin_client",
        "services.hermes.prompts.get_supabase_admin_client",
        "services.content_formats.get_supabase_admin_client",
        "services.hermes.workshops.workshop_service.get_supabase_admin_client",
        "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
        "services.hermes.workshops.repurposing_workshop.get_supabase_admin_client",
        "services.hermes.workshops.editorial_workshop.get_supabase_admin_client",
        "services.hermes.workshops.radar_workshop.get_supabase_admin_client",
        "services.hermes.workshops.reference_examples.get_supabase_admin_client",
        "services.thumbnail_store.get_supabase_admin_client",
    ]
    patches = [patch(t, return_value=db) for t in targets]
    prev_admin = supabase_client_module._supabase_admin_client
    supabase_client_module._supabase_admin_client = db
    try:
        for p in patches:
            p.start()
        yield db
    finally:
        for p in reversed(patches):
            p.stop()
        supabase_client_module._supabase_admin_client = prev_admin


def _non_empty_groups(decision: Dict[str, Any]) -> set[str]:
    refs = decision.get("context_refs")
    assert isinstance(refs, dict), f"Se esperaba dict en context_refs, obtenido: {refs!r}"
    return {group for group, ids in refs.items() if ids}


def _blocks_for_group(
    db: DecisionContextFakeSupabase, decision: Dict[str, Any], group: str
) -> List[Dict[str, Any]]:
    ids = set((decision.get("context_refs") or {}).get(group) or [])
    return [b for b in db.store["decision_context_blocks"] if b.get("id") in ids]


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(120, 140, 160)).save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# (a) record_agent_decision(context=...) — captura declarada vs [] vs None
# ---------------------------------------------------------------------------


def test_record_agent_decision_with_explicit_context_stores_only_declared_refs_rules_and_influences():
    from services.hermes.decision_context import ContextBlock
    from services.hermes.memory import record_agent_decision

    db = _seed_db(1)
    blocks = [
        ContextBlock(
            group="material",
            title="Material de entrada",
            text="Tema: Reforma Passivhaus en Madrid",
            source_kind="input",
            source_id=None,
        ),
        ContextBlock(
            group="correccion",
            title="Regla 10: usa cifras reales de obra",
            text="Regla 10: usa cifras reales de obra",
            source_kind="brand_rule",
            source_id="10",
        ),
    ]

    with _use_fake_supabase(db):
        decision = record_agent_decision(
            account_id=1,
            session_id=None,
            decision_type="rapid_piece",
            tool_args={"format": "carousel"},
            rationale="Pieza generada.",
            confidence_source="none",
            workshop_type="rapid_reaction",
            context=blocks,
        )

    assert _non_empty_groups(decision) == {"material", "correccion"}
    # Regla 20, lección 30 e investigación 40 están activas en BD, pero no se declararon
    rule_ids = {str(x) for x in (decision.get("applied_rule_ids") or [])}
    assert rule_ids == {"10"}
    influences = (decision.get("tool_args") or {}).get("influences") or {}
    assert not influences.get("lessons")
    assert not influences.get("directives")


def test_record_agent_decision_with_empty_context_list_saves_no_rules_or_influences():
    from services.hermes.memory import record_agent_decision

    db = _seed_db(1)
    with _use_fake_supabase(db):
        decision = record_agent_decision(
            account_id=1,
            session_id=None,
            decision_type="rapid_extract",
            tool_args={"excerpt": "Dato clave"},
            rationale="Extracto elegido.",
            confidence_source="none",
            workshop_type="rapid_reaction",
            context=[],
        )

    assert decision.get("context_refs") == {}
    assert decision.get("applied_rule_ids") == []
    assert decision.get("applied_rule_labels") == []
    influences = (decision.get("tool_args") or {}).get("influences") or {}
    assert not influences.get("lessons")
    assert not influences.get("directives")


def test_record_agent_decision_with_context_none_preserves_legacy_behavior():
    from services.hermes.memory import record_agent_decision

    db = _seed_db(1)
    with _use_fake_supabase(db):
        decision = record_agent_decision(
            account_id=1,
            session_id=None,
            decision_type="suggest_schedule_change",
            tool_args={"suggested_best_times": ["19:00"]},
            rationale="Ajuste sugerido.",
            confidence_score=0.75,
            status="active",
            workshop_type="rapid_reaction",
            context=None,
        )

    assert decision.get("context_refs") is None
    rule_ids = {str(x) for x in (decision.get("applied_rule_ids") or [])}
    assert rule_ids == {"10", "20"}
    influences = (decision.get("tool_args") or {}).get("influences") or {}
    assert len(influences.get("lessons") or []) == 1
    assert len(influences.get("directives") or []) == 1


# ---------------------------------------------------------------------------
# (b) Deduplicación por (account_id, group, text_hash) e inmutabilidad histórica
# ---------------------------------------------------------------------------


def test_context_blocks_deduplicate_same_text_and_preserve_history_on_edit():
    from services.hermes.decision_context import ContextBlock
    from services.hermes.memory import record_agent_decision

    db = _seed_db(1)
    block_v1 = ContextBlock(
        group="correccion",
        title="Corrección de extensión",
        text="Máximo 2 frases por caption.",
        source_kind="brand_rule",
        source_id="10",
    )
    block_v2 = ContextBlock(
        group="correccion",
        title="Corrección de extensión",
        text="Máximo 3 frases por caption.",
        source_kind="brand_rule",
        source_id="10",
    )

    with _use_fake_supabase(db):
        d1 = record_agent_decision(
            account_id=1,
            session_id=None,
            decision_type="rapid_piece",
            rationale="Primera pieza.",
            confidence_source="none",
            context=[block_v1],
        )
        d2 = record_agent_decision(
            account_id=1,
            session_id=None,
            decision_type="rapid_piece",
            rationale="Segunda pieza con el mismo texto.",
            confidence_source="none",
            context=[block_v1],
        )
        assert len(db.store["decision_context_blocks"]) == 1
        assert d1["context_refs"]["correccion"] == d2["context_refs"]["correccion"]

        d3 = record_agent_decision(
            account_id=1,
            session_id=None,
            decision_type="rapid_piece",
            rationale="Tercera pieza tras editar la regla.",
            confidence_source="none",
            context=[block_v2],
        )
        assert len(db.store["decision_context_blocks"]) == 2
        id_v1 = d1["context_refs"]["correccion"][0]
        id_v2 = d3["context_refs"]["correccion"][0]
        assert id_v1 != id_v2

        by_id = {b["id"]: b for b in db.store["decision_context_blocks"]}
        assert by_id[id_v1]["text"] == "Máximo 2 frases por caption."
        assert by_id[id_v2]["text"] == "Máximo 3 frases por caption."

        # Otra cuenta con el mismo texto crea su propia fila aislada
        d_other = record_agent_decision(
            account_id=2,
            session_id=None,
            decision_type="rapid_piece",
            rationale="Otra cuenta.",
            confidence_source="none",
            context=[block_v1],
        )
        assert len(db.store["decision_context_blocks"]) == 3
        assert d_other["context_refs"]["correccion"][0] != id_v1


# ---------------------------------------------------------------------------
# (c) confidence_source ('none' | 'measured' | 'model')
# ---------------------------------------------------------------------------


def test_confidence_source_none_skips_gemini_and_stores_null_score():
    from services.hermes.memory import record_agent_decision

    db = _seed_db(1)
    with _use_fake_supabase(db), patch("services.hermes.memory.get_gemini_client") as mock_gemini:
        d1 = record_agent_decision(
            account_id=1,
            session_id=None,
            decision_type="rapid_extract",
            rationale="Extracto elegido por el llamador.",
            confidence_score=None,
            confidence_source="none",
            context=[],
        )
        d2 = record_agent_decision(
            account_id=1,
            session_id=None,
            decision_type="rapid_extract",
            rationale=None,
            confidence_score=None,
            confidence_source="none",
            context=[],
        )

    assert mock_gemini.call_count == 0
    assert d1["confidence_source"] == "none"
    assert d1["confidence_score"] is None
    assert d1["rationale"] == "Extracto elegido por el llamador."
    assert d2["confidence_source"] == "none"
    assert d2["confidence_score"] is None


def test_confidence_source_measured_and_model_keep_confidence_score():
    from services.hermes.memory import record_agent_decision

    db = _seed_db(1)
    with _use_fake_supabase(db), patch("services.hermes.memory.get_gemini_client") as mock_gemini:
        measured = record_agent_decision(
            account_id=1,
            session_id=None,
            decision_type="rapid_panel",
            rationale="Panel 8.2/10",
            confidence_score=0.82,
            confidence_source="measured",
            context=[],
        )
        model = record_agent_decision(
            account_id=1,
            session_id=None,
            decision_type="editorial_plan_slot",
            rationale="Slot planificado.",
            confidence_score=0.75,
            confidence_source="model",
            context=[],
        )

    assert mock_gemini.call_count == 0
    assert measured["confidence_source"] == "measured"
    assert measured["confidence_score"] == pytest.approx(0.82)
    assert model["confidence_source"] == "model"
    assert model["confidence_score"] == pytest.approx(0.75)


# ---------------------------------------------------------------------------
# (d) Matriz de pasos de la sección 5 de mente-auditoria.md
# ---------------------------------------------------------------------------


def _ctx_for(db: DecisionContextFakeSupabase, **payloads: Any) -> WorkshopContext:
    return WorkshopContext(
        session_id="sess-1",
        account_id=1,
        account=db.store["instagram_accounts"][0],
        trigger="manual",
        input={
            "topic": "Reforma energética en edificios antiguos",
            "source_post": "Un edificio mal aislado pierde 40% de calor.",
        },
        metadata={},
        payloads=dict(payloads),
        substep_id=1,
    )


@pytest.mark.asyncio
async def test_matrix_steps_without_context_declare_only_material_and_none_confidence():
    from services.hermes.workshops.rapid_reaction_workshop import RapidReactionWorkshop
    from services.hermes.workshops.repurposing_workshop import RepurposingWorkshop

    db = _seed_db(1)
    angles_json = json.dumps(
        {
            "angles": [
                {"format": "reel", "angle": "Ángulo reel 1"},
                {"format": "reel", "angle": "Ángulo reel 2"},
                {"format": "carousel", "angle": "Ángulo carrusel 1"},
                {"format": "carousel", "angle": "Ángulo carrusel 2"},
                {"format": "post", "angle": "Ángulo post 1"},
                {"format": "post", "angle": "Ángulo post 2"},
            ]
        }
    )

    with (
        _use_fake_supabase(db),
        patch(
            "services.hermes.workshops.rapid_reaction_workshop.generate_gemini_content",
            AsyncMock(
                side_effect=[
                    '{"excerpt": "Pierdes 40 % de energía por ventanas antiguas."}',
                    angles_json,
                ]
            ),
        ),
        patch(
            "services.hermes.workshops.repurposing_workshop.generate_gemini_content",
            AsyncMock(return_value='{"thesis": "Aislar bien reduce un 40 % la factura."}'),
        ),
    ):
        await RapidReactionWorkshop().step_extract(_ctx_for(db))
        await RapidReactionWorkshop().step_angles(
            _ctx_for(db, extract={"excerpt": "Pierdes 40 % de energía."})
        )
        await RepurposingWorkshop().step_thesis(_ctx_for(db))

    by_type = {d["decision_type"]: d for d in db.store["agent_decisions"]}
    for dec_type in ("rapid_extract", "rapid_angles", "repurposing_thesis"):
        dec = by_type[dec_type]
        assert _non_empty_groups(dec) == {"material"}, f"{dec_type} solo debe declarar material"
        assert dec.get("confidence_source") == "none"
        assert dec.get("confidence_score") is None
        assert dec.get("applied_rule_ids") == []
        assert not ((dec.get("tool_args") or {}).get("influences"))


@pytest.mark.asyncio
async def test_matrix_rapid_panel_declares_perfil_audience_sector_and_material_with_measured_confidence():
    from services.hermes.workshops.rapid_reaction_workshop import RapidReactionWorkshop

    db = _seed_db(1)
    panel_out = {
        "personas": [{"name": "Marta", "profile": "Propietaria"}],
        "opinions": [
            {
                "index": 0,
                "score": 8.0,
                "weak": False,
                "votes": [{"persona": "Marta", "score": 8.0, "comment": "Útil"}],
            },
            {"index": 1, "score": 6.5, "weak": False, "votes": []},
            {"index": 2, "score": 7.0, "weak": False, "votes": []},
        ],
    }
    angles = [
        {"format": "reel", "angle": "Ángulo reel"},
        {"format": "carousel", "angle": "Ángulo carrusel"},
        {"format": "post", "angle": "Ángulo post"},
    ]
    with (
        _use_fake_supabase(db),
        patch(
            "services.hermes.workshops.rapid_reaction_workshop.run_audience_panel",
            AsyncMock(return_value=panel_out),
        ),
    ):
        await RapidReactionWorkshop().step_panel(_ctx_for(db, angles={"angles": angles}))

    dec = db.store["agent_decisions"][0]
    assert dec["decision_type"] == "rapid_panel"
    assert _non_empty_groups(dec) == {"perfil", "material"}
    assert dec["confidence_source"] == "measured"
    assert dec["confidence_score"] == pytest.approx(0.8)
    perfil_text = "\n".join(b["text"] for b in _blocks_for_group(db, dec, "perfil"))
    assert "Arquitectura sostenible" in perfil_text
    assert "dueños de locales y viviendas urbanas" in perfil_text


@pytest.mark.asyncio
async def test_matrix_full_context_steps_declare_all_seven_groups():
    from services import content_formats
    from services.hermes.workshops.editorial_workshop import EditorialWorkshop
    from services.hermes.workshops.rapid_reaction_workshop import RapidReactionWorkshop
    from services.hermes.workshops.repurposing_workshop import RepurposingWorkshop
    from services.hermes.workshops.stories_workshop import StoriesWorkshop

    db = _seed_db(1)
    # Añadir un post publicado con métricas para que get_reference_examples devuelva un ejemplo
    published_at = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    db.store["posts"].extend(
        [
            {
                "id": 91,
                "instagram_account_id": 1,
                "status": "published",
                "is_collaboration": False,
                "post_type": "CAROUSEL_ALBUM",
                "content_format": "carousel",
                "content": "Ejemplo ganador de carrusel\nDetalle.",
                "publication_date": published_at,
                "post_performance": {"impressions": 5000},
            },
            {
                "id": 92,
                "instagram_account_id": 1,
                "status": "published",
                "is_collaboration": False,
                "post_type": "CAROUSEL_ALBUM",
                "content_format": "carousel",
                "content": "Ejemplo normal de carrusel\nDetalle.",
                "publication_date": published_at,
                "post_performance": {"impressions": 1000},
            },
            {
                "id": 93,
                "instagram_account_id": 1,
                "status": "draft",
                "content": "Caption previo",
                "post_type": "carousel",
                "drive_file_id": None,
                "media_url": None,
            },
        ]
    )
    db.store["content_proposals"].append(
        {
            "id": "prop-1",
            "account_id": 1,
            "status": "pending_approval",
            "slots": [
                {
                    "day": "Monday",
                    "post_id": 93,
                    "theme": "Ahorro térmico",
                    "caption": "Caption previo",
                }
            ],
        }
    )

    carousel_json = json.dumps(
        {
            "slides": [
                {"index": 1, "role": "cover", "text": "Portada corta"},
                {"index": 2, "role": "stake", "text": "El problema de aislar mal"},
                {"index": 3, "role": "idea", "text": "Idea 1"},
                {"index": 4, "role": "idea", "text": "Idea 2"},
                {"index": 5, "role": "recap", "text": "Resumen"},
                {"index": 6, "role": "cta", "text": "Guárdalo"},
            ],
            "caption": "Caption generado de prueba.",
        }
    )
    story_json = json.dumps(
        {
            "frames": [
                {"index": 1, "role": "warmup", "text": "Frame 1", "sticker": "poll"},
                {"index": 2, "role": "value", "text": "Frame 2", "sticker": "question"},
                {"index": 3, "role": "cta", "text": "Frame 3", "sticker": "dm_cta"},
            ]
        }
    )
    repurpose_json = json.dumps(
        {
            "reels": [],
            "carousels": [json.loads(carousel_json)],
        }
    )
    plan_slot_json = json.dumps(
        {
            "day": "Monday",
            "time": "09:00",
            "topic": "Nuevo tema",
            "pillar": "Pilar Reforma Passivhaus",
            "content_type": "carousel",
            "matrix_role": "authority",
            "drive_file_id": "df-2",
            "rationale": "Encaja con la campaña.",
            "confidence": 0.85,
        }
    )

    expected_seven = {"perfil", "campana", "leccion", "invest", "correccion", "limite", "material"}
    content_formats.clear_formats_cache()

    with (
        _use_fake_supabase(db),
        patch(
            "services.content_formats.generate_gemini_content",
            AsyncMock(side_effect=[carousel_json, story_json, repurpose_json]),
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.regenerate_slot_caption",
            AsyncMock(return_value="Caption regenerado del slot."),
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.generate_gemini_content",
            AsyncMock(return_value=plan_slot_json),
        ),
    ):
        # 1. rapid_piece
        await RapidReactionWorkshop().step_piece(
            _ctx_for(
                db,
                extract={"excerpt": "Extracto de partida"},
                panel={
                    "best": [
                        {
                            "format": "carousel",
                            "angle": "Comparativa de ventanas",
                            "panel": {"score": 8.0},
                        }
                    ],
                    "chosen": 0,
                },
            )
        )
        # 2. stories_sequence (después de step_context)
        st_ws = StoriesWorkshop()
        st_ctx = _ctx_for(db)
        st_ctx.payloads["context"] = (await st_ws.step_context(st_ctx)).payload
        await st_ws.step_story(st_ctx)
        # 3. repurposing_piece
        await RepurposingWorkshop().step_repurpose(
            _ctx_for(db, thesis={"thesis": "Aislar ahorra 40%"})
        )
        # 4. editorial_slot_caption
        ed_ws = EditorialWorkshop()
        slot_ctx = WorkshopContext(
            session_id="sess-ed",
            account_id=1,
            account=db.store["instagram_accounts"][0],
            trigger="manual",
            input={},
            metadata={"proposal_id": "prop-1"},
            payloads={
                "plan": {
                    "plan_context": {
                        "campaign": {
                            "has_campaign": True,
                            "campaign_id": "camp-1",
                            "context_text": "Campaña Otoño: foco semanal",
                        }
                    }
                }
            },
            substep_id=1,
            slot_index=0,
            regenerating=True,
        )
        await ed_ws.step_produce(slot_ctx)
        # 5. editorial_plan_slot
        plan_ctx = WorkshopContext(
            session_id="sess-ed",
            account_id=1,
            account=db.store["instagram_accounts"][0],
            trigger="manual",
            input={},
            metadata={},
            payloads={
                "plan": {
                    "slots": [{"day": "Monday", "topic": "Anterior", "drive_file_id": "df-1"}],
                    "plan_context": {
                        "campaign": {
                            "has_campaign": True,
                            "campaign_id": "camp-1",
                            "context_text": "Campaña Otoño: foco semanal",
                        },
                        "drive_files": [{"id": "df-2", "name": "obra.jpg"}],
                    },
                }
            },
            substep_id=1,
            slot_index=0,
        )
        await ed_ws.step_plan(plan_ctx)

    content_formats.clear_formats_cache()
    by_type = {d["decision_type"]: d for d in db.store["agent_decisions"]}

    for dec_type in (
        "rapid_piece",
        "stories_sequence",
        "repurposing_piece",
        "editorial_slot_caption",
    ):
        dec = by_type[dec_type]
        assert _non_empty_groups(dec) == expected_seven, f"{dec_type} debe declarar los 7 grupos"
        assert dec["confidence_source"] == "none"
        assert dec["confidence_score"] is None

    plan_dec = by_type["editorial_plan_slot"]
    assert _non_empty_groups(plan_dec) == expected_seven
    assert plan_dec["confidence_source"] == "model"
    assert plan_dec["confidence_score"] == pytest.approx(0.85)


# ---------------------------------------------------------------------------
# (e) Bloque de voz de marca y verificación en prompts reales de pasos
# ---------------------------------------------------------------------------


def test_build_brand_voice_context_includes_voice_fields_and_excludes_schedule_mix_playbooks():
    from services.hermes.prompts import build_brand_voice_context

    account = _sample_account(1)

    text_none = build_brand_voice_context(account, include_pillars="none")
    text_hint = build_brand_voice_context(account, include_pillars="hint")
    text_yes = build_brand_voice_context(account, include_pillars="yes")

    for txt in (text_none, text_hint, text_yes):
        assert "cercano_unico" in txt
        assert "profesional" in txt.lower()
        assert "dueños de locales y viviendas urbanas" in txt
        assert "frases directas y concretas sin tecnicismos" in txt
        assert "game_changer_vetado" in txt
        assert "sumergete_vetado" in txt
        # Prohibido incluir mix, días, horarios ni playbooks de hashtags
        assert "07:45" not in txt
        assert "21:15" not in txt
        assert "Tuesday" not in txt
        assert "Thursday" not in txt
        assert "reel: 4" not in txt
        assert "carousel: 3" not in txt
        assert "Publicaciones por semana" not in txt
        assert "hashtag-layering" not in txt
        assert "capas" not in txt.lower()

    assert "Pilar Reforma Passivhaus" not in text_none
    assert "Pilar Reforma Passivhaus" in text_hint
    assert "Pilar Reforma Passivhaus" in text_yes
    assert "Pilar Materiales Naturales" in text_yes


@pytest.mark.asyncio
async def test_prompts_of_rapid_piece_stories_and_repurposing_include_brand_voice_and_store_perfil_block():
    from services import content_formats
    from services.hermes.workshops.rapid_reaction_workshop import RapidReactionWorkshop
    from services.hermes.workshops.repurposing_workshop import RepurposingWorkshop
    from services.hermes.workshops.stories_workshop import StoriesWorkshop

    db = _seed_db(1)
    captured_prompts: List[str] = []

    carousel_json = json.dumps(
        {
            "slides": [
                {"index": 1, "role": "cover", "text": "Portada"},
                {"index": 2, "role": "stake", "text": "Problema"},
                {"index": 3, "role": "idea", "text": "Idea 1"},
                {"index": 4, "role": "idea", "text": "Idea 2"},
                {"index": 5, "role": "recap", "text": "Resumen"},
                {"index": 6, "role": "cta", "text": "CTA"},
            ],
            "caption": "Caption.",
        }
    )
    story_json = json.dumps(
        {
            "frames": [
                {"index": 1, "role": "warmup", "text": "F1", "sticker": "poll"},
                {"index": 2, "role": "value", "text": "F2", "sticker": "question"},
                {"index": 3, "role": "cta", "text": "F3", "sticker": "dm_cta"},
            ]
        }
    )
    repurpose_json = json.dumps({"reels": [], "carousels": [json.loads(carousel_json)]})
    responses = iter([carousel_json, story_json, repurpose_json])

    async def _fake_gemini(prompt: str, **_kw: Any) -> str:
        captured_prompts.append(prompt)
        return next(responses)

    content_formats.clear_formats_cache()
    with (
        _use_fake_supabase(db),
        patch("services.content_formats.generate_gemini_content", side_effect=_fake_gemini),
    ):
        await RapidReactionWorkshop().step_piece(
            _ctx_for(
                db,
                extract={"excerpt": "Extracto"},
                panel={
                    "best": [{"format": "carousel", "angle": "Ángulo", "panel": {"score": 8.0}}],
                    "chosen": 0,
                },
            )
        )
        st_ws = StoriesWorkshop()
        st_ctx = _ctx_for(db)
        st_ctx.payloads["context"] = (await st_ws.step_context(st_ctx)).payload
        await st_ws.step_story(st_ctx)
        await RepurposingWorkshop().step_repurpose(_ctx_for(db, thesis={"thesis": "Tesis"}))
    content_formats.clear_formats_cache()

    assert len(captured_prompts) == 3
    for prompt in captured_prompts:
        assert "cercano_unico" in prompt
        assert "dueños de locales y viviendas urbanas" in prompt
        assert "frases directas y concretas sin tecnicismos" in prompt
        assert "game_changer_vetado" in prompt
        assert "Pilar Reforma Passivhaus" in prompt
        # No debe colarse el perfil completo
        assert "07:45" not in prompt
        assert "Tuesday" not in prompt
        assert "reel: 4" not in prompt
        assert "Publicaciones por semana" not in prompt
        assert "hashtag-layering" not in prompt

    for dec in db.store["agent_decisions"]:
        perfil_blocks = _blocks_for_group(db, dec, "perfil")
        assert len(perfil_blocks) >= 1
        assert "cercano_unico" in perfil_blocks[0]["text"]


# ---------------------------------------------------------------------------
# (i) thumbnail_path al registrar decisiones con imagen vs sin imagen
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_thumbnail_path_saved_for_piece_with_image_and_null_without_image():
    from services.hermes.workshops.editorial_workshop import EditorialWorkshop
    from services.hermes.workshops.rapid_reaction_workshop import RapidReactionWorkshop

    db = _seed_db(1)
    png_bytes = _make_png_bytes()
    db.store["posts"].append(
        {
            "id": 201,
            "user_id": "user-1",
            "instagram_account_id": 1,
            "status": "draft",
            "post_type": "post",
            "content": "Texto anterior",
            "media_url": "https://cdn.example.com/foto-obra.jpg",
            "drive_file_id": None,
        }
    )
    db.store["content_proposals"].append(
        {
            "id": "prop-thumb",
            "account_id": 1,
            "status": "pending_approval",
            "slots": [
                {
                    "day": "Monday",
                    "post_id": 201,
                    "theme": "Obra nueva",
                    "caption": "Texto anterior",
                }
            ],
        }
    )

    fake_resp = MagicMock(content=png_bytes)
    fake_resp.raise_for_status = MagicMock()

    with (
        _use_fake_supabase(db),
        patch(
            "services.hermes.workshops.rapid_reaction_workshop.generate_gemini_content",
            AsyncMock(return_value='{"excerpt": "Extracto sin imagen"}'),
        ),
        patch(
            "services.hermes.workshops.editorial_workshop.regenerate_slot_caption",
            AsyncMock(return_value="Caption con foto"),
        ),
        patch("services.media_thumbnails.requests.get", return_value=fake_resp),
    ):
        await RapidReactionWorkshop().step_extract(_ctx_for(db))

        slot_ctx = WorkshopContext(
            session_id="sess-thumb",
            account_id=1,
            account=db.store["instagram_accounts"][0],
            trigger="manual",
            input={},
            metadata={"proposal_id": "prop-thumb"},
            payloads={},
            substep_id=1,
            slot_index=0,
            regenerating=True,
        )
        await EditorialWorkshop().step_produce(slot_ctx)

    by_type = {d["decision_type"]: d for d in db.store["agent_decisions"]}
    assert by_type["rapid_extract"].get("thumbnail_path") is None

    thumb_path = by_type["editorial_slot_caption"].get("thumbnail_path")
    assert isinstance(thumb_path, str) and thumb_path.endswith(".webp")
    assert thumb_path in db.storage.buckets.get("thumbnails", {})
