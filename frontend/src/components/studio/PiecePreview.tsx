import React, { useState } from 'react';
import type {
  BeatItemOutput,
  BeatsResponse,
  CarouselSlide,
  ContentStructure,
  ReelHookCandidate,
  ReelOut,
} from '../../types';
import { driveThumbnailUrl } from '../../api/media';
import SafeZoneOverlay, { SafeZoneToggle } from './SafeZoneOverlay';
import './PiecePreview.css';

export interface PiecePreviewProps {
  format?: string;
  piece?: Record<string, unknown> | null;
  contentStructure?: ContentStructure | null;
  slides?: CarouselSlide[] | null;
  reel?: Partial<ReelOut> | null;
}

const ROLE_LABELS: Record<string, string> = {
  cover: 'Cover',
  stake: 'Problema / Stake',
  idea: 'Idea clave',
  recap: 'Resumen',
  cta: 'Acción',
  photo: 'Foto',
};

const slideImageUrl = (slide: CarouselSlide): string | null => {
  if (slide.media_url) return slide.media_url;
  if (!slide.drive_file_id) return null;
  try {
    return driveThumbnailUrl(slide.drive_file_id, localStorage.getItem('authToken'), 640);
  } catch {
    return null;
  }
};

const getRoleDisplay = (role: string): string => {
  return ROLE_LABELS[role] ?? role;
};

const countWords = (text?: string): number => {
  if (!text) return 0;
  return text.trim().split(/\s+/).filter(Boolean).length;
};

const asRecord = (val: unknown): Record<string, unknown> | null =>
  val && typeof val === 'object' && !Array.isArray(val) ? (val as Record<string, unknown>) : null;

