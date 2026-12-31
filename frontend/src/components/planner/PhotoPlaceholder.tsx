import React, { useState } from 'react';
import { PLACEHOLDER_ART, randomArtIndex } from '../media/placeholderArt';
import './PhotoPlaceholder.css';

interface PhotoPlaceholderProps {
  index?: number;
  variant?: 'default' | 'story' | 'square';
  surface?: 'dark' | 'light';
  className?: string;
}

/** Hueco de foto por llegar con pulso escalonado (AD-16). */
export const PhotoPlaceholder: React.FC<PhotoPlaceholderProps> = ({
  index = 0,
  variant = 'default',
  surface = 'dark',
  className,
}) => {
  const [art] = useState(randomArtIndex);
  const classes = [
    'sl-photo-placeholder',
    `sl-photo-placeholder--d${index % 6}`,
    surface === 'light' ? 'sl-photo-placeholder--light' : '',
    variant === 'story' ? 'sl-photo-placeholder--story' : '',
    variant === 'square' ? 'sl-photo-placeholder--square' : '',
    className ?? '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <span className={classes} data-testid="photo-placeholder" aria-hidden="true">
      <img className="sl-photo-placeholder-art" src={PLACEHOLDER_ART[art]} alt="" />
      {variant === 'story' && (
        <span className="sl-photo-placeholder-segs">
          <i className="sl-photo-placeholder-seg" />
          <i className="sl-photo-placeholder-seg" />
          <i className="sl-photo-placeholder-seg" />
          <i className="sl-photo-placeholder-seg" />
        </span>
      )}
    </span>
  );
};
