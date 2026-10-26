import React, { useMemo, useState } from 'react';
import { apiClient } from '../../../api/client';
import type {
  CarouselSlide,
  ContentFormat,
  Post,
  ReelOut,
  StoryFrame,
  WorkshopSession,
  WorkshopSubstep,
} from '../../../types';
import PieceEditor from '../PieceEditor';
import { browserTimezone } from '../../../utils/timezone';
import StorySequence from '../StorySequence';
import './ReviewRoom.css';

type EditableFormat = Exclude<ContentFormat, 'story'>;

/** Pieza que abre el Hermes Mind Drawer desde la Sala de revisión */
export interface ReviewPieceTarget {
  stepKey: string;
  slotIndex?: number;
  decisionIds?: number[];
  panelOpinion?: string | null;
}

/** Edición guardada desde el PieceEditor: el payload del subpaso de la pieza o, en el
 * Editorial, el post de la propuesta (las piezas ya son posts) */
export type PieceEdit =
  | { kind: 'substep'; stepKey: string; payload: Record<string, unknown> }
  | { kind: 'post'; save: () => Promise<void> };

export interface ReviewRoomProps {
  session: WorkshopSession;
  accountId: number;
  timezone?: string;
  onApprove?: () => void;
  onAddComment?: (pieceRef: string, comment: string, regenerate: boolean) => Promise<void> | void;
  onSavePiece?: (edit: PieceEdit) => Promise<void> | void;
  onOpenDrawer?: (target: ReviewPieceTarget) => void;
  /** Borradores ya creados (despacho fallido por MEDIA_REQUIRED o almacén automático) */
  draftCount?: number;
  isProcessing?: boolean;
}

interface PanelOpinion {
  score?: number | null;
  weak?: boolean;
  votes?: { comment?: string }[];
}

interface ReviewPiece {
  ref: string;
  stepKey: string;
  slotIndex?: number;
  title: string;
  format: string;
  caption: string;
  piece: Record<string, unknown>;
  frames?: StoryFrame[];
  postId?: number;
  issues: string[];
  hookScore?: number | null;
  panelOpinion?: string | null;
  decisionIds?: number[];
}

const MAX_COMMENT = 1000;

const asRecord = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : {};

const asStrings = (value: unknown): string[] => (Array.isArray(value) ? value.map(String) : []);

// Misma línea que `panel_summary` del backend
const panelSummary = (opinion: unknown): string | null => {
  const o = asRecord(opinion) as PanelOpinion;
  if (o.score == null) return null;
  const comments = (o.votes ?? []).map((v) => v.comment).filter(Boolean).join(' / ');
  return `Panel ${o.score}/10${comments ? `: ${comments}` : ''}`;
};

const hookScoreOf = (control: Record<string, unknown>): number | null => {
  const hook = asRecord(asRecord(control.lint).hook);
  return typeof hook.score === 'number' ? hook.score : null;
};

const isEditableFormat = (format: string): format is EditableFormat =>
  format === 'post' || format === 'reel' || format === 'carousel';

