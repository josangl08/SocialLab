import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { PiecePreview } from '../components/studio/PiecePreview';

describe('PiecePreview: foto por lámina sin media_url', () => {
  it('usa la miniatura de Drive cuando la lámina solo trae drive_file_id', () => {
    localStorage.setItem('authToken', 'tok');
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
    expect(imgs[0].getAttribute('src')).toContain('/api/drive/files/abc/image');
    expect(imgs[0].getAttribute('src')).toContain('token=tok');
    expect(screen.getAllByText('Foto').length).toBeGreaterThan(0);
  });
});
