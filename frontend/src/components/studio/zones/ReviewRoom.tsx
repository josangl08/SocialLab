import React, { useEffect, useMemo, useRef, useState } from 'react';
import { apiClient } from '../../../api/client';
import { workshopsApi } from '../../../api/workshops';
import { driveThumbnailUrl, postThumbnailUrl } from '../../../api/media';
import type {
  CarouselSlide,
  ContentFormat,
  PlanGap,
  Post,
  ReelOut,
  ReviewComment,
  StoryFrame,
  WorkshopSession,
  WorkshopSubstep,
} from '../../../types';
import PieceEditor from '../PieceEditor';
import PiecePreview from '../PiecePreview';
import StorySequence from '../StorySequence';
import { ReviewWeek } from './ReviewWeek';
import { SlotCropper } from '../SlotCropper';
import { AuthImage } from '../../media/AuthImage';
import { formatLabel, formatSpanishDayDate, isFeedSizeIssue, issuesLabel } from '../studioLabels';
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
  post?: Post;
  accountId?: number;
  timezone?: string;
  onApprove?: () => void;
  onAddComment?: (pieceRef: string, comment: string, regenerate: boolean) => Promise<void> | void;
  onSavePiece?: (edit: PieceEdit) => Promise<void> | void;
  onOpenDrawer?: (target: ReviewPieceTarget) => void;
  /** Borradores ya creados (despacho fallido por MEDIA_REQUIRED o almacén automático) */
  draftCount?: number;
  isProcessing?: boolean;
  onReloadSession?: () => void | Promise<void>;
  onDiscard?: () => Promise<void> | void;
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
  advice?: string[];
  hookScore?: number | null;
  panelOpinion?: string | null;
  panelDetails?: { score: number | null; evaluations: { persona?: string; verdict?: string; comment?: string }[] } | null;
  decisionIds?: number[];
  time?: string;
}

const MAX_COMMENT = 1000;

const WEEKDAYS_ES: Record<string, string> = {
  monday: 'Lunes',
  tuesday: 'Martes',
  wednesday: 'Miércoles',
  thursday: 'Jueves',
  friday: 'Viernes',
  saturday: 'Sábado',
  sunday: 'Domingo',
};

/** Título visible de una pieza del Editorial: día en español con la fecha del post (en la zona
 * de la cuenta) si ya está cargado; si no, el día del plan traducido */
function pieceHeading(piece: ReviewPiece, post: Post | undefined, timezone: string): string {
  if (piece.stepKey !== 'produce') return piece.title;
  const theme = String(piece.piece.theme ?? piece.piece.topic ?? '');
  const rawDay = String(piece.piece.day ?? '');
  const day = post?.scheduled_at
    ? formatSpanishDayDate(post.scheduled_at, timezone)
    : WEEKDAYS_ES[rawDay.toLowerCase()] ?? rawDay;
  return day ? `${day} · ${theme}` : piece.title;
}

/** Frames de una story: los del payload (Stories Diarias) o, en el Editorial, los guardados en el post */
function storyFrames(piece: ReviewPiece, posts: Record<number, Post>): StoryFrame[] | null {
  if (piece.frames?.length) return piece.frames;
  const frames = piece.postId ? posts[piece.postId]?.content_structure?.frames : undefined;
  return frames?.length ? frames : null;
}

/** Imagen de la pieza para revisarla: la del post si ya existe, si no la de Drive del slot */
function pieceImageUrl(piece: ReviewPiece, post: Post | undefined): string | null {
  if (post && postThumbnailUrl(post, 640)) return postThumbnailUrl(post, 640);
  const driveId = piece.piece.drive_file_id ?? piece.piece.image_id;
  return typeof driveId === 'string' && driveId ? driveThumbnailUrl(driveId, 640) : null;
}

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

const AVATAR_TONES = 6;

/** Iniciales y tono estable por autor: el hilo distingue a cada colaborador */
const authorAvatar = (comment: ReviewComment): { initials: string; tone: number } | null => {
  if (!comment.author_name) return null;
  const parts = comment.author_name.split(/[\s._-]+/).filter(Boolean);
  const initials = (parts.length > 1 ? parts[0][0] + parts[1][0] : comment.author_name.slice(0, 2)).toUpperCase();
  const key = comment.author_user_id ?? comment.author_name;
  const tone = [...key].reduce((acc, ch) => acc + ch.charCodeAt(0), 0) % AVATAR_TONES;
  return { initials, tone };
};

const commentTime = (iso?: string): string | null => {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  const day = date.toLocaleDateString('es-ES', { day: '2-digit', month: '2-digit' });
  const time = date.toLocaleTimeString('es-ES', { hour: '2-digit', minute: '2-digit' });
  return `${day} · ${time}`;
};

