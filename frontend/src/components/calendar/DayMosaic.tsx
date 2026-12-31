import React, { useRef, useState } from 'react';
import { postThumbnailUrl } from '../../api/media';
import type { Post } from '../../types';
import { AuthImage } from '../media/AuthImage';
import PostStatusGlyph, { BillyHelmet } from '../posts/PostStatusGlyph';
import { getPostStatusMeta } from '../posts/postStatus';
import FormatIcon from './FormatIcon';
import {
  formatAccessibleType,
  formatBadgeInfo,
  formatIcon,
  postGalleryImages,
} from './dayMosaicHelpers';
import './DayMosaic.css';

/** Publicación del día con la clase de estado del calendario (event-status-*, event-proposal…). */
export interface MosaicItem {
  post: Post;
  className: string;
  /** Fecha en la zona secundaria cuando cae en otro día (AD-10) */
  secondaryNote?: string;
  /** Hora visible en la zona de la cuenta (HH:mm) */
  timeLabel?: string;
}

interface DayMosaicProps {
  items: MosaicItem[];
  onOpen: (index: number) => void;
  /** Pieza señalada con ratón o teclado (e índice del pase de fotos); null al salir */
  onPreview?: (target: { post: Post; rect: DOMRect; index?: number } | null) => void;
}

/** Tipo MIME propio para que solo las miniaturas del calendario sean soltables en un día. */
export const POST_DRAG_TYPE = 'application/x-sociallab-post';

export const MAX_TILES = 4;

