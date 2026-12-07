import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import { workshopsApi } from '../../api/workshops';
import type {
  ScheduleFreq,
  WorkshopSchedule,
  WorkshopScheduleResponse,
  WorkshopType,
} from '../../types';
import { FactoryCube } from './FactoryCube';
import { FACTORY_CONFIG } from './factoryConfig';
import { WORKSHOP_LABELS } from './studioLabels';
import './SchedulePopover.css';

export interface SchedulePopoverProps {
  accountId: number;
  workshopType: WorkshopType;
  schedule: WorkshopSchedule;
  enabled: boolean;
  hasPendingWork?: boolean;
  onSaved?: (saved: WorkshopScheduleResponse) => void;
  onClose: () => void;
}

const MOBILE_BREAKPOINT = 768;
const DAY_MS = 86_400_000;

const FREQ_LABELS: Record<ScheduleFreq, string> = {
  daily: 'Cada día',
  weekly: 'Cada semana',
  biweekly: 'Cada 2 semanas',
};

const ALLOWED_FREQUENCIES: Record<string, ScheduleFreq[]> = {
  editorial_planner: ['weekly', 'biweekly'],
  daily_stories: ['daily', 'weekly'],
  repurposing_evergreen: ['weekly', 'biweekly'],
  radar_intelligence: ['weekly', 'biweekly'],
};

const DAY_SHORT = ['lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom'];
const DAY_LETTER = ['L', 'M', 'X', 'J', 'V', 'S', 'D'];
const DAY_FULL = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo'];
const MONTH_SHORT = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

const formatHour = (h: number): string => `${String(h).padStart(2, '0')}:00`;

function getLocalNowParts(timeZone: string): { dayMs: number; hour: number } {
  const now = new Date();
  let parts: Intl.DateTimeFormatPart[];
  try {
    parts = new Intl.DateTimeFormat('en-CA', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      hourCycle: 'h23',
    }).formatToParts(now);
  } catch {
    parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: 'UTC',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      hourCycle: 'h23',
    }).formatToParts(now);
  }

  const pick = (type: string): number =>
    Number(parts.find((p) => p.type === type)?.value ?? 0);

  const year = pick('year');
  const month = pick('month');
  const day = pick('day');
  const hour = pick('hour') % 24;
  return {
    dayMs: Date.UTC(year, month - 1, day, 12, 0, 0),
    hour,
  };
}

function dayIndexMon0(utcNoonMs: number): number {
  return (new Date(utcNoonMs).getUTCDay() + 6) % 7;
}

function formatDayShort(dayMs: number): string {
  const d = new Date(dayMs);
  return `${DAY_SHORT[dayIndexMon0(dayMs)]} ${d.getUTCDate()} ${MONTH_SHORT[d.getUTCMonth()]}`;
}

function formatDayHour(dayMs: number, hour: number): string {
  return `${formatDayShort(dayMs)}, ${formatHour(hour)}`;
}

function computeNextRun(
  todayMs: number,
  currentHour: number,
  freq: ScheduleFreq,
  day: number,
  hour: number
): { dayMs: number; offset: number } {
  for (let offset = 0; offset < 9; offset += 1) {
    const candMs = todayMs + offset * DAY_MS;
    if (freq !== 'daily' && dayIndexMon0(candMs) !== day) continue;
    if (offset === 0 && hour <= currentHour) continue;
    return { dayMs: candMs, offset };
  }
  return { dayMs: todayMs + DAY_MS, offset: 1 };
}

function computePlanWeek(occDayMs: number): { startMs: number; started: boolean } {
  const idx = dayIndexMon0(occDayMs);
  const startMs = occDayMs + ((7 - idx) % 7) * DAY_MS;
  return { startMs, started: idx === 0 };
}

