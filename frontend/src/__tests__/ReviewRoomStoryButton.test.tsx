import { render, screen, fireEvent } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import type { WorkshopSession } from '../types';

vi.mock('../api/client', () => ({
  apiClient: { get: vi.fn(() => Promise.resolve([])), post: vi.fn(), putForm: vi.fn() },
  ApiError: class ApiError extends Error {
    detail = '';
  },
}));

vi.mock('../api/content', () => ({
  contentApi: {
    getHookFormulas: () => Promise.resolve([{ id: 1, name: 'Gancho prueba', template: 'Plantilla', best_for: [] }]),
    lintCaption: () => new Promise(() => {}),
  },
}));

const session: WorkshopSession = {
  id: 'sess-1',
  account_id: 1,
  workshop_type: 'rapid_reaction',
  stage: 'review',
  status: 'review',
  trigger: 'manual',
  input: { topic: 'Tema' },
  substeps: [
    {
      id: 10,
      session_id: 'sess-1',
      step_key: 'piece',
      position: 3,
      status: 'done',
      payload: { format: 'post', angle: 'Ángulo', caption: 'Texto', piece: { title: 'Ángulo' } },
      decision_ids: [],
      created_at: '2026-10-26T10:00:03Z',
    },
  ],
  review_comments: [],
  metadata: {},
  created_at: '2026-10-26T10:00:00Z',
  updated_at: '2026-10-26T10:02:00Z',
};

describe('Sala de Revisión — editor sin formato Story (specs/zonas-seguras)', () => {
  test('al editar una pieza se ofrecen Post, Reel y Carrusel, pero no Story', async () => {
    render(<ReviewRoom session={session} accountId={1} onSavePiece={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: 'Editar' }));
    await screen.findByRole('option', { name: /Gancho prueba/i });

    expect(screen.getByRole('button', { name: /^Carrusel$/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Story$/i })).not.toBeInTheDocument();
  });
});
