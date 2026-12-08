import type { WorkshopSchedule, WorkshopType } from '../../types';

/** Cómo se dibuja cada taller como fila de fábrica: lo que entra, lo que fabrica, la revisión y el destino */
export interface FactoryConfig {
  icon: string;
  description: string;
  input: string;
  /** Etiqueta de la flecha Entrada → Fábrica */
  inputTag: string;
  outputTag: string;
  review: { title: string; subtitle: string; icon: string };
  /** Etiqueta de la flecha Revisión → Destino */
  reviewTag: string;
  destination: {
    title: string;
    subtitle: string;
    icon: string;
    /** Color o degradado del icono de destino (AD-16) */
    iconColor: string;
  };
  /** La fábrica arranca sola con el horario de la cuenta (`item.schedule`) */
  programmable?: boolean;
  /** Horario fijo de Aprendizaje; las demás lo traen de la cuenta */
  schedule?: string | null;
  /** Próxima ejecución fija de Aprendizaje */
  nextRun?: string | null;
  /** Subpasos del backend (`SUBSTEPS` sin destinos) para el stepper sin sesión abierta */
  steps: string[];
}

export const FACTORY_ORDER: WorkshopType[] = [
  'editorial_planner',
  'rapid_reaction',
  'daily_stories',
  'repurposing_evergreen',
  'radar_intelligence',
];

const REVIEW_YOURS = { title: 'Revisas tú', subtitle: 'en la Sala de Revisión', icon: 'bi-eye' };

export const FACTORY_CONFIG: Record<WorkshopType, FactoryConfig> = {
  editorial_planner: {
    icon: 'bi-calendar-week',
    description: 'planifica la semana y sus posts',
    input: 'Estrategia, calendario y Drive',
    inputTag: 'plan',
    outputTag: 'posts',
    review: REVIEW_YOURS,
    reviewTag: 'tras tu OK',
    destination: {
      title: 'Calendario',
      subtitle: 'programa la semana',
      icon: 'bi-calendar3',
      iconColor: 'var(--sl-wait)',
    },
    programmable: true,
    steps: ['context', 'plan', 'panel', 'produce', 'control'],
  },
  rapid_reaction: {
    icon: 'bi-lightning-charge',
    description: 'saca ángulos y fabrica la pieza',
    input: 'Noticia, tuit o tendencia',
    inputTag: 'tema',
    outputTag: 'post',
    review: { title: 'Eliges tú', subtitle: 'el ángulo y la pieza', icon: 'bi-eye' },
    reviewTag: 'tras tu OK',
    destination: {
      title: 'Instagram',
      subtitle: 'ahora, en 2 h o almacén',
      icon: 'bi-instagram',
      iconColor: 'var(--sl-ig-gradient)',
    },
    programmable: false,
    steps: ['extract', 'angles', 'panel', 'piece', 'control'],
  },
  daily_stories: {
    icon: 'bi-phone',
    description: 'monta las stories del día',
    input: 'Último post o tema del día',
    inputTag: 'tema',
    outputTag: 'stories',
    review: { title: 'Revisas si falla', subtitle: 'calidad automática', icon: 'bi-shield-check' },
    reviewTag: 'si pasa control',
    destination: {
      title: 'Stories',
      subtitle: 'al calendario o almacén',
      icon: 'bi-collection-play',
      iconColor: 'var(--sl-wait-light)',
    },
    programmable: true,
    steps: ['context', 'story', 'control'],
  },
  repurposing_evergreen: {
    icon: 'bi-recycle',
    description: 'reutiliza lo que ya funcionó',
    input: 'Posts con más tracción',
    inputTag: 'post antiguo',
    outputTag: 'pieza',
    review: { title: 'Revisas si falla', subtitle: 'calidad automática', icon: 'bi-shield-check' },
    reviewTag: 'si pasa control',
    destination: {
      title: 'Calendario',
      subtitle: 'o almacén de reserva',
      icon: 'bi-calendar3',
      iconColor: 'var(--sl-wait)',
    },
    programmable: true,
    steps: ['thesis', 'repurpose', 'control'],
  },
  radar_intelligence: {
    icon: 'bi-broadcast',
    description: 'investiga el algoritmo y el nicho',
    input: 'Tu nicho y tus referentes',
    inputTag: 'señales',
    outputTag: 'investigaciones',
    review: { title: 'Revisas tú', subtitle: 'recomendaciones', icon: 'bi-eye' },
    reviewTag: 'aprobadas',
    destination: {
      title: 'Mente de Billy',
      subtitle: 'investigaciones para las fábricas',
      icon: 'bi-cpu',
      iconColor: 'var(--sl-wait)',
    },
    programmable: true,
    steps: ['search', 'synthesis', 'directives'],
  },
};

export const LEARNING_FACTORY_CONFIG: FactoryConfig = {
  icon: 'bi-graph-up-arrow',
  description: 'aprende de lo que funciona',
  input: 'Métricas de tus posts',
  inputTag: 'métricas',
  outputTag: 'lecciones',
  review: { title: 'Revisas tú', subtitle: 'horarios y mezcla', icon: 'bi-eye' },
  reviewTag: 'validadas',
  destination: {
    title: 'Estrategia y fábricas',
    subtitle: 'ajustes y lecciones',
    icon: 'bi-sliders',
    iconColor: 'var(--sl-ok)',
  },
  schedule: 'Sola, cada día a las 05:00',
  nextRun: 'a las 05:00',
  steps: ['metrics', 'lessons', 'suggestions', 'adjustments'],
};

export const TELEGRAM_FACTORY_CONFIG: FactoryConfig = {
  icon: 'bi-telegram',
  description: 'Avisos y aprobaciones por Telegram',
  input: 'Tus mensajes y botones',
  inputTag: 'mensajes',
  outputTag: 'acciones',
  review: { title: 'Apruebas en el chat', subtitle: 'tarjetas con botones', icon: 'bi-chat-dots' },
  reviewTag: 'aprobado',
  destination: {
    title: 'Planner y avisos',
    subtitle: 'posts y recordatorios',
    icon: 'bi-bell',
    iconColor: 'var(--sl-sky)',
  },
  schedule: null,
  nextRun: null,
  steps: ['link', 'activity', 'review', 'destination'],
};



const DAY_SHORT = ['lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom'];
const DAY_LONG = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo'];
const hh = (h: number): string => `${String(h).padStart(2, '0')}:00`;

/** Texto del chip de la cabecera: «07:00» si es diario, «lun 07:00» si no */
export const formatScheduleChip = (s: WorkshopSchedule): string =>
  s.freq === 'daily' ? hh(s.hour) : `${DAY_SHORT[s.day ?? 0]} ${hh(s.hour)}`;

/** Frase del panel: «Sola, cada día a las 07:00» */
export const describeSchedule = (s: WorkshopSchedule): string => {
  if (s.freq === 'daily') return `Sola, cada día a las ${hh(s.hour)}`;
  const every = s.freq === 'biweekly' ? 'cada 2 semanas, el' : 'cada';
  return `Sola, ${every} ${DAY_LONG[s.day ?? 0]} a las ${hh(s.hour)}`;
};

/** «lun, 25 nov, 07:00» en la zona de la cuenta */
export const formatNextRun = (iso: string, timeZone: string): string => {
  const opts: Intl.DateTimeFormatOptions = { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' };
  try {
    return new Date(iso).toLocaleString('es-ES', { ...opts, timeZone });
  } catch {
    return new Date(iso).toLocaleString('es-ES', { ...opts, timeZone: 'UTC' });
  }
};
