import React from 'react';
import { Link } from 'react-router-dom';
import { useMonthlyCampaign } from '../../features/agent/useMonthlyCampaign';
import type { MonthlyCampaign, ShotItem } from '../../types';
import { getFirstOfDayOfMonth } from '../../utils/campaign';
import { browserTimezone, toWallClock } from '../../utils/timezone';
import PostStatusGlyph from '../posts/PostStatusGlyph';
import './PlannerKeys.css';
import './MonthlyCampaignBlock.css';

interface MonthlyCampaignBlockProps {
  accountId: number | null;
  /** Fecha visible del calendario (hora de pared de la zona de la cuenta). */
  currentDate: Date;
  /** Zona de la cuenta: decide qué semana es «esta semana». */
  timezone?: string;
  /** Las cuentas aún se están leyendo: se pinta la carga en vez de nada */
  pending?: boolean;
  /** Se llama tras crear, aprobar o rechazar la campaña. */
  onCampaignChanged?: () => void;
}

type CampaignRole = 'proof' | 'teach' | 'opinion' | 'offer' | 'story' | 'learning' | 'reflection';

interface WeekFocusEntry {
  text: string;
  role: CampaignRole | null;
}

const MONTHS = [
  'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
  'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
];

const SHOT_FORMAT_LABELS: Record<string, string> = {
  post: 'post',
  carousel: 'carrusel',
  story: 'story',
  reel: 'reel',
};

const WEEK_KEYS = ['1', '2', '3', '4'] as const;

const ROLE_META: Record<CampaignRole, { label: string; paths: React.ReactNode }> = {
  proof: {
    label: 'Prueba',
    paths: <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />,
  },
  teach: {
    label: 'Enseña',
    paths: (
      <>
        <path d="M3 5.5C5.5 4 8.5 4 12 6c3.5-2 6.5-2 9-.5V19c-2.5-1.5-5.5-1.5-9 .5-3.5-2-6.5-2-9-.5z" />
        <path d="M12 6v13.5" />
      </>
    ),
  },
  opinion: {
    label: 'Opinión',
    paths: <path d="M4 5h16v11H10l-5 4v-4H4z" />,
  },
  offer: {
    label: 'Oferta',
    paths: (
      <>
        <path d="M3 12V4h8l10 10-8 8z" />
        <circle cx="7.5" cy="8.5" r="1.4" />
      </>
    ),
  },
  story: {
    label: 'Historia',
    paths: (
      <>
        <circle cx="12" cy="12" r="9" />
        <circle cx="12" cy="12" r="3.2" />
      </>
    ),
  },
  learning: {
    label: 'Aprendizaje',
    paths: (
      <>
        <path d="M12 21v-9" />
        <path d="M12 12C12 7 8 5 4 5c0 4 2 7 8 7z" />
        <path d="M12 14c0-4 3-6 8-6 0 4-2 6-8 6z" />
      </>
    ),
  },
  reflection: {
    label: 'Reflexión',
    paths: (
      <>
        <circle cx="12" cy="12" r="2" />
        <path d="M7.5 7.5a6.4 6.4 0 0 0 0 9M16.5 7.5a6.4 6.4 0 0 1 0 9M4.5 4.5a10.6 10.6 0 0 0 0 15M19.5 4.5a10.6 10.6 0 0 1 0 15" />
      </>
    ),
  },
};

function toRole(raw: string | undefined | null): CampaignRole | null {
  if (!raw) return null;
  const key = raw.trim().toLowerCase();
  return Object.prototype.hasOwnProperty.call(ROLE_META, key) ? (key as CampaignRole) : null;
}

