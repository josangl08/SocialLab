import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../../api/client';
import { workshopsApi } from '../../api/workshops';
import type {
  LatePostDecision,
  LatePostInfo,
  WorkshopDispatchRequest,
  WorkshopSession,
  WorkshopStage,
  WorkshopType,
} from '../../types';
import type { PieceEdit } from './zones/ReviewRoom';

export const LINE_POLL_MS = 3000;

export interface GateInfo {
  step_key: string;
  position: number;
  reason: string;
}

export interface FailureInfo {
  step_key: string;
  position: number;
  total: number;
  code?: string;
  message: string;
}

const errorMessage = (err: unknown, fallback: string): string =>
  err instanceof ApiError ? err.detail : fallback;

const mediaRequiredPostIds = (err: unknown): number[] | null => {
  if (!(err instanceof ApiError) || err.code !== 'MEDIA_REQUIRED') return null;
  const ids = err.data?.post_ids;
  return Array.isArray(ids) ? ids.filter((id): id is number => typeof id === 'number') : [];
};

const latePostsFromError = (err: unknown): LatePostInfo[] | null => {
  if (!(err instanceof ApiError) || err.status !== 409 || err.code !== 'late_posts') return null;
  const posts = err.data?.posts;
  return Array.isArray(posts) ? (posts as LatePostInfo[]) : [];
};

