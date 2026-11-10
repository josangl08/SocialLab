import React, { useLayoutEffect, useMemo, useState } from 'react';
import { ConfidenceRing } from './ConfidenceRing';
import {
  type DecisionSummary,
  type SourceKind,
  type ContextGraphResponse,
  verbFor,
} from './types';
import './DecisionOrbit.css';

export interface DecisionOrbitProps {
  decision: DecisionSummary;
  graph?: ContextGraphResponse | null;
  token?: string | null;
  onChanged?: () => void;
  accountId?: number | null;
}

interface ArcSource {
  key: string;
  kind: SourceKind;
  label: string;
  conflict: boolean;
}

const KIND_LABEL: Record<SourceKind, string> = {
  strategy: 'Estrategia',
  campaign: 'Campaña',
  rule: 'Regla',
  output: 'Resultado',
};

const STAGE_H = 198;

export const DecisionOrbit: React.FC<DecisionOrbitProps> = ({
  decision,
}) => {
  const [openSource, setOpenSource] = useState<string | null>(null);
  const [stageEl, setStageEl] = useState<HTMLDivElement | null>(null);
  const [stageW, setStageW] = useState(520);

  useLayoutEffect(() => {
    if (!stageEl) return;
    setStageW(stageEl.clientWidth || 520);
    const ro = new ResizeObserver(([entry]) => {
      if (entry?.contentRect?.width) {
        setStageW(entry.contentRect.width);
      }
    });
    ro.observe(stageEl);
    return () => ro.disconnect();
  }, [stageEl]);

  const sources = useMemo<ArcSource[]>(() => {
    if (!decision) return [];
    const list: ArcSource[] = [{ key: 'strategy', kind: 'strategy', label: 'Estrategia', conflict: false }];
    if (decision.campaign_label) {
      list.push({ key: 'campaign', kind: 'campaign', label: decision.campaign_label, conflict: false });
    }
    const ruleLabels: string[] = decision.applied_rule_labels ?? [];
    ruleLabels.forEach((label, idx) => {
      list.push({
        key: `rule-${idx}`,
        kind: 'rule',
        label,
        conflict: false,
      });
    });
    return list;
  }, [decision]);

  const W = stageW || 520;
  const cx = W / 2;
  const cy = STAGE_H * 0.58;

  const placed = useMemo(() => {
    const R = Math.max(112, Math.min(176, W / 2 - 62));
    const VF = 0.58;
    const ringR = 54;
    const n = sources.length;
    return sources.map((s, i) => {
      const deg = n === 1 ? 270 : 200 + 140 * (i / (n - 1));
      const t = (deg * Math.PI) / 180;
      const x = cx + R * Math.cos(t);
      const y = cy + R * VF * Math.sin(t);
      const dx = x - cx;
      const dy = y - cy;
      const a = Math.atan2(dy, dx);
      const ex = cx + ringR * Math.cos(a);
      const ey = cy + ringR * Math.sin(a);
      const HALF_W = 55;
      const HALF_H = 20;
      const tt = Math.min(
        Math.abs(dx) > 0.5 ? HALF_W / Math.abs(dx) : Infinity,
        Math.abs(dy) > 0.5 ? HALF_H / Math.abs(dy) : Infinity,
        1,
      );
      return { s, x, y, ex, ey, lx: x - dx * tt, ly: y - dy * tt };
    });
  }, [sources, W, cx, cy]);

  if (!decision) return null;

  return (
    <div className="decision-orbit" data-testid="decision-orbit">
      <div className="decision-orbit__stage" ref={setStageEl}>
        <svg className="decision-orbit__lines" aria-hidden="true">
          {placed.map(({ s, ex, ey, lx, ly }) => (
            <line
              key={s.key}
              x1={ex}
              y1={ey}
              x2={lx}
              y2={ly}
              stroke="#64748b"
              strokeWidth={1.5}
              strokeDasharray="3 3"
            />
          ))}
        </svg>

        <div className="decision-orbit__center" style={{ left: cx, top: cy }}>
          <ConfidenceRing score={decision.confidence_score ?? 0.8} size={64} />
          <span className="decision-orbit__verb">{verbFor(decision.decision_type)}</span>
        </div>

        {placed.map(({ s, x, y }) => (
          <button
            key={s.key}
            type="button"
            className={`decision-orbit__chip ${openSource === s.key ? 'sel' : ''}`}
            style={{ left: x, top: y }}
            data-kind={s.kind}
            data-conflict={s.conflict ? '1' : '0'}
            onClick={() => setOpenSource((curr) => (curr === s.key ? null : s.key))}
          >
            <span className="decision-orbit__chip-k">{KIND_LABEL[s.kind]}</span>
            {s.label !== KIND_LABEL[s.kind] && (
              <span className="decision-orbit__chip-v">{s.label}</span>
            )}
          </button>
        ))}
      </div>

      {openSource && (
        <div className="decision-orbit__source-detail">
          <strong>Fuente:</strong> {sources.find((s) => s.key === openSource)?.label}
        </div>
      )}

      <p className="decision-orbit__rationale">{decision.rationale}</p>
    </div>
  );
};
