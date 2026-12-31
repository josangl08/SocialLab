import { useEffect, useState } from 'react';
import { apiClient } from '../../api/client';

interface Loaded {
  url: string;
  src?: string;
  failed: boolean;
}

/** `src` pintable de una imagen. Las de la API se piden con la sesión en la cabecera y salen
 * como `blob:`; el resto (Storage, CDN, `blob:`) se devuelve tal cual. `failed` solo se activa
 * si el servidor responde con error: un fallo de red deja la imagen sin cargar. */
export function useAuthImageSrc(url: string | null, enabled = true): { src: string | undefined; failed: boolean } {
  const apiRoot = typeof apiClient.getUrl === 'function' ? apiClient.getUrl('/') : '/';
  const needsAuth = !!url && url.startsWith(apiRoot);
  const [loaded, setLoaded] = useState<Loaded | null>(null);

  useEffect(() => {
    if (!url || !needsAuth || !enabled) return;
    const controller = new AbortController();
    let cancelled = false;
    let objectUrl: string | undefined;

    const load = async () => {
      try {
        const res = await fetch(url, {
          headers: { Authorization: `Bearer ${localStorage.getItem('authToken')}` },
          signal: controller.signal,
        });
        if (cancelled) return;
        if (!res.ok) {
          setLoaded({ url, failed: true });
          return;
        }
        const blob = await res.blob();
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setLoaded({ url, src: objectUrl, failed: false });
      } catch {
        // Sin respuesta no se sabe si la imagen existe: no se marca como fallida
      }
    };
    void load();

    return () => {
      cancelled = true;
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      setLoaded(null);
    };
  }, [url, needsAuth, enabled]);

  if (!needsAuth) return { src: url || undefined, failed: false };
  const current = loaded?.url === url ? loaded : null;
  return { src: current?.src, failed: current?.failed ?? false };
}