/** Extrae el texto limpio y el rol desde prefijo «[Story] …» o dict guardado. */
function parseFocusEntry(value: string): WeekFocusEntry {
  const raw = value.trim();
  let text = raw;
  let role: CampaignRole | null = null;

  if (raw.startsWith('{')) {
    const focusMatch = raw.match(/['"]focus['"]\s*:\s*(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")/);
    text = (focusMatch?.[1] ?? focusMatch?.[2] ?? '').replace(/\\(['"])/g, '$1').trim();
    const roleMatch = raw.match(/['"]matrix_role['"]\s*:\s*(?:'([^']*)'|"([^"]*)")/);
    role = toRole(roleMatch?.[1] ?? roleMatch?.[2]);
  }

  const prefixMatch = text.match(/^\[([A-Za-z]+)\]\s*(.*)$/s);
  if (prefixMatch) {
    const prefixRole = toRole(prefixMatch[1]);
    if (prefixRole) {
      if (!role) role = prefixRole;
      text = prefixMatch[2].trim();
    }
  } else {
    const parenMatch = text.match(/^Semana\s+[1-4]\s*\(([A-Za-z]+)\)\s*:\s*(.*)$/is);
    if (parenMatch) {
      const parenRole = toRole(parenMatch[1]);
      if (parenRole) {
        if (!role) role = parenRole;
        text = parenMatch[2].trim();
      }
    }
  }

  return { text, role };
}

/** Las claves llegan como «1», «week_2» o «telemetry_1»: se reduce cada una a su dígito. */
function normalizeWeeklyFocus(raw: Record<string, string> | undefined): Record<string, WeekFocusEntry> {
  const out: Record<string, WeekFocusEntry> = {};
  for (const [key, value] of Object.entries(raw ?? {})) {
    const digit = key.match(/[1-4]/)?.[0];
    if (!digit || !value) continue;
    const entry = parseFocusEntry(value);
    if (entry.text) out[digit] = entry;
  }
  return out;
}

function summarizeShotList(shotList?: Record<string, ShotItem[]>) {
  if (!shotList) return null;
  const weeks = WEEK_KEYS
    .map(week => ({ week, items: Array.isArray(shotList[week]) ? shotList[week] : [] }))
    .filter(entry => entry.items.length > 0);
  if (weeks.length === 0) return null;

  let photos = 0;
  let reels = 0;
  for (const { items } of weeks) {
    for (const item of items) {
      if (item.format === 'reel') {
        reels += 1;
      } else {
        const match = item.brief?.match(/\b(\d+)\s*fotos?\b/i);
        photos += match ? Math.max(1, Number(match[1])) : 1;
      }
    }
  }
  const parts = [
    photos > 0 ? (photos === 1 ? '1 foto' : `${photos} fotos`) : '',
    reels > 0 ? (reels === 1 ? '1 reel' : `${reels} reels`) : '',
  ].filter(Boolean);
  if (parts.length === 0) return null;
  return { summary: `Billy pide ${parts.join(' y ')}`, weeks };
}

/** Rango de días de cada semana y cuál es «esta semana» en la zona de la cuenta. */
function monthWeeks(year: number, monthIndex: number, timezone?: string) {
  const today = toWallClock(new Date(), timezone ?? browserTimezone());
  const isCurrentMonth = today.getFullYear() === year && today.getMonth() === monthIndex;
  const current = Math.min(Math.floor((today.getDate() - 1) / 7), 3);
  const lastDay = new Date(year, monthIndex + 1, 0).getDate();
  return ['1–7', '8–14', '15–21', `22–${lastDay}`].map((range, index) => ({
    range,
    now: isCurrentMonth && index === current,
  }));
}

const RoleTag: React.FC<{ role: CampaignRole; compact?: boolean }> = ({ role, compact = false }) => {
  const meta = ROLE_META[role];
  return (
    <span className="mcb-role">
      <svg viewBox="0 0 24 24" aria-hidden="true">{meta.paths}</svg>
      <span className={compact ? 'mcb-role-name mcb-role-name--compact' : 'mcb-role-name'}>{meta.label}</span>
    </span>
  );
};

/** Carga con la forma de la campaña: lo conocido se escribe y lo que falta se simula. */
const CampaignSkeleton: React.FC<{ year: number; monthIndex: number; timezone?: string }> = ({
  year, monthIndex, timezone,
}) => {
  const month = MONTHS[monthIndex];
  return (
    <div className="mcb-stage">
      <section className="mcb sl-dark" aria-label="Campaña del mes" aria-busy="true">
        <p className="visually-hidden" role="status">Cargando la campaña de {month}</p>
        <div className="mcb-top" aria-hidden="true">
          <div className="mcb-text">
            <h2>Campaña de {month}: <span className="mcb-ghost mcb-ghost--title" /></h2>
            <p className="mcb-sub"><span className="mcb-ghost mcb-ghost--line" /></p>
          </div>
          <div className="mcb-actions">
            <span className="mcb-ghost mcb-ghost--chip" />
            <span className="mcb-ghost mcb-ghost--chip" />
            <span className="mcb-ghost mcb-ghost--button" />
          </div>
        </div>
        <div className="mcb-weeks mcb-weeks--skel" aria-hidden="true">
          {monthWeeks(year, monthIndex, timezone).map(({ range, now }) => (
            <div key={range} className={`mcb-wk${now ? ' mcb-wk--now' : ''}`}>
              <span className="mcb-ghost mcb-ghost--role" />
              <span className="mcb-range">{range} {month.slice(0, 3)}</span>
              <span className="mcb-ghost mcb-ghost--line" />
              <span className="mcb-ghost mcb-ghost--line-short" />
            </div>
          ))}
        </div>
      </section>
    </div>
  );
};

const capitalize = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** Campaña del mes visible: aprobar, rechazar o generar; la edición vive en Estrategia (AD-2, AD-21). */
export const MonthlyCampaignBlock: React.FC<MonthlyCampaignBlockProps> = ({
  accountId, currentDate, timezone, onCampaignChanged, pending,
}) => {
  const monthDate = getFirstOfDayOfMonth(currentDate);
  const { campaign, busy, error, generating, canGenerate, generate, resolve } =
    useMonthlyCampaign(accountId, monthDate, onCampaignChanged);

  const skeleton = (
    <CampaignSkeleton year={currentDate.getFullYear()} monthIndex={currentDate.getMonth()} timezone={timezone} />
  );
  if (!accountId) return pending ? skeleton : null;

  const monthIndex = currentDate.getMonth();
  const month = MONTHS[monthIndex];
  const monthShort = month.slice(0, 3);
  const strategyLink = `/strategy?account=${accountId}&tab=campana&month=${monthDate}`;

  // Mientras el hook conserva la campaña del mes anterior, se muestra la carga
  const loaded = campaign !== null && (campaign.month_date ?? monthDate).slice(0, 10) === monthDate;
  if (!loaded || !campaign) return skeleton;

  if (!campaign.id) {
    return (
      <div className="mcb-stage">
        <section className="mcb sl-dark" aria-label="Campaña del mes">
          <div className="mcb-top">
            <div className="mcb-text">
              <h2>{capitalize(month)} no tiene campaña</h2>
              <p className="mcb-sub">Con una campaña, cada semana tiene su foco y Billy propone piezas que lo siguen.</p>
            </div>
            <div className="mcb-actions">
              {canGenerate && (
                <button type="button" className="sl-key sl-key--sm sl-key--pri" onClick={generate} disabled={busy || generating}>
                  {generating ? 'Generando campaña' : 'Generar campaña'}
                </button>
              )}
              <Link to={strategyLink} className="sl-key sl-key--sm">Crear en Estrategia</Link>
            </div>
          </div>
          {error && <p className="mcb-error" role="alert">{error}</p>}
        </section>
      </div>
    );
  }

  return (
    <CampaignDetail
      campaign={campaign}
      month={month}
      monthShort={monthShort}
      monthIndex={monthIndex}
      year={currentDate.getFullYear()}
      timezone={timezone}
      strategyLink={strategyLink}
      busy={busy}
      generating={generating}
      canGenerate={canGenerate}
      error={error}
      onGenerate={generate}
      onResolve={resolve}
    />
  );
};

interface CampaignDetailProps {
  campaign: MonthlyCampaign;
  month: string;
  monthShort: string;
  monthIndex: number;
  year: number;
  timezone?: string;
  strategyLink: string;
  busy: boolean;
  generating: boolean;
  canGenerate: boolean;
  error: string | null;
  onGenerate: () => void;
  onResolve: (decision: 'approve' | 'reject') => void;
}

function useIsCompactStage(ref: React.RefObject<HTMLDivElement | null>): boolean {
  const [compact, setCompact] = React.useState(() => {
    if (typeof window === 'undefined') return false;
    return window.innerWidth > 0 && window.innerWidth <= 520;
  });

  React.useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = (width: number) => {
      if (width > 0) setCompact(width <= 520);
    };
    update(el.getBoundingClientRect().width);
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(entries => {
      for (const entry of entries) update(entry.contentRect.width);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);

  return compact;
}

const CampaignDetail: React.FC<CampaignDetailProps> = ({
  campaign, month, monthShort, monthIndex, year, timezone, strategyLink,
  busy, generating, canGenerate, error, onGenerate, onResolve,
}) => {
  const stageRef = React.useRef<HTMLDivElement | null>(null);
  const compact = useIsCompactStage(stageRef);
  const pending = campaign.status === 'pending_approval';
  const statusLabel = pending ? 'Por revisar' : campaign.status === 'rejected' ? 'Rechazada' : 'Aprobada';
  const statusGlyph = pending ? 'proposal' : campaign.status === 'rejected' ? 'failed' : 'published';
  const focus = normalizeWeeklyFocus(campaign.weekly_focus);
  const shots = summarizeShotList(campaign.shot_list);

  const weeks = monthWeeks(year, monthIndex, timezone);
  const currentWeekIdx = weeks.findIndex(w => w.now);
  const visibleKeys = WEEK_KEYS.filter(week => focus[week]);
  const defaultIdx = currentWeekIdx >= 0 && focus[String(currentWeekIdx + 1)]
    ? currentWeekIdx
    : (visibleKeys.length > 0 ? Number(visibleKeys[0]) - 1 : 0);

  const [selectedIdx, setSelectedIdx] = React.useState<number | null>(null);
  const activeIdx = selectedIdx !== null && focus[String(selectedIdx + 1)] ? selectedIdx : defaultIdx;
  const activeKey = String(activeIdx + 1);
  const activeEntry = focus[activeKey];
  const activeWeekMeta = weeks[activeIdx];

  return (
    <div className="mcb-stage" ref={stageRef}>
      <section className="mcb sl-dark" aria-label="Campaña del mes">
        <div className="mcb-top">
          <div className="mcb-text">
            <h2>Campaña de {month}: {campaign.title}</h2>
            {campaign.description && <p className="mcb-sub">{campaign.description}</p>}
          </div>
          <div className="mcb-actions">
            <span className="mcb-chip">
              <PostStatusGlyph status={statusGlyph} decorative />
              {statusLabel}
            </span>
            <span className="mcb-chip">{campaign.strategy_mode === 'commercial_campaign' ? 'Comercial' : 'Personal'}</span>
            {!pending && canGenerate && (
              <button type="button" className="sl-key sl-key--sm sl-key--pri" onClick={onGenerate} disabled={busy || generating}>
                {generating ? 'Generando campaña' : 'Generar campaña'}
              </button>
            )}
            <Link to={strategyLink} className="sl-key sl-key--sm">Editar en Estrategia</Link>
          </div>
          {pending && (
            <div className="mcb-decide" role="group" aria-label="Decidir sobre la campaña">
              <button type="button" className="sl-key sl-key--sm sl-key--no" onClick={() => onResolve('reject')} disabled={busy}>
                Rechazar campaña
              </button>
              <button type="button" className="sl-key sl-key--sm sl-key--ok" onClick={() => onResolve('approve')} disabled={busy}>
                Aprobar campaña
              </button>
            </div>
          )}
        </div>

        {visibleKeys.length > 0 && !compact && (
            <div className="mcb-cards">
              <div className="mcb-weeks">
                {visibleKeys.map(week => {
                  const index = Number(week) - 1;
                  const entry = focus[week];
                  const { range, now } = weeks[index];
                  const tintClass = entry.role ? ` mcb-tint--${entry.role}` : '';
                  return (
                    <div key={week} className={`mcb-wk${tintClass}${now ? ' mcb-wk--now' : ''}`}>
                      <div className="mcb-wk-hd">
                        <div className="mcb-wk-who">
                          {entry.role && <RoleTag role={entry.role} />}
                          <span className="mcb-range">{range} {monthShort}</span>
                        </div>
                        <span className="mcb-num" aria-hidden="true">{index + 1}</span>
                      </div>
                      {now && (
                        <span>
                          <span className="mcb-now-tag">Esta semana</span>
                        </span>
                      )}
                      <p className="mcb-txt">{entry.text}</p>
                    </div>
                  );
                })}
              </div>
            </div>
        )}

        {visibleKeys.length > 0 && compact && (
            <div className="mcb-strip-wrap">
              <div className="mcb-strip" role="tablist" aria-label={`Semanas de ${month}`}>
                {visibleKeys.map(week => {
                  const index = Number(week) - 1;
                  const entry = focus[week];
                  const { range, now } = weeks[index];
                  const selected = index === activeIdx;
                  const past = currentWeekIdx >= 0 && index < currentWeekIdx;
                  const tintClass = entry.role ? ` mcb-tint--${entry.role}` : '';
                  const roleSuffix = entry.role ? `, ${ROLE_META[entry.role].label}` : '';
                  const nowSuffix = now ? ', esta semana' : '';
                  return (
                    <button
                      key={week}
                      type="button"
                      role="tab"
                      aria-selected={selected}
                      aria-label={`Semana ${index + 1}, ${range} ${monthShort}${roleSuffix}${nowSuffix}`}
                      className={`mcb-seg${tintClass}${past ? ' mcb-seg--past' : ''}${now ? ' mcb-seg--now' : ''}`}
                      onClick={e => {
                        setSelectedIdx(index);
                        e.currentTarget.focus();
                      }}
                    >
                      <i aria-hidden="true" />
                      <span>
                        {entry.role && <RoleTag role={entry.role} compact />}
                        <span className="mcb-range-s">{range}</span>
                      </span>
                    </button>
                  );
                })}
              </div>

              {activeEntry && activeWeekMeta && (
                <div
                  className={`mcb-detail${activeEntry.role ? ` mcb-tint--${activeEntry.role}` : ''}`}
                  role="tabpanel"
                >
                  <div className="mcb-detail-hd">
                    {activeEntry.role && <RoleTag role={activeEntry.role} />}
                    <span className="mcb-range">{activeWeekMeta.range} {monthShort}</span>
                    {activeWeekMeta.now && <span className="mcb-now-tag">Esta semana</span>}
                  </div>
                  <p className="mcb-txt">{activeEntry.text}</p>
                  <span className="mcb-rest">Las otras tres semanas, en la tira de arriba.</span>
                </div>
              )}
            </div>
        )}

        {shots && (
          <details className="mcb-shots">
            <summary>{shots.summary}</summary>
            <ul>
              {shots.weeks.flatMap(({ week, items }) =>
                items.map((item, idx) => (
                  <li key={`${week}-${idx}`}>
                    <b>Semana {week} · {SHOT_FORMAT_LABELS[item.format] ?? item.format}:</b> {item.brief}
                  </li>
                )),
              )}
            </ul>
          </details>
        )}

        {error && <p className="mcb-error" role="alert">{error}</p>}
      </section>
    </div>
  );
};
