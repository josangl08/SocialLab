import React from 'react';
import { Link } from 'react-router-dom';
import { useMonthlyCampaign } from '../../features/agent/useMonthlyCampaign';
import { getFirstOfDayOfMonth } from '../../utils/campaign';
import './MonthlyCampaignPanel.css';

interface MonthlyCampaignPanelProps {
  accountId: number | null;
  currentDate: Date;
  /** Se llama tras crear, aprobar o rechazar la campaña (el banner se refresca). */
  onCampaignChanged: () => void;
}

/** Campaña mensual en el planner (AD-5): aprobar, rechazar o generar; la edición vive en Estrategia. */
export const MonthlyCampaignPanel: React.FC<MonthlyCampaignPanelProps> = ({ accountId, currentDate, onCampaignChanged }) => {
  const monthDate = getFirstOfDayOfMonth(currentDate);
  const { campaign, busy, error, generating, canGenerate, generate, resolve } =
    useMonthlyCampaign(accountId, monthDate, onCampaignChanged);

  if (!accountId || !campaign) return null;

  const strategyLink = `/strategy?account=${accountId}&tab=campana&month=${monthDate}`;
  const pending = campaign.status === 'pending_approval';

  return (
    <div className="mcp mb-4">
      {pending && (
        <div className="mcp-pending" data-testid="campaign-pending">
          <div className="d-flex align-items-center gap-2 mb-1">
            <i className="bi bi-robot" />
            <strong>Hermes propone una campaña para este mes</strong>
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

      {!pending && (
        <div className="d-flex align-items-center gap-2 flex-wrap">
          {canGenerate && (
            <button type="button" className="btn btn-sm btn-outline-primary" onClick={generate} disabled={busy || generating}>
              {generating
                ? <><span className="spinner-border spinner-border-sm me-1" />Generando...</>
                : <><i className="bi bi-robot me-1" />Generar con Hermes</>}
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
