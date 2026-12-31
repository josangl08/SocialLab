import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { Calendar, dateFnsLocalizer } from 'react-big-calendar';
import type { DateLocalizer, Event as CalendarEvent, View } from 'react-big-calendar';
import withDragAndDrop from 'react-big-calendar/lib/addons/dragAndDrop';
import { format, parse, startOfWeek, getDay } from 'date-fns';
import { es } from 'date-fns/locale';
import 'react-big-calendar/lib/css/react-big-calendar.css';
import 'react-big-calendar/lib/addons/dragAndDrop/styles.css';
import '../planner/PlannerKeys.css';
import './CalendarView.css';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiClient } from '../../api/client';
import { postThumbnailUrl } from '../../api/media';
import type { InstagramAccount, Post } from '../../types';
import { accountZones, browserTimezone, formatInZones, fromWallClock, toWallClock, zoneLabel } from '../../utils/timezone';
import PostDetailModal from '../posts/PostDetailModal';
import PostStatusGlyph, { BillyHelmet } from '../posts/PostStatusGlyph';
import { getPostStatusMeta, LEGEND_STATUSES, resolvePostStatus } from '../posts/postStatus';
import MediaLightbox from '../media/MediaLightbox';
import PostPreview, { type PreviewTarget } from './PostPreview';
import RememberedDay from './RememberedDay';
import { readCalendarMemory, saveCalendarMemory, type RememberedPiece } from './calendarMemory';
import { AuthImage } from '../media/AuthImage';
import DayMosaic, { MAX_TILES, type MosaicItem } from './DayMosaic';
import FormatIcon from './FormatIcon';
import { formatAccessibleType, formatBadgeInfo, sequenceFrameCount } from './dayMosaicHelpers';

interface CalendarViewProps {
  onNewPost?: (date?: string) => void;
  onEdit?: (post: Post) => void;
  onOpenStories?: (postId?: number, accountId?: number) => void;
  refreshSignal?: number;
  onFocusProposalPost?: (postId: number) => void;
  onDragSuccess?: () => void;
  timezone?: string;
  secondaryTimezone?: string;
  accounts?: InstagramAccount[];
  /** Fecha y vista controladas por la página (AD-1); sin ellas el calendario las lleva él. */
  date?: Date;
  onDateChange?: (date: Date) => void;
  view?: View;
  onViewChange?: (view: View) => void;
  /** Oculta la barra de react-big-calendar: la sustituye la de la página. */
  hideToolbar?: boolean;
}

const locales = { es };
const localizer = dateFnsLocalizer({
  format,
  parse,
  startOfWeek: (date: Date) => startOfWeek(date, { weekStartsOn: 1 }),
  getDay,
  locales,
});

// Must be created outside the component to avoid re-instantiation on every render.
const DnDCalendar = withDragAndDrop(Calendar as any);

function dayKey(date: Date): string {
  return `${date.getFullYear()}-${date.getMonth() + 1}-${date.getDate()}`;
}

// Vista de mes: un evento por día con todas sus publicaciones, ordenadas por hora,
// que pinta DayMosaic (react-big-calendar solo sabe apilar eventos en filas)
/** Solo las piezas se arrastran; los mosaicos y los recuerdos, no */
const isDraggable = (event: CalendarEvent): boolean => 'type' in event && event.type === 'post';

function groupEventsByDay(events: any[]): any[] {
  const days = new Map<string, any[]>();
  for (const e of [...events].sort((a, b) => a.start.getTime() - b.start.getTime())) {
    const key = dayKey(e.start);
    days.set(key, [...(days.get(key) ?? []), e]);
  }
  return [...days.entries()].map(([key, dayEvents]) => {
    const start = new Date(dayEvents[0].start);
    start.setHours(0, 0, 0, 0);
    return {
      id: `day-${key}`,
      title: `${dayEvents.length} piezas`,
      start,
      end: start,
      allDay: true,
      type: 'day' as const,
      items: dayEvents.map((e): MosaicItem => ({
        post: e.resource,
        className: e.className,
        secondaryNote: e.secondaryNote,
        timeLabel: hhmm(e.start),
      })),
      className: 'event-day-mosaic',
    };
  });
}

