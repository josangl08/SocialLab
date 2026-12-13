import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
import type { WorkshopHubItem, WorkshopSession, WorkshopSubstep } from '../types';

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    putForm: vi.fn(),
    delete: vi.fn(),
    getUrl: (path: string) => path,
  },
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    getSession: vi.fn(),
    startWorkshop: vi.fn(),
    continueWorkshop: vi.fn(),
    runSubstep: vi.fn(),
    patchSubstep: vi.fn(),
    createReviewComment: vi.fn(),
    dispatchWorkshop: vi.fn(),
    chainToWorkshop: vi.fn(),
    discardWorkshop: vi.fn(),
  },
}));

vi.mock('../components/studio/PieceEditor', () => ({
  default: () => <div data-testid="piece-editor">Editor</div>,
}));

vi.mock('../components/studio/StorySequence', () => ({
  default: () => <div data-testid="story-sequence">StorySequence</div>,
}));

const SESSION_ID = 'sess-smoke-2';

function substeps(slots: Record<string, unknown>[]): WorkshopSubstep[] {
  return [
    {
      id: 1,
      session_id: SESSION_ID,
      step_key: 'panel',
      position: 2,
      status: 'done',
      payload: {
        // Forma real del paso Panel: `votes` con `persona`, `score` y `comment`
        slots: [
          {
            drive_file_id: 'drive-601',
            panel: {
              score: 5.7,
              votes: [
                { persona: 'Leo', score: 3, comment: 'Pasaría de largo' },
                { persona: 'Clara', score: 8, comment: 'Lo guardaría' },
              ],
            },
          },
          { drive_file_id: 'drive-602', panel: { score: 7, votes: [{ persona: 'Mateo', score: 7, comment: 'Me para' }] } },
        ],
      },
      decision_ids: [],
      created_at: '2026-11-13T10:00:00Z',
    },
    {
      id: 2,
      session_id: SESSION_ID,
      step_key: 'produce',
      position: 3,
      status: 'done',
      payload: { slots },
      decision_ids: [],
      created_at: '2026-11-13T10:00:00Z',
    },
    {
      id: 3,
      session_id: SESSION_ID,
      step_key: 'control',
      position: 4,
      status: 'done',
      payload: {
        pieces: slots.map((s) => ({ post_id: s.post_id, issues: ['La foto no cabe en el feed: recórtala a 4:5'] })),
      },
      decision_ids: [],
      created_at: '2026-11-13T10:00:05Z',
    },
  ];
}

const SLOT_601 = {
  day: 'Monday', post_id: 601, post_type: 'post', caption: 'Pieza 601',
  image_id: 'drive-601', drive_file_id: 'drive-601', theme: 'Tema 601',
};
const SLOT_602 = {
  day: 'Tuesday', post_id: 602, post_type: 'post', caption: 'Pieza 602',
  image_id: 'drive-602', drive_file_id: 'drive-602', theme: 'Tema 602',
};

function session(slots: Record<string, unknown>[], issues: string[]): WorkshopSession {
  return {
    id: SESSION_ID,
    account_id: 1,
    workshop_type: 'editorial_planner',
    stage: 'review',
    status: 'review',
    trigger: 'manual',
    input: {},
    substeps: substeps(slots),
    review_comments: [],
    metadata: { proposal_id: 'prop-smoke-2', review_issues: issues },
    created_at: '2026-11-13T10:00:00Z',
    updated_at: '2026-11-13T10:00:00Z',
  };
}

describe('Corrección del smoke 2026-11-13 (3)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue({});
  });

  test('descartar una pieza en la Revisión refresca también la Planta (el resumen del cajón baja sin recargar)', async () => {
    const item: WorkshopHubItem = {
      workshop_type: 'editorial_planner',
      state: 'needs_review',
      session_id: SESSION_ID,
      summary: '2 incidencias',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    };
    let current = session([SLOT_601, SLOT_602], ['Post 601: x', 'Post 602: y']);
    vi.mocked(workshopsApi.getSession).mockImplementation(async () => current);
    vi.mocked(apiClient.delete).mockImplementation(async () => {
      current = session([SLOT_602], ['Post 602: y']);
      return { remaining_slots: 1 };
    });
    const onReloadHub = vi.fn();

    render(<FactoryDrawer item={item} station="review" onClose={vi.fn()} onReloadHub={onReloadHub} />);

    await waitFor(() => expect(screen.getByText('Pieza 601')).toBeInTheDocument());
    onReloadHub.mockClear();

    fireEvent.click(screen.getByRole('button', { name: /Descartar pieza/i }));
    fireEvent.click(screen.getByRole('button', { name: /Confirmar descarte/i }));

    await waitFor(() => expect(screen.getByText('Pieza 602')).toBeInTheDocument());
    expect(onReloadHub).toHaveBeenCalled();
  });

  test('la opinión del panel con la forma real (`votes` con `persona`) se ve plegada como "Panel N/10" con "Ver opiniones"', async () => {
    render(<ReviewRoom session={session([SLOT_601, SLOT_602], [])} accountId={1} />);

    expect(screen.getByText('Panel 5.7/10')).toBeInTheDocument();
    expect(screen.queryByText(/Pasaría de largo/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Ver opiniones' }));

    expect(screen.getByText(/Pasaría de largo/)).toBeInTheDocument();
    expect(screen.getByText(/Leo/)).toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/602'));
  });

  test('una pieza sin día se titula "Pieza N", nunca "Slot N"', async () => {
    const noDay = { ...SLOT_601, day: undefined };
    render(<ReviewRoom session={session([noDay], [])} accountId={1} />);

    expect(screen.getByRole('heading', { name: /^Pieza 1 · / })).toBeInTheDocument();
    expect(screen.queryByText(/Slot 1/)).not.toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/601'));
  });
});
