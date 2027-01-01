import React from 'react';
import './FormatIcon.css';

export type FormatIconName = 'post' | 'carousel' | 'reel' | 'story' | 'sequence';

interface FormatIconProps {
  icon: FormatIconName;
  className?: string;
}

/** Iconos SVG de tipo de publicación (AD-20, etiqueta-tipo-mes.html). Usan currentColor. */
const FormatIcon: React.FC<FormatIconProps> = ({ icon, className }) => {
  const cls = className ? `sl-format-ico ${className}` : 'sl-format-ico';
  switch (icon) {
    case 'post':
      return (
        <svg className={cls} viewBox="0 0 12 12" aria-hidden="true">
          <rect x="1.5" y="1.5" width="9" height="9" rx="2" fill="none" stroke="currentColor" strokeWidth="1.5" />
        </svg>
      );
    case 'carousel':
      return (
        <svg className={cls} viewBox="0 0 12 12" aria-hidden="true">
          <rect x="3.5" y="1" width="7.5" height="7.5" rx="1.8" fill="none" stroke="currentColor" strokeWidth="1.4" />
          <path d="M1 3.5v5.2A2.3 2.3 0 0 0 3.3 11h5.2" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
        </svg>
      );
    case 'reel':
      return (
        <svg className={cls} viewBox="0 0 12 12" aria-hidden="true">
          <rect x="1.2" y="1.2" width="9.6" height="9.6" rx="2.4" fill="none" stroke="currentColor" strokeWidth="1.4" />
          <path d="M4.8 3.9v4.2L8.3 6z" fill="currentColor" />
        </svg>
      );
    case 'story':
      return (
        <svg className={cls} viewBox="0 0 12 12" aria-hidden="true">
          <circle cx="6" cy="6" r="4.6" fill="none" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2.2 1.3" />
        </svg>
      );
    case 'sequence':
      return (
        <svg className={cls} viewBox="0 0 12 12" aria-hidden="true">
          <circle cx="6" cy="6" r="4.6" fill="none" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2.2 1.3" />
          <circle cx="6" cy="6" r="1.6" fill="currentColor" />
        </svg>
      );
  }
};

export default FormatIcon;
