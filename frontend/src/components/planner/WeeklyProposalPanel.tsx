import React, { useState, useEffect, useCallback, useRef } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiClient, ApiError } from '../../api/client';
import { driveDisconnected } from '../../api/driveStatus';
import { driveThumbnailUrl, postThumbnailUrl, type ThumbnailSize } from '../../api/media';
import type { ContentProposal, CalendarSlot, InstagramAccount, LatePostDecision, LatePostInfo } from '../../types';
import { AuthImage } from '../media/AuthImage';
import { BillyAvatar } from '../studio/BillyAvatar';
import { LatePostsDecision, type LatePostsDecisionItem } from './LatePostsDecision';
import { PhotoPlaceholder } from './PhotoPlaceholder';
import {
  browserTimezone, fromDatetimeLocalValue, fromWallClock, toDatetimeLocalValue, toWallClock, zoneLabel,
} from '../../utils/timezone';
import './PlannerKeys.css';
import './WeeklyProposalPanel.css';
import CloseIcon from '../common/CloseIcon';

interface WeeklyProposalPanelProps {
  accountId: number | null;
  refreshSignal: number;
  onProposalAction: () => void;
  onProposalsFound?: () => void;
  focusPostId?: number | null;
  onFocusHandled?: () => void;
  timezone?: string;
  secondaryTimezone?: string;
}

interface DriveImage {
  id: string;
  name: string;
}

type SlotActionKey = string;

const POST_TYPE_LABELS: Record<string, string> = {
  reel: 'Reel',
  carousel: 'Carrusel',
  story: 'Story',
  post: 'Post',
};

const MATRIX_ROLE_LABELS: Record<string, string> = {
  proof: 'Proof',
  teach: 'Teach',
  opinion: 'Opinion',
  offer: 'Offer',
  // 'Story' a secas se confunde con el formato Story
  story: 'Storytelling',
  learning: 'Learning',
  reflection: 'Reflection',
};

const MESES_CORTOS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

function shortWeekDate(weekStart: string): string {
  const d = new Date(`${weekStart}T12:00:00`);
  if (Number.isNaN(d.getTime())) return weekStart;
  return `${d.getDate()} ${MESES_CORTOS[d.getMonth()]}`;
}

// Miniatura de la foto adjuntada por Telegram (Storage) o de la imagen de Drive
function slotImageSrc(slot: CalendarSlot, size: ThumbnailSize): string | null {
  if (slot.post_id && (slot.media_url || slot.image_id)) {
    return postThumbnailUrl({ id: slot.post_id, media_url: slot.media_url, drive_file_id: slot.image_id }, size);
  }
  if (slot.image_id) return driveThumbnailUrl(slot.image_id, size);
  return slot.media_url ?? null;
}

function slotBadgeLabel(slot: CalendarSlot): string {
  const ptype = slot.post_type ?? 'post';
  const typeLabel = POST_TYPE_LABELS[ptype] ?? ptype;
  const role = slot.matrix_role;
  return role ? `${MATRIX_ROLE_LABELS[role] ?? role} · ${typeLabel}` : typeLabel;
}

const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const WEEKDAY_LABELS: Record<string, string> = {
  Monday: 'lun', Tuesday: 'mar', Wednesday: 'mié',
  Thursday: 'jue', Friday: 'vie', Saturday: 'sáb', Sunday: 'dom',
};

function getDayNumber(weekStart: string, dayName: string): number {
  const base = new Date(weekStart + 'T12:00:00');
  base.setDate(base.getDate() + WEEKDAYS.indexOf(dayName));
  return base.getDate();
}

