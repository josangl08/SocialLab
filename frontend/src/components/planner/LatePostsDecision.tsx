import React, { useEffect, useId, useRef, useState } from 'react';
import type { LatePostDecision, LatePostInfo } from '../../types';
import { fromWallClock, toWallClock } from '../../utils/timezone';
import { formatLabel } from '../studio/studioLabels';
import './LatePostsDecision.css';

export interface LatePostsDecisionItem extends LatePostInfo {
  title?: string;
  post_type?: string;
}

export interface LatePostsDecisionProps {
  posts: LatePostsDecisionItem[];
  totalCount: number;
  timezone: string;
  isSubmitting?: boolean;
  error?: string | null;
  onConfirm: (decisions: LatePostDecision[]) => void | Promise<void>;
  onClose: () => void;
}

type ChoiceKind = 'skip' | 'next' | 'manual' | 'now';

interface ItemDraft {
  choice: ChoiceKind;
  manualText?: string;
}

const MONTH_SHORT = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
const LATE_GRACE_MS = 5 * 60_000;

function formatDayAndTime(iso: string | null, timeZone: string): string {
  if (!iso) return 'Sin hora';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'Sin hora';
  const wall = toWallClock(date, timeZone);
  const weekday = new Intl.DateTimeFormat('es-ES', { timeZone, weekday: 'short' })
    .format(date)
    .replace('.', '')
    .toLowerCase();
  const day = wall.getDate();
  const month = MONTH_SHORT[wall.getMonth()] ?? '';
  const hh = String(wall.getHours()).padStart(2, '0');
  const mm = String(wall.getMinutes()).padStart(2, '0');
  return `${weekday} ${day} ${month} · ${hh}:${mm}`;
}

function validateManualDate(
  raw: string,
  timeZone: string
): { iso: string | null; error: string } {
  const match = /^(\d{1,2})\/(\d{1,2})\s+(\d{1,2}):(\d{2})$/.exec(raw.trim());
  const formatErr = 'No entiendo esa fecha. Escríbela como 11/12 18:30.';
  if (!match) return { iso: null, error: formatErr };

  const day = Number(match[1]);
  const month = Number(match[2]);
  const hour = Number(match[3]);
  const minute = Number(match[4]);

  if (month < 1 || month > 12 || day < 1 || day > 31 || hour < 0 || hour > 23 || minute < 0 || minute > 59) {
    return { iso: null, error: formatErr };
  }

  const nowDate = new Date();
  const nowWall = toWallClock(nowDate, timeZone);
  const nowYear = nowWall.getFullYear();
  const nowMonth = nowWall.getMonth() + 1;

  let year = nowYear;
  if (nowMonth === 12 && month === 1) year = nowYear + 1;
  else if (nowMonth === 1 && month === 12) year = nowYear - 1;

  const candidateWall = new Date(year, month - 1, day, hour, minute, 0, 0);
  if (
    candidateWall.getFullYear() !== year ||
    candidateWall.getMonth() !== month - 1 ||
    candidateWall.getDate() !== day
  ) {
    return { iso: null, error: formatErr };
  }

  const iso = fromWallClock(candidateWall, timeZone);
  const candidateMs = new Date(iso).getTime();
  if (candidateMs <= nowDate.getTime() + LATE_GRACE_MS) {
    const nowHh = String(nowWall.getHours()).padStart(2, '0');
    const nowMm = String(nowWall.getMinutes()).padStart(2, '0');
    const nowMonthLabel = MONTH_SHORT[nowWall.getMonth()] ?? '';
    return {
      iso: null,
      error: `Esa fecha ya ha pasado. Elige una posterior a las ${nowHh}:${nowMm} del ${nowWall.getDate()} ${nowMonthLabel}.`,
    };
  }

  return { iso, error: '' };
}

function buildDecision(
  post: LatePostsDecisionItem,
  draft: ItemDraft | undefined,
  timezone: string
): LatePostDecision | null {
  if (!draft) return null;
  if (draft.choice === 'skip') {
    return { post_id: post.post_id, action: 'skip' };
  }
  if (draft.choice === 'now') {
    return { post_id: post.post_id, action: 'publish_now' };
  }
  if (draft.choice === 'next') {
    if (!post.suggested_at) return null;
    return { post_id: post.post_id, action: 'reschedule', scheduled_at: post.suggested_at };
  }
  if (draft.choice === 'manual') {
    const raw = draft.manualText ?? '';
    if (!raw.trim()) return null;
    const parsed = validateManualDate(raw, timezone);
    if (!parsed.iso) return null;
    return { post_id: post.post_id, action: 'reschedule', scheduled_at: parsed.iso };
  }
  return null;
}

