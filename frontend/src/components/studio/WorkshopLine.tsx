import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../../api/client';
import { workshopsApi } from '../../api/workshops';
import type {
  WorkshopDispatchRequest,
  WorkshopSession,
  WorkshopStage,
  WorkshopSubstep,
  WorkshopType,
} from '../../types';
import { InputZone } from './zones/InputZone';
import { FabricationZone } from './zones/FabricationZone';
import { ReviewRoom, type ReviewPieceTarget, type PieceEdit } from './zones/ReviewRoom';
import { DestinationZone } from './zones/DestinationZone';
import type { DrawerTarget } from './HermesMindDrawer';
import { WORKSHOP_LABELS, sessionStatusLabel, stepLabel } from './studioLabels';
import './WorkshopLine.css';

export const LINE_POLL_MS = 3000;

const STAGES: { key: WorkshopStage; label: string }[] = [
  { key: 'input', label: '1. Entrada' },
  { key: 'fabrication', label: '2. Fabricación' },
  { key: 'review', label: '3. Revisión' },
  { key: 'destination', label: '4. Destino' },
];

const CLOSED_STATUSES = new Set(['dispatched', 'stored', 'discarded']);

interface GateInfo {
  step_key: string;
  position: number;
  reason: string;
}

interface FailureInfo {
  step_key: string;
  position: number;
  total: number;
  message: string;
}

export interface WorkshopLineProps {
  accountId: number;
  /** Taller de la Entrada; con `sessionId` manda el de la sesión cargada */
  workshopType: WorkshopType | null;
  sessionId: string | null;
  /** Sesión nueva (arranque, encadenado) o vuelta a la Entrada (descartar) */
  onSessionChange: (sessionId: string | null, workshopType: WorkshopType) => void;
  onBackToHub?: () => void;
  onOpenDrawer?: (target: DrawerTarget) => void;
  timezone?: string;
}

const errorMessage = (err: unknown, fallback: string): string =>
  err instanceof ApiError ? err.detail : fallback;

/** `post_ids` de un 422 MEDIA_REQUIRED al despachar; null si es otro error */
const mediaRequiredPostIds = (err: unknown): number[] | null => {
  if (!(err instanceof ApiError) || err.code !== 'MEDIA_REQUIRED') return null;
  const ids = err.data.post_ids;
  return Array.isArray(ids) ? ids.filter((id): id is number => typeof id === 'number') : [];
};

