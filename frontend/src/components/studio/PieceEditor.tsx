import React from 'react';
import type { ReelOut, CarouselSlide, ContentFormat, StrategyMode } from '../../types';
import CarouselEditor from './CarouselEditor';
import FormatEditor, { type SavePostPayload } from './FormatEditor';
import QualityInspector from './QualityInspector';
import './PieceEditor.css';

export interface PieceEditorProps {
  format: ContentFormat;
  onFormatChange: (format: ContentFormat) => void;
  caption: string;
  onCaptionChange: (caption: string) => void;
  mediaFile: File | null;
  onMediaFileChange: (mediaFile: File | null) => void;
  mediaUrl: string | null;
  scheduledAt: string;
  onScheduledAtChange: (scheduledAt: string) => void;
  timezone: string;
  secondaryTimezone?: string | null;
  strategyMode: StrategyMode;
  hasTelegram: boolean;
  onSave: (payload: SavePostPayload) => Promise<void>;
  loading?: boolean;
  reel: ReelOut | null;
  slides: CarouselSlide[] | null;
  onSlidesChange: (slides: CarouselSlide[] | null) => void;
  origin?: React.ReactNode;
  inspector?: React.ReactNode;
  /** Sala de revisión: guardado propio en lugar de Programar / Borrador (ver FormatEditor) */
  saveActions?: React.ReactNode;
  showMedia?: boolean;
  allowStory?: boolean;
}

export const PieceEditor: React.FC<PieceEditorProps> = ({
  format,
  onFormatChange,
  caption,
  onCaptionChange,
  mediaFile,
  onMediaFileChange,
  mediaUrl,
  scheduledAt,
  onScheduledAtChange,
  timezone,
  secondaryTimezone,
  strategyMode,
  hasTelegram,
  onSave,
  loading = false,
  reel,
  slides,
  onSlidesChange,
  origin,
  inspector,
  saveActions,
  showMedia,
  allowStory,
}) => {
  const handleChooseHook = (hookText: string) => {
    const lines = caption.split('\n');
    lines[0] = hookText;
    onCaptionChange(lines.join('\n'));
  };

  return (
    <div className="piece-editor row g-4">
      <div className="col-lg-7">
        {origin}
        {format === 'reel' && reel && reel.hooks.length > 0 && (
          <div className="studio-hook-candidates mb-3" role="group" aria-label="Ganchos candidatos">
            <label className="form-label text-secondary small d-block">
              <i className="bi bi-lightning-charge me-1 text-warning"></i>Ganchos candidatos
            </label>
            {reel.hooks.map((hook, idx) => (
              <button
                key={idx}
                type="button"
                className={`studio-hook-btn ${caption.split('\n')[0] === hook.text ? 'active' : ''}`}
                onClick={() => handleChooseHook(hook.text)}
              >
                <span className="badge bg-secondary me-2">{hook.score}</span>
                {hook.text}
              </button>
            ))}
          </div>
        )}

        {format === 'carousel' && slides && (
          <div className="mb-3">
            <CarouselEditor slides={slides} onSlidesChange={onSlidesChange} />
          </div>
        )}

        <FormatEditor
          format={format}
          onFormatChange={onFormatChange}
          caption={caption}
          onCaptionChange={onCaptionChange}
          mediaFile={mediaFile}
          onMediaFileChange={onMediaFileChange}
          mediaUrl={mediaUrl}
          scheduledAt={scheduledAt}
          onScheduledAtChange={onScheduledAtChange}
          timezone={timezone}
          secondaryTimezone={secondaryTimezone}
          strategyMode={strategyMode}
          hasTelegram={hasTelegram}
          onSave={onSave}
          loading={loading}
          saveActions={saveActions}
          showMedia={showMedia}
          allowStory={allowStory}
        />
      </div>

      <div className="piece-editor-inspector col-lg-5">
        <QualityInspector
          caption={caption}
          format={format === 'story' ? 'post' : format}
          beats={reel?.beats.beats}
          beatsTotalSeconds={reel?.beats.total_s}
          beatsLoopsToHook={reel?.beats.loops_to_hook}
        />
        {inspector}
      </div>
    </div>
  );
};

export default PieceEditor;