export const PiecePreview: React.FC<PiecePreviewProps> = ({
  format,
  piece,
  contentStructure,
  slides: slidesProp,
  reel,
}) => {
  const [showSafeZones, setShowSafeZones] = useState(false);
  const normFormat = (format ?? '').toLowerCase();
  const isCarousel = normFormat === 'carousel' || normFormat === 'carousel_album';
  const isReel = normFormat === 'reel';

  if (!isCarousel && !isReel) {
    return null;
  }

  const nestedPiece = asRecord(piece?.piece);

  if (isCarousel) {
    const rawSlides: CarouselSlide[] =
      contentStructure?.slides ??
      slidesProp ??
      (Array.isArray(piece?.slides) ? (piece!.slides as CarouselSlide[]) : null) ??
      (Array.isArray(nestedPiece?.slides) ? (nestedPiece!.slides as CarouselSlide[]) : null) ??
      [];

    if (!rawSlides || rawSlides.length === 0) {
      return null;
    }

    const sortedSlides = [...rawSlides].sort((a, b) => (a.index ?? 0) - (b.index ?? 0));

    return (
      <div className="studio-piece-preview studio-piece-preview--carousel">
        <SafeZoneToggle checked={showSafeZones} onChange={setShowSafeZones} />
        <span className="studio-piece-preview__section-label">Láminas ({sortedSlides.length})</span>
        <div className="studio-piece-preview__slides">
          {sortedSlides.map((slide, idx) => {
            const roleDisplay = getRoleDisplay(slide.role);
            const words = typeof slide.word_count === 'number' ? slide.word_count : countWords(slide.text);
            const wordsLabel = `${words} ${words === 1 ? 'palabra' : 'palabras'}`;
            return (
              <div
                key={slide.index ?? idx}
                className="studio-piece-preview__slide"
                data-testid="piece-preview-slide"
              >
                {(slideImageUrl(slide) || showSafeZones) && (
                  <div className="studio-piece-preview__slide-media safe-zone-host">
                    {slideImageUrl(slide) && (
                      <img
                        src={slideImageUrl(slide) ?? undefined}
                        alt={`Lámina ${slide.index ?? idx + 1}`}
                        className="studio-piece-preview__slide-img"
                      />
                    )}
                    {showSafeZones && <SafeZoneOverlay kind="feed" />}
                  </div>
                )}
                <div className="studio-piece-preview__slide-header">
                  <span className="studio-piece-preview__role">{roleDisplay}</span>
                  <span className="studio-piece-preview__words">{wordsLabel}</span>
                </div>
                <p className="studio-piece-preview__text">{slide.text}</p>
              </div>
            );
          })}
        </div>
      </div>
    );
  }

  if (isReel) {
    const rawHooks: ReelHookCandidate[] =
      contentStructure?.hooks ??
      reel?.hooks ??
      (Array.isArray(piece?.hooks) ? (piece!.hooks as ReelHookCandidate[]) : null) ??
      (Array.isArray(nestedPiece?.hooks) ? (nestedPiece!.hooks as ReelHookCandidate[]) : null) ??
      [];

    const rawBeatsObj: BeatsResponse | null =
      contentStructure?.beats ??
      reel?.beats ??
      (piece?.beats as BeatsResponse) ??
      (nestedPiece?.beats as BeatsResponse) ??
      null;

    const rawOnScreenText: string[] =
      contentStructure?.on_screen_text ??
      reel?.on_screen_text ??
      (Array.isArray(piece?.on_screen_text) ? (piece!.on_screen_text as string[]) : null) ??
      (Array.isArray(nestedPiece?.on_screen_text) ? (nestedPiece!.on_screen_text as string[]) : null) ??
      [];

    const beatsList: Array<BeatItemOutput | string> = Array.isArray(rawBeatsObj)
      ? (rawBeatsObj as Array<BeatItemOutput | string>)
      : Array.isArray(rawBeatsObj?.beats)
      ? rawBeatsObj.beats
      : [];

    if (beatsList.length === 0 && rawHooks.length === 0) {
      return null;
    }

    const chosenHook = rawHooks.length > 0 ? rawHooks[0] : null;
    const hookText = typeof chosenHook === 'string' ? chosenHook : (chosenHook as ReelHookCandidate | null)?.text;

    return (
      <div className="studio-piece-preview studio-piece-preview--reel">
        <SafeZoneToggle checked={showSafeZones} onChange={setShowSafeZones} />
        {showSafeZones && (
          <div className="studio-piece-preview__reel-frame safe-zone-host" aria-label="Fotograma 9:16">
            <SafeZoneOverlay kind="reel" />
          </div>
        )}
        {hookText && (
          <div className="studio-piece-preview__hook">
            <span className="studio-piece-preview__section-label">Gancho</span>
            <p className="studio-piece-preview__hook-text">{hookText}</p>
          </div>
        )}

        <div className="studio-piece-preview__beats">
          <span className="studio-piece-preview__section-label">Estructura de escenas</span>
          <div className="studio-piece-preview__beats-list">
            {beatsList.map((beat, idx) => {
              const beatLabel = typeof beat === 'string' ? `Escena ${idx + 1}` : beat?.label ?? `Escena ${idx + 1}`;
              const beatText = typeof beat === 'string' ? beat : beat?.text;
              const duration = typeof beat !== 'string' && typeof beat?.duration_s === 'number' && beat.duration_s > 0 ? beat.duration_s : null;
              return (
                <div
                  key={idx}
                  className="studio-piece-preview__beat"
                  data-testid="piece-preview-beat"
                >
                  <div className="studio-piece-preview__beat-header">
                    <span className="studio-piece-preview__beat-label">{beatLabel}</span>
                    {duration != null && (
                      <span className="studio-piece-preview__beat-duration">{duration}s</span>
                    )}
                  </div>
                  {beatText && <p className="studio-piece-preview__beat-text">{beatText}</p>}
                </div>
              );
            })}
          </div>
        </div>

        {rawOnScreenText.length > 0 && (
          <div className="studio-piece-preview__overlay">
            <span className="studio-piece-preview__section-label">Texto en pantalla</span>
            <ul className="studio-piece-preview__overlay-list">
              {rawOnScreenText.map((text, idx) => (
                <li key={idx} className="studio-piece-preview__overlay-item">
                  {text}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    );
  }

  return null;
};

export default PiecePreview;
