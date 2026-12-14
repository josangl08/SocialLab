import React from 'react';
import { Link } from 'react-router-dom';
import { useMonthlyCampaign } from '../../features/agent/useMonthlyCampaign';
import type { ShotItem } from '../../types';
import { getFirstOfDayOfMonth } from '../../utils/campaign';
import './MonthlyCampaignPanel.css';

interface MonthlyCampaignPanelProps {
  accountId: number | null;
  currentDate: Date;
  /** Se llama tras crear, aprobar o rechazar la campaña (el banner se refresca). */
  onCampaignChanged: () => void;
}

const SHOT_FORMAT_LABELS: Record<string, string> = {
  post: 'post',
  carousel: 'carrusel',
  story: 'story',
  reel: 'reel',
};

function summarizeShotList(shotList?: Record<string, ShotItem[]>): {
  summary: string | null;
  weeks: { week: string; items: ShotItem[] }[];
} {
  if (!shotList) return { summary: null, weeks: [] };
  const weeks = (['1', '2', '3', '4'] as const)
    .map((w) => ({ week: w, items: Array.isArray(shotList[w]) ? shotList[w] : [] }))
    .filter((entry) => entry.items.length > 0);
  if (weeks.length === 0) return { summary: null, weeks: [] };

  let photos = 0;
  let reels = 0;
  for (const { items } of weeks) {
    for (const item of items) {
      if (item.format === 'reel') reels += 1;
      else photos += 1;
    }
  }
  const parts = [
    photos > 0 ? (photos === 1 ? '1 foto' : `${photos} fotos`) : '',
    reels > 0 ? (reels === 1 ? '1 reel' : `${reels} reels`) : '',
  ].filter(Boolean);
  if (parts.length === 0) return { summary: null, weeks: [] };
  return { summary: `Billy pide ${parts.join(' y ')}`, weeks };
}

/** Campaña mensual en el planner (AD-5): aprobar, rechazar o generar; la edición vive en Estrategia. */
export const MonthlyCampaignPanel: React.FC<MonthlyCampaignPanelProps> = ({ accountId, currentDate, onCampaignChanged }) => {
  const monthDate = getFirstOfDayOfMonth(currentDate);
  const { campaign, busy, error, generating, canGenerate, generate, resolve } =
    useMonthlyCampaign(accountId, monthDate, onCampaignChanged);

  if (!accountId || !campaign) return null;

  const strategyLink = `/strategy?account=${accountId}&tab=campana&month=${monthDate}`;
  const pending = campaign.status === 'pending_approval';
  const shots = summarizeShotList(campaign.shot_list);

  return (
    <div className="mcp mb-4">
      {pending && (
        <div className="mcp-pending" data-testid="campaign-pending">
          <div className="d-flex align-items-center gap-2 mb-1">
            <i className="bi bi-robot" />
            <strong>Billy propone una campaña para este mes</strong>
          </div>
          <p className="small mcp-muted mb-2">Apruébala o revísala y pide cambios en Estrategia.</p>
          <div className="d-flex gap-2 flex-wrap">
            <button type="button" className="btn btn-sm btn-success" onClick={() => resolve('approve')} disabled={busy}>
              <i className="bi bi-check-lg me-1" />Aprobar
            </button>
            <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => resolve('reject')} disabled={busy}>
              <i className="bi bi-x-lg me-1" />Rechazar
            </button>
            <Link to={strategyLink} className="btn btn-sm btn-outline-secondary">
              <i className="bi bi-pencil-square me-1" />Editar en Estrategia
            </Link>
          </div>
        </div>
      )}

      {shots.summary && (
        <div className="mcp-shots">
          <div className="mcp-shots-sum">
            <span className="mcp-glyph-attn" aria-hidden="true" />
            <span>
              <strong>{shots.summary}</strong>
            </span>
          </div>
          <details className="mcp-detail">
            <summary>Ver qué pide cada semana</summary>
            <div className="mcp-weeks">
              {shots.weeks.map(({ week, items }) => {
                const focus = campaign.weekly_focus?.[week];
                return (
                  <div key={week} className="mcp-week">
                    <h4>
                      Semana {week}
                      {focus ? ` · ${focus}` : ''}
                    </h4>
                    <ul className="mcp-shots-list">
                      {items.map((item, idx) => (
                        <li key={`${item.format}-${idx}`} className="mcp-shot-item">
                          <span className="mcp-shot-fmt">
                            {SHOT_FORMAT_LABELS[item.format] ?? item.format}
                          </span>
                          <span>{item.brief}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                );
              })}
            </div>
          </details>
        </div>
      )}

      {!pending && (
        <div className="d-flex align-items-center gap-2 flex-wrap">
          {canGenerate && (
            <button type="button" className="btn btn-sm mcp-btn-secondary" onClick={generate} disabled={busy || generating}>
              {generating
                ? <><span className="spinner-border spinner-border-sm me-1" />Generando...</>
                : <><i className="bi bi-robot me-1" />Generar con Billy</>}
            </button>
          )}
          <Link to={strategyLink} className="btn btn-sm btn-outline-secondary">
            <i className="bi bi-pencil-square me-1" />{campaign.id ? 'Editar en Estrategia' : 'Crear en Estrategia'}
          </Link>
        </div>
      )}

      {error && <div className="alert alert-danger py-2 px-3 small mt-2 mb-0">{error}</div>}
    </div>
  );
};