export function useWorkshopSession(
  accountId: number | undefined,
  workshopType: WorkshopType | null,
  sessionId: string | null
) {
  const [session, setSession] = useState<WorkshopSession | null>(null);
  const [loading, setLoading] = useState<boolean>(sessionId !== null);
  const [processing, setProcessing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [missingMedia, setMissingMedia] = useState<number[] | null>(null);
  const [latePosts, setLatePosts] = useState<LatePostInfo[] | null>(null);

  const requestRef = useRef<AbortController | null>(null);
  const currentSessionIdRef = useRef<string | null>(sessionId);
  currentSessionIdRef.current = session?.id ?? sessionId;

  const loadSession = useCallback(async () => {
    const idToLoad = currentSessionIdRef.current;
    if (!idToLoad) return;
    const controller = new AbortController();
    requestRef.current = controller;
    try {
      const data = await workshopsApi.getSession(idToLoad, { signal: controller.signal });
      if (data) {
        setSession(data);
        setError(null);
      }
    } catch (err) {
      if (controller.signal.aborted) return;
      setError(errorMessage(err, 'No se ha podido cargar la sesión de la fábrica. Vuelve a intentarlo.'));
    } finally {
      if (requestRef.current === controller) {
        requestRef.current = null;
      }
    }
  }, []);

  useEffect(() => {
    requestRef.current?.abort();
    requestRef.current = null;
    setSession(null);
    setNotice(null);
    setError(null);
    setMissingMedia(null);
    setLatePosts(null);

    if (!sessionId) {
      setLoading(false);
      return;
    }

    setLoading(true);
    const controller = new AbortController();
    requestRef.current = controller;

    const res = workshopsApi.getSession(sessionId, { signal: controller.signal });
    if (res && typeof res.then === 'function') {
      res
        .then((data) => {
          if (data) {
            setSession(data);
            setError(null);
          }
        })
        .catch((err) => {
          if (!controller.signal.aborted) {
            setError(errorMessage(err, 'No se ha podido cargar la sesión de la fábrica. Vuelve a intentarlo.'));
          }
        })
        .finally(() => {
          if (requestRef.current === controller) {
            requestRef.current = null;
          }
          setLoading(false);
        });
    } else {
      setLoading(false);
    }

    return () => {
      controller.abort();
    };
  }, [sessionId]);

  // Polling de 3 s solo mientras la sesión está en estado running
  const isRunning = session?.status === 'running';
  useEffect(() => {
    if (!isRunning) return;
    const timer = window.setInterval(() => {
      if (requestRef.current) return;
      void loadSession();
    }, LINE_POLL_MS);
    return () => window.clearInterval(timer);
  }, [isRunning, loadSession]);

  const runAction = async <T,>(action: () => Promise<T>, fallback: string): Promise<T | void> => {
    setProcessing(true);
    setError(null);
    setNotice(null);
    setMissingMedia(null);
    try {
      const res = await action();
      return res;
    } catch (err) {
      await loadSession();
      const late = latePostsFromError(err);
      const mediaPostIds = mediaRequiredPostIds(err);
      if (late) {
        setLatePosts(late);
        setError(null);
        setMissingMedia(null);
      } else if (mediaPostIds) {
        setMissingMedia(mediaPostIds);
        setError(null);
      } else {
        setError(errorMessage(err, fallback));
        setMissingMedia(null);
      }
    } finally {
      setProcessing(false);
    }
  };

  const substeps = session?.substeps ?? [];
  const metadata = (session?.metadata as Record<string, unknown> | undefined) ?? {};
  const gate = (metadata.gate as GateInfo | undefined) ?? null;
  const failure = (metadata.failure as FailureInfo | undefined) ?? null;
  const staleSteps = substeps.filter((s) => s.payload?.stale === true);
  const currentStage: WorkshopStage = session?.stage ?? 'input';

  const start = async (input: Record<string, unknown>): Promise<WorkshopSession | void> => {
    const type = session?.workshop_type ?? workshopType;
    if (!type || accountId == null) return;
    return runAction(async () => {
      const created = await workshopsApi.startWorkshop({
        account_id: accountId,
        workshop_type: type,
        input,
      });
      setSession(created);
      return created;
    }, 'No se ha podido iniciar la fábrica. Vuelve a intentarlo.');
  };

  const continueSession = async (payload?: Record<string, unknown>): Promise<WorkshopSession | void> => {
    const id = session?.id ?? sessionId;
    if (!id) return;
    return runAction(async () => {
      const updated = await workshopsApi.continueWorkshop(id, payload ? { payload } : {});
      setSession(updated);
      return updated;
    }, 'No se ha podido continuar la línea. Vuelve a intentarlo.');
  };

  const retry = async (): Promise<void> => {
    const id = session?.id ?? sessionId;
    if (!id || !failure) return;
    await runAction(async () => {
      await workshopsApi.runSubstep(id, failure.step_key, {
        slot_index: null,
        custom_instructions: null,
      });
      await loadSession();
    }, 'No se ha podido reintentar el paso. Vuelve a intentarlo.');
  };

  const discard = async (): Promise<void> => {
    const id = session?.id ?? sessionId;
    if (!id) return;
    await runAction(async () => {
      await workshopsApi.discardWorkshop(id);
      setSession(null);
    }, 'No se ha podido descartar la sesión. Vuelve a intentarlo.');
  };

  const dispatch = async (
    action: WorkshopDispatchRequest['dispatch_action'] | (string & {}),
    decisions?: LatePostDecision[]
  ): Promise<void> => {
    const id = session?.id ?? sessionId;
    if (!id) return;
    await runAction(async () => {
      const payload: WorkshopDispatchRequest = {
        dispatch_action: action as WorkshopDispatchRequest['dispatch_action'],
        ...(decisions ? { decisions } : {}),
      };
      const res = await workshopsApi.dispatchWorkshop(id, payload);
      setLatePosts(null);
      setNotice(`Enviado: ${res.posts_count} publicación(es).`);
      await loadSession();
    }, 'No se ha podido enviar a destino. Vuelve a intentarlo.');
  };

  const chain = async (target: string, index?: number): Promise<WorkshopSession | void> => {
    const id = session?.id ?? sessionId;
    if (!id) return;
    return runAction(async () => {
      const chained = await workshopsApi.chainToWorkshop(id, target, index ?? 0);
      return chained;
    }, 'No se ha podido encadenar a otra fábrica. Vuelve a intentarlo.');
  };

  const addComment = async (pieceRef: string, body: string, regenerateWithComment: boolean): Promise<void> => {
    const id = session?.id ?? sessionId;
    if (!id) return;
    await runAction(async () => {
      const res = await workshopsApi.createReviewComment(id, {
        piece_ref: pieceRef,
        body,
        regenerate: regenerateWithComment,
      });
      setNotice(
        res.regenerating
          ? 'Comentario guardado; Billy está rehaciendo la pieza con él.'
          : res.rule
            ? 'Comentario guardado: Billy lo aplicará como regla de esta fábrica.'
            : 'Comentario guardado en el hilo de la pieza.'
      );
      await loadSession();
    }, 'No se ha podido guardar el comentario. Vuelve a intentarlo.');
  };

  const savePiece = async (edit: PieceEdit): Promise<void> => {
    const id = session?.id ?? sessionId;
    if (!id) return;
    await runAction(async () => {
      if (edit.kind === 'substep') {
        setSession(await workshopsApi.patchSubstep(id, edit.stepKey, { payload: edit.payload }));
      } else {
        await edit.save();
        await workshopsApi.runSubstep(id, 'control');
        await loadSession();
      }
      setNotice('Cambios guardados en la pieza.');
    }, 'No se han podido guardar los cambios de la pieza. Vuelve a intentarlo.');
  };

  const regenerate = async (
    stepKey: string,
    slotIndex?: number,
    customInstructions?: string
  ): Promise<void> => {
    const id = session?.id ?? sessionId;
    if (!id) return;
    await runAction(async () => {
      await workshopsApi.runSubstep(id, stepKey, {
        slot_index: slotIndex ?? null,
        custom_instructions: customInstructions || null,
      });
      await loadSession();
    }, 'No se ha podido regenerar el paso. Vuelve a intentarlo.');
  };

  return {
    session,
    loading,
    processing,
    error,
    notice,
    missingMedia,
    latePosts,
    clearLatePosts: () => setLatePosts(null),
    currentStage,
    gate,
    failure,
    staleSteps,
    loadSession,
    start,
    continueSession,
    retry,
    discard,
    dispatch,
    chain,
    addComment,
    savePiece,
    regenerate,
  };
}