/** Piezas de la sesión según el subpaso de pieza de cada taller (`PIECE_STEP`). */
function reviewPieces(session: WorkshopSession): ReviewPiece[] {
  const byKey = new Map<string, WorkshopSubstep>((session.substeps ?? []).map((s) => [s.step_key, s]));
  const payloadOf = (key: string) => byKey.get(key)?.payload ?? {};
  const control = payloadOf('control');
  const controlIssues = asStrings(control.issues);

  switch (session.workshop_type) {
    case 'rapid_reaction':
    case 'repurposing_evergreen': {
      const key = session.workshop_type === 'rapid_reaction' ? 'piece' : 'repurpose';
      const payload = payloadOf(key);
      if (!payload.caption) return [];
      let panelOpinion: string | null = null;
      if (session.workshop_type === 'rapid_reaction') {
        const panel = payloadOf('panel');
        const best = Array.isArray(panel.best) ? (panel.best as Record<string, unknown>[]) : [];
        const chosen = best.find((b) => b.format === payload.format && b.angle === payload.angle);
        panelOpinion = panelSummary(chosen?.panel);
      }
      return [{
        ref: key,
        stepKey: key,
        title: payload.angle ? String(payload.angle) : 'Pieza',
        format: String(payload.format ?? 'post'),
        caption: String(payload.caption),
        piece: asRecord(payload.piece),
        issues: controlIssues,
        hookScore: hookScoreOf(asRecord(control.control)),
        panelOpinion,
        decisionIds: byKey.get(key)?.decision_ids,
      }];
    }
    case 'daily_stories': {
      const story = asRecord(payloadOf('story').story);
      const frames = Array.isArray(story.frames) ? (story.frames as StoryFrame[]) : [];
      if (frames.length === 0) return [];
      return [{
        ref: 'story',
        stepKey: 'story',
        title: 'Secuencia del día',
        format: 'story',
        caption: String(story.caption ?? ''),
        piece: story,
        frames,
        issues: controlIssues,
        decisionIds: byKey.get('story')?.decision_ids,
      }];
    }
    case 'editorial_planner': {
      const slots = Array.isArray(payloadOf('produce').slots)
        ? (payloadOf('produce').slots as Record<string, unknown>[])
        : [];
      const panelSlots = Array.isArray(payloadOf('panel').slots)
        ? (payloadOf('panel').slots as Record<string, unknown>[])
        : [];
      const checked = Array.isArray(control.pieces) ? (control.pieces as Record<string, unknown>[]) : [];
      return slots.map((slot, i) => {
        const postId = typeof slot.post_id === 'number' ? slot.post_id : undefined;
        const check = checked.find((p) => p.post_id === postId) ?? {};
        return {
          ref: `produce:${i}`,
          stepKey: 'produce',
          slotIndex: i,
          title: `${String(slot.day ?? `Slot ${i + 1}`)} · ${String(slot.theme ?? slot.topic ?? '')}`,
          format: String(slot.post_type ?? 'post'),
          caption: String(slot.caption ?? ''),
          piece: slot,
          postId,
          issues: asStrings(check.issues),
          hookScore: typeof check.hook_score === 'number' ? check.hook_score : null,
          panelOpinion: panelSummary(panelSlots[i]?.panel),
        };
      });
    }
    default:
      return [];
  }
}

interface EditorState {
  ref: string;
  format: EditableFormat;
  caption: string;
  slides: CarouselSlide[] | null;
  mediaFile: File | null;
  post: Post | null;
}

