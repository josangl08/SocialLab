import React from 'react';
import { SAFE_ZONES, type SafeZoneKind } from './safeZones';
import './SafeZoneOverlay.css';

export interface SafeZoneOverlayProps {
  kind: SafeZoneKind;
}

/** Marca las zonas que tapa la interfaz de Instagram. No captura clics. */
export const SafeZoneOverlay: React.FC<SafeZoneOverlayProps> = ({ kind }) => (
  <div
    className="safe-zone-overlay"
    data-testid="safe-zone-overlay"
    data-kind={kind}
    aria-hidden="true"
    style={{ pointerEvents: 'none' }}
  >
    {kind === 'feed' && (
      <div
        className="safe-zone-overlay__feed-frame"
        data-testid="safe-zone-feed-frame"
        style={{ aspectRatio: SAFE_ZONES.feed.aspect }}
      />
    )}
    {kind === 'story' && (
      <>
        <div className="safe-zone-overlay__band safe-zone-overlay__band--top" data-testid="safe-zone-top"
          style={{ height: `${SAFE_ZONES.story.top}%` }} />
      </>
    )}
    {kind === 'reel' && (
      <>
        <div className="safe-zone-overlay__band safe-zone-overlay__band--top" data-testid="safe-zone-top"
          style={{ height: `${SAFE_ZONES.reel.top}%` }} />
        <div className="safe-zone-overlay__band safe-zone-overlay__band--bottom" data-testid="safe-zone-bottom"
          style={{ height: `${SAFE_ZONES.reel.bottom}%` }} />
        <div className="safe-zone-overlay__band safe-zone-overlay__band--right" data-testid="safe-zone-right"
          style={{ width: `${SAFE_ZONES.reel.right}%` }} />
      </>
    )}
  </div>
);

export interface SafeZoneToggleProps {
  checked: boolean;
  onChange: (value: boolean) => void;
}

/** Interruptor «Zonas seguras» compartido por las previsualizaciones. */
export const SafeZoneToggle: React.FC<SafeZoneToggleProps> = ({ checked, onChange }) => (
  <label className="safe-zone-toggle">
    <input
      type="checkbox"
      className="safe-zone-toggle__input"
      role="switch"
      checked={checked}
      onChange={(e) => onChange(e.target.checked)}
    />
    <span className="safe-zone-toggle__track" aria-hidden="true">
      <span className="safe-zone-toggle__thumb" />
    </span>
    <span className="safe-zone-toggle__label">Zonas seguras</span>
  </label>
);

export default SafeZoneOverlay;
