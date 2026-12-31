"""
Hermes Workshop Review Slot Service:
Lógica de dominio para la Sala de Revisión del Editorial:
- Recorte de imagen de feed (vista previa y persistencia en Storage)
- Descarte de slots y borradores asociados (idempotente)
- Limpieza de incidencias de tamaño de feed en el subpaso de control
"""

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional, Tuple

from database.supabase_client import get_supabase_admin_client
from services.carousel_children import save_slides_children
from services.post_media import (
    INSTAGRAM_IMAGE_MAX_BYTES,
    STORAGE_BUCKET,
    apply_slot_image,
    create_crop_preview,
    crop_to_feed,
    open_image,
    remove_deleted_post_crops,
    to_jpeg,
)
from services.telegram_service import TelegramService

logger = logging.getLogger(__name__)


class SlotNotFound(Exception):
    """El recurso (propuesta, slot, post o imagen) no fue encontrado."""

    pass


class SlotConflict(Exception):
    """Conflicto con el estado actual del post (ej. scheduled o published)."""

    pass


class SlotBadRequest(Exception):
    """Petición inválida (ej. formato de post no compatible con recorte al feed)."""

    pass


class DatabaseError(Exception):
    """Fallo en la persistencia con la base de datos."""

    pass


def _get_proposal_and_slots(
    client: Any, proposal_id: str
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    client = client or get_supabase_admin_client()
    res = client.table("content_proposals").select("*").eq("id", proposal_id).execute()
    if res and res.data:
        proposal = res.data[0]
        slots = proposal.get("slots")
        if slots is not None:
            return proposal, list(slots)
    raise SlotNotFound("Propuesta no encontrada")


def _validate_crop_target(post: Dict[str, Any], slot: Dict[str, Any]) -> None:
    """Verifica que el post sea un draft de feed apto para recorte (post/carousel)."""
    post_format = (
        post.get("content_format") or post.get("post_type") or slot.get("post_type") or "post"
    )
    if str(post_format).lower() in ("story", "reel"):
        raise SlotBadRequest(f"Solo se pueden recortar posts de feed (recibido {post_format})")

    status = post.get("status") or "draft"
    if status in ("scheduled", "published") or status != "draft":
        raise SlotConflict(f"El post no está en borrador (estado: {status})")


async def _apply_crop(original_img: bytes, anchor: float) -> bytes:
    cropped = await asyncio.to_thread(crop_to_feed, original_img, anchor)
    if cropped is None:
        cropped = await asyncio.to_thread(
            to_jpeg, open_image(original_img), INSTAGRAM_IMAGE_MAX_BYTES
        )
    return cropped


async def _upload_crop_to_storage(client: Any, storage_path: str, cropped_bytes: bytes) -> str:
    def _sync() -> str:
        storage = client.storage.from_(STORAGE_BUCKET)
        storage.upload(
            storage_path, cropped_bytes, {"content-type": "image/jpeg", "upsert": "true"}
        )
        return storage.get_public_url(storage_path)

    return await asyncio.to_thread(_sync)


def _save_slides(client: Any, post: Dict[str, Any], content_structure: Dict[str, Any]) -> None:
    """Guarda las láminas y rehace `carousel_children` (AD-20), que queda vacía si falla. Siempre
    se rehace: la ruta de la lámina es fija y la foto cambia sin cambiar la URL. La lista de una
    pieza publicada no se toca."""
    fields: Dict[str, Any] = {"content_structure": content_structure}
    refresh = post.get("status") != "published"
    if refresh:
        fields["carousel_children"] = None
    client.table("posts").update(fields).eq("id", post["id"]).execute()
    if refresh:
        save_slides_children(client, {**post, **fields})


async def get_crop_preview(
    client: Any,
    session_id: str,
    proposal_id: str,
    post_id: int,
    anchor: float = 0.5,
    user_id: Optional[str] = None,
    slide_index: Optional[int] = None,
) -> bytes:
    """Genera la vista previa en JPEG del recorte con la proporción del feed y el anchor dado."""
    client = client or get_supabase_admin_client()
    post_res = await asyncio.to_thread(client.table("posts").select("*").eq("id", post_id).execute)
    if not post_res or not post_res.data:
        raise SlotNotFound("Post no encontrado")
    post = post_res.data[0]
    if user_id is not None and str(post.get("user_id") or "") != str(user_id):
        raise SlotNotFound("Post no encontrado")

    if slide_index is not None:
        slides = (post.get("content_structure") or {}).get("slides")
        if not isinstance(slides, list) or slide_index < 0 or slide_index >= len(slides):
            raise SlotBadRequest(f"slide_index {slide_index} fuera de rango")
        target_slide = slides[slide_index]
        image_id = (
            target_slide.get("drive_file_id")
            or target_slide.get("image_id")
            or target_slide.get("source_drive_id")
            or post.get("drive_file_id")
        )
    else:
        _, slots = await asyncio.to_thread(_get_proposal_and_slots, client, proposal_id)
        slot = next((s for s in slots if s.get("post_id") == post_id), None)
        if not slot:
            raise SlotNotFound("Post no encontrado en la propuesta")
        _validate_crop_target(post, slot)
        image_id = (
            slot.get("image_id")
            or slot.get("source_drive_id")
            or slot.get("drive_file_id")
            or post.get("drive_file_id")
        )

    if not image_id:
        raise SlotNotFound("El post no tiene foto de Drive asociada")

    user_str = str(user_id or post.get("user_id") or "")
    original_img = await TelegramService()._download_drive_image(user_str, image_id)
    if not original_img:
        raise SlotNotFound("No se pudo descargar la imagen original")

    return await asyncio.to_thread(create_crop_preview, original_img, anchor)


async def crop_post(
    client: Any,
    session_id: str,
    proposal_id: str,
    post_id: int,
    anchor: float = 0.5,
    user_id: Optional[str] = None,
    slide_index: Optional[int] = None,
) -> Dict[str, str]:
    """Aplica el recorte al post, lo sube a Storage, actualiza post/slot y limpia la incidencia de control."""
    client = client or get_supabase_admin_client()

    post_res = await asyncio.to_thread(client.table("posts").select("*").eq("id", post_id).execute)
    if not post_res or not post_res.data:
        raise SlotNotFound("Post no encontrado")
    post = post_res.data[0]
    if user_id is not None and str(post.get("user_id") or "") != str(user_id):
        raise SlotNotFound("Post no encontrado")

    if slide_index is not None:
        slides = (post.get("content_structure") or {}).get("slides")
        if not isinstance(slides, list) or slide_index < 0 or slide_index >= len(slides):
            raise SlotBadRequest(f"slide_index {slide_index} fuera de rango")

        target_slide = slides[slide_index]
        image_id = (
            target_slide.get("drive_file_id")
            or target_slide.get("image_id")
            or target_slide.get("source_drive_id")
            or post.get("drive_file_id")
        )
        user_str = str(user_id or post.get("user_id") or "")
        if not image_id:
            raise SlotNotFound(
                f"La lámina {slide_index + 1} no tiene foto original de Drive para recortar"
            )
        original_img = await TelegramService()._download_drive_image(user_str, image_id)
        if not original_img:
            raise SlotNotFound(
                f"No se pudo descargar la foto original de la lámina {slide_index + 1}"
            )

        cropped = await _apply_crop(original_img, anchor)
        storage_path = f"posts/{post_id}/slide_{slide_index}.jpg"
        media_url = await _upload_crop_to_storage(client, storage_path, cropped)

        target_slide["media_url"] = media_url
        target_slide["crop_anchor"] = anchor
        content_structure = post.get("content_structure") or {}
        content_structure["slides"] = slides
        await asyncio.to_thread(_save_slides, client, post, content_structure)
        return {"media_url": media_url}

    _, slots = await asyncio.to_thread(_get_proposal_and_slots, client, proposal_id)
    slot_index = next((i for i, s in enumerate(slots) if s.get("post_id") == post_id), None)
    if slot_index is None:
        raise SlotNotFound("Post no encontrado en la propuesta")

    slot = slots[slot_index]
    _validate_crop_target(post, slot)

    image_id = (
        slot.get("image_id")
        or slot.get("source_drive_id")
        or slot.get("drive_file_id")
        or post.get("drive_file_id")
    )
    if not image_id:
        raise SlotNotFound("El post no tiene foto de Drive asociada")

    user_str = str(user_id or post.get("user_id") or "")
    original_img = await TelegramService()._download_drive_image(user_str, image_id)
    if not original_img:
        raise SlotNotFound("No se pudo descargar la imagen original")

    cropped = await _apply_crop(original_img, anchor)

    # La descarga tarda segundos: otra pieza pudo descartarse o este post borrarse mientras tanto.
    # Se relee antes de escribir para no restaurar slots descartados.
    _, slots = await asyncio.to_thread(_get_proposal_and_slots, client, proposal_id)
    slot_index = next((i for i, s in enumerate(slots) if s.get("post_id") == post_id), None)
    if slot_index is None:
        raise SlotNotFound("Post no encontrado en la propuesta")
    post_res = await asyncio.to_thread(client.table("posts").select("*").eq("id", post_id).execute)
    if not post_res or not post_res.data:
        raise SlotNotFound("Post no encontrado")

    media_url = await asyncio.to_thread(
        apply_slot_image, client, proposal_id, slot_index, slots, post_id, cropped
    )

    await asyncio.to_thread(clean_control_size_issue, client, session_id, post_id)
    await asyncio.to_thread(refresh_review_issues, client, session_id)

    return {"media_url": media_url}


async def set_slide_image(
    client: Any, post_id: int, slide_index: int, image_bytes: bytes, *, user_id: Optional[str]
) -> str:
    """Sustituye la imagen de una lámina por una ya recortada (JPEG listo para Instagram), sin tocar
    la portada ni las demás láminas. Ruta fija por post y lámina (idempotente, como `crop_post`)."""
    client = client or get_supabase_admin_client()
    post_res = await asyncio.to_thread(client.table("posts").select("*").eq("id", post_id).execute)
    if not post_res or not post_res.data:
        raise SlotNotFound("Post no encontrado")
    post = post_res.data[0]
    if not user_id or str(post.get("user_id") or "") != str(user_id):
        raise SlotNotFound("Post no encontrado")
    content_structure = post.get("content_structure") or {}
    slides = content_structure.get("slides")
    if (
        not isinstance(slides, list)
        or not 0 <= slide_index < len(slides)
        or not isinstance(slides[slide_index], dict)
    ):
        raise SlotBadRequest(f"slide_index {slide_index} fuera de rango")

    media_url = await _upload_crop_to_storage(
        client, f"posts/{post_id}/slide_{slide_index}.jpg", image_bytes
    )
    slides[slide_index]["media_url"] = media_url
    content_structure["slides"] = slides
    await asyncio.to_thread(_save_slides, client, post, content_structure)
    return media_url


def _remove_post_control_issues(client: Any, session_id: str, post_id: int) -> None:
    """Quita del subpaso de control la pieza descartada y sus incidencias ("Post <id>: ...")."""
    res = (
        client.table("workshop_substeps")
        .select("*")
        .eq("session_id", session_id)
        .eq("step_key", "control")
        .execute()
    )
    if not (res and res.data):
        return
    substep = res.data[0]
    payload = substep.get("payload") or {}
    pieces = payload.get("pieces") or []
    issues = payload.get("issues") or []
    new_pieces = [p for p in pieces if p.get("post_id") != post_id]
    new_issues = [i for i in issues if not str(i).startswith(f"Post {post_id}:")]
    if len(new_pieces) != len(pieces) or len(new_issues) != len(issues):
        payload["pieces"] = new_pieces
        payload["issues"] = new_issues
        client.table("workshop_substeps").update({"payload": payload}).eq(
            "id", substep["id"]
        ).execute()


def set_piece_approval(
    client: Any, session_id: str, post_id: int, approved: bool
) -> Dict[str, List[int]]:
    """Marca o desmarca una pieza como aprobada en `metadata.review_approved` (idempotente).
    No cambia el estado de la sesión ni de la propuesta: eso lo hace "Aprobar y pasar a Destino"."""
    client = client or get_supabase_admin_client()
    sess_res = client.table("workshop_sessions").select("*").eq("id", session_id).execute()
    if not (sess_res and sess_res.data):
        raise SlotNotFound("Sesión no encontrada")
    session = sess_res.data[0]
    if session.get("status") != "review":
        raise SlotConflict("La sesión no está en revisión")
    metadata = session.get("metadata") or {}
    proposal_id = metadata.get("proposal_id")
    if not proposal_id:
        raise SlotNotFound("Propuesta no encontrada")
    _, slots = _get_proposal_and_slots(client, proposal_id)
    if not any(s.get("post_id") == post_id for s in slots):
        raise SlotNotFound("Post no encontrado en la propuesta")

    current = list(metadata.get("review_approved") or [])
    updated = [pid for pid in current if pid != post_id] + ([post_id] if approved else [])
    if updated != current:
        client.table("workshop_sessions").update(
            {"metadata": {**metadata, "review_approved": updated}}
        ).eq("id", session_id).execute()
    return {"review_approved": updated}


def _forget_piece_approval(client: Any, session_id: str, post_id: int) -> None:
    sess_res = client.table("workshop_sessions").select("*").eq("id", session_id).execute()
    if not (sess_res and sess_res.data):
        return
    metadata = sess_res.data[0].get("metadata") or {}
    approved = metadata.get("review_approved") or []
    if post_id in approved:
        remaining = [pid for pid in approved if pid != post_id]
        client.table("workshop_sessions").update(
            {"metadata": {**metadata, "review_approved": remaining}}
        ).eq("id", session_id).execute()


def refresh_review_issues(client: Any, session_id: str) -> None:
    """Recalcula `metadata.review_issues` de la sesión desde las incidencias de sus subpasos,
    igual que al terminar la Fabricación (resumen del cajón)."""
    sess_res = client.table("workshop_sessions").select("*").eq("id", session_id).execute()
    if not (sess_res and sess_res.data):
        return
    session = sess_res.data[0]
    metadata = session.get("metadata") or {}
    sub_res = (
        client.table("workshop_substeps")
        .select("*")
        .eq("session_id", session_id)
        .order("position")
        .execute()
    )
    issues = [i for s in (sub_res.data or []) for i in (s.get("payload") or {}).get("issues") or []]
    if metadata.get("review_issues") == issues:
        return
    client.table("workshop_sessions").update(
        {"metadata": {**metadata, "review_issues": issues}}
    ).eq("id", session_id).execute()


def clean_control_size_issue(client: Any, session_id: str, post_id: int) -> None:
    """Elimina la advertencia 'no cabe en el feed' del subpaso de control para el post dado."""
    client = client or get_supabase_admin_client()
    res = (
        client.table("workshop_substeps")
        .select("*")
        .eq("session_id", session_id)
        .eq("step_key", "control")
        .execute()
    )
    if res and res.data:
        substep = res.data[0]
        payload = substep.get("payload") or {}
        changed = False
        pieces = payload.get("pieces") or []
        for p in pieces:
            if p.get("post_id") == post_id:
                orig_issues = p.get("issues") or []
                new_issues = [i for i in orig_issues if "no cabe en el feed" not in str(i).lower()]
                if len(new_issues) != len(orig_issues):
                    p["issues"] = new_issues
                    changed = True
        issues = payload.get("issues") or []
        new_global_issues = [
            i
            for i in issues
            if not (
                str(i).startswith(f"Post {post_id}:") and "no cabe en el feed" in str(i).lower()
            )
        ]
        if len(new_global_issues) != len(issues):
            payload["issues"] = new_global_issues
            changed = True
        if changed:
            client.table("workshop_substeps").update({"payload": payload}).eq(
                "id", substep["id"]
            ).execute()


def discard_post_slot(
    client: Any,
    session_id: str,
    proposal_id: str,
    post_id: int,
) -> Dict[str, int]:
    """
    Elimina un post de la propuesta y su borrador asociado de forma idempotente.
    Si ya no está en la propuesta pero pertenecía a produce/sesión, limpia produce y retorna 200.
    Si no quedan slots en la propuesta, la marca como rejected.
    """
    client = client or get_supabase_admin_client()
    proposal, slots = _get_proposal_and_slots(client, proposal_id)
    slot = next((s for s in slots if s.get("post_id") == post_id), None)

    # Comprobar si pertenecía al subpaso de producción o ya fue descartado
    produce_res = (
        client.table("workshop_substeps")
        .select("*")
        .eq("session_id", session_id)
        .eq("step_key", "produce")
        .execute()
    )
    produce_substep = produce_res.data[0] if (produce_res and produce_res.data) else None
    produce_payload = (produce_substep.get("payload") or {}) if produce_substep else {}
    produce_post_ids = produce_payload.get("post_ids") or []
    produce_slots = produce_payload.get("slots") or []
    discarded_pids = produce_payload.get("discarded_post_ids") or []

    in_produce = (
        post_id in produce_post_ids
        or post_id in discarded_pids
        or any(s.get("post_id") == post_id for s in produce_slots)
    )

    if not slot and not in_produce:
        raise SlotNotFound("Post no encontrado en la propuesta")

    # Invariante: solo se borra de posts si su status es 'draft'
    deleted = client.table("posts").delete().eq("id", post_id).eq("status", "draft").execute()
    remove_deleted_post_crops(client, proposal_id, slots, (deleted.data if deleted else None) or [])

    remaining_slots = slots
    if slot:
        remaining_slots = [s for s in slots if s.get("post_id") != post_id]
        proposal["slots"] = remaining_slots
        now_iso = datetime.now(timezone.utc).isoformat()

        try:
            if len(remaining_slots) == 0:
                proposal["status"] = "rejected"
                client.table("content_proposals").update(
                    {
                        "slots": remaining_slots,
                        "status": "rejected",
                        "resolved_at": now_iso,
                    }
                ).eq("id", proposal_id).execute()
            else:
                client.table("content_proposals").update({"slots": remaining_slots}).eq(
                    "id", proposal_id
                ).execute()
        except Exception as e:
            logger.exception(
                "Error al actualizar la propuesta al descartar post %s: %s", post_id, e
            )
            raise DatabaseError("Error al actualizar la propuesta") from e

    # Quitar el slot y post_id también del payload produce de forma idempotente
    if produce_substep:
        try:
            orig_slots = produce_payload.get("slots") or []
            new_slots = [s for s in orig_slots if s.get("post_id") != post_id]
            orig_post_ids = produce_payload.get("post_ids") or []
            new_post_ids = [pid for pid in orig_post_ids if pid != post_id]
            if "discarded_post_ids" not in produce_payload:
                produce_payload["discarded_post_ids"] = []
            if post_id not in produce_payload["discarded_post_ids"]:
                produce_payload["discarded_post_ids"].append(post_id)
            produce_payload["slots"] = new_slots
            produce_payload["post_ids"] = new_post_ids
            client.table("workshop_substeps").update({"payload": produce_payload}).eq(
                "id", produce_substep["id"]
            ).execute()
        except Exception as e:
            logger.exception(
                "Error al actualizar payload produce al descartar post %s: %s", post_id, e
            )
            raise DatabaseError("Error al actualizar el subpaso de producción") from e

    try:
        _remove_post_control_issues(client, session_id, post_id)
        _forget_piece_approval(client, session_id, post_id)
        refresh_review_issues(client, session_id)
    except Exception as e:
        logger.exception("Error al actualizar la sesión al descartar post %s: %s", post_id, e)
        raise DatabaseError("Error al actualizar la sesión") from e

    return {"remaining_slots": len(remaining_slots)}
