"""Contexto exacto de cada decisión del agente (guia-estilo-billy, bloque K).

Cada texto distinto que se envía al agente se guarda una sola vez por cuenta y grupo
(`decision_context_blocks`); la decisión solo apunta a sus ids (`context_refs`). Así la
Mente puede enseñar el texto exacto que recibió cada decisión, aunque la regla, la lección
o el perfil cambien después.

Este módulo no importa `memory` ni `prompts` al cargarse (los dos dependen de él).
"""

import hashlib
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

GROUPS = ("perfil", "campana", "invest", "leccion", "correccion", "limite", "material")
THUMBNAIL_SIZE = 160


@dataclass
class ContextBlock:
    group: str
    title: str
    text: str
    source_kind: Optional[str] = None
    source_id: Optional[str] = None
    # Etiqueta corta para las reglas (`Tone`, `Format`…): `applied_rule_labels`
    label: Optional[str] = None


def block_hash(block: ContextBlock) -> str:
    return hashlib.sha256(
        f"{block.group}|{block.source_id or ''}|{block.text}".encode("utf-8")
    ).hexdigest()


def store_blocks(db: Any, account_id: int, blocks: Iterable[ContextBlock]) -> Dict[str, List[Any]]:
    """Guarda cada bloque (upsert por cuenta + grupo + hash del texto) y devuelve los ids por
    grupo, sin repetir. Un texto editado es una fila nueva: las decisiones antiguas siguen
    apuntando al texto que recibieron."""
    refs: Dict[str, List[Any]] = {}
    seen: Dict[Tuple[str, str], Any] = {}
    for block in blocks:
        if block.group not in GROUPS or not str(block.text or "").strip():
            continue
        digest = block_hash(block)
        key = (block.group, digest)
        if key not in seen:
            row = (
                db.table("decision_context_blocks")
                .upsert(
                    {
                        "account_id": account_id,
                        "group": block.group,
                        "source_kind": block.source_kind,
                        "source_id": block.source_id,
                        "title": block.title,
                        "text": block.text,
                        "text_hash": digest,
                    },
                    on_conflict="account_id,group,text_hash",
                )
                .execute()
            )
            seen[key] = row.data[0]["id"] if row.data else None
        block_id = seen[key]
        if block_id is not None and block_id not in refs.setdefault(block.group, []):
            refs[block.group].append(block_id)
    return {group: ids for group, ids in refs.items() if ids}


def _as_id(value: Optional[str]) -> Any:
    return int(value) if value is not None and str(value).isdigit() else value


def declared_rules(blocks: Iterable[ContextBlock]) -> Tuple[List[Any], List[str]]:
    """`applied_rule_ids` y `applied_rule_labels` solo de las correcciones declaradas."""
    rules = [b for b in blocks if b.group == "correccion"]
    ids = [
        int(b.source_id) for b in rules if b.source_id is not None and str(b.source_id).isdigit()
    ]
    labels = list(dict.fromkeys(b.label for b in rules if b.label))
    return ids, labels


def declared_influences(blocks: Iterable[ContextBlock]) -> Dict[str, List[Dict[str, Any]]]:
    """`tool_args.influences` solo de las lecciones e investigaciones declaradas."""
    influences = {
        "lessons": [
            {"id": _as_id(b.source_id), "title": b.title} for b in blocks if b.group == "leccion"
        ],
        "directives": [
            {"id": _as_id(b.source_id), "title": b.title} for b in blocks if b.group == "invest"
        ],
    }
    return {k: v for k, v in influences.items() if v}


# --- Constructores de bloques (reutilizan lo que ya envían los prompts) ---


def profile_block(text: str, title: str = "Perfil de la cuenta") -> ContextBlock:
    return ContextBlock("perfil", title, text, "profile")


def campaign_block(
    text: str, campaign_id: Optional[str] = None, title: str = "Campaña del mes"
) -> ContextBlock:
    return ContextBlock(
        "campana", title, text, "campaign", str(campaign_id) if campaign_id else None
    )


def lesson_blocks(rows: Iterable[Dict[str, Any]]) -> List[ContextBlock]:
    return [
        ContextBlock(
            "leccion",
            str(r["title"]),
            f"{r['title']}. {r.get('summary') or ''} (confianza {float(r.get('confidence_score') or 0):.1f})".rstrip(),
            "performance_insight",
            str(r["id"]) if r.get("id") is not None else None,
        )
        for r in rows
        if r.get("title")
    ]


def directive_blocks(rows: Iterable[Dict[str, Any]]) -> List[ContextBlock]:
    return [
        ContextBlock(
            "invest",
            str(r["title"]),
            f"- {r['title']}",
            "algorithm_directive",
            str(r["id"]) if r.get("id") is not None else None,
        )
        for r in rows
        if r.get("title")
    ]


def rule_blocks(rows: Iterable[Dict[str, Any]]) -> List[ContextBlock]:
    return [
        ContextBlock(
            "correccion",
            str(r["rule_text"]),
            str(r["rule_text"]),
            "brand_rule",
            str(r["id"]) if r.get("id") is not None else None,
            (str(r["rule_type"]).replace("_", " ").title() if r.get("rule_type") else None),
        )
        for r in rows
        if r.get("rule_text")
    ]


def limit_block(banned: Iterable[Any], fixed_rules: str) -> ContextBlock:
    banned_list = [str(b) for b in banned if b]
    parts = []
    if banned_list:
        parts.append(f"Frases vetadas (no las uses nunca): {', '.join(banned_list)}.")
    parts.append(fixed_rules)
    return ContextBlock("limite", "Límites de la cuenta", "\n".join(parts), "guardrail")


def material_block(title: str, text: str) -> ContextBlock:
    return ContextBlock("material", title, text, "input")


def factory_voice_blocks(
    account_id: int, account: Dict[str, Any], include_pillars: str
) -> Tuple[str, List[ContextBlock]]:
    """Voz de marca de Reacción Rápida, Stories y Reciclaje: el texto que se añade al prompt
    y sus bloques `perfil`, `campana` (solo el modo) y `limite`. Síncrona (consulta la campaña)."""
    from services import content_formats
    from services.hermes.prompts import build_brand_voice_context

    voice = build_brand_voice_context(account, include_pillars)
    mode = content_formats.get_strategy_mode(account_id)
    blocks = [
        profile_block(voice, "Voz de marca"),
        campaign_block(f"Modo de la estrategia: {mode}.", None, "Modo de la campaña"),
        limit_block(account.get("banned_phrases") or [], content_formats._COMMON_RULES),
    ]
    return voice, blocks


# --- Miniaturas ---


def decision_thumbnail(
    user_id: str, media_url: Optional[str] = None, drive_file_id: Optional[str] = None
) -> Optional[str]:
    """Miniatura de 160 px (WebP) de la imagen de una decisión, guardada en el bucket
    `thumbnails`; devuelve su ruta o None si no hay imagen previsualizable. Best-effort: un
    fallo no impide registrar la decisión. Síncrona (descarga y sube)."""
    if not (media_url or drive_file_id) or not user_id:
        return None
    try:
        from services import media_thumbnails, thumbnail_store

        data = media_thumbnails.thumbnail_bytes(media_url, drive_file_id, user_id, THUMBNAIL_SIZE)
        if data is None:
            return None
        path = f"{user_id}/decisions/{uuid.uuid4().hex}_{THUMBNAIL_SIZE}.webp"
        thumbnail_store.upload_decision_thumbnail(path, data)
        return path
    except Exception:
        logger.warning("decision_thumbnail failed", exc_info=True)
        return None
