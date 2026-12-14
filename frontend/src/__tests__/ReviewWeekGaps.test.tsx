import { render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { apiClient } from '../api/client';
import { FabricationZone } from '../components/studio/zones/FabricationZone';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import type { PlanGap, WorkshopSession } from '../types';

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

const TWO_GAPS: PlanGap[] = [
  {
    content_type: 'carousel',
    photos_needed: 3,
    videos_needed: 0,
    photos_available: 1,
    brief: 'Despensa abierta con luz de mañana',
  },
  {
    content_type: 'reel',
    photos_needed: 0,
    videos_needed: 1,
    photos_available: 0,
    brief: 'Manos montando la mesa, 10 s',
  },
];

function buildEditorialReviewSession(gaps: PlanGap[]): WorkshopSession {
  return {
    id: 'sess-review-gaps',
    account_id: 1,
    workshop_type: 'editorial_planner',
    stage: 'review',
    status: 'review',
    trigger: 'manual',
    input: {},
    metadata: { plan_gaps: gaps },
    substeps: [
      {
        id: 1,
        session_id: 'sess-review-gaps',
        step_key: 'plan',
        position: 1,
        status: 'done',
        payload: {
          week_start: '2026-12-21',
          slots: [
            { day: 'Monday', content_type: 'post', topic: 'Especias de invierno', drive_file_id: 'd-1' },
            { day: 'Wednesday', content_type: 'post', topic: 'Mantel de la abuela', drive_file_id: 'd-2' },
            { day: 'Friday', content_type: 'story', topic: 'Vela y servilleta', drive_file_id: 'd-3' },
          ],
          gaps,
        },
        decision_ids: [],
        created_at: '2026-12-14T10:00:00Z',
      },
      {
        id: 2,
        session_id: 'sess-review-gaps',
        step_key: 'produce',
        position: 3,
        status: 'done',
        payload: {
          slots: [
            { day: 'Monday', post_id: 11, post_type: 'post', topic: 'Especias de invierno', caption: 'Caption Post 1', drive_file_id: 'd-1' },
            { day: 'Wednesday', post_id: 12, post_type: 'post', topic: 'Mantel de la abuela', caption: 'Caption Post 2', drive_file_id: 'd-2' },
            { day: 'Friday', post_id: 13, post_type: 'story', topic: 'Vela y servilleta', caption: 'Caption Story 3', drive_file_id: 'd-3', frames: [{ index: 0, text: 'Frame 1' }] },
          ],
        },
        decision_ids: [],
        created_at: '2026-12-14T10:01:00Z',
      },
      {
        id: 3,
        session_id: 'sess-review-gaps',
        step_key: 'control',
        position: 4,
        status: 'done',
        payload: {
          pieces: [
            { post_id: 11, issues: [] },
            { post_id: 12, issues: [] },
            { post_id: 13, issues: [] },
          ],
        },
        decision_ids: [],
        created_at: '2026-12-14T10:02:00Z',
      },
    ],
    review_comments: [],
    created_at: '2026-12-14T10:00:00Z',
    updated_at: '2026-12-14T10:02:00Z',
  };
}

describe('ReviewWeekGaps (Sala de Revisión y Fabricación)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue({});
  });

  test('ReviewRoom con 2 huecos y 3 piezas muestra sección "Huecos sin foto" con 2 tarjetas sin botones y conserva las 3 piezas', async () => {
    const session = buildEditorialReviewSession(TWO_GAPS);
    render(<ReviewRoom session={session} accountId={1} />);

    // Piezas intactas en número y orden
    const cells = screen.getAllByTestId('rvw-cell');
    expect(cells).toHaveLength(3);
    expect(within(cells[0]).getByAltText(/Especias de invierno/i)).toBeInTheDocument();
    expect(within(cells[1]).getByAltText(/Mantel de la abuela/i)).toBeInTheDocument();
    expect(within(cells[2]).getByAltText(/Vela y servilleta/i)).toBeInTheDocument();

    // Sección Huecos sin foto
    const gapsHeading = screen.getByText('Huecos sin foto');
    const gapsSection = (gapsHeading.closest('section, .rvw-gaps, .gaps-sec') ??
      gapsHeading.parentElement?.parentElement ??
      gapsHeading.parentElement) as HTMLElement;
    expect(gapsSection).toBeInTheDocument();

    expect(within(gapsSection).getByText('Falta foto · Carrusel')).toBeInTheDocument();
    expect(within(gapsSection).getByText('Falta vídeo · Reel')).toBeInTheDocument();
    expect(within(gapsSection).getByText('Despensa abierta con luz de mañana')).toBeInTheDocument();
    expect(within(gapsSection).getByText('Manos montando la mesa, 10 s')).toBeInTheDocument();
    expect(within(gapsSection).getAllByText(/Drive/i).length).toBeGreaterThan(0);

    // La sección de huecos no tiene botones de aprobar, programar ni descartar
    expect(within(gapsSection).queryAllByRole('button')).toHaveLength(0);

    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
  });

  test('ReviewRoom sin huecos no muestra la sección "Huecos sin foto"', async () => {
    const session = buildEditorialReviewSession([]);
    render(<ReviewRoom session={session} accountId={1} />);

    expect(screen.getAllByTestId('rvw-cell')).toHaveLength(3);
    expect(screen.queryByText('Huecos sin foto')).not.toBeInTheDocument();
    expect(screen.queryByText(/Falta (foto|vídeo)/i)).not.toBeInTheDocument();

    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
  });

  test('FabricationZone con plan.gaps muestra "Huecos sin foto: 1 carrusel y 1 reel"', () => {
    const session: WorkshopSession = {
      id: 'sess-fab-gaps',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'fabrication',
      status: 'paused',
      trigger: 'manual',
      input: {},
      metadata: { plan_gaps: TWO_GAPS },
      substeps: [
        {
          id: 1,
          session_id: 'sess-fab-gaps',
          step_key: 'plan',
          position: 1,
          status: 'done',
          payload: {
            week_start: '2026-12-21',
            slots: [
              { day: 'Monday', time: '10:00', content_type: 'post', topic: 'Especias', pillar: 'Cocina', drive_file_id: 'd-1' },
            ],
            gaps: TWO_GAPS,
          },
          decision_ids: [],
          created_at: '2026-12-14T10:00:00Z',
        },
        {
          id: 2,
          session_id: 'sess-fab-gaps',
          step_key: 'panel',
          position: 2,
          status: 'review',
          payload: {
            slots: [
              { day: 'Monday', time: '10:00', content_type: 'post', topic: 'Especias', pillar: 'Cocina', drive_file_id: 'd-1', panel: { score: 8 } },
            ],
          },
          decision_ids: [],
          created_at: '2026-12-14T10:01:00Z',
        },
      ],
      created_at: '2026-12-14T10:00:00Z',
      updated_at: '2026-12-14T10:01:00Z',
    };

    render(<FabricationZone session={session} onContinue={vi.fn()} />);

    expect(screen.getByText('Huecos sin foto: 1 carrusel y 1 reel')).toBeInTheDocument();
  });
});
