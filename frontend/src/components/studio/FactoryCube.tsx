import React from 'react';
import './FactoryCube.css';

export interface FactoryCubeProps {
  /** Clase de color (`editorial_planner`, `review`…) definida en FactoryCube.css */
  tone: string;
  icon: string;
  size?: 'md' | 'sm';
  working?: boolean;
}

/** Caja isométrica con el emblema del taller, como los iconos 3D de la referencia */
export const FactoryCube: React.FC<FactoryCubeProps> = ({ tone, icon, size = 'md', working = false }) => (
  <span className={`factory-cube factory-cube--${tone} factory-cube--${size}`} aria-hidden="true">
    <svg viewBox="0 0 48 48" className="factory-cube__svg">
      <ellipse cx="24" cy="44" rx="17" ry="3.5" className="factory-cube__shadow" />
      <polygon points="24,5 42,14 24,23 6,14" className="factory-cube__top" />
      <polygon points="6,14 24,23 24,42 6,33" className="factory-cube__left" />
      <polygon points="24,23 42,14 42,33 24,42" className="factory-cube__right" />
      <rect x="20" y="2" width="8" height="6" rx="1.5" className="factory-cube__chimney" />
    </svg>
    <span className="factory-cube__emblem">
      <i className={`bi ${icon}`} />
    </span>
    {working && <span className="factory-cube__smoke" />}
  </span>
);
