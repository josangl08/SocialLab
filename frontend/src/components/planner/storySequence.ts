import type { Post, StoryFrame } from '../../types';

/** Pantallas de una secuencia de Stories (vacío si el post no tiene). */
export function sequenceFrames(post: Post): StoryFrame[] {
  return post.content_structure?.frames ?? [];
}

/** Pantallas que aún no tienen imagen o vídeo. */
export function missingCount(post: Post): number {
  return sequenceFrames(post).filter(f => !f.rendered_url).length;
}

export function hasPhotos(post: Post): boolean {
  return sequenceFrames(post).some(f => !!f.rendered_url);
}

const EMOJI = /\p{Extended_Pictographic}/u;

export function hasEmoji(text: string): boolean {
  return EMOJI.test(text);
}

export function firstSentence(text: string | null | undefined): string {
  return (text ?? '').split('\n')[0].trim();
}

/** Tema de la secuencia; sin tema guardado se nombra por su primera pantalla. */
export function sequenceName(post: Post): string {
  const topic = post.content_structure?.topic?.trim();
  if (topic) return topic.charAt(0).toUpperCase() + topic.slice(1);
  return firstSentence(sequenceFrames(post)[0]?.text) || 'Secuencia sin título';
}

const ORDINALS = ['primera', 'segunda', 'tercera', 'cuarta', 'quinta', 'sexta', 'séptima', 'octava', 'novena', 'décima'];

export function ordinalFeminine(n: number): string {
  return ORDINALS[n - 1] ?? `n.º ${n}`;
}

/** Duración en segundos de un vídeo de Drive, si el servidor la conoce. */
export function durationSeconds(file: { duration_ms?: number | null; duration_seconds?: number | null }): number | null {
  if (typeof file.duration_seconds === 'number' && file.duration_seconds > 0) return file.duration_seconds;
  if (typeof file.duration_ms === 'number' && file.duration_ms > 0) return file.duration_ms / 1000;
  return null;
}

export function clock(seconds: number): string {
  const total = Math.round(seconds);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

export const VIDEO_MIN_SECONDS = 3;
export const VIDEO_MAX_SECONDS = 60;