function getDefaultDatetime(weekStart: string, dayName: string): string {
  const base = new Date(weekStart + 'T09:00:00');
  base.setDate(base.getDate() + WEEKDAYS.indexOf(dayName));
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${base.getFullYear()}-${pad(base.getMonth() + 1)}-${pad(base.getDate())}T09:00`;
}

// Día en que cae el slot: el del instante real de su post en la zona de la cuenta,
// igual que en el calendario; sin post, el día guardado (AD-7)
function slotDay(slot: CalendarSlot, tz: string): string {
  if (!slot.scheduled_at) return slot.day;
  return WEEKDAYS[(toWallClock(slot.scheduled_at, tz).getDay() + 6) % 7];
}

// Mueve el slot a otra columna conservando su hora de pared en la zona (AD-8)
function moveSlot(slot: CalendarSlot, storedDay: string, toColumn: string, tz: string): CalendarSlot {
  if (!slot.scheduled_at) return { ...slot, day: storedDay };
  const wall = toWallClock(slot.scheduled_at, tz);
  wall.setDate(wall.getDate() + WEEKDAYS.indexOf(toColumn) - WEEKDAYS.indexOf(slotDay(slot, tz)));
  return { ...slot, day: storedDay, scheduled_at: fromWallClock(wall, tz) };
}

function hhmm(iso: string, tz: string): string {
  const d = toWallClock(iso, tz);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

const WeeklyProposalPanel: React.FC<WeeklyProposalPanelProps> = ({
  accountId,
  refreshSignal,
  onProposalAction,
  onProposalsFound,
  focusPostId,
  onFocusHandled,
  timezone,
  secondaryTimezone,
}) => {
  const { token } = useAuth();
  const tz = timezone ?? browserTimezone();
  const [proposals, setProposals] = useState<ContentProposal[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [proposalErrors, setProposalErrors] = useState<Record<string, string | null>>({});
  const [latePostsState, setLatePostsState] = useState<{ proposalId: string; posts: LatePostInfo[] } | null>(null);
  const [actionLoading, setActionLoading] = useState<Record<SlotActionKey, boolean>>({});
  const [slotCaptions, setSlotCaptions] = useState<Record<SlotActionKey, string>>({});
  const [typeMenuOpen, setTypeMenuOpen] = useState<SlotActionKey | null>(null);
  const [activeSlot, setActiveSlot] = useState<string | null>(null);
  const [slotTimes, setSlotTimes] = useState<Record<SlotActionKey, string>>({});
  const [imagePicking, setImagePicking] = useState<string | null>(null);
  const [driveImages, setDriveImages] = useState<DriveImage[]>([]);
  const [imagePickLoading, setImagePickLoading] = useState(false);
  const [imagePickError, setImagePickError] = useState<string | null>(null);
  const [driveOff, setDriveOff] = useState(false);
  const [failedImages, setFailedImages] = useState<Record<string, boolean>>({});
  const [dragging, setDragging] = useState<{ proposalId: string; day: string } | null>(null);
  const [dragOverKey, setDragOverKey] = useState<string | null>(null);
  const prevCountRef = useRef<number>(0);
  const hasLoaded = useRef(false);
  const activeSlotRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!token || accountId === null) return;
    const fetchProposals = async () => {
      if (!hasLoaded.current) setLoading(true);
      setError(null);
      try {
        if (!accountId) {
          const accounts = await apiClient.get<InstagramAccount[]>('/instagram/accounts');
          const fetches = accounts.map((acc) =>
            apiClient.get<ContentProposal[]>(`/api/agent/proposals?account_id=${acc.id}`).catch(() => [])
          );
          const arrays = await Promise.all(fetches);
          setProposals(arrays.flat().filter(p => p.status === 'pending_approval'));
        } else {
          const data = await apiClient.get<ContentProposal[]>(`/api/agent/proposals?account_id=${accountId}`);
          setProposals(data.filter(p => p.status === 'pending_approval'));
        }
      } catch (err: unknown) {
        setError(
          err instanceof ApiError
            ? `No se ha cargado la propuesta: ${err.detail}`
            : 'No se ha cargado la propuesta semanal. Comprueba la conexión y vuelve a intentarlo.',
        );
      } finally {
        hasLoaded.current = true;
        setLoading(false);
      }
    };
    fetchProposals();
  }, [token, accountId, refreshSignal]);

  useEffect(() => {
    if (proposals.length > prevCountRef.current) onProposalsFound?.();
    prevCountRef.current = proposals.length;
  }, [proposals.length, onProposalsFound]);

  useEffect(() => {
    if (!focusPostId) return;
    for (const proposal of proposals) {
      const slotIndex = proposal.slots?.findIndex(s => s.post_id === focusPostId);
      if (slotIndex !== undefined && slotIndex >= 0) {
        setActiveSlot(`${proposal.id}-${slotIndex}`);
        onFocusHandled?.();
        setTimeout(() => activeSlotRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 150);
        return;
      }
    }
  }, [focusPostId, proposals, onFocusHandled]);

  const setSlotLoading = (key: SlotActionKey, val: boolean) =>
    setActionLoading(prev => ({ ...prev, [key]: val }));

  const setProposalErr = (proposalId: string, msg: string | null) =>
    setProposalErrors(prev => ({ ...prev, [proposalId]: msg }));

  const handleProposalApprove = useCallback(async (proposalId: string, decisions?: LatePostDecision[]) => {
    setSlotLoading(`${proposalId}-approve`, true);
    setProposalErr(proposalId, null);
    try {
      await apiClient.post(
        `/api/agent/proposals/${proposalId}/approve`,
        decisions ? { decisions } : undefined
      );
      setProposals(prev => prev.filter(p => p.id !== proposalId));
      setLatePostsState(prev => (prev?.proposalId === proposalId ? null : prev));
      setActiveSlot(null);
      onProposalAction();
    } catch (err: unknown) {
      if (
        err instanceof ApiError &&
        err.status === 409 &&
        err.code === 'late_posts' &&
        Array.isArray(err.data?.posts)
      ) {
        setLatePostsState({ proposalId, posts: err.data.posts as LatePostInfo[] });
      } else {
        const msg = err instanceof ApiError
          ? err.detail
          : 'No se ha aprobado la semana. Vuelve a intentarlo.';
        setProposalErr(proposalId, msg);
      }
    } finally {
      setSlotLoading(`${proposalId}-approve`, false);
    }
  }, [onProposalAction]);

  const handleProposalReject = useCallback(async (proposalId: string) => {
    setSlotLoading(`${proposalId}-reject`, true);
    setProposalErr(proposalId, null);
    try {
      await apiClient.post(`/api/agent/proposals/${proposalId}/reject`);
      setProposals(prev => prev.filter(p => p.id !== proposalId));
      setLatePostsState(prev => (prev?.proposalId === proposalId ? null : prev));
      setActiveSlot(null);
      onProposalAction();
    } catch (err: unknown) {
      const msg = err instanceof ApiError
        ? err.detail
        : 'No se ha rechazado la propuesta. Vuelve a intentarlo.';
      setProposalErr(proposalId, msg);
    } finally {
      setSlotLoading(`${proposalId}-reject`, false);
    }
  }, [onProposalAction]);

  const handleRegen = useCallback(async (proposalId: string, slotIndex: number) => {
    const key = `${proposalId}-${slotIndex}`;
    setSlotLoading(key + '-regen', true);
    setProposalErr(proposalId, null);
    try {
      const data = await apiClient.post<{ caption: string }>(
        `/api/agent/proposals/${proposalId}/slots/${slotIndex}/regenerate`
      );
      setSlotCaptions(prev => ({ ...prev, [key]: data.caption }));
      setProposals(prev => prev.map(p => {
        if (p.id !== proposalId) return p;
        return { ...p, slots: p.slots.map((s, i) => i === slotIndex ? { ...s, caption: data.caption } : s) };
      }));
    } catch {
      setProposalErr(proposalId, 'No se ha regenerado el texto. Vuelve a intentarlo.');
    } finally {
      setSlotLoading(key + '-regen', false);
    }
  }, []);

  const handleSkip = useCallback(async (proposalId: string, slotIndex: number) => {
    const key = `${proposalId}-${slotIndex}-skip`;
    setSlotLoading(key, true);
    setProposalErr(proposalId, null);
    try {
      await apiClient.post(`/api/agent/proposals/${proposalId}/slots/${slotIndex}/skip`);
      setProposals(prev => prev.map(p => {
        if (p.id !== proposalId) return p;
        return { ...p, slots: p.slots.map((s, i) => i === slotIndex ? { ...s, post_id: undefined } : s) };
      }));
      setActiveSlot(null);
    } catch {
      setProposalErr(proposalId, 'No se ha omitido la pieza. Vuelve a intentarlo.');
    } finally {
      setSlotLoading(key, false);
    }
  }, []);

  const handleTypeChange = useCallback(async (proposalId: string, slotIndex: number, post_type: string) => {
    const key = `${proposalId}-${slotIndex}-type`;
    setSlotLoading(key, true);
    setTypeMenuOpen(null);
    setProposalErr(proposalId, null);
    try {
      await apiClient.post(`/api/agent/proposals/${proposalId}/slots/${slotIndex}/type`, { post_type });
      setProposals(prev => prev.map(p => {
        if (p.id !== proposalId) return p;
        return { ...p, slots: p.slots.map((s, i) => i === slotIndex ? { ...s, post_type } : s) };
      }));
    } catch {
      setProposalErr(proposalId, 'No se ha cambiado el formato. Vuelve a intentarlo.');
    } finally {
      setSlotLoading(key, false);
    }
  }, []);

  const handleHookSelect = useCallback(async (proposalId: string, slotIndex: number, hook: string) => {
    const key = `${proposalId}-${slotIndex}`;
    setSlotLoading(key + '-hook', true);
    setProposalErr(proposalId, null);
    try {
      const data = await apiClient.patch<{ caption: string }>(
        `/api/agent/proposals/${proposalId}/slots/${slotIndex}/hook`,
        { hook }
      );
      setSlotCaptions(prev => ({ ...prev, [key]: data.caption }));
      setProposals(prev => prev.map(p => {
        if (p.id !== proposalId) return p;
        return { ...p, slots: p.slots.map((s, i) => i === slotIndex ? { ...s, caption: data.caption } : s) };
      }));
    } catch {
      setProposalErr(proposalId, 'No se ha cambiado el gancho. Vuelve a intentarlo.');
    } finally {
      setSlotLoading(key + '-hook', false);
    }
  }, []);

  const handleSaveTime = useCallback(async (
    proposalId: string,
    slotIndex: number,
    slot: CalendarSlot,
    datetime: string,
    fallbackDt: string,
  ) => {
    if (!slot.post_id || !datetime) return;
    const slotTimeKey = `${proposalId}-${slotIndex}`;
    const key = `${slotTimeKey}-time`;
    setSlotLoading(key, true);
    setProposalErr(proposalId, null);
    try {
      const isoTime = fromDatetimeLocalValue(datetime, tz);
      await apiClient.put(`/api/scheduler/reschedule/${slot.post_id}`, { new_scheduled_time: isoTime });
      setProposals(prev => prev.map(p => {
        if (p.id !== proposalId) return p;
        return { ...p, slots: p.slots.map((s, i) => i === slotIndex ? { ...s, scheduled_at: isoTime } : s) };
      }));
    } catch {
      setSlotTimes(prev => ({ ...prev, [slotTimeKey]: fallbackDt }));
      setProposalErr(proposalId, 'No se ha guardado la hora. Vuelve a intentarlo.');
    } finally {
      setSlotLoading(key, false);
    }
  }, [tz]);

  const openImagePicker = useCallback(async (slotKey: string) => {
    if (!accountId) return;
    setImagePicking(slotKey);
    setImagePickLoading(true);
    setImagePickError(null);
    setDriveOff(false);
    try {
      const data = await apiClient.get<DriveImage[]>(`/api/drive/images?account_id=${accountId}`);
      setDriveImages(data);
    } catch (err) {
      setDriveImages([]);
      if (driveDisconnected(err)) setDriveOff(true);
      else setImagePickError('No se han cargado tus archivos de Drive. Vuelve a intentarlo.');
    } finally {
      setImagePickLoading(false);
    }
  }, [accountId]);

  const handleImageSelect = useCallback(async (proposalId: string, slotIndex: number, fileId: string) => {
    const key = `${proposalId}-${slotIndex}-img`;
    setSlotLoading(key, true);
    setImagePicking(null);
    setProposalErr(proposalId, null);
    try {
      await apiClient.patch(`/api/agent/proposals/${proposalId}/slots/${slotIndex}/image`, { drive_file_id: fileId });
      setProposals(prev => prev.map(p => {
        if (p.id !== proposalId) return p;
        return { ...p, slots: p.slots.map((s, i) => i === slotIndex ? { ...s, image_id: fileId, media_url: null } : s) };
      }));
    } catch {
      setProposalErr(proposalId, 'No se ha cambiado la imagen. Vuelve a intentarlo.');
    } finally {
      setSlotLoading(key, false);
    }
  }, []);

  // fromColumn/toColumn son columnas visibles; el backend busca los slots por su día guardado
  const handleSlotReorder = useCallback(async (proposalId: string, fromColumn: string, toColumn: string) => {
    const proposal = proposals.find(p => p.id === proposalId);
    const fromSlot = proposal?.slots.find(s => slotDay(s, tz) === fromColumn);
    if (!proposal || !fromSlot) return;
    const toSlot = proposal.slots.find(s => slotDay(s, tz) === toColumn);
    const fromDay = fromSlot.day;
    const toDay = toSlot ? toSlot.day : toColumn;
    setProposals(prev => prev.map(p => {
      if (p.id !== proposalId) return p;
      const newSlots = p.slots.map(s => {
        if (s === fromSlot) return moveSlot(s, toDay, toColumn, tz);
        if (s === toSlot) return moveSlot(s, fromDay, fromColumn, tz);
        return s;
      });
      return { ...p, slots: newSlots };
    }));
    try {
      await apiClient.patch(`/api/agent/proposals/${proposalId}/slots/reorder`, {
        from_day: fromDay, to_day: toDay, timezone: tz,
      });
      onProposalAction();
    } catch {
      setProposalErr(proposalId, 'No se ha reordenado la semana. Vuelve a intentarlo.');
    }
  }, [onProposalAction, proposals, tz]);

  if (loading) {
    return (
      <div className="wpp-loading" role="status">
        <span className="sl-loading-label">Cargando propuesta semanal</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="wpp-error-note" role="alert">
        {error}
      </div>
    );
  }

  if (proposals.length === 0) return null;

  return (
    <div className="wpp-container">
      {proposals.map(proposal => {
        const activeCount = proposal.slots.filter(s => s.post_id != null).length || proposal.slots.length;
        return (
          <section key={proposal.id} className="wpp-card" aria-labelledby={`wpp-title-${proposal.id}`}>
            {/* Header */}
            <div className="wpp-header">
              <BillyAvatar size={56} state="waiting" />
              <div className="wpp-header-text">
                <h2 id={`wpp-title-${proposal.id}`} className="wpp-title">
                  Tengo {activeCount} {activeCount === 1 ? 'pieza' : 'piezas'} para la semana del {shortWeekDate(proposal.week_start)}
                </h2>
                <p className="wpp-subtitle">
                  Pulsa una para cambiarla. Al aprobar, se programan todas a su hora.
                </p>
              </div>
              <div className="wpp-header-actions">
                <button
                  type="button"
                  onClick={() => handleProposalReject(proposal.id)}
                  disabled={!!actionLoading[`${proposal.id}-reject`]}
                  className="sl-key sl-key--no"
                >
                  Rechazar propuesta
                </button>
                <button
                  type="button"
                  onClick={() => handleProposalApprove(proposal.id)}
                  disabled={!!actionLoading[`${proposal.id}-approve`]}
                  className="sl-key sl-key--ok"
                >
                  Aprobar semana
                </button>
              </div>
            </div>

            {proposalErrors[proposal.id] && latePostsState?.proposalId !== proposal.id && (
              <div className="wpp-action-error" role="alert">
                {proposalErrors[proposal.id]}
              </div>
            )}

            {/* 7-day grid */}
            <div className="wpp-week-row">
              {WEEKDAYS.map(day => {
                const slotIndex = proposal.slots.findIndex((s: CalendarSlot) => slotDay(s, tz) === day);
                const slot = slotIndex >= 0 ? proposal.slots[slotIndex] : undefined;
                const slotKey = `${proposal.id}-${slotIndex}`;
                const dayNum = getDayNumber(proposal.week_start, day);
                const isActive = activeSlot === slotKey && slot != null;
                const isSkipped = slot != null && slot.post_id == null;
                const ptype = slot?.post_type ?? 'post';
                const thumbSrc = slot ? slotImageSrc(slot, 480) : null;
                const thumbKey = `${slotKey}-thumb`;

                let boxClass = 'wpp-day-box';
                if (slot && !isSkipped) boxClass += ' wpp-day-box--slot';
                if (isActive) boxClass += ' wpp-day-box--active';
                if (isSkipped) boxClass += ' wpp-day-box--skipped';
                if (
                  dragOverKey === `${proposal.id}:${day}` &&
                  dragging?.proposalId === proposal.id &&
                  dragging.day !== day
                ) boxClass += ' wpp-day-box--drag-over';

                if (!slot || isSkipped) {
                  return (
                    <div
                      key={day}
                      className={boxClass}
                      onDragOver={(e) => {
                        if (dragging && dragging.proposalId === proposal.id && dragging.day !== day) {
                          e.preventDefault();
                          setDragOverKey(`${proposal.id}:${day}`);
                        }
                      }}
                      onDrop={(e) => {
                        e.preventDefault();
                        if (!dragging || dragging.proposalId !== proposal.id) return;
                        handleSlotReorder(proposal.id, dragging.day, day);
                        setDragging(null);
                        setDragOverKey(null);
                      }}
                    >
                      <div className="wpp-day-header">
                        <span className="wpp-day-label">{WEEKDAY_LABELS[day]}</span>
                        <span className="wpp-day-number">{dayNum}</span>
                      </div>
                      <div className="wpp-day-empty">Sin pieza</div>
                    </div>
                  );
                }

                return (
                  <button
                    key={day}
                    type="button"
                    className={boxClass}
                    aria-expanded={isActive}
                    onClick={() => setActiveSlot(isActive ? null : slotKey)}
                    draggable
                    onDragStart={(e) => {
                      e.dataTransfer.effectAllowed = 'move';
                      setDragging({ proposalId: proposal.id, day });
                    }}
                    onDragEnd={() => { setDragging(null); setDragOverKey(null); }}
                    onDragOver={(e) => {
                      if (dragging && dragging.proposalId === proposal.id && dragging.day !== day) {
                        e.preventDefault();
                        setDragOverKey(`${proposal.id}:${day}`);
                      }
                    }}
                    onDrop={(e) => {
                      e.preventDefault();
                      if (!dragging || dragging.proposalId !== proposal.id) return;
                      handleSlotReorder(proposal.id, dragging.day, day);
                      setDragging(null);
                      setDragOverKey(null);
                    }}
                  >
                    <div className="wpp-day-header">
                      <span className="wpp-day-label">{WEEKDAY_LABELS[day]}</span>
                      <span className="wpp-day-number">{dayNum}</span>
                    </div>

                    <div className="wpp-day-content">
                      {thumbSrc && !failedImages[thumbKey] && (
                        <AuthImage placeholderArt
                          src={thumbSrc}
                          alt={slot.theme ?? ''}
                          className="wpp-day-thumb"
                          loading="lazy"
                          onError={() => setFailedImages(prev => ({ ...prev, [thumbKey]: true }))}
                        />
                      )}
                      <span className={`wpp-badge wpp-badge--${ptype}`}>
                        <span>{slotBadgeLabel(slot)}</span>
                        {slot.scheduled_at ? `, ${hhmm(slot.scheduled_at, tz)}` : ''}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>

            {/* Expanded detail panel */}
            {activeSlot && activeSlot.startsWith(proposal.id) && (() => {
              const idx = parseInt(activeSlot.split('-').pop() ?? '-1', 10);
              if (idx < 0 || idx >= proposal.slots.length) return null;
              const slot = proposal.slots[idx];
              const caption = slotCaptions[activeSlot] ?? slot.caption;
              const ptype = slot.post_type ?? 'post';
              const slotTimeKey = `${proposal.id}-${idx}`;
              const defaultDt = slot.scheduled_at
                ? toDatetimeLocalValue(slot.scheduled_at, tz)
                : getDefaultDatetime(proposal.week_start, slotDay(slot, tz));
              const currentDt = slotTimes[slotTimeKey] ?? defaultDt;
              const detailThumbSrc = slotImageSrc(slot, 480);
              const detailThumbKey = `${activeSlot}-detail-thumb`;

              return (
                <div className="wpp-detail-panel" ref={activeSlotRef}>
                  {/* Image zone */}
                  <div className="wpp-detail-img-wrap">
                    {detailThumbSrc && !failedImages[detailThumbKey] && (
                      <AuthImage placeholderArt
                        src={detailThumbSrc}
                        alt={slot.theme ?? ''}
                        className="wpp-detail-thumb"
                        loading="lazy"
                        onError={() => setFailedImages(prev => ({ ...prev, [detailThumbKey]: true }))}
                      />
                    )}
                    <button
                      type="button"
                      className="sl-key sl-key--sm"
                      onClick={() => openImagePicker(activeSlot)}
                      disabled={!!actionLoading[slotTimeKey + '-img']}
                    >
                      Cambiar imagen
                    </button>
                  </div>

                  {/* Image picker overlay */}
                  {imagePicking === activeSlot && (
                    <div className="wpp-img-picker">
                      <div className="wpp-img-picker-header">
                        <span>Elegir foto de Drive</span>
                        <button
                          type="button"
                          className="wpp-img-picker-close"
                          aria-label="Cerrar"
                          onClick={() => setImagePicking(null)}
                        >
                          <CloseIcon />
                        </button>
                      </div>
                      {imagePickLoading ? (
                        <div>
                          <p className="sl-loading-label" role="status">Cargando tus archivos de Drive</p>
                          <div className="wpp-img-picker-grid" aria-hidden="true">
                            {[0, 1, 2, 3].map(i => (
                              <PhotoPlaceholder key={i} index={i} surface="light" className="wpp-img-picker-ph" />
                            ))}
                          </div>
                        </div>
                      ) : driveOff ? (
                        <div className="wpp-img-picker-empty" role="alert">
                          <p>Drive no está conectado. Conéctalo para elegir tus fotos.</p>
                          <Link to="/settings" className="sl-key sl-key--sm">Conectar Drive</Link>
                        </div>
                      ) : imagePickError ? (
                        <p className="wpp-img-picker-empty" role="alert">{imagePickError}</p>
                      ) : driveImages.length === 0 ? (
                        <p className="wpp-img-picker-empty">No quedan fotos sin usar en Drive.</p>
                      ) : (
                        <div className="wpp-img-picker-grid">
                          {driveImages.map(img => (
                            <button
                              key={img.id}
                              type="button"
                              className="wpp-img-picker-item"
                              onClick={() => handleImageSelect(proposal.id, idx, img.id)}
                              title={img.name}
                            >
                              <AuthImage placeholderArt
                                src={driveThumbnailUrl(img.id, 320)}
                                alt={img.name}
                                loading="lazy"
                              />
                              <span className="wpp-img-picker-name">{img.name}</span>
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  <div className="wpp-detail-body">
                    <p className="wpp-detail-caption">{caption}</p>

                    {ptype === 'reel' && (slot.hook_candidates?.length ?? 0) > 0 && (
                      <div className="wpp-hooks">
                        <span className="wpp-hooks-label">Opciones de gancho</span>
                        {slot.hook_candidates!.map(hook => {
                          const selected = caption.split('\n', 1)[0] === hook;
                          return (
                            <button
                              key={hook}
                              type="button"
                              className={`wpp-hook-option${selected ? ' wpp-hook-option--selected' : ''}`}
                              aria-pressed={selected}
                              onClick={() => !selected && handleHookSelect(proposal.id, idx, hook)}
                              disabled={!!actionLoading[activeSlot + '-hook']}
                            >
                              {hook}
                            </button>
                          );
                        })}
                      </div>
                    )}

                    {/* Date/time input */}
                    <div className="wpp-time-row">
                      <div className="wpp-time-field">
                        <label htmlFor={`wpp-time-${slotTimeKey}`} className="wpp-time-label">
                          Fecha y hora
                        </label>
                        <input
                          id={`wpp-time-${slotTimeKey}`}
                          type="datetime-local"
                          className="wpp-time-input"
                          value={currentDt}
                          onChange={e => setSlotTimes(prev => ({ ...prev, [slotTimeKey]: e.target.value }))}
                        />
                      </div>
                      <button
                        type="button"
                        className="sl-key sl-key--sm wpp-time-save"
                        onClick={() => handleSaveTime(proposal.id, idx, slot, currentDt, defaultDt)}
                        disabled={!!actionLoading[slotTimeKey + '-time']}
                      >
                        {actionLoading[slotTimeKey + '-time'] ? 'Guardando...' : 'Guardar hora'}
                      </button>
                    </div>
                    <p className="wpp-zone-hint" data-testid="schedule-zone-hint">
                      Hora de {zoneLabel(tz)}.
                      {currentDt && secondaryTimezone && secondaryTimezone !== tz
                        ? ` En ${zoneLabel(secondaryTimezone)} son las ${hhmm(fromDatetimeLocalValue(currentDt, tz), secondaryTimezone)}.`
                        : ''}
                    </p>

                    <div className="wpp-actions">
                      <button
                        type="button"
                        onClick={() => handleRegen(proposal.id, idx)}
                        disabled={!!actionLoading[activeSlot + '-regen']}
                        className="sl-key sl-key--sm"
                      >
                        {actionLoading[activeSlot + '-regen'] ? 'Regenerando...' : 'Regenerar texto'}
                      </button>

                      <div className="wpp-type-dropdown">
                        <button
                          type="button"
                          onClick={() => setTypeMenuOpen(typeMenuOpen === activeSlot ? null : activeSlot)}
                          disabled={!!actionLoading[activeSlot + '-type']}
                          className="sl-key sl-key--sm"
                        >
                          Cambiar formato
                        </button>
                        {typeMenuOpen === activeSlot && (
                          <div className="wpp-type-menu">
                            {Object.entries(POST_TYPE_LABELS).map(([val, label]) => (
                              <button key={val} type="button" onClick={() => handleTypeChange(proposal.id, idx, val)}>
                                {label}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>

                      <button
                        type="button"
                        onClick={() => handleSkip(proposal.id, idx)}
                        disabled={!!actionLoading[activeSlot + '-skip']}
                        className="sl-key sl-key--sm sl-key--no"
                      >
                        Omitir pieza
                      </button>
                    </div>
                  </div>
                </div>
              );
            })()}

            {latePostsState?.proposalId === proposal.id && (() => {
              const lateItems: LatePostsDecisionItem[] = latePostsState.posts.map((lp) => {
                const slot = proposal.slots.find((s) => s.post_id === lp.post_id);
                return {
                  ...lp,
                  title: slot?.theme,
                  post_type: slot?.post_type,
                };
              });
              const activeSlotCount = proposal.slots.filter((s) => s.post_id != null).length || proposal.slots.length;
              return (
                <LatePostsDecision
                  posts={lateItems}
                  totalCount={activeSlotCount}
                  timezone={tz}
                  isSubmitting={!!actionLoading[`${proposal.id}-approve`]}
                  error={proposalErrors[proposal.id] ?? null}
                  onConfirm={(decisions) => handleProposalApprove(proposal.id, decisions)}
                  onClose={() => setLatePostsState(null)}
                />
              );
            })()}
          </section>
        );
      })}
    </div>
  );
};

export default WeeklyProposalPanel;
