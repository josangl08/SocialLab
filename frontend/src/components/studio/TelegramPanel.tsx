import React, { useCallback, useEffect, useState } from 'react';
import type { WorkshopStage } from '../../types';
import {
  telegramApi,
  type TelegramSettings,
  type TelegramDestination,
  type TelegramReviewMode,
  type TelegramLinkTokenResponse,
} from '../../api/telegram';
import './TelegramPanel.css';

export interface TelegramPanelProps {
  accountId?: number;
  isLinked?: boolean;
  station?: WorkshopStage | 'input';
  onClose?: () => void;
  onLinkStatusChange?: (linked: boolean) => void;
}

const FACTORIES: { key: string; label: string }[] = [
  { key: 'editorial', label: 'Editorial' },
  { key: 'rapid_reaction', label: 'Reacción Rápida' },
  { key: 'daily_stories', label: 'Stories Diarias' },
  { key: 'recycling', label: 'Reciclaje' },
  { key: 'radar', label: 'Radar' },
  { key: 'learning', label: 'Aprendizaje' },
];

export const TelegramPanel: React.FC<TelegramPanelProps> = ({
  accountId,
  isLinked = false,
  station,
  onClose,
  onLinkStatusChange,
}) => {
  const [linked, setLinked] = useState<boolean>(isLinked);
  const [tokenData, setTokenData] = useState<TelegramLinkTokenResponse | null>(null);
  const [linking, setLinking] = useState<boolean>(false);
  const [unlinking, setUnlinking] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [settings, setSettings] = useState<TelegramSettings | null>(null);
  const [loadingSettings, setLoadingSettings] = useState<boolean>(false);
  const [savingSettings, setSavingSettings] = useState<boolean>(false);
  const [sendingTest, setSendingTest] = useState<boolean>(false);

  // Form states
  const [destinations, setDestinations] = useState<Record<string, TelegramDestination>>({});
  const [notifyFailures, setNotifyFailures] = useState<Record<string, boolean>>({});
  const [reviewModes, setReviewModes] = useState<Record<string, TelegramReviewMode>>({});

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
        setDestinations(data.destinations ?? {});
        setNotifyFailures(data.notify_failures ?? {});
        setReviewModes(data.review_mode ?? {});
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

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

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

  const handleSaveRouting = async () => {
    if (!accountId) return;
    setSavingSettings(true);
    setError(null);
    setNotice(null);
    try {
      const patchPayload = {
        destinations,
        notify_failures: notifyFailures,
        review_mode: reviewModes,
        briefing: {
          enabled: briefingEnabled,
          hour: briefingHour,
        },
        notify_status: notifyStatus,
        notify_reconnect: notifyReconnect,
      };
      const updated = await telegramApi.patchSettings(accountId, patchPayload);
      setSettings(updated);
      setNotice('Ajustes y matriz de enrutamiento guardados correctamente.');
    } catch {
      setError('Error al guardar el enrutamiento de Telegram.');
    } finally {
      setSavingSettings(false);
    }
  };

  const handleSendTestMessage = async (factoryKey?: string) => {
    if (!accountId) return;
    setSendingTest(true);
    setError(null);
    setNotice(null);
    try {
      const dest = factoryKey ? destinations[factoryKey] : undefined;
      await telegramApi.sendTestMessage({
        account_id: accountId,
        chat_id: dest?.chat_id,
        thread_id: dest?.thread_id,
        factory: factoryKey,
      });
      setNotice('Mensaje de prueba enviado a Telegram.');
    } catch {
      setError('Error al enviar el mensaje de prueba a Telegram.');
    } finally {
      setSendingTest(false);
    }
  };

  const updateDestinationLabel = (factoryKey: string, label: string) => {
    setDestinations((prev) => ({
      ...prev,
      [factoryKey]: {
        ...(prev[factoryKey] ?? { chat_id: '' }),
        label,
      },
    }));
  };

  const updateReviewMode = (factoryKey: string, mode: TelegramReviewMode) => {
    setReviewModes((prev) => ({
      ...prev,
      [factoryKey]: mode,
    }));
  };

  const toggleNotifyFailures = (factoryKey: string, val: boolean) => {
    setNotifyFailures((prev) => ({
      ...prev,
      [factoryKey]: val,
    }));
  };

  return (
    <div
      className="telegram-panel"
      role="dialog"
      aria-label="Hermes Connect"
      data-testid="telegram-panel"
    >
      <header className="telegram-panel__header d-flex justify-content-between align-items-center mb-3">
        <div>
          <h2 className="h5 fw-bold text-dark mb-0">Hermes Connect</h2>
          <p className="small text-muted mb-0">Control de canales, temas y avisos por Telegram</p>
        </div>
        {onClose && (
          <button
            type="button"
            className="btn-close"
            onClick={onClose}
            aria-label="Cerrar"
          />
        )}
      </header>

      {error && <div className="alert alert-danger py-2 mb-3">{error}</div>}
      {notice && <div className="alert alert-success py-2 mb-3">{notice}</div>}

      {/* Vínculo con Telegram */}
      <section className="telegram-panel__section telegram-panel__input mb-4">
        <header className="mb-2">
          <h3 className="h6 fw-bold text-dark mb-1">Vínculo con Telegram</h3>
        </header>

        <div className="card p-3 bg-light border">
          {linked ? (
            <div>
              <div className="d-flex align-items-center justify-content-between mb-3">
                <div className="d-flex align-items-center gap-2">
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

              <div className="d-flex align-items-center gap-2">
                <button
                  type="button"
                  className="btn btn-outline-primary btn-sm"
                  onClick={() => handleSendTestMessage()}
                  disabled={sendingTest}
                >
                  {sendingTest ? 'Enviando...' : 'Probar destino'}
                </button>
              </div>
            </div>
          ) : (
            <div>
              <p className="small text-muted mb-3">
                Genera un código temporal para vincular tu chat o supergrupo de Telegram.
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

      {/* Matriz de Enrutamiento por Fábrica */}
      <section className="telegram-panel__section telegram-panel__routing mb-4">
        <header className="d-flex justify-content-between align-items-center mb-2">
          <div>
            <h3 className="h6 fw-bold text-dark mb-1">Matriz de enrutamiento por fábrica</h3>
            <p className="small text-muted mb-0">
              Personaliza el chat o tema de cada fábrica y su nivel de supervisión.
            </p>
          </div>
        </header>

        {loadingSettings ? (
          <div className="text-center py-3 text-muted small">Cargando matriz de enrutamiento...</div>
        ) : (
          <div className="card p-3 border">
            <div className="d-flex flex-column gap-3 mb-3">
              {FACTORIES.map((f) => {
                const dest = destinations[f.key] ?? { chat_id: '', label: '' };
                const mode = reviewModes[f.key] ?? (f.key === 'editorial' ? 'review' : 'none');
                const onlyFailures = Boolean(notifyFailures[f.key]);

                return (
                  <div key={f.key} className="border-bottom pb-3">
                    <div className="d-flex justify-content-between align-items-center mb-2">
                      <strong className="text-dark small">{f.label}</strong>
                      <div className="form-check form-switch mb-0">
                        <input
                          id={`fail-check-${f.key}`}
                          className="form-check-input"
                          type="checkbox"
                          role="switch"
                          checked={onlyFailures}
                          onChange={(e) => toggleNotifyFailures(f.key, e.target.checked)}
                        />
                        <label htmlFor={`fail-check-${f.key}`} className="form-check-label small text-muted">
                          Solo si falla
                        </label>
                      </div>
                    </div>

                    <div className="row g-2">
                      <div className="col-sm-6">
                        <input
                          type="text"
                          className="form-control form-control-sm"
                          placeholder="Tema o destino (ej. #editorial)"
                          aria-label={`Tema de ${f.label}`}
                          value={dest.label ?? ''}
                          onChange={(e) => updateDestinationLabel(f.key, e.target.value)}
                        />
                      </div>
                      <div className="col-sm-6">
                        <select
                          className="form-select form-select-sm"
                          aria-label={`Nivel de ${f.label}`}
                          value={mode}
                          onChange={(e) => updateReviewMode(f.key, e.target.value as TelegramReviewMode)}
                        >
                          <option value="review">Revisar con botones</option>
                          <option value="notify">Solo avisar</option>
                          <option value="none">Silente</option>
                        </select>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="d-flex justify-content-between align-items-center">
              <button
                type="button"
                className="btn btn-outline-secondary btn-sm"
                onClick={() => handleSendTestMessage()}
                disabled={sendingTest}
              >
                {sendingTest ? 'Enviando...' : 'Enviar prueba'}
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={handleSaveRouting}
                disabled={savingSettings}
              >
                {savingSettings ? 'Guardando...' : 'Guardar enrutamiento'}
              </button>
            </div>
          </div>
        )}
      </section>

      {/* Briefing y Alertas */}
      <section className="telegram-panel__section telegram-panel__destination">
        <header className="mb-2">
          <h3 className="h6 fw-bold text-dark mb-1">Briefing y alertas</h3>
          <p className="small text-muted mb-0">
            Resumen diario matutino y alertas de reconexión.
          </p>
        </header>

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

          <div className="d-flex justify-content-end">
            <button
              type="button"
              className="btn btn-outline-primary btn-sm"
              onClick={handleSaveRouting}
              disabled={savingSettings}
            >
              {savingSettings ? 'Guardando...' : 'Guardar briefing'}
            </button>
          </div>
        </div>
      </section>
    </div>
  );
};
