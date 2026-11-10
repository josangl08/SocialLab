import React, { useCallback, useEffect, useState } from 'react';
import type { WorkshopStage } from '../../types';
import { telegramApi, type TelegramSettings, type TelegramLinkTokenResponse } from '../../api/telegram';
import { workshopsApi } from '../../api/workshops';
import './TelegramPanel.css';

export interface TelegramPanelProps {
  accountId?: number;
  isLinked?: boolean;
  station?: WorkshopStage | 'input';
  onClose?: () => void;
  onLinkStatusChange?: (linked: boolean) => void;
}

interface MindDecision {
  id: string | number;
  verb: string;
  origin?: string;
  created_at?: string;
}

const FACTORY_REVIEW_LIST: { key: string; altKey?: string; label: string }[] = [
  { key: 'editorial', altKey: 'editorial_planner', label: 'Editorial' },
  { key: 'rapid_reaction', label: 'Reacción Rápida' },
  { key: 'daily_stories', altKey: 'stories', label: 'Stories Diarias' },
  { key: 'recycling', altKey: 'repurposing_evergreen', label: 'Reciclaje' },
  { key: 'radar', altKey: 'radar_intelligence', label: 'Radar' },
  { key: 'learning', label: 'Aprendizaje' },
];

export const TelegramPanel: React.FC<TelegramPanelProps> = ({
  accountId,
  isLinked = false,
  station = 'input',
  onLinkStatusChange,
}) => {
  const [linked, setLinked] = useState<boolean>(isLinked);
  const [tokenData, setTokenData] = useState<TelegramLinkTokenResponse | null>(null);
  const [linking, setLinking] = useState<boolean>(false);
  const [unlinking, setUnlinking] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Activity in fabrication station
  const [decisions, setDecisions] = useState<MindDecision[]>([]);
  const [loadingActivity, setLoadingActivity] = useState<boolean>(false);

  // Settings for review & destination stations
  const [settings, setSettings] = useState<TelegramSettings | null>(null);
  const [loadingSettings, setLoadingSettings] = useState<boolean>(false);
  const [savingSettings, setSavingSettings] = useState<boolean>(false);

  // Form states in destination station
  const [briefingEnabled, setBriefingEnabled] = useState<boolean>(true);
  const [briefingHour, setBriefingHour] = useState<number>(9);
  const [notifyStatus, setNotifyStatus] = useState<boolean>(true);
  const [notifyReconnect, setNotifyReconnect] = useState<boolean>(true);

  useEffect(() => {
    setLinked(isLinked);
  }, [isLinked]);

  const loadSettings = useCallback(async () => {
    if (!accountId) return;
    setLoadingSettings(true);
    try {
      const data = await telegramApi.getSettings(accountId);
      setSettings(data);
      if (data) {
        setBriefingEnabled(data.briefing?.enabled ?? true);
        setBriefingHour(data.briefing?.hour ?? 9);
        setNotifyStatus(data.notify_status ?? true);
        setNotifyReconnect(data.notify_reconnect ?? true);
      }
    } catch {
      setError('No se pudieron cargar los ajustes de Telegram.');
    } finally {
      setLoadingSettings(false);
    }
  }, [accountId]);

  const loadActivity = useCallback(async () => {
    if (!accountId) return;
    setLoadingActivity(true);
    setError(null);
    try {
      const res = await workshopsApi.listMindDecisions(accountId, { factory: 'telegram' });
      setDecisions(Array.isArray(res?.data) ? (res.data as unknown as MindDecision[]) : []);
    } catch {
      setError('No se pudo cargar la actividad de Telegram.');
    } finally {
      setLoadingActivity(false);
    }
  }, [accountId]);

  useEffect(() => {
    if (station === 'fabrication') {
      void loadActivity();
    } else if (station === 'review' || station === 'destination') {
      void loadSettings();
    }
  }, [station, loadActivity, loadSettings]);

  const handleGenerateToken = async () => {
    setLinking(true);
    setError(null);
    try {
      const data = await telegramApi.generateLinkToken();
      setTokenData(data);
    } catch {
      setError('Error al generar el token de vinculación.');
    } finally {
      setLinking(false);
    }
  };

  const handleUnlink = async () => {
    if (!accountId) return;
    setUnlinking(true);
    setError(null);
    try {
      await telegramApi.unlinkAccount(accountId);
      setLinked(false);
      setTokenData(null);
      setNotice('Cuenta desvinculada de Telegram.');
      onLinkStatusChange?.(false);
    } catch {
      setError('Error al desvincular la cuenta de Telegram.');
    } finally {
      setUnlinking(false);
    }
  };

  const handleSaveSettings = async () => {
    if (!accountId) return;
    setSavingSettings(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await telegramApi.patchSettings(accountId, {
        briefing: {
          enabled: briefingEnabled,
          hour: briefingHour,
        },
        notify_status: notifyStatus,
        notify_reconnect: notifyReconnect,
      });
      setSettings(updated);
      setNotice('Ajustes guardados correctamente.');
    } catch {
      setError('Error al guardar los ajustes de avisos.');
    } finally {
      setSavingSettings(false);
    }
  };

  return (
    <div className="telegram-panel" data-testid="telegram-panel">
      {error && <div className="alert alert-danger py-2 mb-3">{error}</div>}
      {notice && <div className="alert alert-success py-2 mb-3">{notice}</div>}

      {/* ESTACIÓN ENTRADA: VÍNCULO */}
      {station === 'input' && (
        <section className="telegram-panel__section telegram-panel__input">
          <header className="mb-3">
            <h3 className="h6 fw-bold text-dark mb-1">Vínculo con Telegram</h3>
            <p className="small text-muted mb-0">
              Conecta tu cuenta para recibir notificaciones y aprobar o revisar desde Telegram.
            </p>
          </header>

          <div className="card p-3 mb-3 bg-light border">
            {linked ? (
              <div>
                <div className="d-flex align-items-center gap-2 mb-3">
                  <span className="badge bg-success">Vinculado</span>
                  <span className="small text-dark fw-semibold">Tu cuenta está conectada con Telegram</span>
                </div>
                <button
                  type="button"
                  className="btn btn-outline-danger btn-sm"
                  onClick={handleUnlink}
                  disabled={unlinking}
                >
                  {unlinking ? 'Desvinculando...' : 'Desvincular'}
                </button>
              </div>
            ) : (
              <div>
                <p className="small text-muted mb-3">
                  Genera un código temporal para vincular tu chat privado o de grupo de Telegram.
                </p>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={handleGenerateToken}
                  disabled={linking}
                >
                  {linking ? 'Generando...' : 'Vincular'}
                </button>

                {tokenData && (
                  <div className="alert alert-info mt-3 mb-0 py-2">
                    <p className="mb-0 small">
                      Código de vinculación: <strong>{tokenData.link_token || tokenData.token}</strong>
                    </p>
                  </div>
                )}
              </div>
            )}
          </div>
        </section>
      )}

      {/* ESTACIÓN FÁBRICA: ACTIVIDAD POR CHAT */}
      {station === 'fabrication' && (
        <section className="telegram-panel__section telegram-panel__fabrication">
          <header className="mb-3">
            <h3 className="h6 fw-bold text-dark mb-1">Actividad reciente por chat</h3>
            <p className="small text-muted mb-0">
              Decisiones, revisiones y ediciones realizadas a través de Telegram.
            </p>
          </header>

          {loadingActivity ? (
            <div className="text-center py-4 text-muted small">Cargando actividad...</div>
          ) : decisions.length === 0 ? (
            <div className="text-center py-4 text-muted small">No hay actividad reciente por chat.</div>
          ) : (
            <div className="d-flex flex-column gap-2">
              {decisions.map((dec) => (
                <div key={dec.id} className="card p-3 border shadow-sm">
                  <div className="d-flex justify-content-between align-items-center">
                    <span className="fw-semibold text-dark">{dec.verb}</span>
                    {dec.origin && (
                      <span className="badge bg-light text-muted border">
                        {dec.origin}
                      </span>
                    )}
                  </div>
                  {dec.created_at && (
                    <small className="text-muted mt-1">
                      {new Date(dec.created_at).toLocaleString('es-ES')}
                    </small>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* ESTACIÓN REVISIÓN: QUÉ FÁBRICAS REVISAN */}
      {station === 'review' && (
        <section className="telegram-panel__section telegram-panel__review">
          <header className="mb-3">
            <h3 className="h6 fw-bold text-dark mb-1">Revisión por Telegram</h3>
            <p className="small text-muted mb-0">
              Qué fábricas tienen habilitada la revisión o notificación en el chat.
            </p>
          </header>

          {loadingSettings ? (
            <div className="text-center py-4 text-muted small">Cargando configuración...</div>
          ) : (
            <div className="list-group">
              {FACTORY_REVIEW_LIST.map((f) => {
                const mode =
                  settings?.review_mode?.[f.key] ??
                  (f.altKey ? settings?.review_mode?.[f.altKey] : undefined) ??
                  'none';
                const modeLabel =
                  mode === 'review'
                    ? 'Avisarme y revisar en Telegram'
                    : mode === 'notify'
                    ? 'Avisarme por Telegram'
                    : 'No avisar';
                const badgeClass =
                  mode === 'review'
                    ? 'bg-primary'
                    : mode === 'notify'
                    ? 'bg-info text-dark'
                    : 'bg-light text-muted border';

                return (
                  <div
                    key={f.key}
                    className="list-group-item d-flex justify-content-between align-items-center py-2"
                  >
                    <div>
                      <strong className="text-dark small">{f.label}</strong>
                    </div>
                    <span className={`badge ${badgeClass} small`}>{modeLabel}</span>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* ESTACIÓN DESTINO: CONFIGURACIÓN DE AVISOS */}
      {station === 'destination' && (
        <section className="telegram-panel__section telegram-panel__destination">
          <header className="mb-3">
            <h3 className="h6 fw-bold text-dark mb-1">Configuración de avisos</h3>
            <p className="small text-muted mb-0">
              Controla los resúmenes diarios y notificaciones de publicación en Telegram.
            </p>
          </header>

          {loadingSettings ? (
            <div className="text-center py-4 text-muted small">Cargando configuración...</div>
          ) : (
            <div className="card p-3 border bg-light">
              <div className="form-check form-switch mb-3">
                <input
                  id="telegram-briefing-switch"
                  className="form-check-input"
                  type="checkbox"
                  role="switch"
                  checked={briefingEnabled}
                  onChange={(e) => setBriefingEnabled(e.target.checked)}
                />
                <label
                  htmlFor="telegram-briefing-switch"
                  className="form-check-label fw-semibold text-dark small"
                >
                  Resumen diario (Briefing)
                </label>
              </div>

              <div className="mb-3">
                <label
                  htmlFor="telegram-briefing-hour"
                  className="form-label small text-muted mb-1"
                >
                  Hora del resumen (0–23)
                </label>
                <input
                  id="telegram-briefing-hour"
                  className="form-control form-control-sm"
                  type="number"
                  min="0"
                  max="23"
                  value={briefingHour}
                  onChange={(e) => setBriefingHour(parseInt(e.target.value, 10) || 0)}
                />
              </div>

              <div className="form-check form-switch mb-3">
                <input
                  id="telegram-notify-status"
                  className="form-check-input"
                  type="checkbox"
                  role="switch"
                  checked={notifyStatus}
                  onChange={(e) => setNotifyStatus(e.target.checked)}
                />
                <label
                  htmlFor="telegram-notify-status"
                  className="form-check-label fw-semibold text-dark small"
                >
                  Avisos de publicación
                </label>
              </div>

              <div className="form-check form-switch mb-3">
                <input
                  id="telegram-notify-reconnect"
                  className="form-check-input"
                  type="checkbox"
                  role="switch"
                  checked={notifyReconnect}
                  onChange={(e) => setNotifyReconnect(e.target.checked)}
                />
                <label
                  htmlFor="telegram-notify-reconnect"
                  className="form-check-label fw-semibold text-dark small"
                >
                  Avisos de reconexión
                </label>
              </div>

              <div className="d-flex justify-content-end mt-2">
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={handleSaveSettings}
                  disabled={savingSettings}
                >
                  {savingSettings ? 'Guardando...' : 'Guardar cambios'}
                </button>
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
};
