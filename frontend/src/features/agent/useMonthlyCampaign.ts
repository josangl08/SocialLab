import { useEffect, useState } from 'react';
import { apiClient, ApiError } from '../../api/client';
import type { MonthlyCampaign } from '../../types';
import { withCampaignDefaults } from '../../utils/campaign';

const POLL_MS = 4000;
const POLL_TIMEOUT_MS = 45000;

const editable = (c: MonthlyCampaign) =>
  JSON.stringify([c.strategy_mode, c.title, c.description, c.milestones, c.weekly_focus]);

/**
 * Campaña mensual de una cuenta (AD-2): carga, generación con Hermes (sondeo),
 * aprobar/rechazar, edición local y guardado. `onChanged` avisa tras cada cambio en el servidor.
 */
export const useMonthlyCampaign = (accountId: number | null, monthDate: string, onChanged?: () => void) => {
  const [campaign, setCampaign] = useState<MonthlyCampaign | null>(null);
  const [saved, setSaved] = useState<MonthlyCampaign | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedFlash, setSavedFlash] = useState(false);
  const [genStartedAt, setGenStartedAt] = useState<number | null>(null);

  const load = (data: Partial<MonthlyCampaign> | null) => {
    if (!accountId) return;
    const merged = withCampaignDefaults(accountId, monthDate, data);
    setCampaign(merged);
    setSaved(merged);
  };

  /** Aplica a borrador y referencia un cambio que ya está en el servidor. */
  const applyServer = (patch: Partial<MonthlyCampaign>) => {
    setCampaign(prev => (prev ? { ...prev, ...patch } : prev));
    setSaved(prev => (prev ? { ...prev, ...patch } : prev));
  };

  useEffect(() => {
    if (!accountId) { setCampaign(null); setSaved(null); return; }
    let cancelled = false;
    apiClient.get<Partial<MonthlyCampaign> | null>(`/api/agent/campaign?account_id=${accountId}&month_date=${monthDate}`)
      .then(data => { if (!cancelled) load(data); })
      .catch(() => { if (!cancelled) load(null); });
    setError(null);
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accountId, monthDate]);

  // Hermes redacta el borrador en segundo plano: se consulta hasta que aparece
  useEffect(() => {
    if (!genStartedAt || !accountId) return;
    const poll = async () => {
      try {
        const data = await apiClient.get<Partial<MonthlyCampaign> | null>(
          `/api/agent/campaign?account_id=${accountId}&month_date=${monthDate}`
        );
        if (data?.id) {
          load(data);
          setGenStartedAt(null);
          onChanged?.();
        }
      } catch { /* errores transitorios: se sigue consultando hasta el timeout */ }
    };
    const interval = setInterval(poll, POLL_MS);
    const timeout = setTimeout(() => {
      setGenStartedAt(null);
      setError('Hermes no respondió a tiempo. Inténtalo de nuevo en unos segundos.');
    }, POLL_TIMEOUT_MS);
    return () => { clearInterval(interval); clearTimeout(timeout); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [genStartedAt, accountId, monthDate, onChanged]);

  const run = async (action: () => Promise<void>, failMessage: string) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(e instanceof ApiError ? e.detail : failMessage);
    } finally {
      setBusy(false);
    }
  };

  const generate = () => run(async () => {
    await apiClient.post('/api/agent/campaign/trigger', { account_id: accountId, month_date: monthDate });
    setGenStartedAt(Date.now());
  }, 'Error al generar la campaña');

  const resolve = (decision: 'approve' | 'reject') => run(async () => {
    if (!campaign?.id) return;
    const updated = await apiClient.post<Partial<MonthlyCampaign>>(`/api/agent/campaign/${campaign.id}/${decision}`);
    applyServer(updated);
    onChanged?.();
  }, decision === 'approve' ? 'Error al aprobar la campaña' : 'Error al rechazar la campaña');

  const save = () => {
    if (!campaign) return;
    if (!campaign.title.trim()) { setError('El título es obligatorio'); return; }
    return run(async () => {
      const result = await apiClient.post<MonthlyCampaign>('/api/agent/campaign', { ...campaign, account_id: accountId });
      load(result);
      setSavedFlash(true);
      setTimeout(() => setSavedFlash(false), 3000);
      onChanged?.();
    }, 'Error al guardar la campaña');
  };

  const update = (patch: Partial<MonthlyCampaign>) => setCampaign(prev => (prev ? { ...prev, ...patch } : prev));

  /** El chat con Hermes ya guardó el cambio en el servidor. */
  const applyChatUpdate = (updated: Partial<MonthlyCampaign>) => {
    applyServer(updated);
    onChanged?.();
  };

  return {
    campaign,
    busy,
    error,
    savedFlash,
    generating: genStartedAt !== null,
    dirty: campaign !== null && saved !== null && editable(campaign) !== editable(saved),
    canGenerate: campaign !== null && (!campaign.id || campaign.status === 'rejected'),
    generate,
    resolve,
    save,
    update,
    applyChatUpdate,
  };
};
