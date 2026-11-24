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

const failedEditorialItem: WorkshopHubItem = {
  workshop_type: 'editorial_planner',
  state: 'failed',
  session_id: 'sess-drive',
  queue_count: 0,
  stored_count: 0,
  autorun: false,
};

describe('FailureCause (AD-11: causa del fallo y Drive desconectado)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(workshopsApi.getMind).mockResolvedValue({});
    vi.mocked(workshopsApi.listRules).mockResolvedValue([]);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValue({
      data: [],
      meta: { total: 0, limit: 20 },
    });
  });

  test('detecta Drive desconectado por code === "drive_disconnected" aunque cambie el texto del mensaje', async () => {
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
          position: 2,
          total: 5,
          code: 'drive_disconnected',
          message: 'La conexión con la carpeta de fotos ha caducado.',
        },
      },
      created_at: '2026-11-17T10:00:00Z',
      updated_at: '2026-11-17T10:01:00Z',
    } as unknown as WorkshopSession);

    render(<FactoryDrawer item={failedEditorialItem} onClose={vi.fn()} onOpenLine={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: /conectar drive/i }));

    expect(assign).toHaveBeenCalledWith('/settings');
    vi.unstubAllGlobals();
  });

  test('no ofrece Conectar Drive cuando code no es "drive_disconnected" aunque el mensaje empiece por el prefijo antiguo', async () => {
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
          position: 2,
          total: 5,
          code: 'step',
          message: 'Drive está desconectado temporalmente.',
        },
      },
      created_at: '2026-11-17T10:00:00Z',
      updated_at: '2026-11-17T10:01:00Z',
    } as unknown as WorkshopSession);

    render(<FactoryDrawer item={failedEditorialItem} onClose={vi.fn()} onOpenLine={vi.fn()} />);

    await screen.findByText(/sí: un fallo que reintentar/i);
    expect(screen.queryByRole('button', { name: /conectar drive/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^ver$/i })).toBeInTheDocument();
  });

  test('un fallo antiguo sin code no rompe el cajón de la fábrica', async () => {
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
          position: 2,
          total: 5,
          message: 'Hermes no devolvió un plan legible; reintenta',
        },
      },
      created_at: '2026-11-10T10:00:00Z',
      updated_at: '2026-11-10T10:01:00Z',
    } as unknown as WorkshopSession);

    render(<FactoryDrawer item={failedEditorialItem} onClose={vi.fn()} onOpenLine={vi.fn()} />);

    await screen.findByText(/sí: un fallo que reintentar/i);
    expect(screen.queryByRole('button', { name: /conectar drive/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^ver$/i })).toBeInTheDocument();
  });
});
