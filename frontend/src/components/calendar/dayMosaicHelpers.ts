import { isStorageVideo, type ThumbnailSize } from '../../api/media';
import type { CarouselChild, Post } from '../../types';
import type { FormatIconName } from './FormatIcon';

// El sync de métricas guarda el media_type de Instagram (VIDEO, CAROUSEL_ALBUM) en post_type
const FORMAT_ICONS: Record<string, string> = {
  reel:           'bi-camera-video',
  video:          'bi-camera-video',
  carousel:       'bi-collection',
  carousel_album: 'bi-collection',
  story:          'bi-layers',
  stories:        'bi-layers',
};

export function formatIcon(post: Post): string {
  if (isStorageVideo(post.media_url) || post.content_structure?.frames?.[0]?.media_type === 'video') {
    return 'bi-camera-video';
  }
  return FORMAT_ICONS[(post.content_format ?? post.post_type ?? '').toLowerCase()] ?? 'bi-image';
}

export function sequenceFrameCount(post: Post): number | null {
  const isStory =
    post.content_format === 'story' ||
    ['story', 'stories'].includes((post.post_type ?? '').toLowerCase());
  const frames = post.content_structure?.frames;
  if (!isStory || !Array.isArray(frames) || frames.length < 2) return null;
  return frames.length;
}

export interface FormatBadgeInfo {
  icon: FormatIconName;
  label: string;
  count?: number;
  title?: string;
}

/** Tabla única de tipo y número (AD-20, spec calendar-image-previews). */
export function formatBadgeInfo(post: Post): FormatBadgeInfo {
  const frameCount = sequenceFrameCount(post);
  if (frameCount !== null) {
    return {
      icon: 'sequence',
      label: 'Secuencia',
      count: frameCount,
      title: `${frameCount} pantallas`,
    };
  }
  const key = (post.content_format ?? post.post_type ?? '').toLowerCase();
  if (key === 'story' || key === 'stories') {
    return { icon: 'story', label: 'Story' };
  }
  if (key === 'carousel' || key === 'carousel_album') {
    const count =
      Array.isArray(post.carousel_children) && post.carousel_children.length > 0
        ? post.carousel_children.length
        : undefined;
    if (count !== undefined) {
      const unit = count === 1 ? 'foto' : 'fotos';
      return { icon: 'carousel', label: 'Carrusel', count, title: `${count} ${unit}` };
    }
    return { icon: 'carousel', label: 'Carrusel' };
  }
  if (key === 'reel' || key === 'video' || isStorageVideo(post.media_url)) {
    return { icon: 'reel', label: 'Reel' };
  }
  return { icon: 'post', label: 'Post' };
}

/** Etiqueta visible en vista ampliada y detalle: «Carrusel · 4 fotos», «Secuencia · 3 pantallas», «Post». */
export function formatTypeHeading(info: FormatBadgeInfo): string {
  if (info.icon === 'sequence' && info.count !== undefined) {
    return `${info.label} · ${info.count} pantallas`;
  }
  if (info.icon === 'carousel' && info.count !== undefined) {
    return `${info.label} · ${info.count} ${info.count === 1 ? 'foto' : 'fotos'}`;
  }
  return info.label;
}

/** Prefijo accesible para casilla y filas: «Carrusel, 4 fotos», «Secuencia, 3 pantallas», «Post». */
export function formatAccessibleType(info: FormatBadgeInfo): string {
  if (info.icon === 'sequence' && info.count !== undefined) {
    return `${info.label}, ${info.count} pantallas`;
  }
  if (info.icon === 'carousel' && info.count !== undefined) {
    return `${info.label}, ${info.count} ${info.count === 1 ? 'foto' : 'fotos'}`;
  }
  return info.label;
}

export function carouselChildUrl(child: CarouselChild, size: ThumbnailSize = 640): string {
  const base = child.thumbnail_base;
  if (/\.(webp|jpe?g|png|svg)(\?.*)?$/i.test(base)) return base;
  return `${base}_${size}.webp`;
}

/** Imagen segura para una pantalla de secuencia (nunca devuelve un vídeo). */
export function sequenceFrameImageUrl(frame: {
  cover_url?: string | null;
  rendered_url?: string | null;
  media_type?: string | null;
}): string | null {
  if (frame.cover_url && !isStorageVideo(frame.cover_url)) return frame.cover_url;
  if (frame.media_type === 'video') return null;
  if (frame.rendered_url && !isStorageVideo(frame.rendered_url)) return frame.rendered_url;
  return null;
}

/** Lista ordenada de imágenes para el pase de fotos (carrusel o secuencia completa).
 *  Devuelve [] si no hay más de una imagen o si falta alguna (o es un vídeo sin portada). */
export function postGalleryImages(post: Post, size: ThumbnailSize = 640): string[] {
  if (sequenceFrameCount(post) !== null) {
    const frames = post.content_structure?.frames ?? [];
    if (frames.length <= 1) return [];
    const urls = frames.map(sequenceFrameImageUrl);
    return urls.every((u): u is string => Boolean(u)) ? urls : [];
  }
  const key = (post.content_format ?? post.post_type ?? '').toLowerCase();
  if (key === 'carousel' || key === 'carousel_album') {
    const children = post.carousel_children;
    if (Array.isArray(children) && children.length > 1) {
      const urls = children.map(c =>
        c.thumbnail_base && !isStorageVideo(c.thumbnail_base)
          ? carouselChildUrl(c, size)
          : null,
      );
      return urls.every((u): u is string => Boolean(u)) ? urls : [];
    }
  }
  return [];
}
