import React, { useEffect, useRef, useState } from 'react';
import { ConfidenceRing } from './ConfidenceRing';
import { PostImage } from './PostImage';
import {
  type ContextGroupKey,
  type DecisionSummary,
  type Source,
  CONTEXT_GROUP_META,
  CONTEXT_GROUP_ORDER,
  contextGroupLabel,
  verbFor,
  statusLabel,
  relativeTime,
  postImageSrc,
  fromReferences,
  isSuggestion,
  decisionTone,
} from './types';
import './ExpedienteCard.css';

export interface ExpedienteCardProps {
  decision: DecisionSummary;
  sources?: Source[];
  token?: string | null;
  selected?: boolean;
  activeViewerGroup?: ContextGroupKey | string | null;
  onCorrect?: (decision: DecisionSummary, opener?: HTMLElement | null) => void;
  onRevert?: (decision: DecisionSummary) => void;
  revertError?: string | null;
  onOpenContextGroup?: (decision: DecisionSummary, group: ContextGroupKey, opener?: HTMLElement | null) => void;
}

const ICON_PHOTO = (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.6} className="hm-ph">
    <rect x="3" y="4" width="18" height="16" rx="2" />
    <circle cx="9" cy="10" r="2" />
    <path d="M4 18l5-4 4 3 3-2 4 3" />
  </svg>
);

const Thumb: React.FC<{ decision: DecisionSummary; token?: string | null; small?: boolean }> = ({
  decision,
  token = null,
  small = false,
}) => {
  const base = `exp-thumb${small ? ' exp-thumb-sm' : ''}`;
  if (decision.thumbnail_url) {
    const square = (decision.post_type ?? '').toLowerCase() === 'post';
    return (
      <div className={`${base}${square ? ' is-square' : ''}`}>
        <PostImage src={decision.thumbnail_url} fallback={ICON_PHOTO} />
      </div>
    );
  }
  if (decision.thumbnail_url === undefined && (decision.drive_file_id || decision.media_url)) {
    const square = (decision.post_type ?? '').toLowerCase() === 'post';
    const src = postImageSrc(decision.media_url, decision.drive_file_id, token, decision.related_post_id ?? null);
    if (src) {
      return (
        <div className={`${base}${square ? ' is-square' : ''}`}>
          <PostImage src={src} fallback={ICON_PHOTO} />
        </div>
      );
    }
  }
  // Sin imagen asociada no se pinta ficha vacía
  return null;
};

const TONE_GLYPH: Record<string, React.ReactNode> = {
  create: <path d="M12 5v14M5 12h14" />,
  suggest: <circle cx="12" cy="12" r="8" />,
  choose: <path d="M13 3 5 14h6l-1 7 8-11h-6z" />,
  consult: (
    <>
      <path d="M3 12s3.5-6 9-6 9 6 9 6-3.5 6-9 6-9-6-9-6z" />
      <circle cx="12" cy="12" r="2.2" />
    </>
  ),
  discard: <path d="M6 6l12 12M18 6 6 18" />,
};

const STATUS_GLYPH: Record<string, React.ReactNode> = {
  active: <path d="m2.5 6.4 2.3 2.3 4.7-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />,
  accepted: <circle cx="6" cy="6" r="3" fill="none" stroke="currentColor" strokeWidth="2" />,
  suggested: <circle cx="6" cy="6" r="3" fill="none" stroke="currentColor" strokeWidth="2" />,
  auto_applied: <rect x="2.6" y="2.6" width="6.8" height="6.8" rx="1" fill="currentColor" transform="rotate(45 6 6)" />,
  overridden: <path d="M6 1.5 11 10.5H1z" fill="currentColor" />,
  dismissed: <path d="M6 1.5 11 10.5H1z" fill="currentColor" />,
};

const DAY_TRANSLATIONS: Record<string, string> = {
  monday: 'lun',
  tuesday: 'mar',
  wednesday: 'mié',
  thursday: 'jue',
  friday: 'vie',
  saturday: 'sáb',
  sunday: 'dom',
};

function formatPanelRationale(rationale: string): string[] {
  const parts = rationale.split(/\s*\|\s*/);
  return parts
    .map((part) => {
      const match = part.match(/^([A-Za-z]+):\s*Panel\s*([0-9]+(?:\.[0-9]+)?)\/10(?::\s*(.*))?$/i);
      if (!match) return part;
      const [, rawDay, scoreStr, rest] = match;
      const day = DAY_TRANSLATIONS[rawDay.toLowerCase()] ?? rawDay;
      const score = Number.parseFloat(scoreStr);
      const scoreFormatted = Number.isInteger(score) ? `${score}/10` : `${score}/10`;
      return `${day} · ${scoreFormatted}${rest ? ` · ${rest}` : ''}`;
    });
}

