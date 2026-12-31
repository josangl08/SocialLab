import React from 'react';
import { postThumbnailUrl } from '../../api/media';
import type { Post } from '../../types';
import { formatInZones } from '../../utils/timezone';
import { AuthImage } from '../media/AuthImage';
import PostStatusGlyph from '../posts/PostStatusGlyph';
import FormatIcon from './FormatIcon';
import { formatBadgeInfo, formatTypeHeading, postGalleryImages } from './dayMosaicHelpers';
import './PostPreview.css';

export interface PreviewTarget {
  post: Post;
  /** Posición de la ficha señalada */
  rect: DOMRect;
  /** Índice actual del pase de fotos (carrusel o secuencia) */
  index?: number;
}

interface PostPreviewProps extends PreviewTarget {
  zones: { primary?: string | null; secondary?: string | null };
  /** Imagen a mostrar en lugar de la miniatura de la pieza */
  src?: string | null;
}

const WIDTH = 240;
const HEIGHT = 390;
const GAP = 8;
const MAX_DOTS = 6;

/** Vista ampliada al pasar el ratón; no recibe el puntero, el clic sigue yendo a la ficha. */
const PostPreview: React.FC<PostPreviewProps> = ({ post, rect, zones, src: given, index }) => {
  const ref = React.useRef<HTMLDivElement>(null);

  const date = new Date(post.publication_date ?? post.scheduled_at ?? post.created_at);
  const fmt = formatBadgeInfo(post);
  const gallery = given === undefined ? postGalleryImages(post, 640) : [];
  const hasGallery = gallery.length > 1;
  const activeIdx = hasGallery
    ? Math.min(gallery.length - 1, Math.max(0, index ?? 0))
    : 0;
  const src = hasGallery
    ? gallery[activeIdx]
    : given === undefined
      ? postThumbnailUrl(post, 640)
      : given;
  const dotCount = hasGallery ? Math.min(gallery.length, MAX_DOTS) : 0;
  const activeDot = hasGallery
    ? Math.min(dotCount - 1, Math.floor((activeIdx * dotCount) / gallery.length))
    : 0;

  // Junto a la ficha y siempre dentro de la zona libre (sin tapar el menú ni salir de la ventana)
  React.useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const navWidth = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--sl-nav-w')) || 0;
    const box = el.getBoundingClientRect();
    const width = box.width || WIDTH;
    const height = box.height || HEIGHT;
    const fitsRight = rect.right + GAP + width <= window.innerWidth - GAP;
    const left = fitsRight ? rect.right + GAP : Math.max(navWidth + GAP, rect.left - GAP - width);
    const top = Math.max(GAP, Math.min(rect.top, window.innerHeight - height - GAP));
    el.style.left = `${left}px`;
    el.style.top = `${top}px`;
  }, [rect, src, post.content, zones]);

  return (
    <div ref={ref} className="sl-preview" role="tooltip">
      {src && (
        <div className="sl-preview-media">
          <AuthImage placeholderArt key={src} src={src} alt="" className="sl-preview-img" />
          {hasGallery && (
            <>
              <div className="sl-preview-dots" aria-hidden="true">
                {Array.from({ length: dotCount }, (_, k) => (
                  <i key={k} className={k === activeDot ? 'is-on' : undefined} />
                ))}
              </div>
              <span className="sl-preview-count">{activeIdx + 1}/{gallery.length}</span>
            </>
          )}
        </div>
      )}
      <div className="sl-preview-info">
        <div className="sl-preview-type">
          <FormatIcon icon={fmt.icon} className="sl-preview-type-ico" />
          <span>{formatTypeHeading(fmt)}</span>
        </div>
        <PostStatusGlyph status={post.status} isAiGenerated={post.is_ai_generated} showLabel />
        <span>{formatInZones(date, zones)}</span>
        <p>{post.content}</p>
      </div>
    </div>
  );
};

export default PostPreview;
