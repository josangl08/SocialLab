import React, { useEffect, useState, useCallback, useRef } from 'react';
import 'bootstrap-icons/font/bootstrap-icons.css';
import { Link } from 'react-router-dom';
import { apiClient, ApiError } from '../../api/client';
import type { AccountSummary, InstagramAccount, LoginType } from '../../types';
import { AccountTimezoneSettings } from './AccountTimezoneSettings';
import { DeleteAccountModal, type AccountSummaryState } from './DeleteAccountModal';
import { DisconnectAccountModal } from './DisconnectAccountModal';
import { LoginMethodModal } from './LoginMethodModal';
import { LOGIN_METHODS } from './loginMethods';
import './AccountKey.css';
import './AccountsPage.css';

type TokenStatus = 'valid' | 'expiring' | 'expired';

function getTokenStatus(expiresAt: string | null | undefined, tokenInvalid?: boolean): TokenStatus {
  if (tokenInvalid) return 'expired';
  if (!expiresAt) return 'expired';
  const exp = new Date(expiresAt);
  const now = new Date();
  const diffDays = (exp.getTime() - now.getTime()) / (1000 * 60 * 60 * 24);
  if (diffDays < 0) return 'expired';
  if (diffDays < 7) return 'expiring';
  return 'valid';
}

function extractDriveFolderId(input: string): string {
  const match = input.match(/\/folders\/([a-zA-Z0-9_-]+)/);
  return match ? match[1] : input.trim();
}

