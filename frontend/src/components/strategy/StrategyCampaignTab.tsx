import React, { useEffect, useState } from 'react';
import { CampaignChatBox } from '../../features/agent/CampaignChatBox';
import { useMonthlyCampaign } from '../../features/agent/useMonthlyCampaign';
import './StrategyCampaignTab.css';

const SHOT_FORMAT_LABELS: Record<string, string> = {
  post: 'post',
  carousel: 'carrusel',
  story: 'story',
  reel: 'reel',
};

export interface StrategyCampaignTabProps {
  accountId: number;
  monthDate: string;
  onMonthChange: (month: string) => void;
  onDirtyChange: (dirty: boolean) => void;
}

/** Pestaña Campaña (AD-3): campaña de un mes con Hermes, chat y formulario completo. */
export const StrategyCampaignTab: React.FC<StrategyCampaignTabProps> = ({
  accountId, monthDate, onMonthChange, onDirtyChange,
}) => {
  const {
    campaign, busy, error, savedFlash, generating, dirty, canGenerate,
    generate, resolve, save, update, applyChatUpdate,
  } = useMonthlyCampaign(accountId, monthDate);
  const [showChat, setShowChat] = useState(false);
  const [newMilestoneDate, setNewMilestoneDate] = useState('');
  const [newMilestoneEvent, setNewMilestoneEvent] = useState('');

  useEffect(() => { onDirtyChange(dirty); }, [dirty, onDirtyChange]);

  const addMilestone = () => {
    const event = newMilestoneEvent.trim();
    if (!campaign || !newMilestoneDate || !event) return;
    update({ milestones: [...campaign.milestones, { date: newMilestoneDate, event }].sort((a, b) => a.date.localeCompare(b.date)) });
    setNewMilestoneDate('');
    setNewMilestoneEvent('');
  };

  return (
    <div className="sct">
      <div className="d-flex align-items-center gap-2 flex-wrap mb-3">
        <label className="sct-label mb-0" htmlFor="sct-month">Mes</label>
        <input id="sct-month" type="month" className="form-control form-control-sm sct-input sct-month"
          value={monthDate.slice(0, 7)} onChange={e => { if (e.target.value) onMonthChange(`${e.target.value}-01`); }} />
      </div>

      {!campaign ? (
        <div className="d-flex justify-content-center py-4"><div className="spinner-border text-primary" role="status" /></div>
      ) : (
        <>
          {campaign.status === 'pending_approval' && (
            <div className="sct-pending" data-testid="campaign-pending">
              <div className="d-flex align-items-center gap-2 mb-1">
                <i className="bi bi-robot" />
                <strong>Billy propone una campaña para este mes</strong>
              </div>
              <p className="small sct-muted mb-2">Revísala, pide cambios en el chat o apruébala.</p>
              <div className="d-flex gap-2 flex-wrap">
                <button type="button" className="btn btn-sm btn-success" onClick={() => resolve('approve')} disabled={busy}>
                  <i className="bi bi-check-lg me-1" />Aprobar
                </button>
                <button type="button" className="btn btn-sm btn-outline-danger"
                  onClick={() => { setShowChat(false); resolve('reject'); }} disabled={busy}>
                  <i className="bi bi-x-lg me-1" />Rechazar
                </button>
              </div>
            </div>
          )}

          {(canGenerate || campaign.id) && (
            <div className="d-flex align-items-center gap-2 flex-wrap mb-3">
              {canGenerate && (
                <button type="button" className="btn btn-sm sct-btn-secondary" onClick={generate} disabled={busy || generating}>
                  {generating
                    ? <><span className="spinner-border spinner-border-sm me-1" />Generando...</>
                    : <><i className="bi bi-robot me-1" />Generar con Billy</>}
                </button>
              )}
              {campaign.id && (
                <button type="button" className="btn btn-sm btn-outline-secondary" aria-expanded={showChat}
                  onClick={() => setShowChat(v => !v)}>
                  <i className="bi bi-chat-dots me-1" />Chat con Billy
                </button>
              )}
            </div>
          )}

          {error && <div className="alert alert-danger py-2 px-3 small mb-3">{error}</div>}

          {showChat && campaign.id && (
            <div className="mb-3">
              <CampaignChatBox campaignId={campaign.id} accountId={accountId} monthDate={monthDate}
                onCampaignUpdated={applyChatUpdate} />
            </div>
          )}

          <div className="sct-form">
            <div className="mb-3">
              <span className="sct-label">Modo de estrategia</span>
              <div className="d-flex gap-2">
                {(['commercial_campaign', 'personal_storyline'] as const).map(mode => (
                  <button key={mode} type="button" aria-pressed={campaign.strategy_mode === mode}
                    className={`btn btn-sm flex-grow-1 ${campaign.strategy_mode === mode ? 'sct-btn-primary' : 'btn-outline-secondary'}`}
                    onClick={() => update({ strategy_mode: mode })}>
                    {mode === 'commercial_campaign' ? 'Campaña comercial' : 'Hilo personal'}
                  </button>
                ))}
              </div>
            </div>
            <div className="mb-3">
              <label className="sct-label" htmlFor="sct-title">Título</label>
              <input id="sct-title" className="form-control form-control-sm sct-input" value={campaign.title}
                onChange={e => update({ title: e.target.value })} placeholder="Ej: Lanzamiento Producto X / Viaje a Japón" />
            </div>
            <div className="mb-3">
              <label className="sct-label" htmlFor="sct-description">Descripción</label>
              <textarea id="sct-description" className="form-control form-control-sm sct-input" rows={3} value={campaign.description}
                onChange={e => update({ description: e.target.value })} placeholder="Ej: Foco en dar a conocer las ventajas de X..." />
            </div>
            <div className="mb-3">
              <span className="sct-label">Hitos</span>
              {campaign.milestones.map((m, i) => (
                <div key={`${m.date}-${i}`} className="sct-milestone">
                  <span className="sct-milestone-date">{m.date}</span>
                  <span className="flex-grow-1">{m.event}</span>
                  <button type="button" className="sct-remove" aria-label={`Quitar hito ${m.event}`}
                    onClick={() => update({ milestones: campaign.milestones.filter((_, j) => j !== i) })}>
                    <i className="bi bi-trash" />
                  </button>
                </div>
              ))}
              <div className="d-flex gap-2">
                <input type="date" aria-label="Fecha del hito" className="form-control form-control-sm sct-input sct-date"
                  value={newMilestoneDate} onChange={e => setNewMilestoneDate(e.target.value)} />
                <input className="form-control form-control-sm sct-input" aria-label="Nuevo hito" placeholder="Nuevo hito..."
                  value={newMilestoneEvent} onChange={e => setNewMilestoneEvent(e.target.value)}
                  onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addMilestone(); } }} />
                <button type="button" className="btn btn-sm btn-outline-secondary" onClick={addMilestone} aria-label="Añadir hito">
                  <i className="bi bi-plus" />
                </button>
              </div>
            </div>
            <div className="mb-3">
              <span className="sct-label">Foco por semana</span>
              {(() => {
                const shotList = campaign.shot_list;
                const hasShotList = Boolean(
                  shotList && Object.values(shotList).some(items => Array.isArray(items) && items.length > 0)
                );
                const shotsTitle =
                  campaign.strategy_mode === 'personal_storyline'
                    ? 'Idea para fotografiar'
                    : 'Fotos para producir';
                return (['1', '2', '3', '4'] as const).map(week => {
                  const weekShots = shotList?.[week] ?? [];
                  return (
                    <div key={week} className="sct-week-block mb-2">
                      <div className="d-flex align-items-center gap-2">
                        <span className="sct-week">Semana {week}</span>
                        <input className="form-control form-control-sm sct-input" aria-label={`Foco semana ${week}`}
                          value={campaign.weekly_focus[week] || ''} placeholder={`Foco para la semana ${week}`}
                          onChange={e => update({ weekly_focus: { ...campaign.weekly_focus, [week]: e.target.value } })} />
                      </div>
                      {hasShotList && (
                        <div className="sct-shots-box">
                          <div className="sct-shots-title">
                            <span className="sct-glyph-attn" aria-hidden="true" />
                            <span>{shotsTitle}</span>
                          </div>
                          {weekShots.length > 0 ? (
                            <ul className="sct-shots-list">
                              {weekShots.map((shot, idx) => (
                                <li key={`${shot.format}-${idx}`} className="sct-shot-item">
                                  <span className="sct-shot-fmt">
                                    {SHOT_FORMAT_LABELS[shot.format] ?? shot.format}
                                  </span>
                                  <span>{shot.brief}</span>
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <p className="sct-shots-empty mb-0">
                              Billy no ha pedido fotos para esta semana.
                            </p>
                          )}
                        </div>
                      )}
                    </div>
                  );
                });
              })()}
            </div>
            <div className="d-flex justify-content-end align-items-center gap-2">
              {dirty && <span className="small sct-muted">Cambios sin guardar</span>}
              {savedFlash && !dirty && <span className="small sct-saved"><i className="bi bi-check2-circle me-1" />Guardada</span>}
              <button type="button" className="btn btn-sm sct-btn-primary" onClick={save} disabled={busy}>Guardar campaña</button>
            </div>
          </div>
        </>
      )}
    </div>
  );
};
