"""Talleres de Hermes Studio. Importar cada módulo registra su taller en WORKSHOPS."""

from services.hermes.workshops.base_workshop import WORKSHOPS, get_workshop
from services.hermes.workshops import (  # noqa: F401
    editorial_workshop,
    radar_workshop,
    rapid_reaction_workshop,
    repurposing_workshop,
    stories_workshop,
)

__all__ = ["WORKSHOPS", "get_workshop"]
