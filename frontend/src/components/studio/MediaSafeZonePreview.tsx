import React, { useRef, useState } from 'react';
import { CENTERED_FRAMING, clampFraming, type Framing } from '../../utils/imageCrop';
import SafeZoneOverlay, { SafeZoneToggle } from './SafeZoneOverlay';
import type { SafeZoneKind } from './safeZones';
import './MediaSafeZonePreview.css';

export interface MediaSafeZonePreviewProps {
  src: string;
  isVideo?: boolean;
  kind: SafeZoneKind;
  framing?: Framing;
  onFramingChange?: (framing: Framing) => void;
}

const KEY_STEP = 0.05;

/** Previsualizador único proporcional con zonas seguras conmutables y encuadre de imagen. */
export const MediaSafeZonePreview: React.FC<MediaSafeZonePreviewProps> = ({
  src,
  isVideo = false,
  kind,
  framing,
  onFramingChange,
}) => {
  const [showSafeZones, setShowSafeZones] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const frameRef = useRef<HTMLDivElement>(null);
  const imgRef = useRef<HTMLImageElement>(null);
  const dragRef = useRef<{ startX: number; startY: number; origin: Framing } | null>(null);

  const activeFraming = clampFraming(framing ?? CENTERED_FRAMING);
  const canFrame = !isVideo && Boolean(onFramingChange);
  const aspectRatio = kind === 'feed' ? '4 / 5' : '9 / 16';

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!canFrame || e.button !== 0) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture?.(e.pointerId);
    dragRef.current = { startX: e.clientX, startY: e.clientY, origin: activeFraming };
    setIsDragging(true);
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!canFrame || !dragRef.current || !onFramingChange) return;
    const frameEl = frameRef.current;
    const imgEl = imgRef.current;
    const frameW = frameEl?.clientWidth || 240;
    const frameH = frameEl?.clientHeight || (kind === 'feed' ? 300 : 426);
    const natW = imgEl?.naturalWidth || 0;
    const natH = imgEl?.naturalHeight || 0;

    let renderedW = frameW;
    let renderedH = frameH;
    if (natW > 0 && natH > 0 && frameW > 0 && frameH > 0) {
      const imgAspect = natW / natH;
      const frameAspect = frameW / frameH;
      if (imgAspect > frameAspect) {
        renderedW = frameH * imgAspect;
        renderedH = frameH;
      } else {
        renderedW = frameW;
        renderedH = frameW / imgAspect;
      }
    }

    const { origin } = dragRef.current;
    const rangeX = renderedW * origin.zoom - frameW;
    const rangeY = renderedH * origin.zoom - frameH;
    const dx = e.clientX - dragRef.current.startX;
    const dy = e.clientY - dragRef.current.startY;

    const nextX = rangeX > 0.5 ? origin.x - dx / rangeX : origin.x;
    const nextY = rangeY > 0.5 ? origin.y - dy / rangeY : origin.y;

    onFramingChange(clampFraming({ zoom: activeFraming.zoom, x: nextX, y: nextY }));
  };

  const handlePointerEnd = () => {
    dragRef.current = null;
    setIsDragging(false);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (!canFrame || !onFramingChange) return;
    let dx = 0;
    let dy = 0;
    if (e.key === 'ArrowRight') dx = KEY_STEP;
    else if (e.key === 'ArrowLeft') dx = -KEY_STEP;
    else if (e.key === 'ArrowDown') dy = KEY_STEP;
    else if (e.key === 'ArrowUp') dy = -KEY_STEP;
    else return;

    e.preventDefault();
    onFramingChange(
      clampFraming({
        zoom: activeFraming.zoom,
        x: Math.round((activeFraming.x + dx) * 1000) / 1000,
        y: Math.round((activeFraming.y + dy) * 1000) / 1000,
      }),
    );
  };

  return (
    <div className="media-safe-zone-preview">
      <div className="media-safe-zone-preview__header">
        <SafeZoneToggle checked={showSafeZones} onChange={setShowSafeZones} />
      </div>

      <div
        ref={frameRef}
        className={[
          'media-safe-zone-preview__frame',
          'safe-zone-host',
          canFrame ? 'media-safe-zone-preview__frame--interactive' : '',
          isDragging ? 'media-safe-zone-preview__frame--dragging' : '',
        ]
          .filter(Boolean)
          .join(' ')}
        data-testid="safe-zone-media-frame"
        data-kind={kind}
        style={{ aspectRatio }}
        tabIndex={canFrame ? 0 : undefined}
        aria-label={canFrame ? 'Encuadre de la imagen; arrastra o usa las flechas' : undefined}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerEnd}
        onPointerCancel={handlePointerEnd}
        onKeyDown={handleKeyDown}
      >
        {isVideo ? (
          <video
            src={src}
            muted
            playsInline
            preload="auto"
            className="media-safe-zone-preview__media media-safe-zone-preview__media--video"
          />
        ) : (
          <img
            ref={imgRef}
            src={src}
            alt="Vista previa del medio"
            draggable={false}
            className="media-safe-zone-preview__media media-safe-zone-preview__media--image"
            style={{
              objectPosition: `${activeFraming.x * 100}% ${activeFraming.y * 100}%`,
              transform: activeFraming.zoom > 1 ? `scale(${activeFraming.zoom})` : undefined,
              transformOrigin: `${activeFraming.x * 100}% ${activeFraming.y * 100}%`,
            }}
          />
        )}
        {showSafeZones && <SafeZoneOverlay kind={kind} />}
      </div>

      {canFrame && (
        <div className="media-safe-zone-preview__controls">
          <label className="media-safe-zone-preview__zoom">
            <span className="media-safe-zone-preview__zoom-label">Zoom</span>
            <input
              type="range"
              min={1}
              max={4}
              step={0.05}
              value={activeFraming.zoom}
              onChange={(e) =>
                onFramingChange?.(clampFraming({ ...activeFraming, zoom: Number(e.target.value) }))
              }
              className="media-safe-zone-preview__zoom-slider"
            />
            <span className="media-safe-zone-preview__zoom-value">
              {activeFraming.zoom.toFixed(1)}×
            </span>
          </label>
        </div>
      )}
    </div>
  );
};

export default MediaSafeZonePreview;
