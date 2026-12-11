/**
 * Tests desde spec (`specs/session-token-protection` § Protected Images Without Token in the URL)
 * y design.md (AD-4) para AuthImage y useAuthImageSrc.
 */
import { render, screen, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import { AuthImage } from '../components/media/AuthImage';
import { apiClient } from '../api/client';

describe('AuthImage (AD-4)', () => {
  const originalCreateObjectURL = URL.createObjectURL;
  const originalRevokeObjectURL = URL.revokeObjectURL;

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    localStorage.setItem('authToken', 'jwt-secret-123');
    URL.createObjectURL = vi.fn(() => 'blob:http://localhost/obj-1');
    URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    URL.createObjectURL = originalCreateObjectURL;
    URL.revokeObjectURL = originalRevokeObjectURL;
  });

  test('URL de la API hace fetch con Authorization Bearer, sin token= en la URL, y acaba con src blob:', async () => {
    const apiUrl = apiClient.getUrl('/api/posts/42/thumbnail?size=320');
    const blob = new Blob(['webp'], { type: 'image/webp' });
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      blob: () => Promise.resolve(blob),
    }) as any;

    render(<AuthImage src={apiUrl} alt="miniatura" />);
    const img = screen.getByRole('img', { name: 'miniatura' });

    await waitFor(() => {
      expect(img).toHaveAttribute('src', 'blob:http://localhost/obj-1');
    });

    expect(globalThis.fetch).toHaveBeenCalledTimes(1);
    const [fetchedUrl, fetchedInit] = vi.mocked(globalThis.fetch).mock.calls[0];
    expect(fetchedUrl).toBe(apiUrl);
    expect(String(fetchedUrl)).not.toContain('token=');
    const headers = fetchedInit?.headers as Record<string, string>;
    expect(headers.Authorization).toBe('Bearer jwt-secret-123');
  });

  test('revoca el object URL al cambiar la URL y al desmontar', async () => {
    let counter = 0;
    URL.createObjectURL = vi.fn(() => `blob:http://localhost/obj-${++counter}`);
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      blob: () => Promise.resolve(new Blob(['img'])),
    }) as any;

    const url1 = apiClient.getUrl('/api/posts/1/thumbnail?size=160');
    const url2 = apiClient.getUrl('/api/posts/2/thumbnail?size=160');
    const { rerender, unmount } = render(<AuthImage src={url1} alt="foto" />);

    await waitFor(() => {
      expect(screen.getByRole('img', { name: 'foto' })).toHaveAttribute('src', 'blob:http://localhost/obj-1');
    });

    rerender(<AuthImage src={url2} alt="foto" />);
    await waitFor(() => {
      expect(screen.getByRole('img', { name: 'foto' })).toHaveAttribute('src', 'blob:http://localhost/obj-2');
    });
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:http://localhost/obj-1');

    unmount();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:http://localhost/obj-2');
  });

  test('ignora una respuesta tardía de una URL anterior', async () => {
    let counter = 0;
    URL.createObjectURL = vi.fn(() => `blob:http://localhost/obj-${++counter}`);

    let resolveFirst!: (val: unknown) => void;
    let resolveSecond!: (val: unknown) => void;
    const firstPromise = new Promise(r => { resolveFirst = r; });
    const secondPromise = new Promise(r => { resolveSecond = r; });

    globalThis.fetch = vi.fn()
      .mockReturnValueOnce(firstPromise)
      .mockReturnValueOnce(secondPromise) as any;

    const url1 = apiClient.getUrl('/api/workshops/sessions/s1/posts/1/crop-preview?anchor=0.1');
    const url2 = apiClient.getUrl('/api/workshops/sessions/s1/posts/1/crop-preview?anchor=0.9');

    const { rerender } = render(<AuthImage src={url1} alt="recorte" />);
    rerender(<AuthImage src={url2} alt="recorte" />);

    // Responde primero la segunda petición
    resolveSecond({ ok: true, status: 200, blob: () => Promise.resolve(new Blob(['2'])) });
    await waitFor(() => {
      expect(screen.getByRole('img', { name: 'recorte' })).toHaveAttribute('src', 'blob:http://localhost/obj-1');
    });

    // Luego llega tarde la primera: no debe pisar el src actual
    resolveFirst({ ok: true, status: 200, blob: () => Promise.resolve(new Blob(['1'])) });
    await new Promise(r => setTimeout(r, 20));
    expect(screen.getByRole('img', { name: 'recorte' })).toHaveAttribute('src', 'blob:http://localhost/obj-1');
  });

  test('URL pública (Storage o CDN) va directa a src sin fetch', () => {
    const publicUrl = 'https://p.supabase.co/storage/v1/object/public/thumbnails/u/1/abc_320.webp';
    globalThis.fetch = vi.fn();

    render(<AuthImage src={publicUrl} alt="pública" />);
    const img = screen.getByRole('img', { name: 'pública' });

    expect(img).toHaveAttribute('src', publicUrl);
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  test('una respuesta HTTP 404 llama a onError', async () => {
    const onError = vi.fn();
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 404,
      blob: () => Promise.resolve(new Blob()),
    }) as any;

    render(<AuthImage src={apiClient.getUrl('/api/drive/files/missing/image')} alt="ausente" onError={onError} />);

    await waitFor(() => {
      expect(onError).toHaveBeenCalledTimes(1);
    });
  });

  test('si fetch rechaza, devuelve undefined o falta createObjectURL, no llama a onError y la <img> sigue sin src', async () => {
    const onError = vi.fn();
    const apiUrl = apiClient.getUrl('/api/posts/99/thumbnail');

    // 1. fetch rechaza
    globalThis.fetch = vi.fn().mockRejectedValue(new Error('Network down')) as any;
    const { rerender } = render(<AuthImage src={apiUrl} alt="resiliente" onError={onError} />);
    await new Promise(r => setTimeout(r, 20));
    let img = screen.getByRole('img', { name: 'resiliente' });
    expect(img).not.toHaveAttribute('src');
    expect(onError).not.toHaveBeenCalled();

    // 2. fetch devuelve undefined (mock sin configurar en tests heredados)
    globalThis.fetch = vi.fn().mockReturnValue(undefined) as any;
    rerender(<AuthImage src={apiClient.getUrl('/api/posts/100/thumbnail')} alt="resiliente" onError={onError} />);
    await new Promise(r => setTimeout(r, 20));
    img = screen.getByRole('img', { name: 'resiliente' });
    expect(img).not.toHaveAttribute('src');
    expect(onError).not.toHaveBeenCalled();

    // 3. URL.createObjectURL ausente en jsdom
    (URL as any).createObjectURL = undefined;
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      blob: () => Promise.resolve(new Blob(['ok'])),
    }) as any;
    rerender(<AuthImage src={apiClient.getUrl('/api/posts/101/thumbnail')} alt="resiliente" onError={onError} />);
    await new Promise(r => setTimeout(r, 20));
    img = screen.getByRole('img', { name: 'resiliente' });
    expect(img).not.toHaveAttribute('src');
    expect(onError).not.toHaveBeenCalled();
  });
});
