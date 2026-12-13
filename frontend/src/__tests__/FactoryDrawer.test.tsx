import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { workshopsApi } from '../api/workshops';
import type { WorkshopHubItem, WorkshopSession } from '../types';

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

vi.mock('../components/studio/zones/InputZone', () => ({
  InputZone: ({ onStart, isLoading }: { onStart?: (data: { topic: string }) => void; isLoading?: boolean }) => (
    <div data-testid="input-zone">
      <span>Zona de Entrada</span>
      <button type="button" onClick={() => onStart?.({ topic: 'Tema' })} disabled={isLoading}>
        Comenzar Fabricación
      </button>
    </div>
  ),
}));

vi.mock('../components/studio/zones/FabricationZone', () => ({
  FabricationZone: ({
    onContinue,
    onDiscard,
  }: {
    onContinue?: (data: { chosen_angle: number }) => void;
    onDiscard?: () => void;
  }) => (
    <div data-testid="fabrication-zone">
      <span>Zona de Fabricación</span>
      <button type="button" onClick={() => onContinue?.({ chosen_angle: 1 })}>
        Continuar
      </button>
      {onDiscard && (
        <button type="button" onClick={onDiscard}>
          Descartar sesión
        </button>
      )}
    </div>
  ),
}));

vi.mock('../components/studio/zones/ReviewRoom', () => ({
  ReviewRoom: ({ onApprove }: { onApprove?: () => void }) => (
    <div data-testid="review-room">
      <span>Sala de Revisión</span>
      <button type="button" onClick={onApprove}>
        Aprobar
      </button>
    </div>
  ),
}));

vi.mock('../components/studio/zones/DestinationZone', () => ({
  DestinationZone: ({ onDispatch, onChain }: { onDispatch?: (action: string) => void; onChain?: (type: string, pieceIndex: number) => void }) => (
    <div data-testid="destination-zone">
      <span>Zona de Destino</span>
      <button type="button" onClick={() => onDispatch?.('save_draft')}>
        Guardar en almacén
      </button>
      <button type="button" onClick={() => onChain?.('repurposing_evergreen', 0)}>
        Encadenar
      </button>
    </div>
  ),
}));

const idleStories: WorkshopHubItem = {
  workshop_type: 'daily_stories',
  state: 'idle',
  session_id: null,
  queue_count: 0,
  stored_count: 2,
  autorun: true,
  schedule: { freq: 'daily', day: 0, hour: 7, timezone: 'UTC' },
};

