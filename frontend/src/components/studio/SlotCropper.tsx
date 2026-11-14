import React, { useState } from 'react';
import { apiClient } from '../../api/client';
import './SlotCropper.css';

export interface SlotCropperProps {
  sessionId: string;
  postId?: number;
  slotIndex?: number;
  slideIndex?: number;
  initialAnchor?: number;
  targetRatio?: string;
  onClose: () => void;
  onCropApplied: (mediaUrl: string) => void;
}

export const SlotCropper: React.FC<SlotCropperProps> = ({
  sessionId,
  postId,
  slotIndex,
  slideIndex,
  initialAnchor = 0.5,
  targetRatio = '4:5',
  onClose,
  onCropApplied,
}) => {
  const [anchor, setAnchor] = useState<number>(initialAnchor);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const basePath = `/api/workshops/sessions/${sessionId}/posts/${postId}`;

  let token: string | null = null;
  try {
    token = localStorage.getItem('authToken');
  } catch {
    token = null;
  }
  const tokenParam = token ? `&token=${encodeURIComponent(token)}` : '';
  const slideParam = slideIndex !== undefined ? `&slide_index=${slideIndex}` : '';

  const previewPath = `${basePath}/crop-preview?anchor=${anchor}&t=${anchor}${slideParam}${tokenParam}`;
  const previewUrl = typeof apiClient.getUrl === 'function' ? apiClient.getUrl(previewPath) : previewPath;

  const handleApply = async () => {
    setIsSubmitting(true);
    setError(null);
    try {
      const res = await apiClient.post<{ media_url: string }>(
        `${basePath}/crop`,
        { anchor, ...(slideIndex !== undefined ? { slide_index: slideIndex } : {}) }
      );
      onCropApplied(res.media_url);
      onClose();
    } catch {
      setError('No se pudo aplicar el recorte. Inténtalo de nuevo.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const isSlide = slideIndex !== undefined;
  const dialogTitle = isSlide ? 'Recortar lámina' : 'Recortar foto para el feed';

  return (
    <div className="slot-cropper-overlay" role="dialog" aria-modal="true" aria-label={dialogTitle}>
      <div
        className="slot-cropper-modal"
        role="region"
        aria-label={dialogTitle}
      >
        <div className="slot-cropper__header">
          <div className="d-flex align-items-center gap-2">
            <h4 className="h6 mb-0 text-dark">
              {isSlide ? `Ajustar encuadre (${targetRatio})` : `Recortar foto para el feed (${targetRatio})`}
            </h4>
          </div>
          <button
            type="button"
            className="btn-close"
            onClick={onClose}
            aria-label="Cerrar"
          />
        </div>

        <div className="slot-cropper__body">
          {error && <div className="alert alert-danger py-1 px-2 small mb-0 w-100">{error}</div>}

          <div className="slot-cropper__preview-wrapper">
            <img
              src={previewUrl}
              alt="Vista previa del recorte"
              className="slot-cropper__preview-img"
            />
          </div>

          <div className="slot-cropper__controls">
            <div className="slot-cropper__anchors">
              <button
                type="button"
                className={`btn btn-sm ${anchor === 0.0 ? 'btn-primary' : 'btn-outline-secondary'}`}
                onClick={() => setAnchor(0.0)}
              >
                Arriba
              </button>
              <button
                type="button"
                className={`btn btn-sm ${anchor === 0.5 ? 'btn-primary' : 'btn-outline-secondary'}`}
                onClick={() => setAnchor(0.5)}
              >
                Centro
              </button>
              <button
                type="button"
                className={`btn btn-sm ${anchor === 1.0 ? 'btn-primary' : 'btn-outline-secondary'}`}
                onClick={() => setAnchor(1.0)}
              >
                Abajo
              </button>
            </div>

            <div className="d-flex align-items-center gap-2">
              <span className="small text-muted">Ajuste fino:</span>
              <input
                type="range"
                className="form-range"
                min="0"
                max="1"
                step="0.05"
                value={anchor}
                onChange={(e) => setAnchor(parseFloat(e.target.value))}
                aria-label="Ajustar encuadre"
              />
            </div>
          </div>
        </div>

        <div className="slot-cropper__footer">
          <button
            type="button"
            className="btn btn-sm btn-outline-secondary"
            onClick={onClose}
            disabled={isSubmitting}
          >
            Cancelar
          </button>
          <button
            type="button"
            className="btn btn-sm btn-primary"
            onClick={handleApply}
            disabled={isSubmitting}
          >
            {isSubmitting ? 'Aplicando...' : 'Aplicar recorte'}
          </button>
        </div>
      </div>
    </div>
  );
};
