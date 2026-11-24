import React from 'react';
import './BillyAvatar.css';

export type BillyState = 'idle' | 'working' | 'waiting' | 'failed';

export interface BillyAvatarProps {
  size?: number;
  state?: BillyState;
  label?: string;
  className?: string;
}

const VALID_STATES: ReadonlySet<BillyState> = new Set<BillyState>([
  'idle',
  'working',
  'waiting',
  'failed',
]);

const STATE_LABELS: Record<BillyState, string> = {
  idle: 'Billy: en reposo',
  working: 'Billy: trabajando',
  waiting: 'Billy: esperando',
  failed: 'Billy: fallo',
};

const LAMP_COLORS: Record<BillyState, string> = {
  idle: 'var(--sl-ink-muted)',
  working: 'var(--sl-ok)',
  waiting: 'var(--sl-attn)',
  failed: 'var(--sl-fail)',
};

const resolveBillyState = (state: BillyState | undefined): BillyState => {
  if (state && VALID_STATES.has(state)) {
    return state;
  }
  return 'idle';
};

const renderStatusGlyph = (state: BillyState): React.ReactNode => {
  switch (state) {
    case 'working':
      return (
        <svg
          className="billy-avatar__glyph billy-avatar__glyph--working"
          viewBox="0 0 10 10"
          aria-hidden="true"
        >
          <circle cx="5" cy="5" r="4.5" fill="var(--sl-ok)" />
        </svg>
      );
    case 'waiting':
      return (
        <svg
          className="billy-avatar__glyph billy-avatar__glyph--waiting"
          viewBox="0 0 10 10"
          aria-hidden="true"
        >
          <rect
            x="1.6"
            y="1.6"
            width="6.8"
            height="6.8"
            rx="1"
            fill="var(--sl-attn)"
            transform="rotate(45 5 5)"
          />
        </svg>
      );
    case 'failed':
      return (
        <svg
          className="billy-avatar__glyph billy-avatar__glyph--failed"
          viewBox="0 0 10 10"
          aria-hidden="true"
        >
          <path d="M5 .6 9.6 9.2H.4z" fill="var(--sl-fail)" />
        </svg>
      );
    case 'idle':
    default:
      return (
        <svg
          className="billy-avatar__glyph billy-avatar__glyph--idle"
          viewBox="0 0 10 10"
          aria-hidden="true"
        >
          <circle
            cx="5"
            cy="5"
            r="3.6"
            fill="none"
            stroke="var(--sl-wait)"
            strokeWidth="1.8"
          />
        </svg>
      );
  }
};

export const BillyAvatar: React.FC<BillyAvatarProps> = ({
  size = 40,
  state = 'idle',
  label,
  className,
}) => {
  const resolvedState = resolveBillyState(state);
  const isSmall = size <= 28;
  const lampColor = LAMP_COLORS[resolvedState];
  const accessibleLabel = label && label.trim().length > 0 ? label : STATE_LABELS[resolvedState];
  const eyeOffsetY = resolvedState === 'waiting' ? -1.2 : 0;

  const wrapperClassName = [
    'billy-avatar',
    `billy-avatar--${resolvedState}`,
    isSmall ? 'billy-avatar--small' : '',
    className ?? '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <span className={wrapperClassName} role="img" aria-label={accessibleLabel}>
      <svg
        className="billy-avatar__svg"
        width={size}
        height={size}
        viewBox="0 0 64 64"
        aria-hidden="true"
      >
        <rect
          x="9"
          y="22"
          width="46"
          height="37"
          rx="15"
          fill="var(--sl-billy-head)"
          stroke="rgba(255, 255, 255, 0.22)"
          strokeWidth="1.2"
        />
        <path d="M8 31a24 19 0 0 1 48 0z" fill="var(--sl-billy-helmet)" />
        {resolvedState !== 'idle' && (
          <g className="billy-avatar__halo">
            <circle cx="32" cy="18" r="13" fill={lampColor} opacity="0.28" />
            <circle cx="32" cy="18" r="9.5" fill={lampColor} opacity="0.35" />
          </g>
        )}
        <rect x="23" y="9" width="18" height="14" rx="5" fill="var(--sl-ink)" />
        <circle cx="32" cy="16" r="5.2" fill={lampColor} />
        <circle cx="30.4" cy="14.4" r="1.3" fill="var(--sl-card)" opacity="0.7" />
        <rect x="5" y="30" width="54" height="6" rx="3" fill="var(--sl-billy-brim)" />

        {isSmall ? (
          <>
            <circle cx="24.5" cy="45" r="3.6" fill="var(--sl-card)" />
            <circle cx="39.5" cy="45" r="3.6" fill="var(--sl-card)" />
          </>
        ) : (
          <>
            <ellipse cx="17.5" cy="51.5" rx="3.4" ry="2.1" fill="rgba(251, 113, 133, 0.55)" />
            <ellipse cx="46.5" cy="51.5" rx="3.4" ry="2.1" fill="rgba(251, 113, 133, 0.55)" />

            {resolvedState === 'working' ? (
              <path
                d="M20.5 46q4 -5.5 8 0M35.5 46q4 -5.5 8 0"
                fill="none"
                stroke="var(--sl-card)"
                strokeWidth="2.4"
                strokeLinecap="round"
              />
            ) : (
              <>
                <circle cx="24.5" cy="45" r="4.6" fill="var(--sl-card)" />
                <circle cx="39.5" cy="45" r="4.6" fill="var(--sl-card)" />
                <circle cx="25.2" cy={45.6 + eyeOffsetY} r="2.6" fill="var(--sl-ink)" />
                <circle cx="40.2" cy={45.6 + eyeOffsetY} r="2.6" fill="var(--sl-ink)" />
                <circle cx="26.2" cy={44.4 + eyeOffsetY} r="1" fill="var(--sl-card)" />
                <circle cx="41.2" cy={44.4 + eyeOffsetY} r="1" fill="var(--sl-card)" />
              </>
            )}

            {resolvedState === 'failed' ? (
              <path
                d="M29 54.5q3 -2.6 6 0"
                fill="none"
                stroke="var(--sl-card)"
                strokeWidth="2"
                strokeLinecap="round"
              />
            ) : resolvedState === 'waiting' ? (
              <ellipse cx="32" cy="53" rx="2" ry="2.3" fill="var(--sl-card)" />
            ) : (
              <path
                d="M28 51.5q4 4 8 0z"
                fill="var(--sl-card)"
                stroke="var(--sl-card)"
                strokeWidth="1.6"
                strokeLinejoin="round"
              />
            )}

            {resolvedState === 'failed' && (
              <g className="billy-avatar__drop">
                <path
                  d="M54 17C54 17 61.5 26 61.5 31a7.5 7.5 0 0 1-15 0C46.5 26 54 17 54 17z"
                  fill="var(--sl-wait-light)"
                  stroke="var(--sl-card)"
                  strokeWidth="1.6"
                  strokeLinejoin="round"
                />
                <path d="M50.8 30.5a3.4 3.4 0 0 1 1.6-3" fill="none" stroke="var(--sl-card)" strokeWidth="1.6" strokeLinecap="round" opacity="0.85" />
              </g>
            )}
          </>
        )}
      </svg>
      {isSmall && renderStatusGlyph(resolvedState)}
    </span>
  );
};

export default BillyAvatar;
