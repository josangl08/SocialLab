import { render, screen, waitFor } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import { apiClient } from '../api/client';

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn().mockResolvedValue({}),
    putForm: vi.fn(),
    delete: vi.fn(),
    getUrl: (path: string) => path,
  },
}));

vi.mock('../components/studio/PieceEditor', () => ({
  default: ({ caption, saveActions }: { caption?: string; saveActions?: React.ReactNode }) => (
    <div data-testid="piece-editor">
      <span>Editor de Pieza: {caption}</span>
      {saveActions}
    </div>
  ),
}));

vi.mock('../components/studio/StorySequence', () => ({
  default: ({ sequence }: { sequence: unknown[] }) => (
    <div data-testid="story-sequence">
      <span>Secuencia de Stories ({sequence.length} frames)</span>
    </div>
  ),
}));

import type { WorkshopSession } from '../types';

describe('ScheduleConflictProposal in ReviewRoom (specs/telegram-weekly-card/spec.md)', () => {
  const conflictMessage =
    'Aviso de conflicto en la programación: la cuenta tiene modo fijo en Jueves (1 día), pero el plan prevé 2 publicaciones. Prevalece la configuración manual.';

  const createConflictSession = (conflictText: string | null = conflictMessage): WorkshopSession => ({
    id: 'sess-conflict-review-1',
    account_id: 1,
    workshop_type: 'editorial_planner',
    stage: 'review',
    status: 'review',
    trigger: 'manual',
    input: {},
    metadata: conflictText
      ? {
          schedule_conflict: conflictText,
          schedule_conflict_warning: conflictText,
        }
      : {},
    substeps: [
      {
        id: 101,
        session_id: 'sess-conflict-review-1',
        step_key: 'produce',
        position: 3,
        status: 'done',
        payload: {
          slots: [
            { day: 'Thursday', post_id: 11, post_type: 'post', caption: 'Pieza Jueves' },
            { day: 'Friday', post_id: 12, post_type: 'post', caption: 'Pieza Viernes' },
          ],
        },
        decision_ids: [],
        created_at: '2026-11-15T10:00:00Z',
      },
    ],
    review_comments: [],
    created_at: '2026-11-15T10:00:00Z',
    updated_at: '2026-11-15T10:01:00Z',
  });

  test('la propuesta en Revisión muestra el aviso de conflicto en español cuando existe', async () => {
    const session = createConflictSession(conflictMessage);
    render(<ReviewRoom session={session} accountId={1} />);

    // El aviso de conflicto debe mostrarse en la pantalla de revisión
    expect(screen.getByText(/Aviso de conflicto en la programación/i)).toBeInTheDocument();
    expect(screen.getByText(/Prevalece la configuración manual/i)).toBeInTheDocument();

    // El plan no cambia: ambas piezas siguen estando presentes y visibles
    expect(screen.getByText('Pieza Jueves')).toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/12'));
  });

  test('la propuesta en Revisión no muestra aviso de conflicto cuando no existe', async () => {
    const session = createConflictSession(null);
    render(<ReviewRoom session={session} accountId={1} />);

    expect(screen.queryByText(/Aviso de conflicto en la programación/i)).not.toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/12'));
  });
});
