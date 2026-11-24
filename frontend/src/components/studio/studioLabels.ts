import type { FactoryType, WorkshopType } from '../../types';

export const WORKSHOP_LABELS: Record<FactoryType | WorkshopType, string> = {
  editorial_planner: 'Editorial',
  rapid_reaction: 'Reacción Rápida',
  daily_stories: 'Stories Diarias',
  repurposing_evergreen: 'Reciclaje',
  radar_intelligence: 'Radar',
  learning: 'Aprendizaje',
  telegram: 'Buzón',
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
  directives: 'Investigaciones',
  metrics: 'Métricas',
  lessons: 'Lecciones',
  suggestions: 'Sugerencias',
  adjustments: 'Ajustes',
  link: 'Vinculación',
  activity: 'Actividad',
  review: 'Revisión',
  destination: 'Destino',
};

export const stepLabel = (stepKey: string): string => STEP_LABELS[stepKey] ?? stepKey;

export const SESSION_STATUS_LABELS: Record<string, string> = {
  idle: 'en espera',
  queued: 'en cola',
  pending: 'pendiente',
  running: 'trabajando',
  needs_review: 'requiere revisión',
  review: 'revisión',
  paused: 'requiere revisión',
  failed: 'fallo',
  ready: 'listo para destino',
  stored: 'en el almacén',
  dispatched: 'enviado',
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

export const issuesLabel = (count: number): string => {
  if (count === 1) return '1 incidencia';
  if (count === 0) return 'sin incidencias';
  return `${count} incidencias`;
};

export const isFeedSizeIssue = (issue: string): boolean => {
  return /no cabe en el feed|4:5|1\.91:1/i.test(issue);
};

const FORMAT_LABELS: Record<string, string> = {
  post: 'Post',
  carousel: 'Carrusel',
  reel: 'Reel',
  story: 'Story',
};

export const PLAN_FORMATS = Object.keys(FORMAT_LABELS);

/** Días del plan: la clave en inglés es la que guarda el paso Plan y usa la Producción */
export const PLAN_DAYS: { value: string; label: string }[] = [
  { value: 'Monday', label: 'Lunes' },
  { value: 'Tuesday', label: 'Martes' },
  { value: 'Wednesday', label: 'Miércoles' },
  { value: 'Thursday', label: 'Jueves' },
  { value: 'Friday', label: 'Viernes' },
  { value: 'Saturday', label: 'Sábado' },
  { value: 'Sunday', label: 'Domingo' },
];

export const formatLabel = (format?: string | null): string => {
  if (!format) return '';
  const key = format.toLowerCase();
  return FORMAT_LABELS[key] ?? format;
};

export const formatSpanishDayDate = (isoOrDate: string | Date, timeZone: string = 'Europe/Madrid'): string => {
  const d =
    typeof isoOrDate === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(isoOrDate)
      ? new Date(`${isoOrDate}T12:00:00Z`)
      : new Date(isoOrDate);
  const formatter = new Intl.DateTimeFormat('es-ES', {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    timeZone,
  });
  return formatter.format(d);
};
