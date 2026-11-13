import React from 'react';
import { ConfidenceRing } from './ConfidenceRing';
import { PostImage } from './PostImage';
import { SourceChip } from './SourceChip';
import {
  type DecisionSummary,
  type Source,
  verbFor,
  statusLabel,
  relativeTime,
  postImageSrc,
  fromReferences,
  isSuggestion,
} from './types';
import './ExpedienteCard.css';

export interface ExpedienteCardProps {
  decision: DecisionSummary;
  sources?: Source[];
  token?: string | null;
  selected?: boolean;
  onSelect?: (id: number) => void;
}

const ICON_CAL = (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.6} className="hm-ph">
    <rect x="3" y="5" width="18" height="16" rx="2" />
    <path d="M3 10h18M8 3v4M16 3v4" />
  </svg>
);
const ICON_CLOCK = (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.6} className="hm-ph">
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7v5l3 2" />
  </svg>
);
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
  if (decision.related_post_id) {
    const square = (decision.post_type ?? '').toLowerCase() === 'post';
    const src = postImageSrc(decision.media_url, decision.drive_file_id, token, decision.related_post_id);
    return (
      <div className={`${base}${square ? ' is-square' : ''}`}>
        <PostImage src={src} fallback={ICON_PHOTO} />
      </div>
    );
  }
  return (
    <div className={`${base} is-square`}>{decision.related_proposal_id ? ICON_CAL : ICON_CLOCK}</div>
  );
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
  sources = [],
  token = null,
  selected = false,
  onSelect,
}) => {
  const badgeClass =
    decision.status === 'overridden'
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
  const isLowConfidence = typeof decision.confidence_score === 'number' && decision.confidence_score < 0.60;
  const panelLines =
    decision.decision_type === 'editorial_panel' || decision.rationale?.includes(': Panel')
      ? formatPanelRationale(decision.rationale)
      : null;

  return (
    <article
      className={`exp${selected ? ' sel' : ''}${isLowConfidence ? ' exp--low-confidence' : ''}`}
      data-testid="expediente-card"
      role="button"
      tabIndex={0}
      onClick={() => onSelect?.(decision.id)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onSelect?.(decision.id);
        }
      }}
    >
      <div className="exp-bar">
        <ConfidenceRing score={decision.confidence_score} size={48} />
        <span className="exp-verb">{verbFor(decision.decision_type)}</span>
        <span className={`hm-badge ${badgeClass}`}>{badgeLabel}</span>
        {fromReferences(decision) && <span className="hm-badge exp-badge-refs">Referentes</span>}
        <span className="exp-when">{relativeTime(decision.created_at)}</span>
      </div>

      <div className={`exp-body${selected ? ' exp-body-mini' : ''}`}>
        <Thumb decision={decision} token={token} small={selected} />
        <div className="exp-main">
          {sources.length > 0 && (
            <div className="exp-sources">
              {sources.map((s) => (
                <SourceChip key={s.key} label={s.label} kind={s.kind} conflict={s.conflict} />
              ))}
            </div>
          )}
          {decision.target_label && (
            <div className="exp-target text-muted small mb-1">{decision.target_label}</div>
          )}
          {selected ? (
            <span className="exp-open-hint">Detalle en la Órbita</span>
          ) : panelLines ? (
            <p className="exp-reason">
              {panelLines.map((line, i) => (
                <span key={i} className="d-block">{line}</span>
              ))}
            </p>
          ) : (
            <p className="exp-reason">{decision.rationale}</p>
          )}
        </div>
      </div>
    </article>
  );
};