const AccountsPage: React.FC = () => {
  const [accounts, setAccounts] = useState<InstagramAccount[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // Selector de tipo de login: abierto para una cuenta nueva ({}) o para cambiar el de una existente
  const [loginChooser, setLoginChooser] = useState<{ accountId?: number; current?: LoginType } | null>(null);
  const [checkingSummaryId, setCheckingSummaryId] = useState<number | null>(null);
  const [disconnectModal, setDisconnectModal] = useState<{
    account: InstagramAccount;
    summary: AccountSummary | null;
  } | null>(null);
  const [deleteModalAccount, setDeleteModalAccount] = useState<InstagramAccount | null>(null);
  const [summaryStates, setSummaryStates] = useState<Record<number, AccountSummaryState>>({});
  const [leavingAccountId, setLeavingAccountId] = useState<number | null>(null);
  const [toastMessage, setToastMessage] = useState<string | null>(null);

  const [telegramLinking, setTelegramLinking] = useState<number | null>(null);
  const [telegramUnlinking, setTelegramUnlinking] = useState<number | null>(null);
  const [linkTokens, setLinkTokens] = useState<Record<number, string>>({});
  const [driveSaving, setDriveSaving] = useState<number | null>(null);
  const [driveUnlinking, setDriveUnlinking] = useState<number | null>(null);
  const [driveInputs, setDriveInputs] = useState<Record<number, string>>({});
  const [driveSuccess, setDriveSuccess] = useState<Record<number, boolean>>({});
  const [driveConnected, setDriveConnected] = useState<boolean>(false);
  const [driveConnectedBanner, setDriveConnectedBanner] = useState(false);
  const [instagramError, setInstagramError] = useState<string | null>(null);

  const headingRef = useRef<HTMLHeadingElement>(null);
  const disconnectBtnRefs = useRef<Record<number, HTMLButtonElement | null>>({});
  const reconnectBtnRefs = useRef<Record<number, HTMLButtonElement | null>>({});
  const deleteBtnRefs = useRef<Record<number, HTMLButtonElement | null>>({});
  const pendingFocusReconnectIdRef = useRef<number | null>(null);
  const toastTimerRef = useRef<number | null>(null);
  const leavingTimerRef = useRef<number | null>(null);

  const showToast = useCallback((msg: string) => {
    setToastMessage(msg);
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    toastTimerRef.current = window.setTimeout(() => {
      setToastMessage(null);
      toastTimerRef.current = null;
    }, 2600);
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
      if (leavingTimerRef.current !== null) window.clearTimeout(leavingTimerRef.current);
    };
  }, []);

  const fetchAccountSummary = useCallback(async (accountId: number): Promise<AccountSummary | null> => {
    try {
      const res = await apiClient.get<{ data: AccountSummary }>(`/instagram/accounts/${accountId}/summary`);
      return res.data;
    } catch {
      return null;
    }
  }, []);

  const loadAccountSummary = useCallback(async (accountId: number) => {
    setSummaryStates(prev => ({ ...prev, [accountId]: { status: 'loading', data: null } }));
    const data = await fetchAccountSummary(accountId);
    setSummaryStates(prev => ({
      ...prev,
      [accountId]: data ? { status: 'ok', data } : { status: 'error', data: null },
    }));
  }, [fetchAccountSummary]);

  const fetchAccounts = useCallback(async () => {
    const token = localStorage.getItem('authToken');
    if (!token) return;
    try {
      const data = await apiClient.get<InstagramAccount[]>('/instagram/accounts?include_inactive=true');
      setAccounts(data);
      const inactive = data.filter(a => a.is_active === false);
      for (const acc of inactive) {
        void loadAccountSummary(acc.id);
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.detail : 'Error al cargar cuentas');
    } finally {
      setLoading(false);
    }
  }, [loadAccountSummary]);

  useEffect(() => {
    fetchAccounts();

    // Handle ?drive_connected=true redirect from OAuth callback
    const params = new URLSearchParams(window.location.search);
    if (params.get('drive_connected') === 'true') {
      setDriveConnectedBanner(true);
      setTimeout(() => setDriveConnectedBanner(false), 5000);
      window.history.replaceState({}, '', window.location.pathname);
    }

    // ?instagram_error=no_linked_page: Facebook Login sin Página con Instagram vinculado
    if (params.get('instagram_error') === 'no_linked_page') {
      setInstagramError(
        'Ninguna de las Páginas de Facebook que autorizaste tiene una cuenta profesional de Instagram vinculada. '
        + 'Vincúlala desde la configuración de la Página o conecta con Instagram.'
      );
      window.history.replaceState({}, '', window.location.pathname);
    }

    // Fetch Drive connection status for the current user
    const token = localStorage.getItem('authToken');
    if (token) {
      apiClient.get<{ connected: boolean }>('/api/drive/status')
        .then(data => setDriveConnected(data.connected === true))
        .catch(() => {});
    }
  }, [fetchAccounts]);

  useEffect(() => {
    if (pendingFocusReconnectIdRef.current !== null) {
      const id = pendingFocusReconnectIdRef.current;
      const btn = reconnectBtnRefs.current[id];
      if (btn) {
        btn.focus();
        pendingFocusReconnectIdRef.current = null;
      }
    }
  }, [accounts]);

  const handleOpenDisconnect = async (account: InstagramAccount) => {
    setCheckingSummaryId(account.id);
    const summary = await fetchAccountSummary(account.id);
    setCheckingSummaryId(null);
    setDisconnectModal({ account, summary });
  };

  const handleCloseDisconnect = () => {
    const accountId = disconnectModal?.account.id;
    setDisconnectModal(null);
    if (accountId !== undefined) {
      disconnectBtnRefs.current[accountId]?.focus();
    }
  };

  const handleDisconnected = (accountId: number) => {
    const target = disconnectModal?.account ?? accounts.find(a => a.id === accountId);
    const prevSummary = disconnectModal?.summary ?? null;
    const displayUsername = target?.username || target?.account_name || String(accountId);

    setDisconnectModal(null);
    pendingFocusReconnectIdRef.current = accountId;

    if (prevSummary) {
      setSummaryStates(prev => ({
        ...prev,
        [accountId]: {
          status: 'ok',
          data: {
            ...prevSummary,
            draft: prevSummary.draft + prevSummary.scheduled,
            scheduled: 0,
          },
        },
      }));
    } else {
      void loadAccountSummary(accountId);
    }

    setAccounts(prev =>
      prev.map(a =>
        a.id === accountId
          ? { ...a, is_active: false, token_invalid: true, telegram_chat_id: null }
          : a
      )
    );
    setLinkTokens(prev => {
      const next = { ...prev };
      delete next[accountId];
      return next;
    });

    showToast(`@${displayUsername} desconectada`);
  };

  const handleCloseDelete = () => {
    const accountId = deleteModalAccount?.id;
    setDeleteModalAccount(null);
    if (accountId !== undefined) {
      deleteBtnRefs.current[accountId]?.focus();
    }
  };

  const handleDeleted = (accountId: number) => {
    const target = deleteModalAccount ?? accounts.find(a => a.id === accountId);
    const displayUsername = target?.username || target?.account_name || String(accountId);

    setDeleteModalAccount(null);
    setLeavingAccountId(accountId);
    showToast(`@${displayUsername} eliminada`);
    headingRef.current?.focus();

    if (leavingTimerRef.current !== null) {
      window.clearTimeout(leavingTimerRef.current);
    }
    leavingTimerRef.current = window.setTimeout(() => {
      setAccounts(prev => prev.filter(a => a.id !== accountId));
      setLeavingAccountId(null);
      leavingTimerRef.current = null;
    }, 200);
  };

  const handleTelegramLink = async (accountId: number) => {
    const token = localStorage.getItem('authToken');
    if (!token) return;
    setTelegramLinking(accountId);
    try {
      const data = await apiClient.post<{ token: string }>('/api/telegram/generate-link-token');
      setLinkTokens(prev => ({ ...prev, [accountId]: data.token }));
    } catch (e) {
      alert(e instanceof ApiError ? e.detail : 'Error al generar token');
    } finally {
      setTelegramLinking(null);
    }
  };

  const handleTelegramUnlink = async (accountId: number) => {
    const token = localStorage.getItem('authToken');
    if (!token) return;
    setTelegramUnlinking(accountId);
    try {
      await apiClient.put(`/instagram/accounts/${accountId}/config`, { telegram_chat_id: null });
      setAccounts(prev => prev.map(a => a.id === accountId ? { ...a, telegram_chat_id: null } : a));
      setLinkTokens(prev => { const next = { ...prev }; delete next[accountId]; return next; });
    } catch (e) {
      alert(e instanceof ApiError ? e.detail : 'Error al desvincular');
    } finally {
      setTelegramUnlinking(null);
    }
  };

  const handleDriveSave = async (accountId: number, input: string) => {
    const folderId = extractDriveFolderId(input);
    if (!folderId) return;
    const token = localStorage.getItem('authToken');
    if (!token) return;
    setDriveSaving(accountId);
    try {
      await apiClient.put(`/instagram/accounts/${accountId}/config`, { drive_folder_id: folderId });
      setAccounts(prev => prev.map(a => a.id === accountId ? { ...a, drive_folder_id: folderId } : a));
      setDriveInputs(prev => { const next = { ...prev }; delete next[accountId]; return next; });
      setDriveSuccess(prev => ({ ...prev, [accountId]: true }));
      setTimeout(() => setDriveSuccess(prev => { const next = { ...prev }; delete next[accountId]; return next; }), 3000);
    } catch (e) {
      alert(e instanceof ApiError ? e.detail : 'Error al vincular carpeta');
    } finally {
      setDriveSaving(null);
    }
  };

  const handleDriveUnlink = async (accountId: number) => {
    const token = localStorage.getItem('authToken');
    if (!token) return;
    setDriveUnlinking(accountId);
    try {
      await apiClient.put(`/instagram/accounts/${accountId}/config`, { drive_folder_id: null });
      setAccounts(prev => prev.map(a => a.id === accountId ? { ...a, drive_folder_id: null } : a));
    } catch (e) {
      alert(e instanceof ApiError ? e.detail : 'Error al desvincular carpeta');
    } finally {
      setDriveUnlinking(null);
    }
  };

  const handleDisconnectDrive = async () => {
    const token = localStorage.getItem('authToken');
    if (!token) return;
    await apiClient.delete('/api/drive/auth');
    setDriveConnected(false);
  };

  const handleConnect = async (method: LoginType, accountId?: number) => {
    const token = localStorage.getItem('authToken');
    if (!token) return;
    try {
      const body = accountId !== undefined
        ? { account_id: String(accountId), method }
        : { method };
      const { url } = await apiClient.post<{ url: string }>('/instagram/login-url', body);
      window.location.href = url;
    } catch (e) {
      alert(e instanceof ApiError ? e.detail : 'Error al conectar con Instagram');
    }
  };

  const handleConnectDrive = async (accountId: number) => {
    const token = localStorage.getItem('authToken');
    if (!token) return;
    try {
      const { url } = await apiClient.post<{ url: string }>('/api/drive/auth-url', { account_id: accountId });
      window.location.href = url;
    } catch (e) {
      alert(e instanceof ApiError ? e.detail : 'Error al conectar con Google Drive');
    }
  };

  const statusBadge = (status: TokenStatus) => {
    if (status === 'valid') return (
      <span className="st-badge st-badge-success">
        <i className="bi bi-check-circle"></i>Conectada
      </span>
    );
    if (status === 'expiring') return (
      <span className="st-badge st-badge-warning">
        <i className="bi bi-exclamation-triangle"></i>Expira pronto
      </span>
    );
    return (
      <span className="st-badge st-badge-danger">
        <i className="bi bi-x-circle"></i>Reconectar
      </span>
    );
  };

  const spinner = <span className="spinner-border spinner-border-sm" role="status" style={{ width: 12, height: 12 }}></span>;

  if (loading) return (
    <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}>
      <div className="spinner-border" style={{ color: 'var(--sl-indigo)' }} role="status"></div>
    </div>
  );

  if (error) return (
    <div style={{ background: 'rgba(252,165,165,0.08)', border: '1px solid rgba(252,165,165,0.2)', borderRadius: 12, padding: '12px 16px', color: 'var(--sl-red)', fontSize: 14 }}>
      {error}
    </div>
  );

  return (
    <>
      {driveConnectedBanner && (
        <div className="st-success-msg" style={{ marginBottom: 16 }}>
          <i className="bi bi-check-circle-fill"></i>
          Google Drive conectado correctamente
        </div>
      )}

      {instagramError && (
        <div className="alert alert-warning py-2" role="alert" style={{ marginBottom: 16 }}>
          <i className="bi bi-exclamation-triangle me-1"></i>
          {instagramError}
        </div>
      )}

      {/* Accounts header */}
      <div className="st-accounts-header">
        <h3 ref={headingRef} tabIndex={-1} className="st-accounts-title">
          <i className="bi bi-instagram"></i>
          Cuentas de Instagram
        </h3>
        <button className="st-btn st-btn-primary st-btn-sm" onClick={() => setLoginChooser({})}>
          <i className="bi bi-plus-circle"></i>Conectar cuenta
        </button>
      </div>

      {accounts.length === 0 ? (
        <div className="st-empty">
          <i className="bi bi-instagram"></i>
          No tienes cuentas de Instagram conectadas.
          <br />
          <button className="st-btn st-btn-ghost st-btn-sm" style={{ marginTop: 12 }} onClick={() => setLoginChooser({})}>
            Conectar ahora
          </button>
        </div>
      ) : (
        <div className="st-accounts-grid">
          {accounts.map(account => {
            if (account.is_active === false) {
              const summaryEntry = summaryStates[account.id];
              const summary = summaryEntry?.status === 'ok' ? summaryEntry.data : null;
              const displayUsername = account.username || account.account_name || `Cuenta ${account.id}`;
              return (
                <article
                  key={account.id}
                  className={`st-account-card acct-card-off${leavingAccountId === account.id ? ' acct-card-leaving' : ''}`}
                  aria-label={`@${displayUsername}, desconectada`}
                >
                  <div className="acct-off-who">
                    {account.profile_picture_url ? (
                      <img
                        src={account.profile_picture_url}
                        alt={account.username || ''}
                        className="acct-off-avatar acct-off-avatar-img"
                      />
                    ) : (
                      <div className="acct-off-avatar acct-off-avatar-fallback" aria-hidden="true">
                        <i className="bi bi-person"></i>
                      </div>
                    )}
                    <div className="acct-off-identity">
                      <div className="acct-off-handle">@{displayUsername}</div>
                      {account.account_name && (
                        <div className="acct-off-meta">{account.account_name}</div>
                      )}
                    </div>
                  </div>

                  <div className="acct-off-row">
                    <span className="acct-status acct-status-off">
                      <span className="acct-glyph-off" aria-hidden="true"></span>
                      Desconectada
                    </span>
                  </div>

                  <div className="acct-off-note">
                    {summary !== null ? (
                      <>
                        Sus <b>{summary.total} publicaciones</b>, las métricas y la configuración se conservan. No aparece en el resto de la app hasta que la reconectes.
                      </>
                    ) : (
                      'Sus publicaciones, las métricas y la configuración se conservan. No aparece en el resto de la app hasta que la reconectes.'
                    )}
                  </div>

                  <div className="acct-off-actions">
                    <button
                      ref={el => { reconnectBtnRefs.current[account.id] = el; }}
                      type="button"
                      className="acct-key acct-key-primary-dark acct-key-sm"
                      onClick={() => handleConnect(account.login_type ?? 'instagram', account.id)}
                    >
                      Reconectar
                    </button>
                    <button
                      ref={el => { deleteBtnRefs.current[account.id] = el; }}
                      type="button"
                      className="acct-key acct-key-danger-outline acct-key-sm"
                      onClick={() => {
                        setDeleteModalAccount(account);
                        // Se recuenta al abrir: la cifra de la tarjeta puede estar vieja.
                        // Con error se muestra el aviso con «Volver a contar»; en carga ya hay una petición en curso.
                        if (summaryStates[account.id]?.status === 'ok') void loadAccountSummary(account.id);
                      }}
                    >
                      Eliminar cuenta y datos
                    </button>
                  </div>

                  <div className="acct-off-sub">
                    <span className="acct-off-sub-label">Telegram</span>
                    <span className="acct-off-meta">Vincúlalo de nuevo al reconectar</span>
                  </div>

                  {account.drive_folder_id && (
                    <div className="acct-off-sub">
                      <span className="acct-off-sub-label">Google Drive</span>
                      <span className="acct-off-meta">Carpeta guardada, sin vigilar</span>
                    </div>
                  )}
                </article>
              );
            }

            const status = getTokenStatus(account.expires_at, account.token_invalid);
            const isChecking = checkingSummaryId === account.id;
            return (
              <div key={account.id} className="st-account-card">
                {/* Profile row */}
                <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 12 }}>
                  {account.profile_picture_url ? (
                    <img
                      src={account.profile_picture_url}
                      alt={account.username || ''}
                      style={{ width: 44, height: 44, borderRadius: '50%', objectFit: 'cover', flexShrink: 0 }}
                    />
                  ) : (
                    <div style={{
                      width: 44, height: 44, borderRadius: '50%', flexShrink: 0,
                      background: 'var(--sl-surface-2)', border: '1px solid var(--sl-border-2)',
                      display: 'flex', alignItems: 'center', justifyContent: 'center'
                    }}>
                      <i className="bi bi-person" style={{ color: 'var(--sl-muted)', fontSize: 18 }}></i>
                    </div>
                  )}
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600, fontSize: '0.9rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      @{account.username || account.account_name || `Cuenta ${account.id}`}
                    </div>
                    {account.account_name && (
                      <div className="st-meta">{account.account_name}</div>
                    )}
                  </div>
                </div>

                {/* Status + followers */}
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
                  {statusBadge(status)}
                  {account.followers_count != null && (
                    <span className="st-meta">
                      <i className="bi bi-people"></i>
                      {account.followers_count.toLocaleString()} seguidores
                    </span>
                  )}
                </div>

                {/* Tipo de login y lo que no incluye */}
                {account.login_type && (
                  <div className="account-login-row">
                    <div className="account-login-info">
                      <span className={`account-login-badge account-login-${account.login_type}`}>
                        <i className={`bi ${LOGIN_METHODS[account.login_type].icon}`}></i>
                        Conectada con {LOGIN_METHODS[account.login_type].name}
                      </span>
                      <span className="account-login-limit">
                        <i className="bi bi-info-circle"></i>{LOGIN_METHODS[account.login_type].limitation}
                      </span>
                    </div>
                    <button
                      className="st-btn st-btn-ghost st-btn-sm"
                      onClick={() => setLoginChooser({ accountId: account.id, current: account.login_type })}
                    >
                      Cambiar
                    </button>
                  </div>
                )}

                {/* Expiry */}
                {account.expires_at && (
                  <div className="st-meta" style={{ marginBottom: 12 }}>
                    <i className="bi bi-clock"></i>
                    Expira: {new Date(account.expires_at).toLocaleDateString('es-ES')}
                  </div>
                )}

                {/* Actions */}
                <div style={{ display: 'flex', gap: 8 }}>
                  {status !== 'valid' && (
                    <button className="st-btn st-btn-accent st-btn-sm" style={{ flex: 1 }} onClick={() => handleConnect(account.login_type ?? 'instagram', account.id)}>
                      <i className="bi bi-arrow-repeat"></i>Reconectar
                    </button>
                  )}
                  <button
                    ref={el => { disconnectBtnRefs.current[account.id] = el; }}
                    type="button"
                    className={`acct-key acct-key-secondary-dark acct-key-sm${isChecking ? ' acct-key-working' : ''}`}
                    onClick={() => handleOpenDisconnect(account)}
                    disabled={isChecking}
                  >
                    {isChecking ? 'Comprobando…' : 'Desconectar'}
                  </button>
                </div>

                {/* Telegram */}
                <div className="st-card-row">
                  <div className="st-card-row-label">
                    <i className="bi bi-telegram" style={{ color: '#29b6f6' }}></i>
                    Telegram
                  </div>
                  {account.telegram_chat_id ? (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <span className="st-badge st-badge-success">Vinculado</span>
                      <button
                        className="st-btn st-btn-ghost st-btn-sm"
                        onClick={() => handleTelegramUnlink(account.id)}
                        disabled={telegramUnlinking === account.id}
                      >
                        {telegramUnlinking === account.id ? spinner : 'Unlink'}
                      </button>
                    </div>
                  ) : (
                    <>
                      <button
                        className="st-btn st-btn-ghost st-btn-sm"
                        onClick={() => handleTelegramLink(account.id)}
                        disabled={telegramLinking === account.id}
                      >
                        {telegramLinking === account.id ? spinner : <><i className="bi bi-telegram"></i>Link Telegram</>}
                      </button>
                      {linkTokens[account.id] && (
                        <div style={{ marginTop: 8 }}>
                          <div className="st-meta">Envía al bot:</div>
                          <code className="st-code">/start {linkTokens[account.id]}</code>
                        </div>
                      )}
                    </>
                  )}
                </div>

                {/* Google Drive */}
                <div className="st-card-row">
                  <div className="st-card-row-label">
                    <i className="bi bi-google" style={{ color: '#ea4335' }}></i>
                    Google Drive
                  </div>
                  {!driveConnected ? (
                    <button
                      type="button"
                      className="st-btn st-btn-ghost st-btn-sm"
                      onClick={() => handleConnectDrive(account.id)}
                    >
                      <i className="bi bi-google"></i>Conectar Drive
                    </button>
                  ) : (
                    <div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
                        <span className="st-badge st-badge-success">Drive conectado</span>
                        <button
                          className="st-btn st-btn-ghost st-btn-sm"
                          onClick={handleDisconnectDrive}
                        >
                          Desconectar
                        </button>
                      </div>
                      {account.drive_folder_id ? (
                        <div>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                            <span className="st-badge st-badge-success">Carpeta vinculada</span>
                            <button
                              className="st-btn st-btn-ghost st-btn-sm"
                              onClick={() => handleDriveUnlink(account.id)}
                              disabled={driveUnlinking === account.id}
                            >
                              {driveUnlinking === account.id ? spinner : 'Unlink'}
                            </button>
                          </div>
                          {driveSuccess[account.id] && (
                            <div className="st-success-msg">
                              <i className="bi bi-check-circle-fill"></i>
                              Carpeta sincronizada correctamente
                            </div>
                          )}
                        </div>
                      ) : (
                        <div>
                          <div style={{ display: 'flex', gap: 8 }}>
                            <input
                              className="st-input"
                              type="text"
                              placeholder="URL o ID de carpeta de Google Drive"
                              value={driveInputs[account.id] ?? ''}
                              onChange={e => setDriveInputs(prev => ({ ...prev, [account.id]: e.target.value }))}
                            />
                            <button
                              className="st-btn st-btn-ghost st-btn-sm"
                              style={{ flexShrink: 0 }}
                              onClick={() => handleDriveSave(account.id, driveInputs[account.id] ?? '')}
                              disabled={driveSaving === account.id || !driveInputs[account.id]?.trim()}
                            >
                              {driveSaving === account.id ? spinner : <><i className="bi bi-folder-symlink"></i>Vincular</>}
                            </button>
                          </div>
                          <div className="st-meta" style={{ marginTop: 5 }}>
                            Puedes pegar la URL completa de la carpeta
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {/* Time zones */}
                <div className="st-card-row">
                  <AccountTimezoneSettings
                    account={account}
                    onUpdate={zones => setAccounts(prev => prev.map(a => a.id === account.id ? { ...a, ...zones } : a))}
                  />
                </div>

                {/* Strategy */}
                <div className="st-card-row">
                  <Link
                    to={`/strategy?account=${account.id}`}
                    className="st-btn st-btn-accent st-strategy-link"
                  >
                    <i className="bi bi-robot"></i>
                    Estrategia →
                    {account.sector && (
                      <span className="st-badge st-badge-success st-strategy-badge">
                        Activa
                      </span>
                    )}
                  </Link>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {loginChooser && (
        <LoginMethodModal
          current={loginChooser.current}
          onChoose={method => handleConnect(method, loginChooser.accountId)}
          onClose={() => setLoginChooser(null)}
        />
      )}

      {disconnectModal && (
        <DisconnectAccountModal
          account={disconnectModal.account}
          summary={disconnectModal.summary}
          onClose={handleCloseDisconnect}
          onDisconnected={handleDisconnected}
        />
      )}

      {deleteModalAccount && (
        <DeleteAccountModal
          account={deleteModalAccount}
          summaryState={summaryStates[deleteModalAccount.id] ?? { status: 'loading', data: null }}
          onRetrySummary={() => void loadAccountSummary(deleteModalAccount.id)}
          onClose={handleCloseDelete}
          onDeleted={handleDeleted}
        />
      )}

      {toastMessage && (
        <div className="acct-toast" role="status">
          {toastMessage}
        </div>
      )}
    </>
  );
};

export default AccountsPage;
