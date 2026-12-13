"""
Panel de audiencia simulado (AD-7): en una sola llamada a Gemini, 3 personas
derivadas del público objetivo y el sector de la cuenta puntúan (0–10) y comentan
cada candidato. Lo usan Editorial (slots del plan) y Reacción Rápida (ángulos).
"""

import json
from typing import Any, Dict, List

from services.gemini_service import clean_and_parse_json, generate_gemini_content
from services.hermes.workshops.base_workshop import WorkshopStepError

PANEL_SIZE = 3
# Por debajo, el candidato se marca como débil para la revisión
WEAK_SCORE = 5.0


def build_panel_prompt(account: Dict[str, Any], candidates: List[Dict[str, Any]]) -> str:
    audience = account.get("target_audience") or "su público objetivo"
    sector = account.get("sector") or "su sector"
    language = "inglés" if account.get("default_language") == "en" else "español"
    return (
        f"Simula un panel de {PANEL_SIZE} personas reales del público de una cuenta de Instagram "
        f"del sector «{sector}» cuyo público objetivo es: {audience}. Crea {PANEL_SIZE} personas "
        "distintas entre sí (edad, motivación, nivel de conocimiento) y haz que cada una puntúe de "
        "0 a 10 cada propuesta según cuánto le haría parar el scroll, guardar o comentar, con un "
        "comentario honesto de una frase en primera persona. Sé exigente: un 5 es indiferencia.\n\n"
        f"Propuestas (índice → contenido):\n{json.dumps(dict(enumerate(candidates)), ensure_ascii=False, default=str)}\n\n"
        f"Escribe en {language}. Responde SOLO con JSON:\n"
        '{"personas": [{"name": "...", "profile": "una línea"}], '
        '"votes": [{"index": 0, "persona": "...", "score": 0, "comment": "..."}]}'
    )


def _aggregate(raw: Dict[str, Any], count: int) -> Dict[str, Any]:
    by_index: Dict[int, List[Dict[str, Any]]] = {i: [] for i in range(count)}
    for vote in raw.get("votes") or []:
        try:
            index = int(vote["index"])
            score = max(0.0, min(10.0, float(vote["score"])))
        except (KeyError, TypeError, ValueError):
            continue
        if index in by_index:
            by_index[index].append(
                {
                    "persona": str(vote.get("persona") or ""),
                    "score": score,
                    "comment": str(vote.get("comment") or ""),
                }
            )
    opinions = []
    for index, votes in by_index.items():
        score = round(sum(v["score"] for v in votes) / len(votes), 1) if votes else None
        opinions.append(
            {
                "index": index,
                "score": score,
                "weak": score is not None and score < WEAK_SCORE,
                "votes": votes,
            }
        )
    return {"personas": raw.get("personas") or [], "opinions": opinions}


async def run_audience_panel(
    account: Dict[str, Any], candidates: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """{personas, opinions: [{index, score (media 0–10 o None), weak, votes}]} en el
    mismo orden que `candidates`. Una llamada; [] candidatos → sin llamada."""
    if not candidates:
        return {"personas": [], "opinions": []}
    try:
        raw = await clean_and_parse_json(
            await generate_gemini_content(build_panel_prompt(account, candidates), json_mode=True)
        )
    except ValueError as e:
        raise WorkshopStepError(
            "El panel de audiencia devolvió una respuesta ilegible.", code="unreadable"
        ) from e
    return _aggregate(raw if isinstance(raw, dict) else {}, len(candidates))


def panel_summary(opinion: Dict[str, Any]) -> str:
    """Opinión del panel en una línea, para rationales y prompts."""
    if opinion.get("score") is None:
        return "Sin opinión del panel."
    comments = " / ".join(v["comment"] for v in opinion.get("votes") or [] if v.get("comment"))
    return f"Panel {opinion['score']}/10: {comments}".strip()
