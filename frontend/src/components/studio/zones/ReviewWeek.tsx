import React, { useEffect, useRef } from 'react';
import { driveThumbnailUrl, postThumbnailUrl } from '../../../api/media';
import type { PlanGap, Post } from '../../../types';
import { AuthImage } from '../../media/AuthImage';
import { formatLabel, isFeedSizeIssue, issuesLabel } from '../studioLabels';
import './ReviewWeek.css';

export interface ReviewWeekPiece {
  ref: string;
  stepKey: string;
  slotIndex?: number;
  title: string;
  format?: string;
  caption?: string;
  piece: Record<string, unknown>;
  postId?: number;
  issues: string[];
  advice?: string[];
  approved?: boolean;
  day?: string;
  time?: string;
}

export interface ReviewWeekProps {
  pieces: ReviewWeekPiece[];
  gaps?: PlanGap[];
  selectedRef?: string;
  onSelectPiece?: (ref: string) => void;
  onCrop?: (slotIndex: number) => void;
  posts?: Record<number, Post>;
  timezone?: string;
}

function gapMissingText(gap: PlanGap): string {
  const isVideo = gap.videos_needed > 0 || gap.content_type === 'reel';
  if (isVideo) {
    return 'No hay vídeos nuevos en Drive.';
  }
  if (gap.content_type === 'carousel') {
    if (gap.photos_available > 0) {
      const avail = gap.photos_available === 1 ? '1 foto libre' : `${gap.photos_available} fotos libres`;
      return `Hay ${avail}; un carrusel necesita al menos 2.`;
    }
    return `Faltan ${gap.photos_needed} fotos en Drive (mínimo 2).`;
  }
  const needed = gap.photos_needed === 1 ? '1 foto' : `${gap.photos_needed} fotos`;
  return `Falta ${needed} en Drive.`;
}

const DAYS: { key: string; label: string }[] = [
  { key: 'monday', label: 'Lun' },
  { key: 'tuesday', label: 'Mar' },
  { key: 'wednesday', label: 'Mié' },
  { key: 'thursday', label: 'Jue' },
  { key: 'friday', label: 'Vie' },
  { key: 'saturday', label: 'Sáb' },
  { key: 'sunday', label: 'Dom' },
];

function normalizeDayKey(piece: ReviewWeekPiece): string {
  const raw = String(piece.piece?.day ?? piece.day ?? piece.title ?? '').toLowerCase();
  if (raw.includes('mon') || raw.includes('lun')) return 'monday';
  if (raw.includes('tue') || raw.includes('mar')) return 'tuesday';
  if (raw.includes('wed') || raw.includes('mié') || raw.includes('mie')) return 'wednesday';
  if (raw.includes('thu') || raw.includes('jue')) return 'thursday';
  if (raw.includes('fri') || raw.includes('vie')) return 'friday';
  if (raw.includes('sat') || raw.includes('sáb') || raw.includes('sab')) return 'saturday';
  if (raw.includes('sun') || raw.includes('dom')) return 'sunday';
  return 'monday';
}

function renderStatusBadge(p: ReviewWeekPiece) {
  const isApproved = Boolean(p.approved ?? p.piece?.approved ?? (p as unknown as Record<string, unknown>).approved);
  if (isApproved) {
    return (
      <span className="rvw-cell__badge rvw-cell__badge--approved">
        Aprobado
      </span>
    );
  }
  const issuesCount = p.issues?.length ?? 0;
  if (issuesCount > 0) {
    return (
      <span className="rvw-cell__badge rvw-cell__badge--issues">
        {issuesLabel(issuesCount)}
      </span>
    );
  }
  const hasComment = Boolean(p.piece?.has_comment ?? (p as unknown as Record<string, unknown>).has_comment);
  if (hasComment) {
    return (
      <span className="rvw-cell__badge rvw-cell__badge--changes">
        Con cambios
      </span>
    );
  }
  return (
    <span className="rvw-cell__badge rvw-cell__badge--ok">
      OK
    </span>
  );
}

function getPieceThumb(piece: ReviewWeekPiece, posts?: Record<number, Post>): string | null {
  const post = piece.postId ? posts?.[piece.postId] : undefined;
  if (post && postThumbnailUrl(post, 320)) return postThumbnailUrl(post, 320);
  const driveId = piece.piece?.drive_file_id ?? piece.piece?.image_id;
  if (typeof driveId === 'string' && driveId) return driveThumbnailUrl(driveId, 320);
  return null;
}

function getPieceTime(piece: ReviewWeekPiece, posts?: Record<number, Post>, timezone: string = 'Europe/Madrid'): string | null {
  if (piece.time) return piece.time;
  const post = piece.postId ? posts?.[piece.postId] : undefined;
  const scheduled = post?.scheduled_at ?? (piece.piece?.scheduled_at as string | undefined);
  if (scheduled) {
    try {
      const d = new Date(scheduled);
      return new Intl.DateTimeFormat('es-ES', {
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
        timeZone: timezone,
      }).format(d);
    } catch {
      // fallback
    }
  }
  const rawTime = piece.piece?.time ?? piece.piece?.scheduled_time;
  if (typeof rawTime === 'string' && rawTime) return rawTime;
  return null;
}