export const ExpedienteCard: React.FC<ExpedienteCardProps> = ({
  decision,
  token = null,
  selected = false,
  activeViewerGroup = null,
  onCorrect,
  onRevert,
  revertError = null,
  onOpenContextGroup,
}) => {
  const [whyOpen, setWhyOpen] = useState(selected);
  const articleRef = useRef<HTMLElement | null>(null);

  // «Ver razón» desde la Fábrica o la Revisión apunta a una decisión: se abre su «Ver por qué»
  useEffect(() => {
    if (!selected) return;
    setWhyOpen(true);
    articleRef.current?.scrollIntoView?.({ block: 'center' });
  }, [selected]);

  const badgeClass =
    decision.status === 'overridden' || decision.status === 'dismissed'
      ? 'badge-overridden'
      : decision.status === 'suggested'
        ? 'badge-suggested'
        : decision.status === 'accepted'
          ? 'badge-accepted'
          : decision.status === 'auto_applied'
            ? 'badge-auto-applied'
            : 'badge-active';
  const badgeLabel =
    decision.status === 'overridden' && isSuggestion(decision) ? 'revertida' : statusLabel(decision.status);
  const tone = decisionTone(decision);
  const summary = decision.target_label;
  const effectiveConfidence =
    decision.confidence !== undefined
      ? decision.confidence
      : decision.confidence_source === 'none'
        ? null
        : (decision.confidence_score ?? null);
  const isLowConfidence = typeof effectiveConfidence === 'number' && effectiveConfidence < 0.60;
  const panelLines =
    decision.decision_type === 'editorial_panel' || decision.rationale?.includes(': Panel')
      ? formatPanelRationale(decision.rationale)
      : null;

  const receivedGroups = CONTEXT_GROUP_ORDER.filter(
    (k) => (decision.context?.groups?.[k]?.length ?? 0) > 0
  );
  const missingGroups = CONTEXT_GROUP_ORDER.filter(
    (k) => !receivedGroups.includes(k)
  ).map((k) => CONTEXT_GROUP_META[k].singular);

  return (
    <article
      className={`exp exp--${tone}${selected ? ' sel' : ''}${isLowConfidence ? ' exp--low-confidence' : ''}`}
      data-testid="expediente-card"
      ref={articleRef}
    >
      <div className="exp-ring">
        {typeof effectiveConfidence === 'number' ? (
          <ConfidenceRing score={effectiveConfidence} size={44} />
        ) : (
          <div className="exp-nodot" aria-hidden="true">
            <span />
          </div>
        )}
      </div>
      <div className="exp-content">
      <div className="exp-bar">
        <span className="exp-glyph" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.6} strokeLinecap="round" strokeLinejoin="round">
            {TONE_GLYPH[tone]}
          </svg>
        </span>
        <span className="exp-verb">{verbFor(decision.decision_type)}</span>
        <span className={`hm-badge ${badgeClass}`}>
          <svg className="hm-badge-glyph" viewBox="0 0 12 12" aria-hidden="true">{STATUS_GLYPH[decision.status]}</svg>
          <span className="hm-badge-text">{badgeLabel}</span>
        </span>
        {fromReferences(decision) && <span className="hm-badge exp-badge-refs">Referentes</span>}
        <span className="exp-when">{relativeTime(decision.created_at)}</span>
      </div>

      <div className="exp-body">
        <div className="exp-main">
          {(
            <>
              {summary && <p className="exp-summary">{summary}</p>}
              {panelLines ? (
                <p className="exp-reason exp-reason--visible">
                  {panelLines.map((line, i) => (
                    <span key={i} className="d-block">{line}</span>
                  ))}
                </p>
              ) : (
                <p className="exp-reason exp-reason--visible">{decision.rationale}</p>
              )}
              <Thumb decision={decision} token={token} small={false} />
              <div
                className="exp-why"
                onClick={(e) => e.stopPropagation()}
                onKeyDown={(e) => e.stopPropagation()}
              >
                <button
                  type="button"
                  className="exp-why-btn"
                  aria-expanded={whyOpen}
                  onClick={(e) => {
                    e.stopPropagation();
                    setWhyOpen((prev) => !prev);
                  }}
                >
                  {whyOpen ? '▾' : '▸'} Ver por qué
                </button>
                {whyOpen && (
                  <>
                  {!decision.context || !decision.context.recorded ? (
                    <div className="exp-legacy">
                      Contexto no registrado: esta decisión es anterior al registro de lo recibido y no se puede reconstruir.
                    </div>
                  ) : (
                    <div className="exp-why-panel">
                      {receivedGroups.length > 0 && (
                        <div className="exp-chips">
                          {receivedGroups.map((k) => {
                            const count = decision.context?.groups?.[k]?.length ?? 0;
                            const meta = CONTEXT_GROUP_META[k];
                            return (
                              <button
                                key={k}
                                type="button"
                                className={`exp-cx exp-cx--${k}`}
                                aria-expanded={activeViewerGroup === k}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onOpenContextGroup?.(decision, k, e.currentTarget);
                                }}
                              >
                                <i aria-hidden="true">{meta.initial}</i>
                                {contextGroupLabel(k, count)}
                              </button>
                            );
                          })}
                        </div>
                      )}
                      {missingGroups.length > 0 && (
                        <p className="exp-miss">No recibió: {missingGroups.join(', ')}.</p>
                      )}
                    </div>
                  )}
                  {decision.status === 'auto_applied' && (
                    <div className="exp-fix">
                      <button
                        type="button"
                        className="exp-fix-btn"
                        onClick={(e) => {
                          e.stopPropagation();
                          onRevert?.(decision);
                        }}
                      >
                        Revertir
                      </button>
                      {revertError && (
                        <p className="exp-fix-error" role="alert">{revertError}</p>
                      )}
                    </div>
                  )}
                  {!isSuggestion(decision) && decision.status !== 'auto_applied' && (
                    <div className="exp-fix">
                      <button
                        type="button"
                        className="exp-fix-btn"
                        onClick={(e) => {
                          e.stopPropagation();
                          onCorrect?.(decision, e.currentTarget);
                        }}
                      >
                        Esto no era lo esperado · Corregir a Billy
                      </button>
                    </div>
                  )}
                  </>
                )}
              </div>
            </>
          )}
        </div>
      </div>
      </div>
    </article>
  );
};
