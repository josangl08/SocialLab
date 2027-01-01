import React from 'react';
import { getPostStatusMeta, type CanonicalPostStatus } from './postStatus';
import './PostStatusGlyph.css';

interface PostStatusGlyphProps {
  status: string | null | undefined;
  isAiGenerated?: boolean | null;
  showLabel?: boolean;
  decorative?: boolean;
  className?: string;
}

function renderGlyphShape(key: CanonicalPostStatus): React.ReactNode {
  switch (key) {
    case 'proposal':
      return (
        <rect
          x="2.4"
          y="2.4"
          width="7.2"
          height="7.2"
          rx="1"
          transform="rotate(45 6 6)"
          fill="var(--sl-attn)"
        />
      );
    case 'draft':
      return (
        <rect
          x="1.8"
          y="1.8"
          width="8.4"
          height="8.4"
          rx="1.5"
          fill="none"
          stroke="var(--sl-off)"
          strokeWidth="1.8"
          strokeDasharray="2.6 1.6"
        />
      );
    case 'scheduled':
      return (
        <circle
          cx="6"
          cy="6"
          r="4.2"
          fill="none"
          stroke="var(--sl-wait)"
          strokeWidth="2.2"
        />
      );
    case 'published':
      return (
        <>
          <circle cx="6" cy="6" r="5.4" fill="var(--sl-ok)" />
          <path
            d="M3.4 6.2 5.3 8l3.4-4"
            fill="none"
            stroke="var(--sl-canvas)"
            strokeWidth="1.6"
          />
        </>
      );
    case 'failed':
      return <path d="M6 .8 11.6 11H.4z" fill="var(--sl-fail)" />;
    case 'publish_uncertain':
      return (
        <rect
          x="2.4"
          y="2.4"
          width="7.2"
          height="7.2"
          rx="1"
          transform="rotate(45 6 6)"
          fill="none"
          stroke="var(--sl-attn)"
          strokeWidth="1.8"
        />
      );
    case 'sent_to_telegram':
      return <path d="M.8 5.6 11.2 1 8.6 11 5.4 7.6z" fill="var(--sl-wait)" />;
  }
}

export const BillyHelmet: React.FC<{ decorative?: boolean; className?: string }> = ({
  decorative = false,
  className,
}) => (
  <svg
    className={className ? `sl-billy-helmet ${className}` : 'sl-billy-helmet'}
    width="14"
    height="12"
    viewBox="0 0 14 12"
    role={decorative ? undefined : 'img'}
    aria-label={decorative ? undefined : 'Propuesta por Billy'}
    aria-hidden={decorative ? true : undefined}
  >
    <path d="M2 8a5 5.4 0 0 1 10 0z" fill="var(--sl-billy-helmet)" />
    <rect x="4.6" y=".6" width="4.8" height="4.4" rx="1.2" fill="var(--sl-text)" />
    <rect x=".6" y="7.4" width="12.8" height="2.4" rx="1.2" fill="var(--sl-billy-brim)" />
  </svg>
);

const PostStatusGlyph: React.FC<PostStatusGlyphProps> = ({
  status,
  isAiGenerated,
  showLabel = false,
  decorative = false,
  className,
}) => {
  const meta = getPostStatusMeta(status, isAiGenerated);
  const hideFromA11y = showLabel || decorative;

  const svg = (
    <svg
      className={showLabel ? 'sl-status-glyph' : className ? `sl-status-glyph ${className}` : 'sl-status-glyph'}
      viewBox="0 0 12 12"
      role={hideFromA11y ? undefined : 'img'}
      aria-label={hideFromA11y ? undefined : meta.label}
      aria-hidden={hideFromA11y ? true : undefined}
    >
      {renderGlyphShape(meta.key)}
    </svg>
  );

  if (!showLabel) return svg;

  return (
    <span className={className ? `sl-status-chip ${className}` : 'sl-status-chip'}>
      {svg}
      <span>{meta.label}</span>
    </span>
  );
};

export default PostStatusGlyph;
