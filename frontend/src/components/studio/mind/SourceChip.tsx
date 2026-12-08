import React from 'react';
import type { SourceKind } from './types';
import './SourceChip.css';

interface SourceChipProps {
  label: string;
  kind: SourceKind;
  conflict?: boolean;
}

const KIND_COLOR: Record<SourceKind, string> = {
  strategy: 'var(--sl-wait)',
  campaign: 'var(--sl-attn)',
  rule: 'var(--sl-ink)',
  output: 'var(--sl-wait-light)',
};

export const SourceChip: React.FC<SourceChipProps> = ({ label, kind, conflict }) => {
  const color = conflict ? 'var(--sl-attn)' : KIND_COLOR[kind];
  return (
    <span
      className="hm-chip"
      style={kind === 'rule' ? undefined : { color: 'var(--sl-white)', background: color, borderColor: color }}
      data-kind={kind}
    >
      {label}
      {conflict ? ' ⚠' : ''}
    </span>
  );
};