export const WorkshopLine: React.FC<WorkshopLineProps> = ({
  accountId,
  workshopType,
  sessionId,
  onSessionChange,
  onBackToHub,
  onOpenDrawer,
  timezone,
}) => {
  const [session, setSession] = useState<WorkshopSession | null>(null);
  const [loading, setLoading] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [missingMedia, setMissingMedia] = useState<number[] | null>(null);
  const requestRef = useRef<AbortController | null>(null);

  const loadSession = useCallback(async () => {
    if (!sessionId) return;
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    try {
      const data = await workshopsApi.getSession(sessionId, { signal: controller.signal });
      setSession(data);
      setError(null);
    } catch (err) {
      if (controller.signal.aborted) return;
      setError(errorMessage(err, 'No se pudo cargar la sesión del taller.'));
    }
  }, [sessionId]);

  useEffect(() => {
    setSession(null);
    setNotice(null);
    setError(null);
    setMissingMedia(null);
    if (!sessionId) return;
    setLoading(true);
    loadSession().finally(() => setLoading(false));
    return () => requestRef.current?.abort();
  }, [sessionId, loadSession]);

  // Polling cada 3 s mientras la línea trabaja (AD-6); el resto de estados no cambian solos
  const isRunning = session?.status === 'running';
  useEffect(() => {
    if (!isRunning) return;
    const timer = window.setInterval(() => {
      void loadSession();
    }, LINE_POLL_MS);
    return () => window.clearInterval(timer);
  }, [isRunning, loadSession]);

  const runAction = async (action: () => Promise<void>, fallback: string) => {
    setProcessing(true);
    setError(null);
    setNotice(null);
    setMissingMedia(null);
    try {
      await action();
    } catch (err) {
      // El estado real puede haber cambiado (409, sesión cerrada…); se recarga antes
      // de pintar el error porque una carga correcta lo limpia
      await loadSession();
      const mediaPostIds = mediaRequiredPostIds(err);
      if (mediaPostIds) setMissingMedia(mediaPostIds);
      else setError(errorMessage(err, fallback));
    } finally {
      setProcessing(false);
    }
  };

  const substeps = session?.substeps ?? [];
  const metadata = session?.metadata ?? {};
  const gate = (metadata.gate as GateInfo | undefined) ?? null;
  const failure = (metadata.failure as FailureInfo | undefined) ?? null;
  const staleSteps = substeps.filter((s) => s.payload?.stale === true);
  const isFailed = session?.status === 'failed';
  const isPaused = session?.status === 'paused';
  const isClosed = session ? CLOSED_STATUSES.has(session.status) : false;
  const currentStage: WorkshopStage = session?.stage ?? 'input';
  const lineType = session?.workshop_type ?? workshopType;
  const currentIndex = STAGES.findIndex((s) => s.key === currentStage);

  const regenerate = (stepKey: string, slotIndex?: number, customInstructions?: string) =>
    runAction(async () => {
      if (!session) return;
      await workshopsApi.runSubstep(session.id, stepKey, {
        slot_index: slotIndex ?? null,
        custom_instructions: customInstructions || null,
      });
      await loadSession();
    }, 'No se pudo regenerar el paso.');

  const openDrawerForSubstep = (substep: WorkshopSubstep | undefined, extra: Partial<DrawerTarget> = {}) => {
    if (!onOpenDrawer) return;
    onOpenDrawer({
      workshopType: lineType,
      decisionIds: substep?.decision_ids ?? [],
      substepId: substep?.id ?? null,
      onRegenerate: substep ? (instructions) => regenerate(substep.step_key, undefined, instructions) : undefined,
      ...extra,
    });
  };

  const handleSubstepDrawer = (substepId?: number, decisionId?: number) => {
    const substep = substeps.find((s) => s.id === substepId);
    openDrawerForSubstep(substep, decisionId ? { decisionIds: [decisionId] } : {});
  };

  const failedStep = failure ? substeps.find((s) => s.step_key === failure.step_key) : undefined;
  const handleRetry = () => {
    if (failure) void regenerate(failure.step_key);
  };
  const handleShowFailure = () => {
    if (!failure) return;
    openDrawerForSubstep(failedStep, {
      failure: { message: failure.message, stepLabel: stepLabel(failure.step_key) },
      onRetry: handleRetry,
    });
  };

  const handleStart = (input: Record<string, unknown>) =>
    runAction(async () => {
      if (!lineType) return;
      const created = await workshopsApi.startWorkshop({ account_id: accountId, workshop_type: lineType, input });
      setSession(created);
      onSessionChange(created.id, created.workshop_type);
    }, 'No se pudo arrancar el taller.');

  const handleContinue = (payload?: Record<string, unknown>) =>
    runAction(async () => {
      if (!session) return;
      setSession(await workshopsApi.continueWorkshop(session.id, payload ? { payload } : {}));
    }, 'No se pudo continuar la línea.');

  const handleContinueQueued = (queuedSessionId: string) => {
    onSessionChange(queuedSessionId, session?.workshop_type ?? workshopType ?? 'repurposing_evergreen');
  };

  const handleAddComment = (pieceRef: string, body: string, regenerateWithComment: boolean) =>
    runAction(async () => {
      if (!session) return;
      const res = await workshopsApi.createReviewComment(session.id, {
        piece_ref: pieceRef,
        body,
        regenerate: regenerateWithComment,
      });
      setNotice(
        res.regenerating
          ? 'Comentario guardado; Hermes está rehaciendo la pieza con él.'
          : res.rule
            ? 'Comentario guardado: Hermes lo aplicará como regla de este taller.'
            : 'Comentario guardado en el hilo de la pieza.'
      );
      await loadSession();
    }, 'No se pudo guardar el comentario.');

  const handleSavePiece = (edit: PieceEdit) =>
    runAction(async () => {
      if (!session) return;
      if (edit.kind === 'substep') {
        setSession(await workshopsApi.patchSubstep(session.id, edit.stepKey, { payload: edit.payload }));
      } else {
        await edit.save();
        // El post de la propuesta cambió: el control (0 llamadas) vuelve a evaluarlo
        await workshopsApi.runSubstep(session.id, 'control');
        await loadSession();
      }
      setNotice('Cambios guardados en la pieza.');
    }, 'No se pudieron guardar los cambios de la pieza.');

  const handleDispatch = (action: WorkshopDispatchRequest['dispatch_action']) =>
    runAction(async () => {
      if (!session) return;
      const res = await workshopsApi.dispatchWorkshop(session.id, { dispatch_action: action });
      setNotice(`Enviado: ${res.posts_count} publicación(es).`);
      await loadSession();
    }, 'No se pudo enviar a destino.');

  const handleChain = (target: string, index?: number) =>
    runAction(async () => {
      if (!session) return;
      const chained = await workshopsApi.chainToWorkshop(session.id, target, index ?? 0);
      onSessionChange(chained.id, chained.workshop_type);
    }, 'No se pudo encadenar al otro taller.');

  const handleDiscard = () =>
    runAction(async () => {
      if (!session) return;
      await workshopsApi.discardWorkshop(session.id);
      onSessionChange(null, session.workshop_type);
    }, 'No se pudo descartar la sesión.');

  const handleReviewDrawer = (target: ReviewPieceTarget) => {
    const substep = substeps.find((s) => s.step_key === target.stepKey);
    openDrawerForSubstep(substep, {
      decisionIds: target.decisionIds ?? substep?.decision_ids ?? [],
      panelOpinion: target.panelOpinion ?? null,
      onRegenerate: (instructions) => regenerate(target.stepKey, target.slotIndex, instructions),
    });
  };

  const draftPostIds = (metadata.post_ids as number[] | undefined) ?? [];
  const draftCount = draftPostIds.length;
  const missingMediaLabel = (postId: number) => {
    const index = draftPostIds.indexOf(postId);
    return index >= 0
      ? `Publicación ${index + 1} de ${draftCount} (borrador #${postId})`
      : `Borrador #${postId}`;
  };
  const showReviewRoom = session && (currentStage === 'review' || (currentStage === 'destination' && session.status === 'ready'));

  return (
    <div className="workshop-line" aria-label="Línea de Fabricación">
      <div className="workshop-line__nav">
        <div className="d-flex align-items-center gap-3">
          {onBackToHub && (
            <button type="button" className="btn btn-sm btn-outline-secondary" onClick={onBackToHub}>
              ← Volver a la Planta
            </button>
          )}
          <div>
            <h2 className="h5 mb-0 text-dark">{lineType ? WORKSHOP_LABELS[lineType] : 'Taller'}</h2>
            {session && (
              <span className="small text-muted">
                {session.trigger === 'scheduled' ? 'Ejecución automática · ' : ''}
                {session.trigger === 'chained' ? 'Encadenada · ' : ''}
                Estado: {sessionStatusLabel(session.status)}
              </span>
            )}
          </div>
        </div>

        <div className="d-flex align-items-center gap-2">
          {isRunning && (
            <span className="spinner-border spinner-border-sm text-primary" role="status" aria-label="Trabajando..." />
          )}
          {session && !isClosed && (
            <button
              type="button"
              className="btn btn-sm btn-outline-danger"
              onClick={handleDiscard}
              disabled={processing}
            >
              Descartar
            </button>
          )}
        </div>
      </div>

      <div className="workshop-line__stages" aria-label="Fases del taller">
        {STAGES.map((s, i) => {
          let stageClass = 'workshop-line__stage-indicator';
          if (i === currentIndex) stageClass += ' workshop-line__stage-indicator--active';
          else if (i < currentIndex) stageClass += ' workshop-line__stage-indicator--completed';
          return (
            <div key={s.key} className={stageClass} aria-current={i === currentIndex ? 'step' : undefined}>
              <span>{s.label}</span>
            </div>
          );
        })}
      </div>

      {error && (
        <div className="alert alert-danger py-2 mb-0" role="alert">
          {error}
        </div>
      )}
      {missingMedia && (
        <div className="alert alert-warning py-2 mb-0" role="alert">
          <strong>No se ha enviado nada: estas publicaciones necesitan imagen.</strong>
          <ul className="mb-1">
            {missingMedia.map((postId) => (
              <li key={postId}>{missingMediaLabel(postId)}</li>
            ))}
          </ul>
          <span className="small">
            Quedan como borrador en el Planner: añádeles la imagen y vuelve a enviarlas desde aquí, sin duplicarlas.
          </span>
        </div>
      )}
      {notice && (
        <div className="alert alert-success py-2 mb-0" role="status">
          {notice}
        </div>
      )}

      {isFailed && failure && (
        <div className="workshop-line__banner alert alert-danger mb-0" role="alert">
          <div>
            <strong>
              Falló en el paso {failure.position} de {failure.total} ({stepLabel(failure.step_key)}).
            </strong>{' '}
            Los pasos anteriores conservan su contenido.
          </div>
          <div className="d-flex gap-2">
            {onOpenDrawer && (
              <button type="button" className="btn btn-sm btn-outline-danger" onClick={handleShowFailure}>
                Ver qué falló
              </button>
            )}
            <button type="button" className="btn btn-sm btn-danger" onClick={handleRetry} disabled={processing}>
              Reintentar
            </button>
          </div>
        </div>
      )}

      {isPaused && gate && (
        <div className="workshop-line__banner alert alert-warning mb-0" role="status">
          <div>
            <strong>Requiere tu decisión en «{stepLabel(gate.step_key)}»:</strong> {gate.reason}
          </div>
        </div>
      )}
      {!gate && staleSteps.length > 0 && (
        <div className="workshop-line__banner alert alert-warning mb-0" role="status">
          El concepto ha cambiado; pulsa refrescar para sincronizar ({staleSteps.map((s) => stepLabel(s.step_key)).join(', ')}).
        </div>
      )}

      <div className="workshop-line__content">
        {loading && !session ? (
          <div className="p-5 text-center text-muted">Cargando sesión…</div>
        ) : (
          <>
            {lineType && (currentStage === 'input' || !session) && (
              <InputZone
                workshopType={lineType}
                session={session}
                accountId={accountId}
                onStart={sessionId ? undefined : handleStart}
                isLoading={processing}
                onContinueQueued={handleContinueQueued}
              />
            )}
            {session && currentStage === 'fabrication' && (
              <FabricationZone
                session={session}
                onContinue={handleContinue}
                onRegenerateSubstep={regenerate}
                onOpenDrawer={onOpenDrawer ? handleSubstepDrawer : undefined}
                isProcessing={processing || isRunning}
              />
            )}
            {showReviewRoom && session && (
              <ReviewRoom
                session={session}
                accountId={accountId}
                timezone={timezone}
                onApprove={session.status === 'review' ? () => handleContinue() : undefined}
                onAddComment={handleAddComment}
                onSavePiece={handleSavePiece}
                onOpenDrawer={onOpenDrawer ? handleReviewDrawer : undefined}
                draftCount={draftCount}
                isProcessing={processing || isRunning}
              />
            )}
            {session && currentStage === 'destination' && (
              <DestinationZone
                session={session}
                onDispatch={session.status === 'ready' ? handleDispatch : undefined}
                onChain={handleChain}
                isProcessing={processing || isRunning}
              />
            )}
          </>
        )}
      </div>
    </div>
  );
};