export const ReviewRoom: React.FC<ReviewRoomProps> = ({
  session,
  accountId,
  timezone,
  onApprove,
  onAddComment,
  onSavePiece,
  onOpenDrawer,
  draftCount = 0,
  isProcessing = false,
}) => {
  const pieces = useMemo(() => reviewPieces(session), [session]);
  const comments = session.review_comments ?? [];
  const canEdit = session.status === 'review' && Boolean(onSavePiece);
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [editorError, setEditorError] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [confirmRegen, setConfirmRegen] = useState<string | null>(null);

  const openEditor = async (piece: ReviewPiece) => {
    if (!isEditableFormat(piece.format)) return;
    setEditorError(null);
    const slides = Array.isArray(piece.piece.slides) ? (piece.piece.slides as CarouselSlide[]) : null;
    let post: Post | null = null;
    if (piece.postId) {
      try {
        post = await apiClient.get<Post>(`/api/posts/${piece.postId}`);
      } catch {
        setEditorError('No se pudo cargar la publicación de la propuesta.');
        return;
      }
    }
    setEditor({
      ref: piece.ref,
      format: piece.format,
      caption: post?.content ?? piece.caption,
      slides: post?.content_structure?.slides ?? slides,
      mediaFile: null,
      post,
    });
  };

  const saveEditor = (piece: ReviewPiece) => {
    if (!editor || !onSavePiece) return;
    const { post } = editor;
    if (post) {
      void onSavePiece({
        kind: 'post',
        save: async () => {
          const form = new FormData();
          form.append('content', editor.caption);
          form.append('post_type', editor.format);
          form.append('status', post.status);
          form.append('content_format', editor.format);
          if (post.scheduled_at) form.append('scheduled_at', post.scheduled_at);
          form.append('instagram_account_id', String(post.instagram_account_id ?? accountId));
          if (editor.format === 'carousel' && editor.slides) {
            form.append('content_structure', JSON.stringify({ slides: editor.slides }));
          }
          if (editor.mediaFile) form.append('media_file', editor.mediaFile, editor.mediaFile.name);
          await apiClient.putForm(`/api/posts/${post.id}`, form);
        },
      });
    } else {
      const nextPiece = editor.format === 'carousel' && editor.slides
        ? { ...piece.piece, slides: editor.slides }
        : piece.piece;
      void onSavePiece({
        kind: 'substep',
        stepKey: piece.stepKey,
        payload: { caption: editor.caption, format: editor.format, piece: nextPiece },
      });
    }
    setEditor(null);
  };

  const submitComment = (piece: ReviewPiece, regenerate: boolean) => {
    const body = (drafts[piece.ref] ?? '').trim();
    if (!body || !onAddComment) return;
    // Regenerar borra los borradores ya creados y la imagen que se les añadiera
    if (regenerate && draftCount > 0 && confirmRegen !== piece.ref) {
      setConfirmRegen(piece.ref);
      return;
    }
    setConfirmRegen(null);
    void Promise.resolve(onAddComment(piece.ref, body, regenerate)).then(() =>
      setDrafts((d) => ({ ...d, [piece.ref]: '' }))
    );
  };

  return (
    <section className="studio-review-room p-3 bg-white rounded shadow-sm" aria-label="Sala de Revisión">
      <div className="studio-review-room__header d-flex justify-content-between align-items-center gap-2">
        <div>
          <h3 className="h5 mb-1 text-dark">Sala de Revisión</h3>
          <p className="text-muted small mb-0">
            Tus comentarios enseñan a este taller: Hermes los aplica en sus siguientes fabricaciones.
          </p>
        </div>
        {onApprove && (
          <button type="button" className="btn btn-success" onClick={onApprove} disabled={isProcessing}>
            Aprobar y pasar a Destino
          </button>
        )}
      </div>

      {editorError && <div className="alert alert-danger py-2 mb-0">{editorError}</div>}

      <div className="studio-review-room__pieces">
        {pieces.length === 0 && (
          <p className="text-muted small mb-0">Esta sesión no tiene piezas que revisar.</p>
        )}
        {pieces.map((piece) => {
          const thread = comments.filter((c) => c.piece_ref === piece.ref);
          const isEditing = editor?.ref === piece.ref;
          const draft = drafts[piece.ref] ?? '';
          return (
            <article key={piece.ref} className="studio-review-room__piece card p-3" aria-label={`Pieza ${piece.title}`}>
              <div className="d-flex justify-content-between align-items-start gap-2 mb-2">
                <div>
                  <h4 className="h6 mb-1 text-dark">{piece.title}</h4>
                  <span className="badge bg-light text-dark border me-1">{piece.format}</span>
                  {piece.hookScore != null && (
                    <span className="badge bg-light text-dark border me-1">Gancho {piece.hookScore}/100</span>
                  )}
                  {piece.issues.length === 0 ? (
                    <span className="badge bg-success-subtle text-success-emphasis">Control OK</span>
                  ) : (
                    <span className="badge bg-warning text-dark">{piece.issues.length} incidencia(s)</span>
                  )}
                </div>
                <div className="btn-group">
                  {onOpenDrawer && (
                    <button
                      type="button"
                      className="btn btn-sm btn-outline-secondary"
                      onClick={() => onOpenDrawer({
                        stepKey: piece.stepKey,
                        slotIndex: piece.slotIndex,
                        decisionIds: piece.decisionIds,
                        panelOpinion: piece.panelOpinion,
                      })}
                    >
                      Ver razón
                    </button>
                  )}
                  {canEdit && isEditableFormat(piece.format) && !isEditing && (
                    <button
                      type="button"
                      className="btn btn-sm btn-outline-primary"
                      onClick={() => void openEditor(piece)}
                      disabled={isProcessing}
                    >
                      Editar
                    </button>
                  )}
                </div>
              </div>

              {piece.issues.length > 0 && (
                <ul className="studio-review-room__issues small text-warning-emphasis mb-2">
                  {piece.issues.map((issue) => <li key={issue}>{issue}</li>)}
                </ul>
              )}
              {piece.panelOpinion && (
                <p className="studio-review-room__panel small text-muted mb-2">{piece.panelOpinion}</p>
              )}

              {isEditing && editor ? (
                <PieceEditor
                  format={editor.format}
                  onFormatChange={(format) => setEditor({ ...editor, format })}
                  caption={editor.caption}
                  onCaptionChange={(caption) => setEditor({ ...editor, caption })}
                  mediaFile={editor.mediaFile}
                  onMediaFileChange={(mediaFile) => setEditor({ ...editor, mediaFile })}
                  mediaUrl={editor.post?.media_url ?? null}
                  scheduledAt=""
                  onScheduledAtChange={() => undefined}
                  timezone={timezone ?? browserTimezone()}
                  strategyMode="personal_storyline"
                  hasTelegram={false}
                  onSave={async () => undefined}
                  loading={isProcessing}
                  reel={editor.format === 'reel' && Array.isArray(piece.piece.hooks) ? (piece.piece as unknown as ReelOut) : null}
                  slides={editor.slides}
                  onSlidesChange={(slides) => setEditor({ ...editor, slides })}
                  showMedia={Boolean(editor.post)}
                  saveActions={
                    <>
                      <button
                        type="button"
                        className="btn btn-sm btn-primary"
                        onClick={() => saveEditor(piece)}
                        disabled={isProcessing}
                      >
                        Guardar cambios
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm btn-outline-secondary"
                        onClick={() => setEditor(null)}
                      >
                        Cancelar
                      </button>
                    </>
                  }
                />
              ) : piece.frames ? (
                <StorySequence accountId={accountId} sequence={piece.frames} />
              ) : (
                <p className="studio-review-room__caption small text-dark mb-2">{piece.caption}</p>
              )}

              <div className="studio-review-room__thread">
                <h5 className="small fw-bold text-dark mb-2">Comentarios ({thread.length})</h5>
                {thread.length > 0 && (
                  <ul className="list-unstyled small mb-2">
                    {thread.map((c) => (
                      <li key={c.id ?? c.created_at} className="studio-review-room__comment">
                        {c.body}
                        {c.rule_id != null && <span className="badge bg-info-subtle text-info-emphasis ms-2">Regla del taller</span>}
                      </li>
                    ))}
                  </ul>
                )}
                {onAddComment && (
                  <>
                    <textarea
                      className="form-control form-control-sm mb-2"
                      rows={2}
                      maxLength={MAX_COMMENT}
                      placeholder="p. ej. «los ganchos de stories más cortos»"
                      aria-label={`Comentario sobre ${piece.title}`}
                      value={draft}
                      onChange={(e) => setDrafts((d) => ({ ...d, [piece.ref]: e.target.value }))}
                    />
                    {confirmRegen === piece.ref && (
                      <div className="alert alert-warning py-2 small" role="alert">
                        Esta sesión ya tiene {draftCount} borrador(es) creado(s). Al regenerar se borran, junto con la
                        imagen que les hayas añadido, y se recrean al enviar a Destino.
                      </div>
                    )}
                    <div className="d-flex gap-2">
                      <button
                        type="button"
                        className="btn btn-sm btn-outline-dark"
                        onClick={() => submitComment(piece, false)}
                        disabled={isProcessing || !draft.trim()}
                      >
                        Comentar
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm btn-outline-primary"
                        onClick={() => submitComment(piece, true)}
                        disabled={isProcessing || !draft.trim()}
                      >
                        {confirmRegen === piece.ref ? 'Sí, regenerar con el comentario' : 'Regenerar con el comentario'}
                      </button>
                      {confirmRegen === piece.ref && (
                        <button type="button" className="btn btn-sm btn-link" onClick={() => setConfirmRegen(null)}>
                          Cancelar
                        </button>
                      )}
                    </div>
                  </>
                )}
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
};
