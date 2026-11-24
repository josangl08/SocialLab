import React, { useCallback, useEffect, useState } from 'react';
import type { WorkshopStage } from '../../types';
import {
  telegramApi,
  type TelegramDestination,
  type TelegramReviewMode,
  type TelegramLinkTokenResponse,
} from '../../api/telegram';
import './TelegramPanel.css';

export interface TelegramPanelProps {
  accountId?: number;
  isLinked?: boolean;
  station?: WorkshopStage | 'input';
  embedded?: boolean;
  onClose?: () => void;
  onLinkStatusChange?: (linked: boolean) => void;
}

const FACTORIES: { key: string; label: string; short: string }[] = [
  { key: 'editorial', label: 'Editorial', short: 'Ed' },
  { key: 'rapid_reaction', label: 'Reacción Rápida', short: 'RR' },
  { key: 'daily_stories', label: 'Stories Diarias', short: 'SD' },
  { key: 'recycling', label: 'Reciclaje', short: 'Rc' },
  { key: 'radar', label: 'Radar', short: 'Ra' },
  { key: 'learning', label: 'Aprendizaje', short: 'Ap' },
];

const HOUR_BANDS = [
  { label: 'Madrugada', range: '0–5', from: 0, to: 5, pick: 6, icon: 'bi-moon-stars' },
  { label: 'Mañana', range: '6–11', from: 6, to: 11, pick: 9, icon: 'bi-brightness-alt-high' },
  { label: 'Tarde', range: '12–19', from: 12, to: 19, pick: 14, icon: 'bi-sun' },
  { label: 'Noche', range: '20–23', from: 20, to: 23, pick: 21, icon: 'bi-moon' },
];

// Posiciones del selector, de arriba abajo: de menos a más intervención
const MODE_POSITIONS: { value: TelegramReviewMode; label: string }[] = [
  { value: 'none', label: 'Silente' },
  { value: 'notify', label: 'Solo avisar' },
  { value: 'review', label: 'Con botones' },
];

