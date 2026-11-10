import React, { useState } from 'react';
import type { FactoryType } from '../../types';
import './FactoryMindBubble.css';

export interface FactoryMindBubbleProps {
  workshopType: FactoryType;
  verb?: string;
  confidence?: number;
  influenceCount?: number;
  decisionId?: number;
  onClick?: (workshopType: FactoryType, decisionId?: number) => void;
  factoryTitle?: string;
}

export const FactoryMindBubble: React.FC<FactoryMindBubbleProps> = ({
  workshopType,
  verb,
  confidence = 1,
  influenceCount = 0,
  decisionId,
  onClick,
  factoryTitle,
}) => {
  const [isOpen, setIsOpen] = useState(false);

  const handleClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    onClick?.(workshopType, decisionId);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.stopPropagation();
      e.preventDefault();
      onClick?.(workshopType, decisionId);
    }
  };

  const titleName = factoryTitle || workshopType;
  const hasDecision = Boolean(decisionId);

  return (
    <button
      type="button"
      className={`fab-mind-bubble mb hd-mb ${!hasDecision ? 'none' : ''} ${isOpen ? 'open' : ''}`}
      data-testid={hasDecision ? `mind-bubble-${workshopType}` : undefined}
      aria-label={`Mente de ${titleName}`}
      onClick={handleClick}
      onKeyDown={handleKeyDown}
      onMouseEnter={() => setIsOpen(true)}
      onMouseLeave={() => setIsOpen(false)}
      onFocus={() => setIsOpen(true)}
      onBlur={() => setIsOpen(false)}
      title={
        hasDecision
          ? `${verb} (${Math.round(confidence * 100)} % confianza · ${influenceCount} ${
              influenceCount === 1 ? 'influencia' : 'influencias'
            })`
          : 'Sin decisiones aún'
      }
    >
      <span className="p">
        <span className="ico" aria-hidden="true">
          🧠
        </span>
        <span className="tx">
          {hasDecision
            ? `${verb} · ${Math.round(confidence * 100)} % · ${influenceCount} ${
                influenceCount === 1 ? 'influencia' : 'influencias'
              } ›`
            : 'Sin decisiones aún'}
        </span>
      </span>
    </button>
  );
};

export default FactoryMindBubble;