describe('FactoryDrawer', () => {
  beforeEach(() => vi.clearAllMocks());

  test('cerrado no pinta contenido', () => {
    render(<FactoryDrawer item={null} onClose={vi.fn()} onOpenLine={vi.fn()} />);
    expect(screen.queryByText('Ahora')).not.toBeInTheDocument();
  });

  test('fábrica en espera: próxima ejecución, stepper de sus subpasos y nada pendiente', () => {
    render(<FactoryDrawer item={idleStories} onClose={vi.fn()} onOpenLine={vi.fn()} />);

    expect(screen.getByRole('heading', { name: 'Stories Diarias' })).toBeInTheDocument();
    expect(screen.getByText('En espera')).toBeInTheDocument();
    expect(screen.getByText('Cada día a las 07:00 · 2 piezas en el almacén')).toBeInTheDocument();
    expect(screen.getAllByRole('listitem').map((li) => li.textContent)).toEqual(['Contexto', 'Secuencia', 'Control', 'Revisión']);
    // Etiquetas recortadas con elipsis: el texto completo queda en el tooltip
    expect(screen.getByText('Secuencia')).toHaveAttribute('title', 'Secuencia');
    expect(screen.getByText('Nada pendiente · avanza sola')).toBeInTheDocument();
    expect(workshopsApi.getSession).not.toHaveBeenCalled();
  });

  test('pestañas de fase: muestra Entrada, Fábrica, Revisión y Destino con la activa marcada y permite cambiar', () => {
    const onStationChange = vi.fn();
    render(
      <FactoryDrawer
        item={idleStories}
        station="input"
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
        onStationChange={onStationChange}
      />
    );

    const tabs = screen.getByRole('tablist', { name: /fases de la fábrica/i });
    expect(tabs).toBeInTheDocument();

    const inputTab = screen.getByRole('tab', { name: /entrada/i });
    const fabTab = screen.getByRole('tab', { name: /fábrica/i });
    const reviewTab = screen.getByRole('tab', { name: /revisión/i });
    const destTab = screen.getByRole('tab', { name: /destino/i });

    expect(inputTab).toHaveAttribute('aria-selected', 'true');
    expect(fabTab).toHaveAttribute('aria-selected', 'false');
    expect(destTab).toHaveAttribute('aria-selected', 'false');

    fireEvent.click(reviewTab);
    expect(onStationChange).toHaveBeenCalledWith('review');
  });

  test('cada fase pinta su zona: Entrada con Comenzar, Fábrica con subpasos y Continuar en puerta, Revisión con Sala y panel ancho, Destino con opciones', async () => {
    const sessionWithGate: WorkshopSession = {
      id: 'sess-gate-1',
      account_id: 1,
      workshop_type: 'rapid_reaction',
      stage: 'fabrication',
      status: 'paused',
      trigger: 'manual',
      input: { topic: 'Tema' },
      substeps: [
        { id: 1, session_id: 'sess-gate-1', step_key: 'extract', position: 1, status: 'done', payload: {}, decision_ids: [], created_at: '' },
        { id: 2, session_id: 'sess-gate-1', step_key: 'angles', position: 2, status: 'review', payload: {}, decision_ids: [], created_at: '' },
      ],
      metadata: {
        gate: { step_key: 'angles', position: 2, reason: 'Decide el ángulo' },
      },
      created_at: '',
      updated_at: '',
    };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(sessionWithGate);

    const item: WorkshopHubItem = {
      workshop_type: 'rapid_reaction',
      state: 'needs_review',
      session_id: 'sess-gate-1',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    };

    // 1. Fase Entrada
    const { rerender } = render(
      <FactoryDrawer item={item} station="input" onClose={vi.fn()} onOpenLine={vi.fn()} />
    );
    expect(screen.getByTestId('input-zone')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Comenzar Fabricación' })).toBeInTheDocument();

    // 2. Fase Fábrica
    rerender(<FactoryDrawer item={item} station="fabrication" onClose={vi.fn()} onOpenLine={vi.fn()} />);
    await waitFor(() => expect(screen.getByTestId('fabrication-zone')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: 'Continuar' })).toBeInTheDocument();

    // 3. Fase Revisión (panel ancho min(1100px, 72vw))
    rerender(<FactoryDrawer item={item} station="review" onClose={vi.fn()} onOpenLine={vi.fn()} />);
    expect(screen.getByTestId('review-room')).toBeInTheDocument();
    const aside = screen.getByRole('dialog', { name: /fábrica reacción rápida/i });
    expect(aside).toHaveClass('factory-drawer--wide');

    // 4. Fase Destino
    rerender(<FactoryDrawer item={item} station="destination" onClose={vi.fn()} onOpenLine={vi.fn()} />);
    expect(screen.getByTestId('destination-zone')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Guardar en almacén' })).toBeInTheDocument();
  });

  test('¿Tienes algo que hacer?: "Sí: 1 pieza para revisar" con botón "Ver" lleva a Revisión', async () => {
    const session: WorkshopSession = {
      id: 'sess-1',
      account_id: 1,
      workshop_type: 'rapid_reaction',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: { topic: 'Tema' },
      substeps: [],
      metadata: {},
      created_at: '2026-10-26T10:00:00Z',
      updated_at: '2026-10-26T10:00:00Z',
    };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(session);
    const onStationChange = vi.fn();
    const item: WorkshopHubItem = {
      workshop_type: 'rapid_reaction',
      state: 'needs_review',
      session_id: 'sess-1',
      summary: 'Revisa la pieza',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    };

    render(
      <FactoryDrawer
        item={item}
        station="input"
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
        onStationChange={onStationChange}
      />
    );

    await waitFor(() =>
      expect(screen.getByText('Sí: 1 pieza para revisar')).toBeInTheDocument()
    );

    const verBtn = screen.getByRole('button', { name: 'Ver' });
    fireEvent.click(verBtn);
    expect(onStationChange).toHaveBeenCalledWith('review');
  });

  test('"Ver más" despliega ENTRA → SALE y DETALLE en pares clave/valor', async () => {
    const session: WorkshopSession = {
      id: 'sess-detail-1',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'fabrication',
      status: 'running',
      trigger: 'manual',
      input: {},
      substeps: [],
      metadata: {},
      created_at: '2026-10-26T10:00:00Z',
      updated_at: '2026-10-26T10:05:00Z',
    };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(session);

    const item: WorkshopHubItem = {
      workshop_type: 'editorial_planner',
      state: 'working',
      session_id: 'sess-detail-1',
      queue_count: 0,
      stored_count: 3,
      autorun: false,
    };

    render(<FactoryDrawer item={item} station="input" onClose={vi.fn()} onOpenLine={vi.fn()} />);

    await waitFor(() => expect(workshopsApi.getSession).toHaveBeenCalled());

    // Antes de desplegar no se ve el detalle
    expect(screen.queryByText(/Cómo arranca/i)).not.toBeInTheDocument();

    const verMasBtn = screen.getByRole('button', { name: /Ver más/i });
    fireEvent.click(verMasBtn);

    // Despliega ENTRA -> SALE
    expect(screen.getByText(/3 en almacén/i)).toBeInTheDocument();
    // Despliega DETALLE
    expect(screen.getByText('Cómo arranca')).toBeInTheDocument();
    expect(screen.getByText('Última actividad')).toBeInTheDocument();
  });

  test('sesión con fallo muestra la línea roja de aviso en AHORA', async () => {
    const failedSession: WorkshopSession = {
      id: 'sess-fail-1',
      account_id: 1,
      workshop_type: 'daily_stories',
      stage: 'fabrication',
      status: 'failed',
      trigger: 'manual',
      input: {},
      substeps: [],
      metadata: {
        failure: {
          step_key: 'story',
          position: 2,
          total: 3,
          message: 'Error en la llamada a Gemini Flash',
        },
      },
      created_at: '2026-10-26T10:00:00Z',
      updated_at: '2026-10-26T10:01:00Z',
    };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(failedSession);

    const item: WorkshopHubItem = {
      workshop_type: 'daily_stories',
      state: 'failed',
      session_id: 'sess-fail-1',
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    };

    render(<FactoryDrawer item={item} station="fabrication" onClose={vi.fn()} onOpenLine={vi.fn()} />);

    await waitFor(() =>
      expect(screen.getByText(/algo falló|Falló hace/i)).toBeInTheDocument()
    );
    expect(screen.getByText(/Secuencia/i)).toBeInTheDocument();
  });

  test('la zona de Fabricación recibe "Descartar sesión" solo con sesión no cerrada y llama a discardWorkshop; no hay "Descartar" al pie', async () => {
    const activeSession: WorkshopSession = {
      id: 'sess-active-1',
      account_id: 1,
      workshop_type: 'rapid_reaction',
      stage: 'fabrication',
      status: 'paused',
      trigger: 'manual',
      input: {},
      substeps: [],
      metadata: {},
      created_at: '',
      updated_at: '',
    };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(activeSession);
    vi.mocked(workshopsApi.discardWorkshop).mockResolvedValue({ status: 'discarded' });

    const item: WorkshopHubItem = {
      workshop_type: 'rapid_reaction',
      state: 'needs_review',
      session_id: 'sess-active-1',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    };

    const { rerender } = render(
      <FactoryDrawer item={item} station="fabrication" onClose={vi.fn()} onOpenLine={vi.fn()} />
    );

    const discardBtn = await screen.findByRole('button', { name: 'Descartar sesión' });
    expect(discardBtn).toBeInTheDocument();

    expect(screen.queryByRole('button', { name: 'Descartar' })).not.toBeInTheDocument();

    fireEvent.click(discardBtn);
    await waitFor(() => expect(workshopsApi.discardWorkshop).toHaveBeenCalledWith('sess-active-1'));

    // Con sesión cerrada (stored, dispatched, discarded) no debe aparecer el botón
    const closedSession: WorkshopSession = { ...activeSession, status: 'stored' };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(closedSession);

    rerender(
      <FactoryDrawer
        item={{ ...item, state: 'stored' }}
        station="destination"
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
      />
    );

    await waitFor(() =>
      expect(screen.queryByRole('button', { name: /^Descartar/ })).not.toBeInTheDocument()
    );
  });
});
