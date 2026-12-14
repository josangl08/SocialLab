"""Necesidad semanal de material, cobertura y huecos sin foto (AD-1, AD-3). Sin I/O."""

from typing import Any, Dict, List, Optional

# El carrusel admite 2-5 fotos (prompts.py); 3 es el uso típico (AD-3 de Cambio A)
CAROUSEL_PHOTOS_ESTIMATE = 3
CAROUSEL_MIN_PHOTOS = 2
PHOTO_FORMATS = ("post", "carousel", "story")
_GAP_ORDER = ("carousel", "post", "story", "reel")


def weekly_mix(raw: Any) -> Dict[str, int]:
    """Solo los valores enteros positivos de `content_type_mix`."""
    return {k: v for k, v in (raw or {}).items() if isinstance(v, int) and v > 0}


def weekly_need(mix: Any) -> Dict[str, Any]:
    pieces = weekly_mix(mix)
    return {
        "pieces": pieces,
        "photos": pieces.get("post", 0)
        + pieces.get("story", 0)
        + pieces.get("carousel", 0) * CAROUSEL_PHOTOS_ESTIMATE,
        "videos": pieces.get("reel", 0),
    }


def coverage(
    mix: Any, free_photos: Optional[int], free_videos: Optional[int]
) -> Optional[Dict[str, Any]]:
    """None sin mix. Sin Drive (`free_*` None) no hay cifras disponibles ni de falta."""
    need = weekly_need(mix)
    if not need["pieces"]:
        return None
    return {
        "pieces": need["pieces"],
        "photos_needed": need["photos"],
        "videos_needed": need["videos"],
        "photos_available": free_photos,
        "videos_available": free_videos,
        "missing_photos": None if free_photos is None else max(0, need["photos"] - free_photos),
        "missing_videos": None if free_videos is None else max(0, need["videos"] - free_videos),
    }


def _covers(content_type: str, slot: Dict[str, Any]) -> bool:
    if str(slot.get("content_type") or "").lower() != content_type:
        return False
    # Un reel solo se da por cubierto con un vídeo
    return content_type != "reel" or str(slot.get("mime_type") or "").startswith("video/")


def plan_gaps(
    mix: Any,
    slots: List[Dict[str, Any]],
    free_photos: int,
    free_videos: int,
    shot_list: Optional[List[Dict[str, str]]] = None,
) -> List[Dict[str, Any]]:
    """Piezas del mix que ni el plan ni el material sobrante cubren."""
    pieces = weekly_mix(mix)
    gaps: List[Dict[str, Any]] = []
    for content_type in _GAP_ORDER:
        missing = pieces.get(content_type, 0) - sum(_covers(content_type, s) for s in slots)
        brief = next(
            (i.get("brief") for i in shot_list or [] if i.get("format") == content_type), None
        )
        for _ in range(missing):
            if content_type == "reel":
                if free_videos >= 1:
                    free_videos -= 1
                    continue
                needed = (0, 1)
            elif content_type == "carousel":
                if free_photos >= CAROUSEL_MIN_PHOTOS:
                    free_photos -= min(CAROUSEL_PHOTOS_ESTIMATE, free_photos)
                    continue
                needed = (CAROUSEL_PHOTOS_ESTIMATE, 0)
            else:
                if free_photos >= 1:
                    free_photos -= 1
                    continue
                needed = (1, 0)
            gaps.append(
                {
                    "content_type": content_type,
                    "photos_needed": needed[0],
                    "videos_needed": needed[1],
                    "photos_available": free_photos,
                    "brief": brief,
                }
            )
    return gaps
