import { render, screen, waitFor } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import { FabricationZone } from '../components/studio/zones/FabricationZone';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import { apiClient } from '../api/client';
import * as studioLabels from '../components/studio/studioLabels';
import type { WorkshopSession } from '../types';

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn().mockResolvedValue({}),
    putForm: vi.fn(),
    delete: vi.fn(),
    getUrl: (path: string) => path,
  },
}));

vi.mock('../components/studio/PieceEditor', () => ({
  default: () => <div data-testid="piece-editor">Editor</div>,
}));

vi.mock('../components/studio/StorySequence', () => ({
  default: () => <div data-testid="story-sequence">StorySequence</div>,
}));

describe('Plan Candidate Thumbnails and Review Labels', () => {
  const editorialSessionPlan: WorkshopSession = {
    id: 'sess-plan-thumbs',
    workshop_type: 'editorial_planner',
    status: 'paused',
    stage: 'fabrication',
    account_id: 1,
    trigger: 'manual',
    input: {},
    substeps: [
      {
        id: 1,
        session_id: 'sess-plan-thumbs',
        step_key: 'plan',
        position: 1,
        status: 'review',
        payload: {
          slots: [
            {
              day: 'Lunes',
              time: '10:00',
              content_type: 'post',
              topic: 'Novedad de producto',
              drive_file_id: 'drive-candidate-thumb-1',
            },
          ],
        },
        decision_ids: [],
        created_at: '2026-11-10T10:00:00Z',
      },
    ],
    review_comments: [],
    metadata: {},
    created_at: '2026-11-10T10:00:00Z',
    updated_at: '2026-11-10T10:00:00Z',
  };

  test('el editor del plan muestra la miniatura de la foto candidata de cada slot', async () => {
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    const origFetch = globalThis.fetch;
    URL.createObjectURL = vi.fn(() => 'blob:http://localhost/plan-thumb');
    URL.revokeObjectURL = vi.fn();
    localStorage.setItem('authToken', 'tok-plan');
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      blob: () => Promise.resolve(new Blob(['img'])),
    }) as any;

    try {
      render(<FabricationZone session={editorialSessionPlan} onContinue={vi.fn()} />);

      // Comprueba que existe una miniatura/imagen para la foto candidata y carga vía fetch autenticado sin token=
      const candidateImg = screen.getByRole('img', { name: /Miniatura foto candidata drive-candidate-thumb-1|Foto candidata/i });
      expect(candidateImg).toBeInTheDocument();
      await waitFor(() => {
        expect(candidateImg).toHaveAttribute('src', 'blob:http://localhost/plan-thumb');
      });
      const call = vi.mocked(globalThis.fetch).mock.calls.find(([u]) => String(u).includes('drive-candidate-thumb-1'));
      expect(call).toBeDefined();
      expect(String(call![0])).not.toContain('token=');
      expect((call![1]?.headers as Record<string, string>)?.Authorization).toBe('Bearer tok-plan');
    } finally {
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
      globalThis.fetch = origFetch;
      localStorage.removeItem('authToken');
    }
  });

  test('concordancia de incidencias en studioLabels: 1 incidencia vs 3 incidencias', () => {
    // La función pluralize o issuesLabel debe exportarse en studioLabels
    const formatIssues = studioLabels.issuesLabel;
    expect(typeof formatIssues).toBe('function');

    expect(formatIssues(1)).toBe('1 incidencia');
    expect(formatIssues(3)).toBe('3 incidencias');
    expect(formatIssues(0)).toMatch(/0 incidencias|sin incidencias/i);
  });

  test('en la Sala de Revisión, el distintivo muestra "1 incidencia" sin el "(s)"', async () => {
    const sessionWith1Issue: WorkshopSession = {
      id: 'sess-1-issue',
      workshop_type: 'editorial_planner',
      status: 'review',
      stage: 'review',
      account_id: 1,
      trigger: 'manual',
      input: {},
      substeps: [
        {
          id: 1,
          session_id: 'sess-1-issue',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              { day: 'Monday', post_id: 101, post_type: 'post', caption: 'Test 1 issue', drive_file_id: 'd1' },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-10T10:00:00Z',
        },
        {
          id: 2,
          session_id: 'sess-1-issue',
          step_key: 'control',
          position: 4,
          status: 'done',
          payload: {
            pieces: [
              { post_id: 101, issues: ['Incidencia única de prueba'] },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-10T10:00:05Z',
        },
      ],
      review_comments: [],
      metadata: {},
      created_at: '2026-11-10T10:00:00Z',
      updated_at: '2026-11-10T10:00:00Z',
    };

    render(<ReviewRoom session={sessionWith1Issue} accountId={1} />);

    expect(screen.getByText('1 incidencia')).toBeInTheDocument();
    expect(screen.queryByText('1 incidencia(s)')).toBeNull();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/101'));
  });

  test('formato de días de la semana en español con fecha con Intl.DateTimeFormat', () => {
    const formatSpanishDate = studioLabels.formatSpanishDayDate;
    expect(typeof formatSpanishDate).toBe('function');

    // Ejemplo: 2026-11-16 (Lunes)
    const formatted = formatSpanishDate('2026-11-16', 'Europe/Madrid');
    // Debe incluir día de la semana en español ("lunes" o "Lun") y fecha/mes ("16", "nov")
    expect(formatted.toLowerCase()).toMatch(/lun.*16.*nov/);
  });
});
