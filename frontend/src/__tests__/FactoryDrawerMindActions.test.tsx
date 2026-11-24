import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { workshopsApi } from '../api/workshops';
import type { WorkshopHubItem, WorkshopSession } from '../types';
import type { DecisionSummary } from '../components/studio/mind/types';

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
  FabricationZone: ({
    onOpenDrawer,
    session,
  }: {
    onOpenDrawer?: (substepId?: number, decisionId?: number) => void;
    session?: WorkshopSession;
  }) => (
    <div data-testid="fabrication-zone">
      <span>Zona de Fabricación</span>
      <button
        type="button"
        onClick={() => {
          const sub = session?.substeps?.find((s) => s.step_key === 'story');
          onOpenDrawer?.(sub?.id, sub?.decision_ids?.[0]);
        }}
      >
        Ver razón story
      </button>
    </div>
  ),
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

describe('FactoryDrawerMindActions (AD-17 / spec: Fallo, Ver la razón, Corregir y regenerar, Regenerar con borradores)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(workshopsApi.getMind).mockResolvedValue({});
    vi.mocked(workshopsApi.listRules).mockResolvedValue([]);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValue({ data: [], meta: { total: 0, limit: 20 } });
  });

  test('un fallo de Stories en el paso story con otro mensaje se muestra tal cual en Mente (ni "angles" ni "Error de conexión con Gemini") y ofrece "Reintentar", que reejecuta el paso fallido', async () => {
    const failedSession: WorkshopSession = {
      id: 'sess-stories-fail',
      account_id: 1,
      workshop_type: 'daily_stories',
      stage: 'fabrication',
      status: 'failed',
      trigger: 'manual',
      input: { topic: 'Historias de producto' },
      substeps: [
        { id: 10, session_id: 'sess-stories-fail', step_key: 'context', position: 1, status: 'done', payload: {}, decision_ids: [100], created_at: '' },
        { id: 11, session_id: 'sess-stories-fail', step_key: 'story', position: 2, status: 'failed', payload: {}, decision_ids: [101], created_at: '' },
        { id: 12, session_id: 'sess-stories-fail', step_key: 'control', position: 3, status: 'pending', payload: {}, decision_ids: [], created_at: '' },
      ],
      metadata: {
        failure: {
          step_key: 'story',
          position: 2,
          total: 3,
          message: 'Timeout generando la historia 2 en Stories',
        },
      },
      created_at: '2026-10-26T10:00:00Z',
      updated_at: '2026-10-26T10:01:00Z',
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(failedSession);
    vi.mocked(workshopsApi.runSubstep).mockResolvedValue({
      id: 11,
      session_id: 'sess-stories-fail',
      step_key: 'story',
      position: 2,
      status: 'running',
      payload: {},
      decision_ids: [],
      created_at: '',
    });

    const item: WorkshopHubItem = {
      workshop_type: 'daily_stories',
      state: 'failed',
      session_id: 'sess-stories-fail',
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    };

    render(
      <FactoryDrawer
        item={item}
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
      />
    );

    const verFalloBtns = await screen.findAllByRole('button', { name: /ver qué falló/i });
    fireEvent.click(verFalloBtns[0]);

    // En Mente debe mostrar el mensaje tal cual
    await waitFor(() => {
      expect(screen.getByText('Timeout generando la historia 2 en Stories')).toBeInTheDocument();
    });

    // Ni "angles" ni el mensaje fijo genérico
    expect(screen.queryByText(/Error de conexión con Gemini/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/^angles$/i)).not.toBeInTheDocument();

    // Ofrece "Reintentar" y reejecuta el paso fallido ('story')
    const retryBtn = screen.getByRole('button', { name: /reintentar/i });
    expect(retryBtn).toBeInTheDocument();

    fireEvent.click(retryBtn);

    await waitFor(() => {
      expect(workshopsApi.runSubstep).toHaveBeenCalledWith(
        'sess-stories-fail',
        'story',
        expect.anything()
      );
    });

    expect(workshopsApi.runSubstep).not.toHaveBeenCalledWith(
      expect.anything(),
      'angles',
      expect.anything()
    );
  });

  test('"Regenerar esta pieza" tras corregir llama a runSubstep con el step_key (y slot si lo hay) de la decisión seleccionada y la corrección como custom_instructions, nunca angles fijo', async () => {
    const session: WorkshopSession = {
      id: 'sess-stories-2',
      account_id: 1,
      workshop_type: 'daily_stories',
      stage: 'fabrication',
      status: 'running',
      trigger: 'manual',
      input: {},
      substeps: [
        { id: 20, session_id: 'sess-stories-2', step_key: 'context', position: 1, status: 'done', payload: {}, decision_ids: [200], created_at: '' },
        { id: 21, session_id: 'sess-stories-2', step_key: 'story', position: 2, status: 'done', payload: {}, decision_ids: [201], created_at: '' },
      ],
      metadata: {},
      created_at: '2026-10-26T10:00:00Z',
      updated_at: '2026-10-26T10:01:00Z',
    };

    const mockDecisions: DecisionSummary[] = [
      {
        id: 201,
        decision_type: 'story_hook',
        confidence_score: 0.9,
        applied_rule_labels: ['Tono dinámico'],
        rationale: 'Apertura con pregunta',
        status: 'active',
        created_at: '2026-10-26T10:00:00Z',
        tool_args: { step_key: 'story', slot_index: 1 },
        substep_id: 21,
      },
    ];

    vi.mocked(workshopsApi.getSession).mockResolvedValue(session);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValue({
      data: mockDecisions as never,
      meta: { total: 1, limit: 20 },
    });
    vi.mocked(workshopsApi.overrideDecision).mockResolvedValue({
      overridden: true,
      learned_rule: 'los ganchos de stories más cortos',
    });
    vi.mocked(workshopsApi.runSubstep).mockResolvedValue({
      id: 21,
      session_id: 'sess-stories-2',
      step_key: 'story',
      position: 2,
      status: 'running',
      payload: {},
      decision_ids: [201],
      created_at: '',
    });

    const item: WorkshopHubItem = {
      workshop_type: 'daily_stories',
      state: 'working',
      session_id: 'sess-stories-2',
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    };

    render(
      <FactoryDrawer
        item={item}
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
      />
    );

    // Accede a "Ver razón" de la pieza/paso story (Scenario: Ver la razón)
    const verRazonBtn = await screen.findByRole('button', { name: /ver razón story/i });
    fireEvent.click(verRazonBtn);

    // Escribe la corrección y envía (Scenario: Corregir y regenerar)
    // «Ver razón» deja la decisión a la vista con su «Ver por qué» abierto; desde ahí se abre el visor para corregir
    fireEvent.click(await screen.findByRole('button', { name: /esto no era lo esperado/i }));
    const input = await screen.findByPlaceholderText(/escribe qué corregir/i);
    fireEvent.change(input, { target: { value: 'los ganchos de stories más cortos' } });

    const correctBtns = screen.getAllByRole('button', { name: /^corregir a Billy$/i });
    fireEvent.click(correctBtns[correctBtns.length - 1]);

    await waitFor(() => {
      expect(workshopsApi.overrideDecision).toHaveBeenCalledWith(
        201,
        expect.objectContaining({
          user_message: 'los ganchos de stories más cortos',
          workshop_type: 'daily_stories',
        })
      );
    });

    // Pulsa "Regenerar esta pieza"
    const regenBtn = await screen.findByRole('button', { name: /regenerar esta pieza/i });
    fireEvent.click(regenBtn);

    // Debe llamar a runSubstep con 'story' y custom_instructions, nunca 'angles' fijo
    await waitFor(() => {
      expect(workshopsApi.runSubstep).toHaveBeenCalledWith(
        'sess-stories-2',
        'story',
        expect.objectContaining({
          custom_instructions: 'los ganchos de stories más cortos',
          slot_index: 1,
        })
      );
    });

    expect(workshopsApi.runSubstep).not.toHaveBeenCalledWith(
      expect.anything(),
      'angles',
      expect.anything()
    );
  });

  test('con metadata.post_ids se avisa antes de regenerar de que se borran los borradores', async () => {
    const sessionWithDrafts: WorkshopSession = {
      id: 'sess-stories-drafts',
      account_id: 1,
      workshop_type: 'daily_stories',
      stage: 'fabrication',
      status: 'running',
      trigger: 'manual',
      input: {},
      substeps: [
        { id: 21, session_id: 'sess-stories-drafts', step_key: 'story', position: 2, status: 'done', payload: {}, decision_ids: [201], created_at: '' },
      ],
      metadata: {
        post_ids: [301, 302],
      },
      created_at: '2026-10-26T10:00:00Z',
      updated_at: '2026-10-26T10:01:00Z',
    };

    const mockDecisions: DecisionSummary[] = [
      {
        id: 201,
        decision_type: 'story_hook',
        confidence_score: 0.9,
        applied_rule_labels: ['Tono dinámico'],
        rationale: 'Apertura con gancho',
        status: 'active',
        created_at: '2026-10-26T10:00:00Z',
        tool_args: { step_key: 'story', slot_index: 0 },
        substep_id: 21,
      },
    ];

    vi.mocked(workshopsApi.getSession).mockResolvedValue(sessionWithDrafts);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValue({
      data: mockDecisions as never,
      meta: { total: 1, limit: 20 },
    });
    vi.mocked(workshopsApi.overrideDecision).mockResolvedValue({
      overridden: true,
      learned_rule: 'más emoción',
    });
    vi.mocked(workshopsApi.runSubstep).mockResolvedValue({
      id: 21,
      session_id: 'sess-stories-drafts',
      step_key: 'story',
      position: 2,
      status: 'running',
      payload: {},
      decision_ids: [201],
      created_at: '',
    });

    const item: WorkshopHubItem = {
      workshop_type: 'daily_stories',
      state: 'working',
      session_id: 'sess-stories-drafts',
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    };

    // Spy on window.confirm in case implementation uses confirm dialog
    const confirmSpy = vi.spyOn(window, 'confirm');

    render(
      <FactoryDrawer
        item={item}
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
      />
    );

    const verRazonBtn = await screen.findByRole('button', { name: /ver razón story/i });
    fireEvent.click(verRazonBtn);

    fireEvent.click(await screen.findByRole('button', { name: /esto no era lo esperado/i }));
    const input = await screen.findByPlaceholderText(/escribe qué corregir/i);
    fireEvent.change(input, { target: { value: 'más emoción' } });

    const correctBtns = screen.getAllByRole('button', { name: /^corregir a Billy$/i });
    fireEvent.click(correctBtns[correctBtns.length - 1]);

    const regenBtn = await screen.findByRole('button', { name: /regenerar esta pieza/i });

    // Caso 1: Si usa confirmación en diálogo nativo y el usuario cancela
    confirmSpy.mockReturnValueOnce(false);
    fireEvent.click(regenBtn);

    // Si la confirmación es por UI inline (alerta/botón de confirmación), debe verse el aviso
    const inlineWarning = screen.queryByText(/borrador.*borra/i);
    if (!confirmSpy.mock.calls.length) {
      // Debe haber aviso inline antes de ejecutar
      expect(inlineWarning).toBeInTheDocument();
      expect(workshopsApi.runSubstep).not.toHaveBeenCalled();

      // Al pulsar confirmar en UI inline, se ejecuta
      const confirmButton = screen.getByRole('button', { name: /sí.*regenerar|confirmar/i });
      fireEvent.click(confirmButton);
      await waitFor(() => {
        expect(workshopsApi.runSubstep).toHaveBeenCalledWith(
          'sess-stories-drafts',
          'story',
          expect.anything()
        );
      });
    } else {
      // Usó window.confirm: al cancelar (false) NO debe haber llamado a runSubstep
      expect(confirmSpy).toHaveBeenCalledWith(expect.stringMatching(/borrador/i));
      expect(workshopsApi.runSubstep).not.toHaveBeenCalled();

      // Caso 2: al aceptar (true), sí ejecuta
      confirmSpy.mockReturnValueOnce(true);
      fireEvent.click(regenBtn);
      await waitFor(() => {
        expect(workshopsApi.runSubstep).toHaveBeenCalledWith(
          'sess-stories-drafts',
          'story',
          expect.anything()
        );
      });
    }

    confirmSpy.mockRestore();
  });
});