function postEventClassName(post: Post): string {
  const base = `event-${post.post_type}`;
  if (resolvePostStatus(post.status, post.is_ai_generated) === 'proposal') return `${base} event-proposal`;
  let className = `${base} event-status-${post.status}`;
  if (post.is_ai_generated) className += ' event-ai-scheduled';
  return className;
}

function hhmm(date: Date): string {
  return `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`;
}

const CalendarView: React.FC<CalendarViewProps> = ({
  onNewPost, onEdit, onOpenStories, refreshSignal, onFocusProposalPost, onDragSuccess, timezone, secondaryTimezone, accounts,
  date, onDateChange, view, onViewChange, hideToolbar,
}) => {
  const { token, syncCompleted } = useAuth();
  const navigate = useNavigate();
  // react-big-calendar solo entiende fechas locales: los eventos van en "reloj de pared"
  // de la zona de la cuenta y se convierten de vuelta al soltar (AD-5)
  const tz = timezone ?? browserTimezone();
  const [posts, setPosts] = useState<Post[]>([]);
  const rescheduleInProgress = React.useRef<Set<number>>(new Set());
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [dragError, setDragError] = useState<string | null>(null);
  const dragErrorTimer = React.useRef<ReturnType<typeof setTimeout> | null>(null);
  const hasLoaded = React.useRef(false);
  const [lightbox, setLightbox] = useState<{ posts: Post[]; index: number } | null>(null);
  const [dayDialog, setDayDialog] = useState<{ date: Date; items: MosaicItem[] } | null>(null);
  const [preview, setPreview] = useState<PreviewTarget | null>(null);
  // Post arrastrado desde una miniatura del mosaico (drag & drop HTML5)
  const draggedPostId = React.useRef<number | null>(null);

  const showDragError = useCallback((message: string) => {
    if (dragErrorTimer.current) clearTimeout(dragErrorTimer.current);
    setDragError(message);
    dragErrorTimer.current = setTimeout(() => setDragError(null), 4000);
  }, []);

  const [refreshKey, setRefreshKey] = useState(0);

  const [ownDate, setOwnDate] = useState<Date>(() => toWallClock(new Date(), tz));
  const [ownView, setOwnView] = useState<View>('month');
  const currentDate = date ?? ownDate;
  const currentView = view ?? ownView;
  const setCurrentDate = useCallback((next: Date) => {
    setOwnDate(next);
    onDateChange?.(next);
  }, [onDateChange]);
  const setCurrentView = useCallback((next: View) => {
    setOwnView(next);
    onViewChange?.(next);
  }, [onViewChange]);
  const [showPostModal, setShowPostModal] = useState<boolean>(false);
  const [selectedPost, setSelectedPost] = useState<Post | null>(null);

  useEffect(() => {
    if (!dayDialog) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setDayDialog(null); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [dayDialog]);

  useEffect(() => {
    const fetchCalendarData = async () => {
      if (!token) {
        setError('No hay sesión activa.');
        setLoading(false);
        return;
      }

      if (!hasLoaded.current) setLoading(true);
      try {
        const loaded = await apiClient.get<Post[]>('/api/posts');
        setPosts(loaded);
        saveCalendarMemory(token, loaded);
        setError(null);
      } catch {
        setError('Comprueba la conexión y vuelve a intentarlo.');
      } finally {
        hasLoaded.current = true;
        setLoading(false);
      }
    };

    fetchCalendarData();
  }, [token, syncCompleted, refreshKey, refreshSignal]);

  const events = useMemo(() => posts.map(post => {
    const iso = post.publication_date ?? post.scheduled_at ?? post.created_at;
    const start = toWallClock(iso, tz);
    let secondaryDay: string | undefined;
    let secondaryTime: string | undefined;
    let secondaryNote: string | undefined;
    if (secondaryTimezone && secondaryTimezone !== tz) {
      const secondary = toWallClock(iso, secondaryTimezone);
      secondaryTime = `${hhmm(secondary)} ${zoneLabel(secondaryTimezone)}`;
      if (dayKey(secondary) !== dayKey(start)) {
        secondaryDay = format(secondary, 'EEE', { locale: es }).replace(/\./g, '').toLowerCase();
        secondaryNote = formatInZones(iso, { primary: secondaryTimezone });
      }
    }
    return {
      id: post.id,
      title: post.content,
      start,
      end: start,
      allDay: false,
      type: 'post' as const,
      resource: post,
      className: postEventClassName(post),
      secondaryDay,
      secondaryTime,
      secondaryNote,
    };
  }), [posts, tz, secondaryTimezone]);

  const handleEventDrop = useCallback(
    async ({ event, start }: { event: any; start: Date | string }) => {
      if (event.type !== 'post') return;
      if (rescheduleInProgress.current.has(event.id)) return;

      const targetDate = new Date(start);
      const today = toWallClock(new Date(), tz);
      today.setHours(0, 0, 0, 0);
      if (targetDate < today) {
        showDragError('No se pueden programar publicaciones en el pasado.');
        return;
      }

      rescheduleInProgress.current.add(event.id);
      const newIso = fromWallClock(targetDate, tz);
      const prevPosts = posts;
      setPosts(prev => prev.map(p => (p.id === event.id ? { ...p, scheduled_at: newIso } : p)));

      try {
        await apiClient.put(`/api/scheduler/reschedule/${event.id}`, {
          new_scheduled_time: newIso,
        });
        onDragSuccess?.();
      } catch {
        setPosts(prevPosts);
        showDragError('No se ha podido reprogramar la publicación. Vuelve a intentarlo.');
      } finally {
        rescheduleInProgress.current.delete(event.id);
      }
    },
    [posts, tz, onDragSuccess, showDragError]
  );

  const handleMosaicDrop = useCallback(({ start }: { start: Date | string }) => {
    const postId = draggedPostId.current;
    draggedPostId.current = null;
    const event = events.find(e => e.id === postId);
    if (!event) return;
    const day = new Date(start);
    if (dayKey(day) === dayKey(event.start)) return;
    // Cambia el día y conserva la hora del post
    const newStart = new Date(event.start);
    newStart.setFullYear(day.getFullYear(), day.getMonth(), day.getDate());
    handleEventDrop({ event, start: newStart });
  }, [events, handleEventDrop]);

  const handleSelectSlot = useCallback(({ start }: { start: Date | string }) => {
    const isoDate = fromWallClock(new Date(start), tz);
    if (onNewPost) onNewPost(isoDate);
    else navigate(`/generate?date=${encodeURIComponent(isoDate)}`);
  }, [navigate, onNewPost, tz]);

  const handleSelectEvent = useCallback((event: any) => {
    if (event.type !== 'post') return; // el mosaico gestiona sus propios clics
    setSelectedPost(event.resource as Post);
    setShowPostModal(true);
  }, []);

  const eventPropGetter = (event: any) => ({ className: event.className });

  // Mientras llega la lista, la vista de mes marca los días de la última visita
  const remembered = useMemo(() => readCalendarMemory(token), [token]);
  const calendarEvents = useMemo(() => {
    if (currentView !== 'month') return events;
    if (!loading) return groupEventsByDay(events);
    const pieces = remembered.map(piece => ({
      start: toWallClock(piece.at, tz),
      resource: piece,
      className: '',
    }));
    return groupEventsByDay(pieces).map(day => ({
      ...day,
      title: '',
      type: 'remembered' as const,
      pieces: day.items.map((i: { post: RememberedPiece }) => i.post),
    }));
  }, [events, currentView, loading, remembered, tz]);

  const EventComponent = useMemo(() => {
    return function CustomCalendarEvent({ event }: { event: any }) {
      if (event.type === 'remembered') return <RememberedDay pieces={event.pieces} />;
      if (event.type === 'day') {
        return (
          <div
            className="sl-day-mosaic-wrap"
            onDragStart={e => {
              const id = Number((e.target as HTMLElement).closest('[data-post-id]')?.getAttribute('data-post-id'));
              draggedPostId.current = Number.isFinite(id) ? id : null;
            }}
            onDragEnd={() => { draggedPostId.current = null; }}
          >
            <DayMosaic
              items={event.items}
              onPreview={setPreview}
              onOpen={index => {
                const posts: Post[] = event.items.map((i: MosaicItem) => i.post);
                const isPhone = typeof window !== 'undefined' && typeof window.matchMedia === 'function'
                  && window.matchMedia('(max-width: 767px)').matches;
                if (isPhone && posts.length > 1) {
                  setDayDialog({ date: event.start as Date, items: event.items as MosaicItem[] });
                  return;
                }
                // «+N más» no es una pieza: abre el visor con todas las del día
                const rest = posts.length > MAX_TILES && index === MAX_TILES - 1;
                if (rest) {
                  setLightbox({ posts, index });
                  return;
                }
                setSelectedPost(posts[index]);
                setShowPostModal(true);
              }}
            />
          </div>
        );
      }
      const post = event.resource as Post;
      const src = postThumbnailUrl(post, 160);
      const frameCount = sequenceFrameCount(post);
      return (
        <span
          className="sl-event-with-thumb"
          onPointerEnter={e => { if (e.pointerType === 'mouse') setPreview({ post, rect: e.currentTarget.getBoundingClientRect() }); }}
          onPointerLeave={() => setPreview(null)}
          onPointerDown={() => setPreview(null)}
        >
          {src && <AuthImage placeholderArt src={src} alt="" loading="lazy" className="sl-event-thumb" />}
          <PostStatusGlyph status={post.status} isAiGenerated={post.is_ai_generated} />
          <span className="sl-event-col">
            <span className="sl-event-title-row">
              <span className="sl-event-title">{event.title}</span>
              {frameCount !== null && (
                <span className="sl-event-seq-count" title={`${frameCount} pantallas`}>
                  {frameCount}
                </span>
              )}
              {post.is_ai_generated && <BillyHelmet />}
            </span>
            {event.secondaryTime && (
              <span className="sl-event-tz">
                {event.secondaryDay && <span className="sl-event-tz-day">{event.secondaryDay}</span>}
                {event.secondaryDay ? ' ' : ''}
                {event.secondaryTime}
              </span>
            )}
          </span>
        </span>
      );
    };
  }, []);

  const AgendaEventComponent = useMemo(() => {
    return function CustomAgendaEvent({ event }: { event: { resource?: Post } }) {
      const post = event.resource;
      if (!post) return null;
      const src = postThumbnailUrl(post, 160);
      const title = post.content.split('\n')[0];
      return (
        <span className="sl-agenda-event">
          {src ? (
            <AuthImage placeholderArt src={src} alt="" loading="lazy" className="sl-agenda-thumb" />
          ) : (
            <span className="sl-agenda-thumb sl-agenda-thumb--empty" aria-hidden="true" />
          )}
          <span className="sl-agenda-title">{title}</span>
          <PostStatusGlyph status={post.status} isAiGenerated={post.is_ai_generated} showLabel className="sl-agenda-chip" />
        </span>
      );
    };
  }, []);

  const calendarFormats = useMemo(() => {
    const fmt = (pattern: string) => (d: Date, culture?: string, loc?: DateLocalizer) =>
      loc?.format ? loc.format(d, pattern, culture) : format(d, pattern, { locale: es });
    return {
      dateFormat: fmt('d'),
      dayFormat: fmt('EEE d'),
      agendaDateFormat: fmt('EEE d MMM'),
      agendaTimeFormat: fmt('HH:mm'),
      timeGutterFormat: fmt('H:mm'),
    };
  }, []);

  const { timeMin, timeMax } = useMemo(() => {
    let minH = 9;
    let maxH = 22;
    let relevant = events;
    if (currentView === 'day') {
      const target = dayKey(currentDate);
      relevant = events.filter(e => dayKey(e.start) === target);
    } else if (currentView === 'week') {
      const weekStart = startOfWeek(currentDate, { weekStartsOn: 1 });
      weekStart.setHours(0, 0, 0, 0);
      const weekEnd = new Date(weekStart);
      weekEnd.setDate(weekEnd.getDate() + 7);
      relevant = events.filter(e => e.start >= weekStart && e.start < weekEnd);
    }
    for (const e of relevant) {
      const h = e.start.getHours();
      if (h < minH) minH = h;
      if (h > maxH) maxH = h;
    }
    return {
      timeMin: new Date(1970, 0, 1, minH, 0, 0),
      timeMax: new Date(1970, 0, 1, maxH, 59, 59),
    };
  }, [events, currentView, currentDate]);

  const agendaEvents = useMemo(() => {
    const start = new Date(currentDate);
    start.setHours(0, 0, 0, 0);
    const end = new Date(start);
    end.setDate(end.getDate() + 30);
    return [...events]
      .filter(e => e.start >= start && e.start < end)
      .sort((a, b) => a.start.getTime() - b.start.getTime());
  }, [events, currentDate]);

  if (error) return (
    <div className="sl-calendar-wrap">
      <div className="sl-cal-note" role="alert">
        <div>
          <strong>No se han cargado tus publicaciones</strong>
          <p>{error}</p>
        </div>
        <button
          type="button"
          className="sl-key sl-key--pri"
          onClick={() => { setError(null); setRefreshKey(k => k + 1); }}
        >
          Volver a cargar
        </button>
      </div>
    </div>
  );

  return (
    <div className={`sl-calendar-wrap sl-calendar-wrap--${currentView}`}>
      <div className="sl-cal-grid-wrap" aria-busy={loading}>
        {/* Dentro del marco: al terminar de cargar no se mueve nada de la página */}
        {loading && (
          <p className="sl-cal-loading" role="status">
            <span className="sl-cal-pulse" aria-hidden="true" />
            Cargando publicaciones
          </p>
        )}
        {dragError && (
          <div className="sl-drag-error" role="alert">
            <i className="bi bi-exclamation-triangle" aria-hidden="true" />
            {dragError}
          </div>
        )}
        {currentView === 'agenda' ? (
          <div className="rbc-calendar">
            <div className="rbc-agenda-view">
              {agendaEvents.length === 0 ? (
                <div className="rbc-agenda-empty">
                  {loading ? '' : 'No hay piezas en estas fechas. Crea una con «Nueva pieza».'}
                </div>
              ) : (
                <div className="rbc-agenda-content">
                  <table className="rbc-agenda-table">
                    <tbody>
                      {agendaEvents.map(event => {
                        const dateStr = format(event.start, 'EEE d MMM', { locale: es }).replace(/\./g, '');
                        return (
                          <tr
                            key={event.id}
                            className="sl-agenda-row"
                            tabIndex={0}
                            onClick={() => handleSelectEvent(event)}
                            onKeyDown={e => {
                              if (e.key === 'Enter' || e.key === ' ') {
                                e.preventDefault();
                                handleSelectEvent(event);
                              }
                            }}
                          >
                            <td className="rbc-agenda-date-cell">{dateStr}</td>
                            <td className="rbc-agenda-time-cell">
                              <strong>{hhmm(event.start)}</strong>
                              {event.secondaryTime && (
                                <span className="sl-agenda-tz">
                                  {event.secondaryDay && <span className="sl-event-tz-day">{event.secondaryDay}</span>}
                                  {event.secondaryDay ? ' ' : ''}
                                  {event.secondaryTime}
                                </span>
                              )}
                            </td>
                            <td className="rbc-agenda-event-cell">
                              <AgendaEventComponent event={event} />
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        ) : (
          <DnDCalendar
            localizer={localizer}
            events={calendarEvents}
            startAccessor="start"
            endAccessor="end"
            defaultView="month"
            views={['month', 'week', 'day', 'agenda']}
            culture="es"
            formats={calendarFormats}
            min={timeMin}
            max={timeMax}
            scrollToTime={timeMin}
            enableAutoScroll={false}
            length={29}
            dayLayoutAlgorithm="no-overlap"
            toolbar={!hideToolbar}
            selectable
            draggableAccessor={isDraggable}
            onEventDrop={handleEventDrop}
            onDropFromOutside={handleMosaicDrop}
            onSelectSlot={handleSelectSlot}
            onSelectEvent={handleSelectEvent}
            eventPropGetter={eventPropGetter}
            components={{ event: EventComponent, agenda: { event: AgendaEventComponent } }}
            date={currentDate}
            onNavigate={setCurrentDate}
            view={currentView}
            onView={setCurrentView}
            getNow={() => toWallClock(new Date(), tz)}
            messages={{
              allDay: 'Todo el día',
              previous: 'Anterior',
              next: 'Siguiente',
              today: 'Hoy',
              month: 'Mes',
              week: 'Semana',
              day: 'Día',
              agenda: 'Agenda',
              date: 'Fecha',
              time: 'Hora',
              event: 'Pieza',
              noEventsInRange: loading ? '' : 'No hay piezas en estas fechas. Crea una con «Nueva pieza».',
              showMore: (total: number) => `+${total} más`,
            }}
          />
        )}
      </div>

      <div className="sl-cal-legend" aria-label="Leyenda del calendario">
        {LEGEND_STATUSES.map(status => (
          <span key={status} className="sl-cal-legend-item">
            <PostStatusGlyph status={status} showLabel />
          </span>
        ))}
        <span className="sl-cal-legend-item">
          <BillyHelmet decorative />
          <span>Propuesta por Billy</span>
        </span>
      </div>

      {preview && !showPostModal && (
        <PostPreview {...preview} zones={accountZones(accounts, preview.post.instagram_account_id)} />
      )}

      {dayDialog && (
        <div className="sl-day-dialog-backdrop" onClick={() => setDayDialog(null)}>
          <div
            className="sl-day-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="sl-day-dialog-title"
            onClick={e => e.stopPropagation()}
          >
            <h2 id="sl-day-dialog-title" className="sl-day-dialog-title">
              {format(dayDialog.date, 'EEE d MMM', { locale: es }).replace(/\./g, '')}
            </h2>
            <div className="sl-day-dialog-list">
              {dayDialog.items.map(item => {
                const { post, timeLabel } = item;
                const fmt = formatBadgeInfo(post);
                const statusMeta = getPostStatusMeta(post.status, post.is_ai_generated);
                const snippet = post.content.split('\n')[0] || fmt.label;
                return (
                  <button
                    key={post.id}
                    type="button"
                    className="sl-day-dialog-row"
                    aria-label={`${formatAccessibleType(fmt)}, ${statusMeta.label}${timeLabel ? `, ${timeLabel}` : ''}${post.is_ai_generated ? ', propuesta por Billy' : ''} — ${snippet}`}
                    onClick={() => {
                      setDayDialog(null);
                      setSelectedPost(post);
                      setShowPostModal(true);
                    }}
                  >
                    <FormatIcon icon={fmt.icon} />
                    {fmt.count !== undefined && <span className="sl-day-dialog-count">{fmt.count}</span>}
                    <PostStatusGlyph status={post.status} isAiGenerated={post.is_ai_generated} decorative />
                    {timeLabel && <span className="sl-day-dialog-time">{timeLabel}</span>}
                    <span className="sl-day-dialog-fmt">{fmt.label}</span>
                    {post.is_ai_generated && <BillyHelmet decorative />}
                  </button>
                );
              })}
            </div>
            <button type="button" className="sl-day-dialog-close" onClick={() => setDayDialog(null)}>
              Cerrar
            </button>
          </div>
        </div>
      )}

      {lightbox && (
        <MediaLightbox
          posts={lightbox.posts}
          startIndex={lightbox.index}
          zonesFor={post => accountZones(accounts, post.instagram_account_id)}
          onClose={() => setLightbox(null)}
          onDetails={post => { setLightbox(null); setSelectedPost(post); setShowPostModal(true); }}
        />
      )}

      <PostDetailModal
        show={showPostModal}
        onHide={() => { setShowPostModal(false); setSelectedPost(null); }}
        post={selectedPost}
        zones={accountZones(accounts, selectedPost?.instagram_account_id)}
        onEdit={onEdit && selectedPost ? () => { setShowPostModal(false); onEdit(selectedPost); } : undefined}
        onOpenStories={onOpenStories}
        onActionSuccess={() => setRefreshKey(k => k + 1)}
        onViewProposal={selectedPost && resolvePostStatus(selectedPost.status, selectedPost.is_ai_generated) === 'proposal' && onFocusProposalPost
          ? () => { setShowPostModal(false); setSelectedPost(null); onFocusProposalPost(selectedPost.id); }
          : undefined}
      />
    </div>
  );
};

export default CalendarView;