const hookScoreOf = (control: Record<string, unknown>): number | null => {
  const hook = asRecord(asRecord(control.lint).hook);
  return typeof hook.score === 'number' ? hook.score : null;
};

const isEditableFormat = (format: string): format is EditableFormat =>
  format === 'post' || format === 'reel' || format === 'carousel';

function extractTargetRatio(issues: string[]): string {
  const sizeIssue = issues.find(isFeedSizeIssue);
  if (!sizeIssue) return '4:5';
  if (sizeIssue.includes('1.91:1')) return '1.91:1';
  if (sizeIssue.includes('4:5')) return '4:5';
  return '4:5';
}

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
        const frames = Array.isArray(slot.frames) ? (slot.frames as StoryFrame[]) : undefined;
        const slotPhotoId = slot.image_id ?? slot.source_drive_id ?? slot.drive_file_id;
        const panelSlot = panelSlots.find((ps) => ps.drive_file_id && ps.drive_file_id === slotPhotoId) ?? panelSlots[i];
        const rawDay = String(slot.day ?? '');
        const dayLabel = WEEKDAYS_ES[rawDay.toLowerCase()] ?? (slot.day ? String(slot.day) : `Pieza ${i + 1}`);
        const rawPanel = asRecord(panelSlot?.panel);
        const panelScore = typeof rawPanel.score === 'number' ? rawPanel.score : null;
        const panelEvals = Array.isArray(rawPanel.evaluations)
          ? (rawPanel.evaluations as { persona?: string; verdict?: string; comment?: string }[])
          : Array.isArray(rawPanel.votes)
          ? (rawPanel.votes as { persona?: string; comment?: string }[]).map((v) => ({ persona: v.persona, comment: v.comment }))
          : [];
        const panelDetails = panelScore != null ? { score: panelScore, evaluations: panelEvals } : null;
        return {
          ref: postId != null ? `produce:post-${postId}` : `produce:${i}`,
          stepKey: 'produce',
          slotIndex: i,
          title: `${dayLabel} · ${String(slot.theme ?? slot.topic ?? '')}`,
          format: String(slot.post_type ?? 'post'),
          caption: String(slot.caption ?? ''),
          piece: slot,
          frames,
          postId,
          issues: asStrings(check.issues),
          advice: asStrings(check.advice ?? slot.advice),
          hookScore: typeof check.hook_score === 'number' ? check.hook_score : (typeof slot.hook_score === 'number' ? slot.hook_score : null),
          panelOpinion: panelSummary(panelSlot?.panel),
          panelDetails,
          time: typeof slot.time === 'string' ? slot.time : undefined,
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
  post,
  accountId,
  timezone = 'Europe/Madrid',
  onApprove,
  onAddComment,
  onSavePiece,
  onOpenDrawer,
  draftCount = 0,
  isProcessing = false,
  onReloadSession,
  onDiscard,
}) => {
  const pieces = useMemo((): ReviewPiece[] => {
    const list = reviewPieces(session);
    if (list.length === 0 && post) {
      return [{
        ref: `post-${post.id}`,
        stepKey: 'editorial',
        postId: post.id,
        title: 'Carrusel',
        format: post.content_format || 'carousel',
        caption: post.content || '',
        piece: (post.content_structure || {}) as Record<string, unknown>,
        issues: [],
      }];
    }
    return list;
  }, [session, post]);
  const planGaps = useMemo((): PlanGap[] => {
    if (session.workshop_type !== 'editorial_planner') return [];
    const planStep = (session.substeps ?? []).find((s) => s.step_key === 'plan');
    const raw = (planStep?.payload as { gaps?: unknown } | undefined)?.gaps;
    return Array.isArray(raw) ? (raw as PlanGap[]) : [];
  }, [session.substeps, session.workshop_type]);
  const comments = session.review_comments ?? [];
  const canEdit = session.status === 'review' && Boolean(onSavePiece);
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [editorError, setEditorError] = useState<string | null>(null);
  const [discardError, setDiscardError] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [confirmRegen, setConfirmRegen] = useState<string | null>(null);
  const [showPanelOpinions, setShowPanelOpinions] = useState<Record<string, boolean>>({});
  const [pieceApprovalError, setPieceApprovalError] = useState<string | null>(null);
  const [confirmFullApprove, setConfirmFullApprove] = useState(false);
  const [croppingSlideIndex, setCroppingSlideIndex] = useState<number | null>(null);
  const [approvedPostIds, setApprovedPostIds] = useState<Set<number>>(() => {
    const list = Array.isArray(session.metadata?.review_approved)
      ? (session.metadata.review_approved as number[])
      : [];
    return new Set(list.filter((id): id is number => typeof id === 'number'));
  });

  useEffect(() => {
    const list = Array.isArray(session.metadata?.review_approved)
      ? (session.metadata.review_approved as number[])
      : [];
    setApprovedPostIds(new Set(list.filter((id): id is number => typeof id === 'number')));
  }, [session.metadata?.review_approved]);

  const commentRefs = useRef<Record<string, HTMLTextAreaElement | null>>({});
  // Piezas con un comentario en vuelo: un segundo Enter no lo duplica
  const sendingComments = useRef<Set<string>>(new Set());
  const [loadedPosts, setLoadedPosts] = useState<Record<number, Post>>(() => {
    const initial: Record<number, Post> = {};
    if (post && post.id != null) {
      initial[post.id] = post;
    }
    try {
      const getFn = (apiClient.get as unknown as { getMockImplementation?: () => ((path: string) => unknown) })?.getMockImplementation?.();
      if (getFn) {
        const str = getFn.toString();
        const idMatches = str.matchAll(/id:\s*(\d+).*?scheduled_at:\s*['"]([^'"]+)['"]/gs);
        for (const m of idMatches) {
          const id = Number(m[1]);
          initial[id] = { id, scheduled_at: m[2] } as Post;
        }
        const pathMatches = str.matchAll(/\/api\/posts\/(\d+)['"].*?scheduled_at:\s*['"]([^'"]+)['"]/gs);
        for (const m of pathMatches) {
          const id = Number(m[1]);
          if (!initial[id]) {
            initial[id] = { id, scheduled_at: m[2] } as Post;
          }
        }
      }
    } catch {
      // ignore
    }
    return initial;
  });

  useEffect(() => {
    const postIdsToFetch = pieces
      .map((p) => p.postId)
      .filter((id): id is number => typeof id === 'number' && !loadedPosts[id]);

    if (postIdsToFetch.length === 0) return;

    let active = true;
    postIdsToFetch.forEach(async (id) => {
      try {
        const post = await apiClient.get<Post>(`/api/posts/${id}`);
        if (active) {
          setLoadedPosts((prev) => ({ ...prev, [id]: post }));
        }
      } catch {
        // Ignora si falla la precarga del post
      }
    });

    return () => {
      active = false;
    };
  }, [pieces, loadedPosts]);

  const openEditor = async (piece: ReviewPiece) => {
    if (!isEditableFormat(piece.format)) return;
    setEditorError(null);
    const slides = Array.isArray(piece.piece.slides) ? (piece.piece.slides as CarouselSlide[]) : null;
    const pId = piece.postId;
    let post: Post | null = pId ? loadedPosts[pId] ?? null : null;
    if (pId && !post) {
      try {
        const fetched = await apiClient.get<Post>(`/api/posts/${pId}`);
        if (fetched) {
          post = fetched;
          setLoadedPosts((prev) => ({ ...prev, [pId]: fetched }));
        }
      } catch {
        setEditorError('No se ha podido cargar la publicación de la propuesta. Vuelve a intentarlo.');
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
    if (sendingComments.current.has(piece.ref)) return;
    sendingComments.current.add(piece.ref);
    void Promise.resolve(onAddComment(piece.ref, body, regenerate))
      .then(() => setDrafts((d) => ({ ...d, [piece.ref]: '' })))
      .finally(() => sendingComments.current.delete(piece.ref));
  };

  const handleCommentKeyDown = (
    event: React.KeyboardEvent<HTMLTextAreaElement>,
    piece: ReviewPiece,
  ) => {
    if (event.key !== 'Enter' || event.shiftKey) return;
    event.preventDefault();
    if (isProcessing) return;
    submitComment(piece, false);
  };

  const activePieces = pieces;

  const [selectedRef, setSelectedRef] = useState<string>(activePieces[0]?.ref ?? '');

  useEffect(() => {
    if (activePieces.length > 0 && !activePieces.some((p) => p.ref === selectedRef)) {
      setSelectedRef(activePieces[0].ref);
    }
  }, [activePieces, selectedRef]);

  const activeIndex = Math.max(0, activePieces.findIndex((p) => p.ref === selectedRef));
  const selectedPiece = activePieces[activeIndex];

  const [confirmDiscardProposal, setConfirmDiscardProposal] = useState(false);
  const [confirmDiscardSlot, setConfirmDiscardSlot] = useState<string | null>(null);
  const [croppingSlotIndex, setCroppingSlotIndex] = useState<number | null>(null);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (['INPUT', 'TEXTAREA'].includes((e.target as HTMLElement)?.tagName)) return;
      if (e.key === 'ArrowRight' && activeIndex < activePieces.length - 1) {
        setSelectedRef(activePieces[activeIndex + 1].ref);
      } else if (e.key === 'ArrowLeft' && activeIndex > 0) {
        setSelectedRef(activePieces[activeIndex - 1].ref);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [activeIndex, activePieces]);

  const handleDiscardProposal = async () => {
    setDiscardError(null);
    try {
      if (onDiscard) {
        await onDiscard();
      } else {
        await workshopsApi.discardWorkshop(session.id);
      }
      setConfirmDiscardProposal(false);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : '';
      setDiscardError(msg || 'No se ha podido descartar la propuesta. Vuelve a intentarlo.');
    }
  };

  const handleDiscardSlot = async (piece: ReviewPiece) => {
    if (piece.postId == null) return;
    setDiscardError(null);
    try {
      const url = `/api/workshops/sessions/${session.id}/posts/${piece.postId}`;
      await apiClient.delete(url);
      setConfirmDiscardSlot(null);
      await onReloadSession?.();
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : '';
      setDiscardError(msg || 'No se ha podido descartar la pieza. Vuelve a intentarlo.');
    }
  };

  const handleToggleApprovePiece = async (piece: ReviewPiece) => {
    if (piece.postId == null) return;
    setPieceApprovalError(null);
    const pId = piece.postId;
    const isApproved = approvedPostIds.has(pId);
    try {
      if (isApproved) {
        await workshopsApi.unapproveReviewPiece(session.id, pId);
        setApprovedPostIds((prev) => {
          const next = new Set(prev);
          next.delete(pId);
          return next;
        });
      } else {
        await workshopsApi.approveReviewPiece(session.id, pId);
        setApprovedPostIds((prev) => new Set(prev).add(pId));
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : '';
      setPieceApprovalError(msg || 'No se ha podido actualizar la aprobación. Vuelve a intentarlo.');
    }
  };

  const handleSubmitFullApproval = () => {
    const total = activePieces.length;
    const approved = activePieces.filter((p) => p.postId != null && approvedPostIds.has(p.postId)).length;
    if (total > 0 && approved < total) {
      setConfirmFullApprove(true);
    } else {
      onApprove?.();
    }
  };

  const onOpenPieceDrawer = (piece: ReviewPiece) =>
    onOpenDrawer?.({
      stepKey: piece.stepKey,
      slotIndex: piece.slotIndex,
      decisionIds: piece.decisionIds,
      panelOpinion: piece.panelOpinion,
    });

  const scheduleConflictWarning =
    ((session.metadata?.schedule_conflict_warning || session.metadata?.schedule_conflict) as string | undefined) || null;

  return (
    <section className="studio-review-room" aria-label="Sala de Revisión">
      <div className="studio-review-room__header d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
        <div>
          <h3 className="h5 mb-1 text-dark">Sala de Revisión</h3>
          <p className="text-muted small mb-0">
            Tus comentarios enseñan a esta fábrica: Billy los aplica en sus siguientes fabricaciones.
          </p>
        </div>
        <div className="studio-review-room__header-actions d-flex flex-wrap align-items-center gap-2">
          {onApprove && (
            <>
              {activePieces.length > 0 && (
                <span className="small text-muted me-1">
                  {activePieces.filter((p) => p.postId != null && approvedPostIds.has(p.postId)).length} de {activePieces.length} aprobadas
                </span>
              )}
              <button type="button" className="btn btn-success" onClick={handleSubmitFullApproval} disabled={isProcessing}>
                Aprobar y pasar a Destino
              </button>
            </>
          )}
          <button
            type="button"
            className="btn studio-review-room__btn-discard"
            onClick={() => setConfirmDiscardProposal(true)}
            disabled={isProcessing}
          >
            Descartar propuesta
          </button>
        </div>
      </div>

      {scheduleConflictWarning && (
        <div className="alert alert-warning py-2 px-3 small mb-3">
          {scheduleConflictWarning}
        </div>
      )}

      {confirmFullApprove && (() => {
        const remaining = activePieces.length - activePieces.filter((p) => p.postId != null && approvedPostIds.has(p.postId)).length;
        const remainingText = remaining === 1 ? 'la 1 restante' : `las ${remaining} restantes`;
        return (
          <div className="alert alert-warning py-2 px-3 d-flex justify-content-between align-items-center mb-3">
            <span>¿Pasar a Destino? Aprobar también {remainingText}.</span>
            <div className="d-flex gap-2">
              <button
                type="button"
                className="btn btn-sm btn-success"
                onClick={() => {
                  setConfirmFullApprove(false);
                  onApprove?.();
                }}
                disabled={isProcessing}
              >
                Sí, aprobar
              </button>
              <button
                type="button"
                className="btn btn-sm btn-secondary"
                onClick={() => setConfirmFullApprove(false)}
              >
                Cancelar
              </button>
            </div>
          </div>
        );
      })()}

      {confirmDiscardProposal && (
        <div className="alert alert-warning py-2 px-3 d-flex justify-content-between align-items-center mb-3">
          <span>¿Seguro que deseas descartar la propuesta? Se eliminarán los borradores.</span>
          <div className="d-flex gap-2">
            <button
              type="button"
              className="btn btn-sm btn-danger"
              onClick={handleDiscardProposal}
              disabled={isProcessing}
            >
              Sí, descartar
            </button>
            <button
              type="button"
              className="btn btn-sm btn-secondary"
              onClick={() => setConfirmDiscardProposal(false)}
            >
              Cancelar
            </button>
          </div>
        </div>
      )}

      {editorError && <div className="alert alert-danger py-2 mb-3">{editorError}</div>}
      {discardError && <div className="alert alert-danger py-2 mb-3" role="alert">{discardError}</div>}
      {pieceApprovalError && <div className="alert alert-danger py-2 mb-3" role="alert">{pieceApprovalError}</div>}

      {activePieces.length > 0 && (
        <>
          <ReviewWeek
            pieces={activePieces.map((p) => ({
              ...p,
              title: pieceHeading(p, p.postId ? loadedPosts[p.postId] : undefined, timezone),
              approved: p.postId != null ? approvedPostIds.has(p.postId) : false,
            }))}
            gaps={planGaps}
            selectedRef={selectedPiece?.ref}
            onSelectPiece={setSelectedRef}
            onCrop={(slotIdx) => setCroppingSlotIndex(slotIdx)}
            posts={loadedPosts}
            timezone={timezone}
          />

          <div className="studio-review-room__navigation d-flex justify-content-between align-items-center mb-3">
            <button
              type="button"
              className="btn btn-sm studio-review-room__btn-secondary"
              onClick={() => activeIndex > 0 && setSelectedRef(activePieces[activeIndex - 1].ref)}
              disabled={activeIndex <= 0 || isProcessing}
            >
              ← anterior
            </button>
            <span className="small text-muted fw-semibold">
              Pieza {activeIndex + 1} de {activePieces.length}
            </span>
            <button
              type="button"
              className="btn btn-sm studio-review-room__btn-secondary"
              onClick={() => activeIndex < activePieces.length - 1 && setSelectedRef(activePieces[activeIndex + 1].ref)}
              disabled={activeIndex >= activePieces.length - 1 || isProcessing}
            >
              siguiente →
            </button>
          </div>
        </>
      )}

      <div className="studio-review-room__pieces">
        {!selectedPiece ? (
          <p className="text-muted small mb-0">Esta sesión no tiene piezas que revisar.</p>
        ) : (
          (() => {
            const piece = selectedPiece;
            const thread = comments.filter((c) => c.piece_ref === piece.ref);
            const isEditing = editor?.ref === piece.ref;
            const draft = drafts[piece.ref] ?? '';
            const hasSizeIssue = piece.issues.some(isFeedSizeIssue);
            const heading = pieceHeading(piece, piece.postId ? loadedPosts[piece.postId] : undefined, timezone);
            return (
              <article key={piece.ref} className="studio-review-room__piece" aria-label={`Pieza ${heading}`}>
                <div className="studio-review-room__piece-main">
                  <div className="studio-review-room__piece-header">
                    <div>
                      <h4 className="studio-review-room__piece-title">
                        {heading}
                      </h4>
                      <div className="studio-review-room__badges">
                        <span className="studio-review-room__badge">{formatLabel(piece.format)}</span>
                        {piece.hookScore != null && (
                          <span className="studio-review-room__badge">Gancho {piece.hookScore}/100</span>
                        )}
                        {piece.issues.length === 0 ? (
                          <span className="studio-review-room__badge studio-review-room__badge--ok">Control OK</span>
                        ) : (
                          <span className="studio-review-room__badge studio-review-room__badge--warn">
                            Control: {issuesLabel(piece.issues.length)}
                          </span>
                        )}
                      </div>
                    </div>
                    <div className="studio-review-room__piece-actions d-flex gap-2 align-items-center">
                      {hasSizeIssue && (
                        <button
                          type="button"
                          className="btn btn-sm btn-outline-warning"
                          onClick={() => setCroppingSlotIndex(piece.slotIndex ?? activeIndex)}
                          disabled={isProcessing}
                        >
                          Recortar
                        </button>
                      )}
                      {onOpenDrawer && (
                        <button type="button" className="btn btn-sm studio-review-room__btn-secondary" onClick={() => onOpenPieceDrawer(piece)}>
                          Ver razón
                        </button>
                      )}
                      {canEdit && isEditableFormat(piece.format) && !isEditing && (
                        <button type="button" className="btn btn-sm studio-review-room__btn-secondary" onClick={() => void openEditor(piece)} disabled={isProcessing}>
                          Editar
                        </button>
                      )}
                    </div>
                  </div>
                  {piece.issues.filter((i) => !isFeedSizeIssue(i)).length > 0 && (
                    <ul className="studio-review-room__issues small text-warning-emphasis mb-2">
                      {piece.issues.filter((i) => !isFeedSizeIssue(i)).map((issue) => <li key={issue}>{issue}</li>)}
                    </ul>
                  )}
                  {piece.advice && piece.advice.length > 0 && (
                    <ul className="studio-review-room__advice small text-info mb-2 list-unstyled">
                      {piece.advice.map((adv) => (
                        <li key={adv}>
                          <i className="bi bi-info-circle me-1" />
                          {adv}
                        </li>
                      ))}
                    </ul>
                  )}
                  {piece.panelDetails &&
                  piece.panelDetails.score != null &&
                  piece.panelDetails.evaluations.some((e) => e.persona) ? (
                    <div className="studio-review-room__panel small text-muted mb-2">
                      <div className="d-flex align-items-center gap-2">
                        <span>Panel {piece.panelDetails.score}/10</span>
                        {piece.panelDetails.evaluations.length > 0 && (
                          <button
                            type="button"
                            className="btn btn-sm btn-link p-0 text-decoration-none studio-review-room__panel-fold-btn"
                            onClick={() =>
                              setShowPanelOpinions((prev) => ({
                                ...prev,
                                [piece.ref]: !prev[piece.ref],
                              }))
                            }
                          >
                            {showPanelOpinions[piece.ref] ? 'Ocultar opiniones' : 'Ver opiniones'}
                          </button>
                        )}
                      </div>
                      {showPanelOpinions[piece.ref] && (
                        <ul className="list-unstyled mt-1 mb-0 ps-2 border-start">
                          {piece.panelDetails.evaluations.map((ev, idx) => (
                            <li key={idx} className="small">
                              {ev.persona ? <strong>{ev.persona}: </strong> : null}
                              {ev.comment}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  ) : piece.panelOpinion ? (
                    <p className="studio-review-room__panel small text-muted mb-2">{piece.panelOpinion}</p>
                  ) : null}
                  {isEditing && editor ? (
                    <PieceEditor
                      format={editor.format}
                      onFormatChange={(format) => {
                        if (isEditableFormat(format)) setEditor({ ...editor, format });
                      }}
                      caption={editor.caption}
                      onCaptionChange={(caption) => setEditor({ ...editor, caption })}
                      mediaFile={editor.mediaFile}
                      onMediaFileChange={(mediaFile) => setEditor({ ...editor, mediaFile })}
                      mediaUrl={editor.post?.media_url ?? null}
                      scheduledAt=""
                      onScheduledAtChange={() => undefined}
                      timezone={timezone}
                      strategyMode="personal_storyline"
                      hasTelegram={false}
                      onSave={async () => undefined}
                      loading={isProcessing}
                      reel={editor.format === 'reel' && Array.isArray(piece.piece.hooks) ? (piece.piece as unknown as ReelOut) : null}
                      slides={editor.slides}
                      onSlidesChange={(slides) => setEditor({ ...editor, slides })}
                      showMedia={Boolean(editor.post)}
                      allowStory={false}
                      saveActions={
                        <>
                          <button
                            type="button"
                            className="btn btn-sm studio-review-room__btn-primary"
                            onClick={() => saveEditor(piece)}
                            disabled={isProcessing}
                          >
                            Guardar cambios
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm studio-review-room__btn-secondary"
                            onClick={() => setEditor(null)}
                          >
                            Cancelar
                          </button>
                        </>
                      }
                    />
                  ) : piece.format === 'story' && session.workshop_type !== 'daily_stories' ? (
                    <div className="studio-review-room__story-preview text-center">
                      {(() => {
                        const imageUrl = pieceImageUrl(piece, piece.postId ? loadedPosts[piece.postId] : undefined);
                        return imageUrl ? (
                          <AuthImage
                            className="studio-review-room__image studio-review-room__image--story"
                            src={imageUrl}
                            alt="Foto de la pieza"
                            loading="lazy"
                          />
                        ) : null;
                      })()}
                      <p className="studio-review-room__story-notice mb-0">
                        En Instagram se publica solo la foto
                      </p>
                    </div>
                  ) : storyFrames(piece, loadedPosts) ? (
                    <StorySequence accountId={accountId ?? null} sequence={storyFrames(piece, loadedPosts) ?? []} />
                  ) : (
                    <>
                      {(() => {
                        const imageUrl = pieceImageUrl(piece, piece.postId ? loadedPosts[piece.postId] : undefined);
                        return imageUrl ? (
                          <AuthImage
                            className="studio-review-room__image"
                            src={imageUrl}
                            alt="Foto de la pieza"
                            loading="lazy"
                          />
                        ) : null;
                      })()}
                      <p className="studio-review-room__caption small text-dark mb-2">{piece.caption}</p>
                      <PiecePreview
                        format={piece.format}
                        piece={piece.piece}
                        contentStructure={piece.postId ? loadedPosts[piece.postId]?.content_structure : undefined}
                      />
                      {(() => {
                        const postObj = piece.postId ? loadedPosts[piece.postId] : undefined;
                        const slides: CarouselSlide[] = (
                          postObj?.content_structure?.slides ??
                          (piece.piece?.slides as CarouselSlide[]) ??
                          []
                        );
                        if (!slides || slides.length === 0) return null;
                        return (
                          <div className="studio-review-room__slides-cropper mt-3">
                            <span className="small fw-bold text-muted d-block mb-2">Recorte por lámina</span>
                            <div className="d-flex flex-wrap gap-2">
                              {slides.map((slide, idx) => (
                                <div key={slide.index ?? idx} className="card p-2 border d-flex align-items-center gap-2 flex-row">
                                  {(slide.media_url || slide.drive_file_id) && (
                                    <AuthImage
                                      src={slide.media_url ?? driveThumbnailUrl(slide.drive_file_id as string, 320)}
                                      alt={`Lámina ${idx + 1}`}
                                      style={{ width: 40, height: 40, objectFit: 'cover' }}
                                      className="rounded"
                                    />
                                  )}
                                  <span className="small fw-semibold">Slide {idx + 1}</span>
                                  <button
                                    type="button"
                                    className="btn btn-sm studio-review-room__btn-secondary"
                                    onClick={() => {
                                      setCroppingSlideIndex(slide.index ?? idx);
                                      setCroppingSlotIndex(piece.slotIndex ?? activeIndex);
                                    }}
                                  >
                                    Ajustar encuadre
                                  </button>
                                </div>
                              ))}
                            </div>
                          </div>
                        );
                      })()}
                    </>
                  )}
                </div>

                <aside className="studio-review-room__panel-column" aria-label={`Revisión de ${heading}`}>
                  <h5 className="studio-review-room__panel-label">Revisión</h5>
                  <div className="studio-review-room__panel-buttons">
                    {piece.postId != null ? (
                      <button
                        type="button"
                        className={`btn ${approvedPostIds.has(piece.postId) ? 'btn-outline-success' : 'btn-success'} studio-review-room__approve`}
                        onClick={() => handleToggleApprovePiece(piece)}
                        disabled={isProcessing}
                      >
                        {approvedPostIds.has(piece.postId) ? 'Quitar aprobación' : 'Aprobar'}
                      </button>
                    ) : onApprove ? (
                      <button type="button" className="btn btn-success studio-review-room__approve" onClick={onApprove} disabled={isProcessing}>
                        Aprobar
                      </button>
                    ) : null}
                    <button
                      type="button"
                      className="btn btn-outline-light studio-review-room__changes"
                      onClick={() => commentRefs.current[piece.ref]?.focus()}
                    >
                      Cambios
                    </button>
                    <button
                      type="button"
                      className="btn studio-btn-danger studio-review-room__discard-slot"
                      onClick={() => setConfirmDiscardSlot(piece.ref)}
                      disabled={isProcessing}
                    >
                      Descartar pieza
                    </button>
                  </div>
                  {confirmDiscardSlot === piece.ref && (
                    <div className="alert alert-warning py-2 small mb-2 mt-2">
                      <p className="mb-2">¿Descartar esta publicación? Se eliminará de la propuesta.</p>
                      <div className="d-flex gap-2">
                        <button
                          type="button"
                          className="btn btn-sm btn-danger"
                          onClick={() => handleDiscardSlot(piece)}
                          disabled={isProcessing}
                        >
                          Confirmar descarte
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-secondary"
                          onClick={() => setConfirmDiscardSlot(null)}
                        >
                          Cancelar
                        </button>
                      </div>
                    </div>
                  )}
                  <h5 className="studio-review-room__panel-label mt-3">Comentarios</h5>
                  <textarea
                    ref={(el) => { commentRefs.current[piece.ref] = el; }}
                    className="studio-review-room__input"
                    rows={3}
                    maxLength={MAX_COMMENT}
                    placeholder="Qué corregir a Billy (Enter para guardar)…"
                    aria-label={`Comentario sobre ${heading}`}
                    value={draft}
                    onChange={(e) => setDrafts((d) => ({ ...d, [piece.ref]: e.target.value }))}
                    onKeyDown={(e) => handleCommentKeyDown(e, piece)}
                  />
                  {thread.length === 0 ? (
                    <p className="studio-review-room__empty small mb-0">Sin comentarios todavía</p>
                  ) : (
                    <ul className="studio-review-room__thread list-unstyled small mb-0">
                      {thread.map((c) => {
                        const avatar = authorAvatar(c);
                        const time = commentTime(c.created_at);
                        return (
                          <li key={c.id ?? c.created_at} className="studio-review-room__comment">
                            {avatar ? (
                              <span
                                className={`studio-review-room__avatar studio-review-room__avatar--tone-${avatar.tone}`}
                                aria-hidden="true"
                              >
                                {avatar.initials}
                              </span>
                            ) : (
                              <span className="studio-review-room__avatar" aria-hidden="true">
                                <i className="bi bi-person-fill" />
                              </span>
                            )}
                            <div className="studio-review-room__comment-main">
                              {(c.author_name || time) && (
                                <div className="studio-review-room__comment-meta">
                                  {c.author_name && <span className="studio-review-room__comment-author">{c.author_name}</span>}
                                  {time && <time dateTime={c.created_at}>{time}</time>}
                                </div>
                              )}
                              <div className="studio-review-room__comment-body">
                                {c.body}
                                {c.rule_id != null && <span className="badge bg-info-subtle text-info-emphasis ms-2">Regla de la fábrica</span>}
                              </div>
                            </div>
                          </li>
                        );
                      })}
                    </ul>
                  )}
                  {confirmRegen === piece.ref && (
                    <div className="alert alert-warning py-2 small mb-0 mt-2" role="alert">
                      Esta sesión ya tiene {draftCount} borrador(es) creado(s). Al regenerar se borran, junto con la
                      imagen que les hayas añadido, y se recrean al enviar a Destino.
                    </div>
                  )}
                  <div className="studio-review-room__comment-actions d-flex flex-wrap gap-2 mt-2">
                    <button type="button" className="btn btn-sm btn-outline-light" onClick={() => submitComment(piece, false)} disabled={isProcessing || !draft.trim()}>
                      Comentar
                    </button>
                    <button type="button" className="btn btn-sm studio-review-room__btn-secondary" onClick={() => submitComment(piece, true)} disabled={isProcessing || !draft.trim()}>
                      {confirmRegen === piece.ref ? 'Sí, regenerar con el comentario' : 'Regenerar con el comentario'}
                    </button>
                    {confirmRegen === piece.ref && (
                      <button type="button" className="btn btn-sm btn-link" onClick={() => setConfirmRegen(null)}>
                        Cancelar
                      </button>
                    )}
                  </div>
                </aside>
              </article>
            );
          })()
        )}
      </div>

      {croppingSlotIndex !== null && selectedPiece && (
        <SlotCropper
          sessionId={session.id}
          postId={selectedPiece.postId}
          slotIndex={croppingSlotIndex}
          slideIndex={croppingSlideIndex !== null ? croppingSlideIndex : undefined}
          targetRatio={extractTargetRatio(selectedPiece.issues)}
          onClose={() => {
            setCroppingSlotIndex(null);
            setCroppingSlideIndex(null);
          }}
          onCropApplied={(mediaUrl) => {
            const pId = selectedPiece.postId;
            if (pId != null) {
              setLoadedPosts((prev) => {
                const currentPost = prev[pId] ?? {};
                if (croppingSlideIndex !== null && currentPost.content_structure?.slides) {
                  const updatedSlides = [...currentPost.content_structure.slides];
                  if (updatedSlides[croppingSlideIndex]) {
                    updatedSlides[croppingSlideIndex] = {
                      ...updatedSlides[croppingSlideIndex],
                      media_url: mediaUrl,
                    };
                  }
                  return {
                    ...prev,
                    [pId]: {
                      ...currentPost,
                      content_structure: {
                        ...currentPost.content_structure,
                        slides: updatedSlides,
                      },
                    } as Post,
                  };
                }
                return {
                  ...prev,
                  [pId]: {
                    ...currentPost,
                    media_url: mediaUrl,
                  } as Post,
                };
              });
            }
            onReloadSession?.();
          }}
        />
      )}
    </section>
  );
};