export const TelegramPanel: React.FC<TelegramPanelProps> = ({
  accountId,
  isLinked = false,
  embedded = false,
  onClose,
  onLinkStatusChange,
}) => {
  const [linked, setLinked] = useState<boolean>(isLinked);
  const [tokenData, setTokenData] = useState<TelegramLinkTokenResponse | null>(null);
  const [linking, setLinking] = useState<boolean>(false);
  const [unlinking, setUnlinking] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [loadingSettings, setLoadingSettings] = useState<boolean>(false);
  const [savingSettings, setSavingSettings] = useState<boolean>(false);
  const [sendingTest, setSendingTest] = useState<boolean>(false);

  // Form states
  const [destinations, setDestinations] = useState<Record<string, TelegramDestination>>({});
  const [notifyFailures, setNotifyFailures] = useState<Record<string, boolean>>({});
  const [reviewModes, setReviewModes] = useState<Record<string, TelegramReviewMode>>({});

  const [openFactory, setOpenFactory] = useState<string | null>(null);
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
      setError('No se han podido cargar los ajustes de Telegram. Vuelve a intentarlo.');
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
      setError('No se ha podido generar el código de vinculación. Vuelve a intentarlo.');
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
      setError('No se ha podido desvincular la cuenta de Telegram. Vuelve a intentarlo.');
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
      await telegramApi.patchSettings(accountId, patchPayload);
      setNotice('Ajustes y matriz de enrutamiento guardados correctamente.');
    } catch {
      setError('No se ha podido guardar el enrutamiento de Telegram. Vuelve a intentarlo.');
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
      setError('No se ha podido enviar el mensaje de prueba a Telegram. Vuelve a intentarlo.');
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
      role={embedded ? undefined : 'dialog'}
      aria-label={embedded ? undefined : 'Buzón'}
      data-testid="telegram-panel"
    >
      <header className="telegram-panel__header d-flex justify-content-between align-items-center mb-3">
        <div>
          <h2 className="h5 fw-bold text-dark mb-0">Buzón</h2>
          <p className="small text-muted mb-0">Avisos y aprobaciones por Telegram</p>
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
        <header className="telegram-panel__head">
          <span className="telegram-panel__head-icon" aria-hidden="true">
            <i className="bi bi-link-45deg" />
          </span>
          <h3 className="telegram-panel__head-title">Vínculo con Telegram</h3>
        </header>

        <div className="telegram-panel__link-card">
          {linked ? (
            <div className="telegram-panel__link">
              <div className="telegram-panel__link-status">
                <span className="telegram-panel__lamp" aria-hidden="true" />
                <span className="telegram-panel__linked">Vinculado</span>
                <span className="telegram-panel__link-text">Tu cuenta está conectada con Telegram</span>
              </div>
              <div className="telegram-panel__link-actions">
                <button
                  type="button"
                  className="btn telegram-panel__btn-secondary"
                  onClick={() => handleSendTestMessage()}
                  disabled={sendingTest}
                >
                  {sendingTest ? 'Enviando...' : 'Probar destino'}
                </button>
                <button
                  type="button"
                  className="btn telegram-panel__btn-danger"
                  onClick={handleUnlink}
                  disabled={unlinking}
                >
                  {unlinking ? 'Desvinculando...' : 'Desvincular'}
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
                className="btn telegram-panel__btn-primary"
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

      {/* Mesa de canales: una tira por fábrica con selector de tres posiciones */}
      <section className="telegram-panel__section telegram-panel__routing">
        <header className="telegram-panel__head">
          <span className="telegram-panel__head-icon" aria-hidden="true">
            <i className="bi bi-sliders" />
          </span>
          <div>
            <h3 className="telegram-panel__head-title">Qué te cuenta cada fábrica</h3>
            <p className="telegram-panel__head-sub">Elige cuánto quieres saber de cada fábrica y dónde.</p>
          </div>
        </header>

        {loadingSettings ? (
          <div className="telegram-panel__loading">Cargando ajustes del Buzón...</div>
        ) : (
          <>
            <div className="telegram-panel__channels">
              {FACTORIES.map((f) => {
                const dest = destinations[f.key] ?? { chat_id: '', label: '' };
                const mode = reviewModes[f.key] ?? (f.key === 'editorial' ? 'review' : 'none');
                const position = MODE_POSITIONS.findIndex((m) => m.value === mode);
                const isOpen = openFactory === f.key;
                return (
                  <div key={f.key} className={`telegram-panel__channel${mode !== 'none' ? ' telegram-panel__channel--on' : ''}`}>
                    <span className={`telegram-panel__mini telegram-panel__mini--${f.key}`} aria-hidden="true">
                      {f.short}
                    </span>
                    <strong className="telegram-panel__channel-name">{f.label}</strong>
                    <span className="telegram-panel__channel-lamp" aria-hidden="true" />
                    <div
                      className="telegram-panel__rail"
                      role="radiogroup"
                      aria-label={`Nivel de ${f.label}`}
                    >
                      <span className="telegram-panel__rail-stop" aria-hidden="true" />
                      <span
                        className="telegram-panel__rail-knob"
                        style={{ top: `${3 + position * 31}px` }}
                        aria-hidden="true"
                      />
                      {MODE_POSITIONS.map((m, j) => (
                        <button
                          key={m.value}
                          type="button"
                          role="radio"
                          aria-checked={mode === m.value}
                          aria-label={m.label}
                          className="telegram-panel__rail-pos"
                          style={{ top: `${j * 31 + 1}px` }}
                          onClick={() => updateReviewMode(f.key, m.value)}
                        />
                      ))}
                    </div>
                    <span className="telegram-panel__channel-mode">
                      {MODE_POSITIONS[position]?.label}
                      {notifyFailures[f.key] && mode !== 'none' && (
                        <small className="telegram-panel__channel-fail">solo si falla</small>
                      )}
                    </span>
                    <button
                      type="button"
                      className="telegram-panel__dest-chip"
                      aria-expanded={isOpen}
                      aria-label={`Destino de ${f.label}`}
                      onClick={() => setOpenFactory(isOpen ? null : f.key)}
                    >
                      {dest.label || 'Principal'}
                    </button>
                  </div>
                );
              })}
            </div>

            {openFactory && (
              <div className="telegram-panel__dest-edit">
                <label className="telegram-panel__dest-label">
                  Destino de {FACTORIES.find((f) => f.key === openFactory)?.label}
                  <input
                    type="text"
                    className="form-control form-control-sm"
                    placeholder="Tema o destino (ej. #editorial)"
                    aria-label={`Tema de ${FACTORIES.find((f) => f.key === openFactory)?.label}`}
                    value={destinations[openFactory]?.label ?? ''}
                    onChange={(e) => updateDestinationLabel(openFactory, e.target.value)}
                  />
                </label>
                <label className="telegram-panel__fail-only" htmlFor={`fail-check-${openFactory}`}>
                  <input
                    id={`fail-check-${openFactory}`}
                    type="checkbox"
                    checked={Boolean(notifyFailures[openFactory])}
                    onChange={(e) => toggleNotifyFailures(openFactory, e.target.checked)}
                  />
                  Solo si falla
                </label>
                <span className="telegram-panel__hint">Vacío = el chat principal.</span>
              </div>
            )}

            <div className="telegram-panel__actions">
              <button
                type="button"
                className="btn telegram-panel__btn-secondary btn-sm"
                onClick={() => handleSendTestMessage()}
                disabled={sendingTest}
              >
                {sendingTest ? 'Enviando...' : 'Enviar prueba'}
              </button>
              <button
                type="button"
                className="btn telegram-panel__btn-primary"
                onClick={handleSaveRouting}
                disabled={savingSettings}
              >
                {savingSettings ? 'Guardando...' : 'Guardar cambios'}
              </button>
            </div>
          </>
        )}
      </section>

      {/* Resumen diario y avisos, con vista previa del mensaje */}
      <section className="telegram-panel__section telegram-panel__destination">
        <header className="telegram-panel__head">
          <span className="telegram-panel__head-icon" aria-hidden="true">
            <i className="bi bi-clock" />
          </span>
          <div>
            <h3 className="telegram-panel__head-title">Resumen diario y avisos</h3>
            <p className="telegram-panel__head-sub">Billy te escribe cada día a la hora que elijas.</p>
          </div>
        </header>

        <div className="telegram-panel__brief">
          <div className="telegram-panel__brief-top">
            <label htmlFor="telegram-briefing-switch" className="telegram-panel__brief-title">
              <input
                id="telegram-briefing-switch"
                type="checkbox"
                role="switch"
                checked={briefingEnabled}
                onChange={(e) => setBriefingEnabled(e.target.checked)}
              />
              Resumen diario
            </label>
            <span className="telegram-panel__brief-hour">{briefingHour}:00</span>
          </div>

          <div className="telegram-panel__bands" role="radiogroup" aria-label="Franja del resumen">
            {HOUR_BANDS.map((band) => {
              const active = briefingHour >= band.from && briefingHour <= band.to;
              return (
                <button
                  key={band.label}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  className="telegram-panel__band"
                  onClick={() => setBriefingHour(active ? briefingHour : band.pick)}
                >
                  <i className={`bi ${band.icon}`} aria-hidden="true" />
                  <span>{band.label}</span>
                  <small>{band.range}</small>
                </button>
              );
            })}
          </div>

          <div className="telegram-panel__stepper" role="group" aria-label="Hora del resumen (0–23)">
            <button
              type="button"
              className="telegram-panel__step"
              aria-label="Una hora antes"
              onClick={() => setBriefingHour((briefingHour + 23) % 24)}
            >
              −
            </button>
            <output className="telegram-panel__time" aria-live="polite">
              {String(briefingHour).padStart(2, '0')}:00
            </output>
            <button
              type="button"
              className="telegram-panel__step"
              aria-label="Una hora después"
              onClick={() => setBriefingHour((briefingHour + 1) % 24)}
            >
              +
            </button>
          </div>

          <div className="telegram-panel__switches">
            <label htmlFor="telegram-notify-status">
              <input
                id="telegram-notify-status"
                type="checkbox"
                role="switch"
                checked={notifyStatus}
                onChange={(e) => setNotifyStatus(e.target.checked)}
              />
              Avisos de publicación
            </label>
            <label htmlFor="telegram-notify-reconnect">
              <input
                id="telegram-notify-reconnect"
                type="checkbox"
                role="switch"
                checked={notifyReconnect}
                onChange={(e) => setNotifyReconnect(e.target.checked)}
              />
              Avisos de reconexión
            </label>
          </div>

          <div className="telegram-panel__preview">
            <small>Así lo verás en Telegram</small>
            <div className="telegram-panel__msg">
              <strong>Billy · resumen de hoy</strong>
              Hoy tienes publicaciones programadas y piezas esperando tu visto bueno.
              <div className="telegram-panel__msg-btns">
                <span>Ver pendientes</span>
                <span>Más tarde</span>
              </div>
            </div>
          </div>

          <div className="telegram-panel__actions">
            <button
              type="button"
              className="btn telegram-panel__btn-secondary"
              onClick={handleSaveRouting}
              disabled={savingSettings}
            >
              {savingSettings ? 'Guardando...' : 'Guardar resumen'}
            </button>
          </div>
        </div>
      </section>
    </div>
  );
};
