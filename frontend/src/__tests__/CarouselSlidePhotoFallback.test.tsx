import { render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { PiecePreview } from '../components/studio/PiecePreview';

describe('PiecePreview: foto por lámina sin media_url', () => {
  it('usa la miniatura de Drive con fetch autenticado y sin token= cuando la lámina solo trae drive_file_id', async () => {
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    let n = 0;
    URL.createObjectURL = vi.fn(() => `blob:http://localhost/slide-${++n}`);
    URL.revokeObjectURL = vi.fn();
    localStorage.setItem('authToken', 'tok');
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      blob: () => Promise.resolve(new Blob(['img'])),
    }) as any;

    try {
      render(
        <PiecePreview
          format="carousel"
          contentStructure={{
            slides: [
              { index: 1, role: 'photo', text: 'Cala', drive_file_id: 'abc' },
              { index: 2, role: 'photo', text: '', drive_file_id: 'def' },
            ],
          }}
        />,
      );
      const imgs = screen.getAllByRole('img');
      expect(imgs).toHaveLength(2);
      await waitFor(() => {
        expect(imgs[0].getAttribute('src')).toMatch(/^blob:/);
      });
      const firstCall = vi.mocked(globalThis.fetch).mock.calls[0];
      expect(String(firstCall[0])).toContain('/api/drive/files/abc/image');
      expect(String(firstCall[0])).not.toContain('token=');
      expect((firstCall[1]?.headers as Record<string, string>)?.Authorization).toBe('Bearer tok');
      expect(screen.getAllByText('Foto').length).toBeGreaterThan(0);
    } finally {
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
    }
  });
});
