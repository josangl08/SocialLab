import React, { useState } from 'react';
import { apiClient } from '../../api/client';
import type { AccountSummary, InstagramAccount } from '../../types';
import { useAccountModalBehavior } from './useAccountModalBehavior';
import './AccountKey.css';
import './DisconnectAccountModal.css';

interface DisconnectAccountModalProps {
  account: InstagramAccount;
  summary: AccountSummary | null;
  onClose: () => void;
  onDisconnected: (accountId: number) => void;
}

export const DisconnectAccountModal: React.FC<DisconnectAccountModalProps> = ({
  account,
  summary,
  onClose,
  onDisconnected,
}) => {
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { dialogRef, keepBtnRef, handleDialogKeyDown, handleScrimClick } = useAccountModalBehavior({
    submitting,
    onClose,
  });

  const displayUsername = account.username || account.account_name || String(account.id);
  const showScheduledCallout = summary === null || summary.scheduled > 0;

  const handleConfirm = async () => {
    setSubmitting(true);
    setError(null);
    try {
      await apiClient.delete(`/instagram/accounts/${account.id}/connection`);
      onDisconnected(account.id);
    } catch {
      setError('No se ha desconectado la cuenta. Vuelve a intentarlo.');
      setSubmitting(false);
    }
  };

  return (
    <div className="acct-scrim" onClick={handleScrimClick}>
      <div
        ref={dialogRef}
        className="acct-modal acct-on-light"
        role="dialog"
        aria-modal="true"
        aria-labelledby="acct-disconnect-title"
        onKeyDown={handleDialogKeyDown}
      >
        <div className="acct-modal-body">
          <h2 id="acct-disconnect-title" className="acct-modal-title">
            ¿Desconectar @{displayUsername}?
          </h2>
          <p className="acct-modal-desc">
            SocialLab dejará de publicar, sincronizar y avisar por esta cuenta. Puedes reconectarla cuando quieras.
          </p>
          <ul className="acct-keeps">
            <li>
              {summary !== null
                ? `Se conservan las ${summary.total} publicaciones, las métricas, la estrategia y la memoria de Billy.`
                : 'Se conservan las publicaciones, las métricas, la estrategia y la memoria de Billy.'}
            </li>
          </ul>
          {showScheduledCallout && (
            <div className="acct-callout acct-callout-attn">
              {summary !== null
                ? `${summary.scheduled} publicaciones programadas volverán a borrador y no se publicarán.`
                : 'Las publicaciones programadas volverán a borrador y no se publicarán.'}
            </div>
          )}
          <ul className="acct-loses">
            <li>Telegram se desvincula. Tendrás que vincularlo de nuevo al reconectar.</li>
            <li>La carpeta de Drive deja de vigilarse hasta que reconectes.</li>
          </ul>
          {error && (
            <div className="acct-callout acct-callout-fail" role="alert">
              {error}
            </div>
          )}
        </div>
        <div className="acct-modal-foot">
          <button
            ref={keepBtnRef}
            type="button"
            className="acct-key"
            onClick={onClose}
            disabled={submitting}
          >
            Conservar conexión
          </button>
          <span className="acct-modal-spacer" />
          <button
            type="button"
            className={`acct-key acct-key-primary-light${submitting ? ' acct-key-working' : ''}`}
            onClick={handleConfirm}
            disabled={submitting}
          >
            {submitting ? 'Desconectando…' : 'Desconectar cuenta'}
          </button>
        </div>
      </div>
    </div>
  );
};