export const ReviewWeek: React.FC<ReviewWeekProps> = ({
  pieces,
  gaps = [],
  selectedRef,
  onSelectPiece,
  onCrop,
  posts,
  timezone = 'Europe/Madrid',
}) => {
  const gridRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const grid = gridRef.current;
    if (!grid) return;
    const target =
      grid.querySelector<HTMLElement>('.rvw-cell[aria-selected="true"]') ??
      grid.querySelector<HTMLElement>('.rvw-cell');
    const col = target?.closest<HTMLElement>('.rvw-col');
    if (col) {
      grid.scrollLeft = Math.max(0, col.offsetLeft - 12);
    }
  }, [selectedRef, pieces]);

  return (
    <div className="rvw-week-wrapper" role="region" aria-label="Vista semanal de la propuesta">
      <div className="rvw-week-hint">
        <span>Desliza para ver toda la semana</span>
        <div className="rvw-week-hint__nav">
          <button
            type="button"
            className="rvw-week-hint__btn"
            aria-label="Ver días anteriores"
            onClick={() => gridRef.current?.scrollBy?.({ left: -160, behavior: 'smooth' })}
          >
            ‹
          </button>
          <button
            type="button"
            className="rvw-week-hint__btn"
            aria-label="Ver días siguientes"
            onClick={() => gridRef.current?.scrollBy?.({ left: 160, behavior: 'smooth' })}
          >
            ›
          </button>
        </div>
      </div>
      <div className="rvw-week-scroller">
      <div className="rvw-week-grid" ref={gridRef}>
        {DAYS.map(({ key, label }) => {
          const dayPieces = pieces.filter((p) => normalizeDayKey(p) === key);
          return (
            <div
              key={key}
              className="rvw-col"
              data-testid={`rvw-day-col-${key}`}
            >
              <div className="rvw-col__header">{label}</div>
              <div className="rvw-col__cells">
                {dayPieces.map((p) => {
                  const isSelected = selectedRef === p.ref;
                  const thumbUrl = getPieceThumb(p, posts);
                  const time = getPieceTime(p, posts, timezone);
                  const hasIssues = p.issues && p.issues.length > 0;
                  const hasSizeIssue = hasIssues && p.issues.some(isFeedSizeIssue);
                  const format = p.format ?? 'post';
                  return (
                    <div
                      key={p.ref}
                      className={`rvw-cell ${isSelected ? 'rvw-cell--selected' : ''}`}
                      data-testid="rvw-cell"
                      aria-selected={isSelected ? 'true' : 'false'}
                      onClick={() => onSelectPiece?.(p.ref)}
                    >
                      <div className="rvw-cell__thumb-container">
                        {thumbUrl ? (
                          <AuthImage
                            src={thumbUrl}
                            alt={p.title}
                            className="rvw-cell__thumb"
                          />
                        ) : (
                          <span className="rvw-cell__placeholder">
                            <i className="bi bi-image" />
                          </span>
                        )}
                      </div>
                      <div className="rvw-cell__meta">
                        <span className={`rvw-cell__badge rvw-cell__badge--${format.toLowerCase()}`}>
                          {formatLabel(format)}
                        </span>
                        {renderStatusBadge(p)}
                      </div>
                      {time && <span className="rvw-cell__time">{time}</span>}
                      {hasSizeIssue && onCrop && (
                        isSelected ? (
                          <span
                            className="btn btn-sm btn-outline-warning rvw-cell__crop-btn mt-1 py-0 px-2"
                            onClick={(e) => {
                              e.stopPropagation();
                              onSelectPiece?.(p.ref);
                              onCrop(p.slotIndex ?? 0);
                            }}
                          >
                            Recortar
                          </span>
                        ) : (
                          <button
                            type="button"
                            className="btn btn-sm btn-outline-warning rvw-cell__crop-btn mt-1 py-0 px-2"
                            onClick={(e) => {
                              e.stopPropagation();
                              onSelectPiece?.(p.ref);
                              onCrop(p.slotIndex ?? 0);
                            }}
                          >
                            Recortar
                          </button>
                        )
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>
      </div>
      {pieces.length > 0 && gaps.length > 0 && (
        <section className="rvw-gaps" aria-label="Huecos sin foto">
          <div className="rvw-gaps__header">
            <h4 className="rvw-gaps__title">
              <span className="rvw-gaps__glyph" aria-hidden="true" />
              Huecos sin foto
            </h4>
            <span className="rvw-gaps__subtitle">No se publicarán esta semana</span>
          </div>
          <div className="rvw-gaps__cards">
            {gaps.map((gap, idx) => {
              const isVideo = gap.videos_needed > 0 || gap.content_type === 'reel';
              return (
                <article key={`${gap.content_type}-${idx}`} className="rvw-gap-card">
                  <div className="rvw-gap-card__head">
                    <span className="rvw-gaps__glyph" aria-hidden="true" />
                    <span>
                      Falta {isVideo ? 'vídeo' : 'foto'} · {formatLabel(gap.content_type)}
                    </span>
                  </div>
                  {gap.brief && <p className="rvw-gap-card__brief">{gap.brief}</p>}
                  <p className="rvw-gap-card__hint">
                    {gapMissingText(gap)} Súbelo a Drive y el siguiente Editorial lo usará.
                  </p>
                </article>
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
};
