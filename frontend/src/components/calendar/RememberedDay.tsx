import React from 'react';
import { PLACEHOLDER_ART } from '../media/placeholderArt';
import PostStatusGlyph from '../posts/PostStatusGlyph';
import { resolvePostStatus } from '../posts/postStatus';
import { MAX_TILES } from './DayMosaic';
import type { RememberedPiece } from './calendarMemory';
import './RememberedDay.css';

interface RememberedDayProps {
  pieces: RememberedPiece[];
}

function layout(count: number): string {
  if (count === 1) return 'sl-mosaic--1';
  return count === 2 ? 'sl-mosaic--2' : 'sl-mosaic--4';
}

/** Espera de un día que tenía publicaciones en la última visita: no se abre ni se arrastra. */
const RememberedDay: React.FC<RememberedDayProps> = ({ pieces }) => (
  <div className={`sl-mosaic sl-remembered ${layout(pieces.length)}`} aria-hidden="true">
    {pieces.slice(0, MAX_TILES).map((piece, i) => (
      <span
        key={i}
        className={`sl-mosaic-tile ${resolvePostStatus(piece.status, piece.billy) === 'proposal' ? 'event-proposal' : `event-status-${piece.status}`}`}
        data-testid="remembered-tile"
      >
        <img className="sl-img-loading" src={PLACEHOLDER_ART[i % PLACEHOLDER_ART.length]} alt="" />
        <span className="sl-mosaic-st">
          <PostStatusGlyph status={piece.status} isAiGenerated={piece.billy} decorative />
        </span>
      </span>
    ))}
  </div>
);

export default RememberedDay;
