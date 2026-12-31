import type { Post } from '../../types';

/** Lo mínimo para pintar la espera en su día: ni textos ni fotos. */
export interface RememberedPiece {
  at: string;
  status: Post['status'];
  billy: boolean;
}

/** Clave por usuario (`sub` del token); sin él no se recuerda nada. */
function keyFor(token: string | null): string | null {
  try {
    const payload = token?.split('.')[1]?.replace(/-/g, '+').replace(/_/g, '/');
    const sub = payload ? (JSON.parse(atob(payload)) as { sub?: unknown }).sub : null;
    return typeof sub === 'string' ? `sl-calendar-days:v1:${sub}` : null;
  } catch {
    return null;
  }
}

export function readCalendarMemory(token: string | null): RememberedPiece[] {
  const key = keyFor(token);
  if (!key) return [];
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(key) ?? '[]');
    return Array.isArray(stored)
      ? (stored as RememberedPiece[]).filter(p => !Number.isNaN(Date.parse(p?.at)))
      : [];
  } catch {
    return [];
  }
}

export function saveCalendarMemory(token: string | null, posts: Post[]): void {
  const key = keyFor(token);
  if (!key) return;
  const pieces: RememberedPiece[] = posts.map(p => ({
    at: p.publication_date ?? p.scheduled_at ?? p.created_at,
    status: p.status,
    billy: !!p.is_ai_generated,
  }));
  try {
    localStorage.setItem(key, JSON.stringify(pieces));
  } catch {
    // Sin sitio en el navegador solo se pierde la espera anticipada
  }
}
