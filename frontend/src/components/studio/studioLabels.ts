import type { WorkshopType } from '../../types';

export const WORKSHOP_LABELS: Record<WorkshopType, string> = {
  editorial_planner: 'Editorial',
  rapid_reaction: 'Reacción Rápida',
  daily_stories: 'Stories Diarias',
  repurposing_evergreen: 'Reciclaje',
  radar_intelligence: 'Radar',
};

// Etiquetas de los subpasos de `SUBSTEPS` en los talleres del backend
const STEP_LABELS: Record<string, string> = {
  context: 'Contexto',
  plan: 'Plan de la semana',
  panel: 'Panel de audiencia',
  produce: 'Producción',
  control: 'Control',
  extract: 'Extracto',
  angles: 'Ángulos',
  piece: 'Pieza',
  story: 'Secuencia',
  thesis: 'Tesis',
  repurpose: 'Reformulación',
  search: 'Búsqueda',
  synthesis: 'Síntesis',
};

export const stepLabel = (stepKey: string): string => STEP_LABELS[stepKey] ?? stepKey;

export const SESSION_STATUS_LABELS: Record<string, string> = {
  pending: 'pendiente',
  running: 'trabajando',
  needs_review: 'requiere revisión',
  review: 'revisión',
  paused: 'en espera',
  failed: 'fallo',
  ready: 'listo para destino',
  done: 'terminado',
  discarded: 'descartado',
};

export const sessionStatusLabel = (status: string): string =>
  SESSION_STATUS_LABELS[status] ?? status;

export const SUBSTEP_STATUS_LABELS: Record<string, string> = {
  pending: 'pendiente',
  running: 'trabajando',
  review: 'revisión',
  done: 'hecho',
  error: 'error',
  skipped: 'omitido',
};

export const substepStatusLabel = (status: string): string =>
  SUBSTEP_STATUS_LABELS[status] ?? status;
