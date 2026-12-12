import { apiClient } from './client';

// Lado mayor en px. Para imágenes recortadas en cuadrado (object-fit: cover), el lado
// corto (~3/4 del mayor en fotos verticales) debe cubrir el tamaño pintado × devicePixelRatio
export type ThumbnailSize = 160 | 320 | 480 | 640;

/** Lo mínimo de un post para resolver su imagen. */
export interface PostMediaRef {
  id: number;
  media_url?: string | null;
  drive_file_id?: string | null;
  thumbnail_url_base?: string | null;
  media_thumbnail_url?: string | null;
}

const VIDEO_URL = /\.(mp4|mov|webm|ogg|m4v)(\?.*)?$/i;

export function isStorageVideo(mediaUrl: string | null | undefined): boolean {
  return !!mediaUrl && VIDEO_URL.test(mediaUrl);
}

// Hash corto del origen de la imagen: cambia la URL (y salta la caché del navegador)
// cuando el post cambia de imagen. Sin la query: la firma de las URLs de Instagram cambia
// en cada sync aunque la imagen sea la misma
function sourceVersion(url: string): string {
  const source = url.split('?')[0];
  let hash = 5381;
  for (let i = 0; i < source.length; i++) hash = ((hash << 5) + hash + source.charCodeAt(i)) | 0;
  return (hash >>> 0).toString(36);
}

const buildApiUrl = (path: string): string =>
  typeof apiClient.getUrl === 'function' ? apiClient.getUrl(path) : path;

/** Miniatura WebP del post; null si no hay imagen previsualizable. Si ya está guardada en
 * Storage sale de allí directamente; si no, la genera (y guarda) el backend. */
export function postThumbnailUrl(
  post: PostMediaRef,
  size: ThumbnailSize = 320,
): string | null {
  if (post.thumbnail_url_base) return `${post.thumbnail_url_base}_${size}.webp`;
  // Un vídeo solo tiene miniatura si Instagram dio su portada
  const source = post.media_url || post.drive_file_id || post.media_thumbnail_url;
  if (!source || (isStorageVideo(post.media_url) && !post.media_thumbnail_url)) return null;
  const params = new URLSearchParams({ size: String(size), v: sourceVersion(source) });
  return buildApiUrl(`/api/posts/${post.id}/thumbnail?${params}`);
}

/** Lo mínimo de un post de analíticas para resolver su miniatura. */
export interface AnalyticsMediaRef {
  post_id?: number | null;
  media_url?: string | null;
  drive_file_id?: string | null;
  thumbnail_url_base?: string | null;
  media_thumbnail_url?: string | null;
}

/** Miniatura de un post de analíticas; null si no hay imagen previsualizable. */
export function analyticsThumbnailUrl(
  item: AnalyticsMediaRef,
  size: ThumbnailSize = 320,
): string | null {
  if (item.post_id != null) {
    return postThumbnailUrl(
      {
        id: item.post_id,
        media_url: item.media_url,
        drive_file_id: item.drive_file_id,
        thumbnail_url_base: item.thumbnail_url_base,
        media_thumbnail_url: item.media_thumbnail_url,
      },
      size,
    );
  }
  if (item.thumbnail_url_base) return `${item.thumbnail_url_base}_${size}.webp`;
  if (item.media_url && !isStorageVideo(item.media_url)) return item.media_url;
  return null;
}

/** Miniatura de un archivo de Drive (selector de imágenes, slots sin post). */
export function driveThumbnailUrl(fileId: string, size: ThumbnailSize = 320): string {
  const params = new URLSearchParams({ size: String(size) });
  return buildApiUrl(`/api/drive/files/${encodeURIComponent(fileId)}/image?${params}`);
}

/** Imagen original (solo para ampliar). */
export function postOriginalUrl(post: PostMediaRef): string | null {
  if (post.media_url) return post.media_url;
  if (post.drive_file_id) {
    return buildApiUrl(
      `/api/drive/files/${encodeURIComponent(post.drive_file_id)}/image`,
    );
  }
  return null;
}
