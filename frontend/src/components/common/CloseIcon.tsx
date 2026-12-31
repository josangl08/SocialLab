import React from 'react';
import './CloseIcon.css';

/** Aspa dibujada: el carácter «×» queda por debajo del centro según la fuente */
const CloseIcon: React.FC<{ size?: number }> = ({ size = 14 }) => (
  <svg className="sl-close-icon" width={size} height={size} viewBox="0 0 14 14" aria-hidden="true">
    <path d="M2 2l10 10M12 2 2 12" />
  </svg>
);

export default CloseIcon;
