import { render, screen, fireEvent } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { workshopsApi } from '../api/workshops';
import type { WorkshopHubItem, WorkshopSession } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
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
    listMindDecisions: vi.fn(),
    getMind: vi.fn(),
    listRules: vi.fn(),
    overrideDecision: vi.fn(),
    revertAutoTuning: vi.fn(),
  },
}));

vi.mock('../components/studio/zones/InputZone', () => ({
  InputZone: () => <div data-testid="input-zone">Zona de Entrada</div>,
}));

vi.mock('../components/studio/zones/FabricationZone', () => ({
  FabricationZone: () => <div data-testid="fabrication-zone">Zona de Fabricación</div>,
}));

vi.mock('../components/studio/zones/ReviewRoom', () => ({
  ReviewRoom: () => <div data-testid="review-room">Sala de Revisión</div>,
}));

vi.mock('../components/studio/zones/DestinationZone', () => ({
  DestinationZone: () => <div data-testid="destination-zone">Zona de Destino</div>,
}));

class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof ResizeObserverMock }).ResizeObserver = ResizeObserverMock;

describe('FactoryDrawer: fallo por Drive desconectado', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(workshopsApi.getMind).mockResolvedValue({});
    vi.mocked(workshopsApi.listRules).mockResolvedValue([]);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValue({ data: [], meta: { total: 0, limit: 20 } });
  });

  test('el botón junto al aviso lleva a /settings, donde se conecta Drive', async () => {
    const assign = vi.fn();
    vi.stubGlobal('location', { ...window.location, assign });
    vi.mocked(workshopsApi.getSession).mockResolvedValue({
      id: 'sess-drive',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'fabrication',
      status: 'failed',
      trigger: 'manual',
      input: {},
      substeps: [],
      metadata: {
        failure: {
          step_key: 'plan',
          code: 'drive_disconnected',
          message: 'Drive está desconectado.',
        },
      },
      created_at: '2026-11-10T10:00:00Z',
      updated_at: '2026-11-10T10:01:00Z',
    } as WorkshopSession);
    const item: WorkshopHubItem = {
      workshop_type: 'editorial_planner',
      state: 'failed',
      session_id: 'sess-drive',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    };

    render(<FactoryDrawer item={item} onClose={vi.fn()} onOpenLine={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: /conectar drive/i }));

    expect(assign).toHaveBeenCalledWith('/settings');
    vi.unstubAllGlobals();
  });
});
