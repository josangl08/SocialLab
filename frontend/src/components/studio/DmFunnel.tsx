import React, { useState } from 'react';
import { contentApi } from '../../api/content';
import type { DmFunnelResponse, StrategyMode } from '../../types';
import '../planner/PlannerKeys.css';
import './CommunityFold.css';

interface DmFunnelProps {
  strategyMode?: StrategyMode;
  accountId?: number;
}

export const DmFunnel: React.FC<DmFunnelProps> = ({ strategyMode, accountId }) => {
  const [keyword, setKeyword] = useState<string>('');
  const [resourceDescription, setResourceDescription] = useState<string>('');
  const [funnel, setFunnel] = useState<DmFunnelResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [copiedSection, setCopiedSection] = useState<string | null>(null);

  // Requirement: En cuentas personales, el bloque de embudo de DM no se muestra
  if (strategyMode === 'personal_storyline') {
    return null;
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!keyword.trim() || !resourceDescription.trim()) return;

    setLoading(true);
    setError(null);
    try {
      const res = await contentApi.generateDmFunnel({
        keyword: keyword.trim(),
        resource_description: resourceDescription.trim(),
        account_id: accountId,
      });
      setFunnel(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se ha podido generar el embudo de mensajes. Vuelve a intentarlo.');
    } finally {
      setLoading(false);
    }
  };

  const copyText = async (text: string, sectionKey: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedSection(sectionKey);
      setTimeout(() => {
        setCopiedSection(null);
      }, 2000);
    } catch {
      // Fallback
    }
  };

  return (
    <details className="cf" data-testid="dm-funnel-panel">
      <summary>
        <h3>Mensajes por palabra clave</h3>
      </summary>
      <div className="cf-body">
        <p className="cf-note">El mensaje de entrega y dos seguimientos, para copiarlos a mano.</p>

        <form onSubmit={handleSubmit} className="cf-body">
          <label className="cf-field">
            Palabra que deben comentar
            <input
              type="text"
              className="cf-input"
              placeholder="Ej: GUIA, SISTEMA, PLANTILLA"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              required
            />
          </label>
          <label className="cf-field">
            Qué les vas a enviar
            <input
              type="text"
              className="cf-input"
              placeholder="Ej: Plantilla de Notion para calendario de contenidos"
              value={resourceDescription}
              onChange={(e) => setResourceDescription(e.target.value)}
              required
            />
          </label>
          <button
            type="submit"
            className="sl-key sl-key--sm"
            disabled={loading || !keyword.trim() || !resourceDescription.trim()}
          >
            {loading ? 'Generando mensajes...' : 'Generar mensajes'}
          </button>
        </form>

        {error && <div className="cf-error" role="alert">{error}</div>}

        {funnel && (
          <div>
            <div className="cf-item">
              <span className="cf-who">Mensaje de entrega</span>
              <div className="cf-reply">
                <p>{funnel.delivery_dm}</p>
                <button
                  type="button"
                  className="sl-key sl-key--sm"
                  onClick={() => copyText(funnel.delivery_dm, 'delivery')}
                  aria-label={'Copiar mensaje de entrega'}
                >
                  {copiedSection === 'delivery' ? 'Copiado' : 'Copiar'}
                </button>
              </div>
            </div>
            {funnel.follow_ups.map((fu, idx) => (
              <div key={idx} className="cf-item">
                <span className="cf-who">Seguimiento {idx + 1}</span>
                <div className="cf-reply">
                  <p>{fu}</p>
                  <button
                    type="button"
                    className="sl-key sl-key--sm"
                    onClick={() => copyText(fu, `fu_${idx}`)}
                    aria-label={`Copiar seguimiento ${idx + 1}`}
                  >
                    {copiedSection === `fu_${idx}` ? 'Copiado' : 'Copiar'}
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </details>
  );
};

export default DmFunnel;
