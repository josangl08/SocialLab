"""
Contrato común de los talleres de Hermes Studio (AD-2, AD-3).

Cada taller declara sus subpasos de Fabricación con su puerta, el modo de su Sala
de revisión y sus destinos; `workshop_service` ejecuta la línea. Un subpaso se
implementa como `async def step_<clave>(self, ctx) -> StepResult`.
"""

from dataclasses import dataclass, field
from typing import Any, ClassVar, Dict, List, Optional, Tuple, Type

import httpx
from google.genai import errors

from models.schemas import GateMode, ReviewMode, WorkshopType
from services.content_quality import lint_caption

# Control (AD-7): avisos del linter que bloquean y nota mínima del gancho
BLOCKING_LINT_CODES = {
    "HOOK_DEALBREAKER",
    "SLOP_DETECTED",
    "INVISIBLE_CHARS",
    "HASHTAGS_OVER_LIMIT",
}
MIN_HOOK_SCORE = 70
# Por debajo, una decisión de Hermes para la línea en una puerta `on_issue` (AD-3)
LOW_CONFIDENCE = 0.6


class WorkshopStepError(Exception):
    """Fallo de un subpaso con un mensaje legible para el usuario y una causa (`code`)."""

    def __init__(self, message: str, code: str = "step") -> None:
        super().__init__(message)
        self.code = code


def classify_failure(e: Exception) -> Tuple[str, str]:
    """Causa (`code`) y mensaje neutro de un fallo de subpaso (AD-11).

    Nunca devuelve `str(e)` de una excepción ajena: los detalles internos van al log."""
    if isinstance(e, WorkshopStepError):
        return e.code, str(e)
    if isinstance(e, errors.ClientError) and e.code == 429:
        return "quota", "Gemini no tiene cuota disponible ahora."
    if isinstance(e, httpx.TimeoutException):
        return "timeout", "Gemini ha tardado demasiado en responder."
    if isinstance(e, errors.ServerError):
        return "ai_unavailable", "Gemini no está disponible ahora."
    return "unexpected", "Ha fallado algo que no esperaba."


@dataclass(frozen=True)
class Substep:
    key: str
    label: str
    gate: GateMode = GateMode.AUTO


@dataclass
class WorkshopContext:
    session_id: str
    account_id: int
    account: Dict[str, Any]
    trigger: str
    input: Dict[str, Any]
    metadata: Dict[str, Any]
    # Payload de cada subpaso de la sesión, por clave (los anteriores ya fabricados)
    payloads: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    substep_id: Optional[int] = None
    # Regeneración de una sola pieza / slot y matiz del usuario (≤ 500)
    slot_index: Optional[int] = None
    custom_instructions: Optional[str] = None
    # Regeneración o reintento pedidos por el usuario: no se sirve nada cacheado
    regenerating: bool = False

    @property
    def scheduled(self) -> bool:
        return self.trigger == "scheduled"

    @property
    def language(self) -> str:
        return self.account.get("default_language") or "es"


@dataclass
class StepResult:
    payload: Dict[str, Any]
    # Incidencias legibles: paran una puerta `on_issue` y deciden la Sala de revisión
    issues: List[str] = field(default_factory=list)
    decision_ids: List[int] = field(default_factory=list)
    # Confianza de la decisión del subpaso, si la hay (< LOW_CONFIDENCE es incidencia)
    confidence: Optional[float] = None
    # Claves que se fusionan en workshop_sessions.metadata (p. ej. proposal_id)
    metadata: Dict[str, Any] = field(default_factory=dict)


class BaseWorkshop:
    TYPE: ClassVar[WorkshopType]
    SUBSTEPS: ClassVar[Tuple[Substep, ...]]
    REVIEW_MODE: ClassVar[ReviewMode]
    # Acciones de destino válidas (AD-8): calendar, publish_now, in_2h, save_draft, directives
    DESTINATIONS: ClassVar[Tuple[str, ...]]
    # Subpaso que fabrica las piezas: el que rehace un comentario de la Sala de revisión
    PIECE_STEP: ClassVar[Optional[str]] = None

    def keys(self) -> List[str]:
        return [s.key for s in self.SUBSTEPS]

    def gate_for(self, key: str, ctx: WorkshopContext) -> GateMode:
        return next(s.gate for s in self.SUBSTEPS if s.key == key)

    async def run_substep(self, key: str, ctx: WorkshopContext) -> StepResult:
        if key not in self.keys():
            raise WorkshopStepError(f"Paso desconocido: {key}")
        return await getattr(self, f"step_{key}")(ctx)

    async def auto_dispatch(self, ctx: WorkshopContext) -> Optional[str]:
        """Destino automático al terminar sin revisión. Devuelve el estado final de la
        sesión, o None para quedar en Destino a la espera del usuario."""
        return None

    def drafts(self, ctx: WorkshopContext) -> List[Dict[str, Any]]:
        """Posts que el Destino crea con lo fabricado: `{content, content_format,
        post_type, content_structure}`. Vacío si el taller no crea posts en Destino."""
        return []


WORKSHOPS: Dict[str, Type[BaseWorkshop]] = {}


def register_workshop(cls: Type[BaseWorkshop]) -> Type[BaseWorkshop]:
    WORKSHOPS[cls.TYPE.value] = cls
    return cls


def get_workshop(workshop_type: str) -> BaseWorkshop:
    if workshop_type not in WORKSHOPS:
        raise WorkshopStepError(f"Taller no disponible: {workshop_type}")
    return WORKSHOPS[workshop_type]()


def caption_control(
    caption: str, language: str = "es", banned: Optional[List[str]] = None
) -> Dict[str, Any]:
    """Control determinista de un texto (AD-7): linter + gancho ≥ 70. Devuelve el
    informe del linter y las incidencias bloqueantes legibles."""
    lint = lint_caption(caption or "", language=language, extra_banned=banned)
    issues = [w["message"] for w in lint["warnings"] if w["code"] in BLOCKING_LINT_CODES]
    if caption and lint["hook"]["score"] < MIN_HOOK_SCORE and not lint["hook"]["dealbreakers"]:
        issues.append(f"Gancho por debajo de {MIN_HOOK_SCORE} ({lint['hook']['score']}/100)")
    return {"lint": lint, "issues": issues}


def piece_draft(content_format: str, caption: str, piece: Dict[str, Any]) -> Dict[str, Any]:
    """Post de una pieza fabricada, con la misma estructura que guarda Pieza suelta
    (slides del carrusel; ganchos, beats y texto en pantalla del Reel; frames)."""
    if content_format == "carousel":
        structure: Optional[Dict[str, Any]] = {"slides": piece.get("slides") or []}
    elif content_format == "reel":
        structure = {
            k: piece[k] for k in ("hooks", "beats", "on_screen_text") if piece.get(k) is not None
        }
    elif content_format == "story":
        structure = {"frames": piece.get("frames") or []}
    else:
        structure = None
    return {
        "content": caption,
        "content_format": content_format,
        "post_type": content_format,
        "content_structure": structure,
    }
