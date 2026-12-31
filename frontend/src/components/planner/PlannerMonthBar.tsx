import React from 'react';
import { addDays, addMonths, format, startOfWeek } from 'date-fns';
import { es } from 'date-fns/locale';
import './PlannerMonthBar.css';

export type PlannerView = 'month' | 'week' | 'day' | 'agenda';

interface PlannerMonthBarProps {
  date: Date;
  view: PlannerView;
  /** Fecha de hoy en la zona de la cuenta. */
  today: Date;
  onDateChange: (date: Date) => void;
  onViewChange: (view: PlannerView) => void;
}

const VIEWS: { key: PlannerView; label: string }[] = [
  { key: 'month', label: 'Mes' },
  { key: 'week', label: 'Semana' },
  { key: 'day', label: 'Día' },
  { key: 'agenda', label: 'Agenda' },
];

const short = (d: Date) => format(d, 'd MMM', { locale: es });

/** Titular del periodo visible, como en el boceto (AD-1). */
function periodLabel(date: Date, view: PlannerView): string {
  let label: string;
  if (view === 'month') {
    label = format(date, 'LLLL yyyy', { locale: es });
  } else if (view === 'week') {
    const monday = startOfWeek(date, { weekStartsOn: 1 });
    label = `${short(monday)} – ${short(addDays(monday, 6))}`;
  } else if (view === 'day') {
    label = format(date, 'EEE d MMM', { locale: es });
  } else {
    label = `${short(date)} – ${short(addDays(date, 29))}`;
  }
  return label.charAt(0).toUpperCase() + label.slice(1);
}

/** Fecha tras avanzar o retroceder un periodo (Mes: un mes; Semana: 7 días; Día: 1; Agenda: 30). */
function shiftDate(date: Date, view: PlannerView, direction: 1 | -1): Date {
  if (view === 'month') return addMonths(date, direction);
  if (view === 'week') return addDays(date, 7 * direction);
  if (view === 'day') return addDays(date, direction);
  return addDays(date, 30 * direction);
}

/** Mes, flechas y vista del calendario; sustituye a la barra de react-big-calendar (AD-1). */
export const PlannerMonthBar: React.FC<PlannerMonthBarProps> = ({
  date, view, today, onDateChange, onViewChange,
}) => (
  <div className="pmb">
    <h2 className="pmb-label" aria-live="polite">{periodLabel(date, view)}</h2>
    <div className="pmb-nav">
      <button type="button" className="pmb-arrow" aria-label="Anterior" onClick={() => onDateChange(shiftDate(date, view, -1))}>‹</button>
      <button type="button" className="pmb-arrow pmb-today" onClick={() => onDateChange(today)}>Hoy</button>
      <button type="button" className="pmb-arrow" aria-label="Siguiente" onClick={() => onDateChange(shiftDate(date, view, 1))}>›</button>
    </div>
    <span className="pmb-gap" />
    <div className="pmb-seg" role="group" aria-label="Periodo">
      {VIEWS.map(({ key, label }) => (
        <button key={key} type="button" aria-pressed={view === key} onClick={() => onViewChange(key)}>
          {label}
        </button>
      ))}
    </div>
  </div>
);
