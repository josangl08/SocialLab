import React from 'react';
import { apiClient } from '../../api/client';
import type { AccountSummary, InstagramAccount } from '../../types';
import { useAccountModalBehavior } from './useAccountModalBehavior';
import './AccountKey.css';
import './DisconnectAccountModal.css';
import './DeleteAccountModal.css';

export type AccountSummaryState =
  | { status: 'loading'; data: null }
  | { status: 'ok'; data: AccountSummary }
  | { status: 'error'; data: null };

interface DeleteAccountModalProps {
  account: InstagramAccount;
  summaryState: AccountSummaryState;
  onRetrySummary: () => void;
  onClose: () => void;
  onDeleted: (accountId: number) => void;
}

export const DeleteAccountModal: React.FC<DeleteAccountModalProps> = ({
  account,
  summaryState,
  onRetrySummary,
  onClose,
  onDeleted,
}) => {
  const [confirmText, setConfirmText] = React.useState('');
  const [submitting, setSubmitting] = React.useState(false);
  const [deleteError, setDeleteError] = React.useState<string | null>(null);

  const { dialogRef, keepBtnRef, handleDialogKeyDown, handleScrimClick } = useAccountModalBehavior({
    submitting,
    onClose,
  });

  const displayUsername = account.username || account.account_name || String(account.id);

  const canDelete =
    summaryState.status === 'ok' &&
    !submitting &&
    confirmText.trim() === `@${displayUsername}`;

  const handleConfirm = async () => {
    if (!canDelete) return;
    setSubmitting(true);
    setDeleteError(null);
    try {
      await apiClient.delete(`/instagram/accounts/${account.id}`);
      onDeleted(account.id);
    } catch {
      setDeleteError('No se ha eliminado la cuenta. Vuelve a intentarlo.');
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
        aria-labelledby="acct-delete-title"
        onKeyDown={handleDialogKeyDown}
      >
        <div className="acct-modal-body">
          <h2 id="acct-delete-title" className="acct-modal-title">
            ¿Eliminar @{displayUsername} y todos sus datos?
          </h2>
          <p className="acct-modal-desc">
            Se borra la cuenta de SocialLab con todo lo que cuelga de ella. Tu cuenta de Instagram no cambia.
          </p>

          {summaryState.status === 'loading' && (
            <div className="acct-counts acct-skeleton" aria-busy="true" aria-label="Contando publicaciones">
              <div className="acct-count"><b>000</b><span>Publicadas</span></div>
              <div className="acct-count"><b>000</b><span>Programadas</span></div>
              <div className="acct-count"><b>000</b><span>Borradores</span></div>
            </div>
          )}

          {summaryState.status === 'error' && (
            <div className="acct-callout acct-callout-fail" role="alert">
              <div>No se ha podido contar lo que se borrará. Vuelve a intentarlo antes de eliminar.</div>
              <button
                type="button"
                className="acct-key acct-key-sm acct-retry-btn"
                onClick={() => {
                  // El botón desaparece al recontar: el foco no puede quedarse fuera del modal.
                  keepBtnRef.current?.focus();
                  onRetrySummary();
                }}
              >
                Volver a contar
              </button>
            </div>
          )}

          {summaryState.status === 'ok' && (
            <div className="acct-counts">
              <div className="acct-count"><b>{summaryState.data.published}</b><span>Publicadas</span></div>
              <div className="acct-count"><b>{summaryState.data.scheduled}</b><span>Programadas</span></div>
              <div className="acct-count"><b>{summaryState.data.draft}</b><span>Borradores</span></div>
            </div>
          )}

          <ul className="acct-loses">
            <li>Métricas, audiencia e historial de seguidores</li>
            <li>Estrategia, campañas y referentes</li>
            <li>Memoria de Billy, decisiones y lecciones</li>
            <li>Sesiones y propuestas de Studio</li>
          </ul>

          <div className="acct-callout acct-callout-fail">
            No se puede deshacer.
          </div>

          <label className="acct-field">
            Escribe @{displayUsername} para confirmar
            <input
              type="text"
              value={confirmText}
              onChange={e => setConfirmText(e.target.value)}
              autoComplete="off"
              spellCheck={false}
              placeholder={`@${displayUsername}`}
              disabled={summaryState.status !== 'ok' || submitting}
            />
          </label>

          {deleteError && (
            <div className="acct-callout acct-callout-fail" role="alert">
              {deleteError}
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
            Conservar cuenta
          </button>
          <span className="acct-modal-spacer" />
          <button
            type="button"
            className={`acct-key acct-key-danger-fill${submitting ? ' acct-key-working' : ''}`}
            onClick={handleConfirm}
            disabled={!canDelete}
          >
            {submitting ? 'Eliminando…' : 'Eliminar cuenta'}
          </button>
        </div>
      </div>
    </div>
  );
};
