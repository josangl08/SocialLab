export const MAX_COLLABORATORS = 3;
const USERNAME = /^[a-z0-9._]{1,30}$/;

/** Misma normalización que el backend: sin @, minúsculas, sin duplicados. null si no valida. */
export function normalizeCollaborators(names: string[]): string[] | null {
  const result: string[] = [];
  for (const raw of names) {
    const name = raw.trim().replace(/^@+/, '').toLowerCase();
    if (!USERNAME.test(name)) return null;
    if (!result.includes(name)) result.push(name);
  }
  return result.length > MAX_COLLABORATORS ? null : result;
}