export const SchedulePopover: React.FC<SchedulePopoverProps> = ({
  accountId,
  workshopType,
  schedule,
  enabled,
  hasPendingWork = false,
  onSaved,
  onClose,
}) => {
  const titleId = useId();
  const freqLabelId = useId();
  const dayLabelId = useId();
  const sliderId = useId();

  const allowedFreqs = ALLOWED_FREQUENCIES[workshopType] ?? ['weekly'];
  const initialFreq = allowedFreqs.includes(schedule.freq) ? schedule.freq : allowedFreqs[0];
  const initialDay = schedule.day ?? 0;
  const clampHourForDay = (type: WorkshopType, f: ScheduleFreq, d: number, h: number): number =>
    type === 'editorial_planner' && f !== 'daily' && d === 0 ? Math.min(h, 6) : h;

  const [freq, setFreq] = useState<ScheduleFreq>(initialFreq);
  const [day, setDay] = useState<number>(initialDay);
  const [hour, setHour] = useState<number>(() =>
    clampHourForDay(workshopType, initialFreq, initialDay, schedule.hour)
  );
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(false);
  const [isMobile, setIsMobile] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth < MOBILE_BREAKPOINT : false
  );

  useEffect(() => {
    const nextFreq = allowedFreqs.includes(schedule.freq) ? schedule.freq : allowedFreqs[0];
    const nextDay = schedule.day ?? 0;
    setFreq(nextFreq);
    setDay(nextDay);
    setHour(clampHourForDay(workshopType, nextFreq, nextDay, schedule.hour));
    setSaveError(false);
  }, [workshopType, schedule.freq, schedule.day, schedule.hour]);

  useEffect(() => {
    const handleResize = () => {
      setIsMobile(window.innerWidth < MOBILE_BREAKPOINT);
    };
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose();
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  const dialogRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // En las filas bajas el panel anclado nace fuera de la pantalla (jsdom no tiene scrollIntoView)
    if (!isMobile) dialogRef.current?.scrollIntoView?.({ block: 'nearest' });
  }, [isMobile]);

  const factoryName = WORKSHOP_LABELS[workshopType] ?? workshopType;
  const factoryIcon = FACTORY_CONFIG[workshopType]?.icon ?? 'bi-calendar-week';
  const isEditorial = workshopType === 'editorial_planner';

  const { todayMs, nextOcc, planWeek, stripCells } = useMemo(() => {
    const nowLocal = getLocalNowParts(schedule.timezone);
    const next = computeNextRun(nowLocal.dayMs, nowLocal.hour, freq, day, hour);

    const runDays = new Set<number>();
    runDays.add(next.dayMs);
    if (freq === 'daily') {
      for (let i = next.offset; i < 14; i += 1) {
        runDays.add(nowLocal.dayMs + i * DAY_MS);
      }
    } else if (freq === 'weekly' && next.offset + 7 < 14) {
      runDays.add(next.dayMs + 7 * DAY_MS);
    } else if (freq === 'biweekly' && next.offset + 14 < 14) {
      runDays.add(next.dayMs + 14 * DAY_MS);
    }

    const plan = isEditorial ? computePlanWeek(next.dayMs) : null;
    const planDays = new Set<number>();
    if (plan) {
      for (let i = 0; i < 7; i += 1) {
        planDays.add(plan.startMs + i * DAY_MS);
      }
    }

    const cells = Array.from({ length: 14 }, (_, i) => {
      const cellMs = nowLocal.dayMs + i * DAY_MS;
      const d = new Date(cellMs);
      return {
        key: cellMs,
        weekdayShort: DAY_SHORT[dayIndexMon0(cellMs)],
        dateNum: d.getUTCDate(),
        isToday: i === 0,
        isRun: runDays.has(cellMs),
        isPlan: planDays.has(cellMs),
      };
    });

    return {
      todayMs: nowLocal.dayMs,
      nextOcc: next,
      planWeek: plan,
      stripCells: cells,
    };
  }, [schedule.timezone, freq, day, hour, isEditorial]);

  const handleSave = async () => {
    setSaving(true);
    setSaveError(false);
    try {
      const res = await workshopsApi.setSchedule({
        account_id: accountId,
        workshop_type: workshopType,
        freq,
        day: freq === 'daily' ? undefined : day,
        hour,
      });
      onSaved?.(res);
      onClose();
    } catch {
      setSaveError(true);
    } finally {
      setSaving(false);
    }
  };

  const mondayEditorialWarning = isEditorial && freq !== 'daily' && day === 0;
  const maxHour = mondayEditorialWarning ? 6 : 23;
  const hourTicks = mondayEditorialWarning ? ['00', '02', '04', '06'] : ['00', '06', '12', '18', '23'];

  const handleSelectDay = (idx: number) => {
    setDay(idx);
    setHour((prev) => clampHourForDay(workshopType, freq, idx, prev));
  };

  const dialogContent = (
    <div
      ref={dialogRef}
      className={isMobile ? 'schedule-sheet' : 'schedule-popover'}
      role="dialog"
      aria-modal={isMobile ? 'true' : undefined}
      aria-labelledby={titleId}
      data-variant={isMobile ? 'sheet' : 'popover'}
    >
      {isMobile && <div className="schedule-sheet__grab" aria-hidden="true" />}

      <div className="schedule-popover__header">
        <FactoryCube tone={workshopType} icon={factoryIcon} size="sm" />
        <div className="schedule-popover__title-wrap">
          <h3 className="schedule-popover__title" id={titleId}>
            Horario de {factoryName}
          </h3>
          <p className="schedule-popover__subtitle">Cuándo arranca sola</p>
        </div>
        <button
          type="button"
          className="schedule-popover__close"
          onClick={onClose}
          aria-label="Cerrar"
        >
          <i className="bi bi-x-lg" aria-hidden="true" />
        </button>
      </div>

      <div className="schedule-popover__body">
        <div>
          <span className="schedule-popover__field-label" id={freqLabelId}>
            Repetir
          </span>
          <div
            className="schedule-popover__freq-group"
            role="radiogroup"
            aria-labelledby={freqLabelId}
          >
            {allowedFreqs.map((option) => (
              <button
                key={option}
                type="button"
                role="radio"
                aria-checked={freq === option}
                className="schedule-popover__freq-btn"
                onClick={() => setFreq(option)}
              >
                {FREQ_LABELS[option]}
              </button>
            ))}
          </div>
        </div>

        {freq !== 'daily' && (
          <div>
            <span className="schedule-popover__field-label" id={dayLabelId}>
              Día
            </span>
            <div
              className="schedule-popover__days"
              role="radiogroup"
              aria-labelledby={dayLabelId}
            >
              {DAY_LETTER.map((letter, idx) => {
                const recommended = isEditorial && idx >= 4;
                const fullName = DAY_FULL[idx];
                return (
                  <button
                    key={fullName}
                    type="button"
                    role="radio"
                    aria-checked={day === idx}
                    aria-label={recommended ? `${fullName} (recomendado)` : fullName}
                    className="schedule-popover__day-btn"
                    onClick={() => handleSelectDay(idx)}
                  >
                    {letter}
                    {recommended && <span className="schedule-popover__day-rec" aria-hidden="true" />}
                  </button>
                );
              })}
            </div>
            {isEditorial && (
              <div className="schedule-popover__rec-legend">
                <i className="schedule-popover__rec-swatch" aria-hidden="true" />
                <span>Recomendado: viernes a domingo, para planificar la semana siguiente</span>
              </div>
            )}
          </div>
        )}

        <div>
          <label className="schedule-popover__field-label" htmlFor={sliderId}>
            Hora
          </label>
          <div className="schedule-popover__slider-row">
            <input
              id={sliderId}
              type="range"
              className="schedule-popover__slider"
              min={0}
              max={maxHour}
              step={1}
              value={hour}
              aria-valuetext={formatHour(hour)}
              onChange={(e) => setHour(Number(e.target.value))}
            />
            <output className="schedule-popover__hour-output" htmlFor={sliderId}>
              {formatHour(hour)}
            </output>
          </div>
          <div className="schedule-popover__ticks" aria-hidden="true">
            {hourTicks.map((tick) => (
              <span key={tick}>{tick}</span>
            ))}
          </div>
        </div>

        <div>
          <span className="schedule-popover__field-label">Próximos 14 días</span>
          <div
            className="schedule-popover__strip"
            role="img"
            aria-label="Calendario de las próximas ejecuciones en los próximos 14 días"
          >
            {stripCells.map((cell) => {
              const classes = [
                'schedule-popover__cell',
                'cell',
                cell.isToday ? 'today' : '',
                cell.isRun ? 'run' : '',
                cell.isPlan ? 'plan' : '',
              ]
                .filter(Boolean)
                .join(' ');
              return (
                <div
                  key={cell.key}
                  data-testid="strip-day"
                  data-run={cell.isRun ? 'true' : undefined}
                  data-plan={cell.isPlan ? 'true' : undefined}
                  className={classes}
                >
                  <span>{cell.weekdayShort}</span>
                  <b>{cell.dateNum}</b>
                </div>
              );
            })}
          </div>
          <div className="schedule-popover__strip-legend">
            <span className="schedule-popover__legend-item">
              <i className="schedule-popover__legend-swatch schedule-popover__legend-swatch--run" aria-hidden="true" />
              arranca
            </span>
            <span className="schedule-popover__legend-item">
              <i className="schedule-popover__legend-swatch schedule-popover__legend-swatch--today" aria-hidden="true" />
              hoy
            </span>
            {isEditorial && (
              <span className="schedule-popover__legend-item">
                <i className="schedule-popover__legend-swatch schedule-popover__legend-swatch--plan" aria-hidden="true" />
                semana que planifica
              </span>
            )}
          </div>
        </div>

        <div className="schedule-popover__tz" data-today={todayMs}>
          <i className="bi bi-globe2" aria-hidden="true" />
          <span>Zona de la cuenta: {schedule.timezone}</span>
        </div>

        {enabled ? (
          <div className="schedule-popover__next" aria-live="polite">
            <div className="schedule-popover__next-row">
              <i className="bi bi-clock" aria-hidden="true" />
              <b>Próxima ejecución: {formatDayHour(nextOcc.dayMs, hour)}</b>
            </div>
            {isEditorial && planWeek && (
              <span className="schedule-popover__next-sub">
                {planWeek.started
                  ? `Planificaría la semana del ${formatDayShort(planWeek.startMs)}, que ya habrá empezado.`
                  : `Planificará la semana del ${formatDayShort(planWeek.startMs)}.`}
              </span>
            )}
            {freq === 'biweekly' && (
              <span className="schedule-popover__next-sub">Y después, cada 2 semanas.</span>
            )}
          </div>
        ) : (
          <div className="schedule-popover__next">
            <div className="schedule-popover__next-row">
              <i className="bi bi-clock" aria-hidden="true" />
              <b>Sin próxima ejecución</b>
            </div>
            <span className="schedule-popover__next-sub">
              El interruptor está apagado. Guarda el horario y actívalo para que {factoryName} arranque sola.
            </span>
          </div>
        )}

        {mondayEditorialWarning && (
          <div className="schedule-popover__note schedule-popover__note--attn">
            <i className="bi bi-diamond-fill schedule-popover__note-icon" aria-hidden="true" />
            <div>
              Los lunes la semana ya ha empezado: solo puedes elegir entre las 00:00 y las 06:00 para dejar margen antes de las publicaciones. Mejor viernes a domingo.
            </div>
          </div>
        )}

        {hasPendingWork && (
          <div className="schedule-popover__note schedule-popover__note--attn">
            <i className="bi bi-diamond-fill schedule-popover__note-icon" aria-hidden="true" />
            <div>
              {factoryName} tiene algo sin revisar. Si sigue así a la hora elegida, no arrancará y te avisaré por Telegram.
            </div>
          </div>
        )}

        {saveError && (
          <div className="schedule-popover__note schedule-popover__note--fail" role="alert">
            <i className="bi bi-exclamation-triangle schedule-popover__note-icon" aria-hidden="true" />
            <div>No se ha guardado el horario. Vuelve a intentarlo.</div>
          </div>
        )}
      </div>

      <div className="schedule-popover__footer">
        <button
          type="button"
          className="schedule-popover__btn"
          onClick={onClose}
        >
          Cancelar
        </button>
        <button
          type="button"
          className="schedule-popover__btn schedule-popover__btn--primary"
          onClick={handleSave}
          disabled={saving}
        >
          {saving ? 'Guardando horario' : 'Guardar horario'}
        </button>
      </div>
    </div>
  );

  if (isMobile) {
    return (
      <>
        <button
          type="button"
          className="schedule-sheet-scrim"
          onClick={onClose}
          aria-label="Cerrar el selector"
        />
        {dialogContent}
      </>
    );
  }

  return dialogContent;
};