export const LatePostsDecision: React.FC<LatePostsDecisionProps> = ({
  posts,
  totalCount,
  timezone,
  isSubmitting = false,
  error = null,
  onConfirm,
  onClose,
}) => {
  const titleId = useId();
  const baseId = useId();
  const blockRef = useRef<HTMLDivElement>(null);
  const [drafts, setDrafts] = useState<Record<number, ItemDraft>>({});

  useEffect(() => {
    setDrafts((prev) => {
      const validIds = new Set(posts.map((p) => p.post_id));
      const next: Record<number, ItemDraft> = {};
      for (const [key, val] of Object.entries(prev)) {
        const id = Number(key);
        if (validIds.has(id)) next[id] = val;
      }
      return next;
    });
  }, [posts]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        onClose();
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  useEffect(() => {
    blockRef.current?.scrollIntoView?.({ block: 'nearest' });
  }, []);

  const count = posts.length;
  const futureCount = Math.max(0, totalCount - count);

  const resolvedDecisions = posts.map((post) => buildDecision(post, drafts[post.post_id], timezone));
  const decidedCount = resolvedDecisions.filter(Boolean).length;
  const remainingCount = count - decidedCount;
  const allDecided = count > 0 && decidedCount === count;
  const allSkipped =
    allDecided &&
    futureCount === 0 &&
    posts.every((post) => drafts[post.post_id]?.choice === 'skip');
  const publishNowCount = posts.filter((post) => drafts[post.post_id]?.choice === 'now').length;

  const handleSelectChoice = (
    event: React.MouseEvent<HTMLButtonElement>,
    postId: number,
    choice: ChoiceKind
  ) => {
    event.currentTarget.focus();
    setDrafts((prev) => ({
      ...prev,
      [postId]: { ...prev[postId], choice },
    }));
  };

  const handleManualInput = (postId: number, value: string) => {
    setDrafts((prev) => ({
      ...prev,
      [postId]: { choice: 'manual', manualText: value },
    }));
  };

  const handleConfirmClick = () => {
    if (!allDecided || isSubmitting) return;
    const list = resolvedDecisions.filter((d): d is LatePostDecision => d !== null);
    void onConfirm(list);
  };

  const titleText =
    count === 1
      ? '1 publicación ya ha pasado de hora'
      : `${count} publicaciones ya han pasado de hora`;

  const confirmLabel = isSubmitting
    ? allSkipped
      ? 'Rechazando propuesta'
      : 'Aprobando semana'
    : allSkipped
    ? 'Rechazar propuesta'
    : 'Aprobar semana';

  return (
    <div
      ref={blockRef}
      className="lpd-block"
      role="group"
      aria-labelledby={titleId}
    >
      <h4 className="lpd-title" id={titleId}>
        <span className="lpd-glyph lpd-glyph--attn" aria-hidden="true" />
        {titleText}
      </h4>
      <p className="lpd-subtitle">
        No se aprueba nada hasta que decidas qué hacer con {count === 1 ? 'ella' : 'cada una'}.
        {futureCount === 1 ? ' La otra se programa con su hora.' : futureCount > 1 ? ` Las otras ${futureCount} se programan con su hora.` : ''}
      </p>

      {posts.map((post) => {
        const draft = drafts[post.post_id];
        const isDecided = buildDecision(post, draft, timezone) !== null;
        const suggestedLabel = post.suggested_at
          ? formatDayAndTime(post.suggested_at, timezone)
          : 'Sin hueco libre';
        const postTitle = post.title?.trim() || `Publicación #${post.post_id}`;
        const postTypeLabel = formatLabel(post.post_type) || 'Publicación';
        const manualValue = draft?.manualText ?? '';
        const manualValidation =
          draft?.choice === 'manual' && manualValue !== ''
            ? validateManualDate(manualValue, timezone)
            : { iso: null, error: '' };
        const inputId = `${baseId}-manual-${post.post_id}`;
        const errorId = `${baseId}-err-${post.post_id}`;

        const helpText =
          draft?.choice === 'skip'
            ? 'Se borra el borrador y su foto vuelve a estar disponible para otras semanas.'
            : draft?.choice === 'next'
            ? `Se programa para el ${suggestedLabel}, el primer día libre a la mejor hora de la cuenta.`
            : draft?.choice === 'now'
            ? 'Se publica en cuanto apruebes la semana.'
            : null;

        return (
          <div
            key={post.post_id}
            className={`lpd-item${isDecided ? '' : ' lpd-item--pending'}`}
          >
            <div className="lpd-item-head">
              <span
                className={`lpd-glyph ${isDecided ? 'lpd-glyph--ok' : 'lpd-glyph--attn'}`}
                aria-hidden="true"
              />
              <div className="lpd-when">
                <s>{formatDayAndTime(post.scheduled_at, timezone)}</s>
              </div>
              <span className="lpd-tag lpd-tag--late">Ya ha pasado</span>
              <span className="lpd-tag">{postTypeLabel}</span>
              <div className="lpd-what">«{postTitle}»</div>
            </div>

            <div
              className="lpd-opts"
              role="radiogroup"
              aria-label={`Qué hacer con ${postTitle}`}
            >
              <button
                type="button"
                role="radio"
                aria-checked={draft?.choice === 'skip'}
                className="lpd-opt"
                onClick={(e) => handleSelectChoice(e, post.post_id, 'skip')}
              >
                Omitir
                <small className="lpd-opt-sub">Borra el borrador</small>
              </button>

              <button
                type="button"
                role="radio"
                aria-checked={draft?.choice === 'next'}
                className="lpd-opt"
                disabled={!post.suggested_at}
                onClick={(e) => handleSelectChoice(e, post.post_id, 'next')}
              >
                Siguiente hueco
                <small className="lpd-opt-sub">{suggestedLabel}</small>
              </button>

              <button
                type="button"
                role="radio"
                aria-checked={draft?.choice === 'manual'}
                className="lpd-opt"
                onClick={(e) => handleSelectChoice(e, post.post_id, 'manual')}
              >
                Otra fecha
                <small className="lpd-opt-sub">La eliges tú</small>
              </button>

              <button
                type="button"
                role="radio"
                aria-checked={draft?.choice === 'now'}
                className="lpd-opt"
                onClick={(e) => handleSelectChoice(e, post.post_id, 'now')}
              >
                Publicar ahora
                <small className="lpd-opt-sub">Al aprobar</small>
              </button>
            </div>

            {draft?.choice === 'manual' && (
              <>
                <div className="lpd-manual">
                  <label htmlFor={inputId} className="lpd-manual-label">
                    Fecha y hora
                  </label>
                  <input
                    id={inputId}
                    type="text"
                    className="lpd-manual-input"
                    placeholder="11/12 18:30"
                    value={manualValue}
                    onChange={(e) => handleManualInput(post.post_id, e.target.value)}
                    aria-invalid={manualValidation.error ? 'true' : 'false'}
                    aria-describedby={manualValidation.error ? errorId : undefined}
                    inputMode="numeric"
                  />
                </div>
                {manualValidation.error && (
                  <div className="lpd-err" id={errorId} role="alert">
                    {manualValidation.error}
                  </div>
                )}
              </>
            )}

            {helpText && <p className="lpd-help">{helpText}</p>}
          </div>
        );
      })}

      {publishNowCount >= 2 && (
        <div className="lpd-note lpd-note--attn" role="note">
          <span className="lpd-glyph lpd-glyph--attn" aria-hidden="true" />
          <span>
            Saldrán {publishNowCount} publicaciones a la vez y cuentan para el límite de 100 que permite Instagram en 24 h.
          </span>
        </div>
      )}

      {allSkipped && (
        <div className="lpd-note" role="note">
          <span className="lpd-glyph lpd-glyph--info" aria-hidden="true" />
          <span>
            Si omites todas, la propuesta se rechaza y la semana podrá volver a planificarse.
          </span>
        </div>
      )}

      {error && (
        <div className="lpd-note lpd-note--fail" role="alert">
          <span>{error}</span>
        </div>
      )}

      <div className="lpd-foot">
        <span className="lpd-cnt" aria-live="polite">
          {allDecided ? 'Todo decidido.' : `Faltan ${remainingCount} por decidir.`}
        </span>
        <button
          type="button"
          className="lpd-key lpd-key--sec"
          onClick={onClose}
          disabled={isSubmitting}
        >
          Cerrar
        </button>
        <button
          type="button"
          className={`lpd-key ${allSkipped ? 'lpd-key--warn' : 'lpd-key--ok'}`}
          onClick={handleConfirmClick}
          disabled={!allDecided || isSubmitting}
          aria-disabled={!allDecided || isSubmitting ? 'true' : undefined}
        >
          {confirmLabel}
        </button>
      </div>
    </div>
  );
};