function fallbackTime(post: Post): string {
  const iso = post.publication_date ?? post.scheduled_at ?? post.created_at;
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

function itemAriaLabel(item: MosaicItem): string {
  const { post, timeLabel } = item;
  const statusMeta = getPostStatusMeta(post.status, post.is_ai_generated);
  const fmt = formatBadgeInfo(post);
  const hhmm = timeLabel ?? fallbackTime(post);
  const snippet = post.content.substring(0, 80);
  return `${formatAccessibleType(fmt)}, ${statusMeta.label}${hhmm ? `, ${hhmm}` : ''}${post.is_ai_generated ? ', propuesta por Billy' : ''} — ${snippet}`;
}

function galleryIndexFromPointer(clientX: number, rect: DOMRect, total: number): number {
  if (rect.width <= 0 || total <= 1) return 0;
  return Math.min(total - 1, Math.max(0, Math.floor(((clientX - rect.left) / rect.width) * total)));
}

const MosaicCover: React.FC<{
  item: MosaicItem;
  items: MosaicItem[];
  src: string | null;
  onOpen: (index: number) => void;
  onPreview?: DayMosaicProps['onPreview'];
}> = ({ item, items, src, onOpen, onPreview }) => {
  const [failed, setFailed] = useState(false);
  const activeIndexRef = useRef(0);
  const { post, className, secondaryNote, timeLabel } = item;
  const isSingle = items.length === 1;
  const fmt = formatBadgeInfo(post);
  const gallery = postGalleryImages(post, 640);
  const hasGallery = gallery.length > 1;
  const hhmm = timeLabel ?? fallbackTime(post);
  const ariaLabel = isSingle
    ? itemAriaLabel(item)
    : `${items.length} piezas: ${items.map(itemAriaLabel).join('; ')}`;

  const emitPreview = (rect: DOMRect, index: number) => {
    activeIndexRef.current = index;
    onPreview?.(hasGallery ? { post, rect, index } : { post, rect });
  };

  return (
    <div
      className={`sl-mosaic-tile sl-mosaic-cover ${className}`}
      data-testid={`mosaic-tile-${post.id}`}
      data-post-id={post.id}
      role="button"
      tabIndex={0}
      aria-label={ariaLabel}
      draggable
      onPointerEnter={e => {
        if (e.pointerType !== 'mouse') return;
        const rect = e.currentTarget.getBoundingClientRect();
        const idx = hasGallery ? galleryIndexFromPointer(e.clientX, rect, gallery.length) : 0;
        emitPreview(rect, idx);
      }}
      onPointerMove={e => {
        if (e.pointerType !== 'mouse' || !hasGallery) return;
        const rect = e.currentTarget.getBoundingClientRect();
        const idx = galleryIndexFromPointer(e.clientX, rect, gallery.length);
        if (idx !== activeIndexRef.current) {
          emitPreview(rect, idx);
        }
      }}
      onPointerLeave={() => {
        activeIndexRef.current = 0;
        onPreview?.(null);
      }}
      onFocus={e => {
        if (!e.currentTarget.matches(':focus-visible')) return;
        emitPreview(e.currentTarget.getBoundingClientRect(), 0);
      }}
      onBlur={() => {
        activeIndexRef.current = 0;
        onPreview?.(null);
      }}
      onKeyDown={e => {
        if (hasGallery && (e.key === 'ArrowRight' || e.key === 'ArrowLeft')) {
          e.preventDefault();
          const next = e.key === 'ArrowRight'
            ? Math.min(gallery.length - 1, activeIndexRef.current + 1)
            : Math.max(0, activeIndexRef.current - 1);
          emitPreview(e.currentTarget.getBoundingClientRect(), next);
          return;
        }
        if (e.key !== 'Enter' && e.key !== ' ') return;
        e.preventDefault();
        activeIndexRef.current = 0;
        onPreview?.(null);
        onOpen(0);
      }}
      onDragStart={e => {
        activeIndexRef.current = 0;
        onPreview?.(null);
        e.dataTransfer.setData(POST_DRAG_TYPE, String(post.id));
        e.dataTransfer.effectAllowed = 'move';
      }}
      onClick={e => {
        e.stopPropagation();
        activeIndexRef.current = 0;
        onPreview?.(null);
        onOpen(0);
      }}
    >
      <span className="sl-mosaic-media">
        {src && !failed ? (
          <AuthImage placeholderArt src={src} alt="" loading="lazy" draggable={false} onError={() => setFailed(true)} />
        ) : (
          <i className={`bi ${formatIcon(post)} sl-mosaic-placeholder`} data-testid={`mosaic-placeholder-${post.id}`} />
        )}
        {fmt.icon !== 'post' && (
          <span className="sl-mosaic-corner" title={fmt.title}>
            <FormatIcon icon={fmt.icon} />
            {fmt.count !== undefined ? fmt.count : null}
          </span>
        )}
        {secondaryNote && (
          <span className="sl-mosaic-tz-mark" title={secondaryNote} data-testid={`mosaic-tz-mark-${post.id}`}>
            <i className="bi bi-globe2" />
          </span>
        )}
      </span>
      {isSingle && (
        <span className="sl-mosaic-foot">
          <span className="sl-mosaic-st">
            <PostStatusGlyph status={post.status} isAiGenerated={post.is_ai_generated} />
          </span>
          {hhmm && <span className="sl-mosaic-time">{hhmm}</span>}
          {post.is_ai_generated && (
            <span className="sl-mosaic-by">
              <BillyHelmet />
            </span>
          )}
        </span>
      )}
    </div>
  );
};

const MosaicLine: React.FC<{
  item: MosaicItem;
  index: number;
  onOpen: (index: number) => void;
  onPreview?: DayMosaicProps['onPreview'];
}> = ({ item, index, onOpen, onPreview }) => {
  const { post, className, timeLabel } = item;
  const fmt = formatBadgeInfo(post);
  const hhmm = timeLabel ?? fallbackTime(post);

  return (
    <div
      className={`sl-mosaic-line ${className}`}
      data-testid={`mosaic-line-${post.id}`}
      data-post-id={post.id}
      role="button"
      tabIndex={0}
      aria-label={itemAriaLabel(item)}
      draggable
      onPointerOver={e => { if (e.pointerType === 'mouse') onPreview?.({ post, rect: e.currentTarget.getBoundingClientRect() }); }}
      onPointerOut={() => onPreview?.(null)}
      onFocus={e => { if (e.currentTarget.matches(':focus-visible')) onPreview?.({ post, rect: e.currentTarget.getBoundingClientRect() }); }}
      onBlur={() => onPreview?.(null)}
      onKeyDown={e => {
        if (e.key !== 'Enter' && e.key !== ' ') return;
        e.preventDefault();
        onPreview?.(null);
        onOpen(index);
      }}
      onDragStart={e => {
        onPreview?.(null);
        e.dataTransfer.setData(POST_DRAG_TYPE, String(post.id));
        e.dataTransfer.effectAllowed = 'move';
      }}
      onClick={e => { e.stopPropagation(); onPreview?.(null); onOpen(index); }}
    >
      <FormatIcon icon={fmt.icon} className="sl-mosaic-line-ico" />
      {fmt.count !== undefined && <span className="sl-mosaic-line-count">{fmt.count}</span>}
      <span className="sl-mosaic-st">
        <PostStatusGlyph status={post.status} isAiGenerated={post.is_ai_generated} />
      </span>
      {hhmm && <span className="sl-mosaic-line-time">{hhmm}</span>}
      <span className="sl-mosaic-fmt">{fmt.label}</span>
      {post.is_ai_generated && (
        <span className="sl-mosaic-by">
          <BillyHelmet />
        </span>
      )}
    </div>
  );
};

/** Casilla del mes (casillas-mes.html variante B + AD-20 etiqueta-tipo-mes.html):
 *  1 pieza → portada grande con pie (glifo, hora y casco);
 *  2–4 piezas → portada + una línea por pieza;
 *  5+ piezas → portada + 3 líneas + «+N más». */
const DayMosaic: React.FC<DayMosaicProps> = ({ items, onOpen, onPreview }) => {
  if (items.length === 0) return null;
  const isSingle = items.length === 1;
  const overflow = items.length > MAX_TILES;
  const shownLines = overflow ? items.slice(0, MAX_TILES - 1) : items;

  return (
    <div className="sl-mosaic" data-testid="day-mosaic">
      <MosaicCover
        item={items[0]}
        items={items}
        src={postThumbnailUrl(items[0].post, 160)}
        onOpen={onOpen}
        onPreview={onPreview}
      />
      {!isSingle && shownLines.map((item, i) => (
        <MosaicLine
          key={item.post.id}
          item={item}
          index={i}
          onOpen={onOpen}
          onPreview={onPreview}
        />
      ))}
      {overflow && (
        <button
          type="button"
          className="sl-mosaic-more"
          onClick={e => { e.stopPropagation(); onOpen(MAX_TILES - 1); }}
        >
          +{items.length - (MAX_TILES - 1)} más
        </button>
      )}
    </div>
  );
};

export default DayMosaic;
