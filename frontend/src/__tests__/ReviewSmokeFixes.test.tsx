import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { SlotCropper } from '../components/studio/SlotCropper';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { DestinationZone } from '../components/studio/zones/DestinationZone';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
import type { WorkshopHubItem, WorkshopSession } from '../types';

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

describe('Review Smoke Fixes Tests (2026-11-13 Smoke Fixes)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  test('la vista previa del recortador carga vía fetch con Authorization y sin token= en la URL', async () => {
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:http://localhost/crop-preview');
    URL.revokeObjectURL = vi.fn();
    localStorage.setItem('authToken', 'token-cropper-xyz');
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      blob: () => Promise.resolve(new Blob(['jpeg'])),
    }) as any;

    try {
      render(
        <SlotCropper
          sessionId="sess-cropper-1"
          postId={101}
          onClose={vi.fn()}
          onCropApplied={vi.fn()}
        />
      );

      const img = screen.getByRole('img', { name: /Vista previa del recorte/i });
      expect(img).toBeInTheDocument();
      await waitFor(() => {
        expect(img.getAttribute('src')).toBe('blob:http://localhost/crop-preview');
      });
      const call = vi.mocked(globalThis.fetch).mock.calls.find(([u]) => String(u).includes('/crop-preview'));
      expect(call).toBeDefined();
      expect(String(call![0])).not.toContain('token=');
      expect((call![1]?.headers as Record<string, string>)?.Authorization).toBe('Bearer token-cropper-xyz');
    } finally {
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
    }
  });

  test('tras "Aplicar recorte" se llama a onReloadSession y, con la sesión recargada sin la incidencia de tamaño, la celda deja de mostrar "Recortar" y baja el número de incidencias', async () => {
    const initialSession: WorkshopSession = {
      id: 'sess-crop-reload',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      metadata: { proposal_id: 'prop-crop-1' },
      substeps: [
        {
          id: 1,
          session_id: 'sess-crop-reload',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              {
                day: 'Monday',
                post_id: 101,
                post_type: 'post',
                caption: 'Foto de feed lunes',
                drive_file_id: 'drive-101',
                image_id: 'drive-101',
                source_drive_id: 'drive-101',
              },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-13T10:00:00Z',
        },
        {
          id: 2,
          session_id: 'sess-crop-reload',
          step_key: 'control',
          position: 4,
          status: 'done',
          payload: {
            pieces: [
              {
                post_id: 101,
                issues: [
                  'La foto no cabe en el feed: recórtala a 4:5',
                  'El caption supera la longitud recomendada',
                ],
              },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-13T10:00:00Z',
        },
      ],
      created_at: '2026-11-13T10:00:00Z',
      updated_at: '2026-11-13T10:00:00Z',
    };

    const reloadedSession: WorkshopSession = {
      ...initialSession,
      substeps: [
        initialSession.substeps![0],
        {
          ...initialSession.substeps![1],
          payload: {
            pieces: [
              {
                post_id: 101,
                issues: [
                  'El caption supera la longitud recomendada',
                ],
              },
            ],
          },
        },
      ],
    };

    vi.mocked(apiClient.post).mockResolvedValueOnce({ media_url: 'https://storage.test/crop-101.jpg' });
    const onReloadSession = vi.fn();

    const { rerender } = render(
      <ReviewRoom
        session={initialSession}
        accountId={1}
        onApprove={vi.fn()}
        onReloadSession={onReloadSession}
      />
    );

    // En la vista de la semana se ven 2 incidencias y el botón Recortar
    expect(screen.getByText('2 incidencias')).toBeInTheDocument();
    const recortarBtn = screen.getByRole('button', { name: /Recortar/i });
    expect(recortarBtn).toBeInTheDocument();

    // Abrir modal de recorte
    fireEvent.click(recortarBtn);
    expect(screen.getByText(/Recortar foto para el feed \(4:5\)/i)).toBeInTheDocument();

    // Aplicar recorte
    const aplicarBtn = screen.getByRole('button', { name: /Aplicar recorte/i });
    fireEvent.click(aplicarBtn);

    await waitFor(() => {
      expect(onReloadSession).toHaveBeenCalled();
    });

    // Con la sesión recargada sin la incidencia de tamaño, la celda baja a 1 incidencia y no muestra Recortar
    rerender(
      <ReviewRoom
        session={reloadedSession}
        accountId={1}
        onApprove={vi.fn()}
        onReloadSession={onReloadSession}
      />
    );

    expect(screen.getByText('1 incidencia')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Recortar/i })).toBeNull();
  });

  test('con FactoryDrawer real: en Fábrica hay "Descartar sesión" en la zona de Fabricación y pide confirmación antes de llamar a discard(); cancelar no descarta; en ninguna estación hay un "Descartar" al pie del cajón', async () => {
    const item: WorkshopHubItem = {
      workshop_type: 'editorial_planner',
      state: 'running',
      session_id: 'sess-fab-test',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    };

    const fabSession: WorkshopSession = {
      id: 'sess-fab-test',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'fabrication',
      status: 'running',
      trigger: 'manual',
      input: {},
      metadata: {},
      substeps: [
        {
          id: 1,
          session_id: 'sess-fab-test',
          step_key: 'plan',
          position: 1,
          status: 'done',
          payload: {},
          decision_ids: [],
          created_at: '2026-11-13T10:00:00Z',
        },
      ],
      created_at: '2026-11-13T10:00:00Z',
      updated_at: '2026-11-13T10:00:00Z',
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(fabSession);
    vi.mocked(workshopsApi.discardWorkshop).mockResolvedValue({ status: 'discarded' });

    render(
      <FactoryDrawer
        item={item}
        station="fabrication"
        onClose={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('Fabricación')).toBeInTheDocument();
    });

    // En ninguna estación hay un "Descartar" al pie del cajón (footer retirado)
    expect(document.querySelector('.factory-drawer__footer')).toBeNull();

    // En la zona de Fabricación hay un botón "Descartar sesión"
    const discardSessionBtn = screen.getByRole('button', { name: /Descartar sesión/i });
    expect(discardSessionBtn).toBeInTheDocument();

    // Pulsar pide confirmación antes de llamar a discard()
    fireEvent.click(discardSessionBtn);
    expect(workshopsApi.discardWorkshop).not.toHaveBeenCalled();

    // Cancelar no descarta
    const cancelBtn = screen.getByRole('button', { name: /Cancelar/i });
    fireEvent.click(cancelBtn);
    expect(workshopsApi.discardWorkshop).not.toHaveBeenCalled();

    // Pulsar y confirmar sí llama a discard()
    fireEvent.click(discardSessionBtn);
    const confirmBtn = screen.getByRole('button', { name: /Confirmar descarte|Sí, descartar|Confirmar/i });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(workshopsApi.discardWorkshop).toHaveBeenCalledWith('sess-fab-test');
    });
  });

  test('"Descartar sesión" de Destino pide confirmación antes de descartar', () => {
    const destSession: WorkshopSession = {
      id: 'sess-dest-test',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'destination',
      status: 'ready',
      trigger: 'manual',
      input: {},
      metadata: {},
      substeps: [],
      created_at: '2026-11-13T10:00:00Z',
      updated_at: '2026-11-13T10:00:00Z',
    };

    const onDiscard = vi.fn();

    render(
      <DestinationZone
        session={destSession}
        onDiscard={onDiscard}
      />
    );

    const discardBtn = screen.getByRole('button', { name: /Descartar sesión/i });
    expect(discardBtn).toBeInTheDocument();

    // Al pulsar pide confirmación y no llama inmediatamente
    fireEvent.click(discardBtn);
    expect(onDiscard).not.toHaveBeenCalled();

    // Cancelar no llama
    const cancelBtn = screen.getByRole('button', { name: /Cancelar/i });
    fireEvent.click(cancelBtn);
    expect(onDiscard).not.toHaveBeenCalled();

    // Confirmar sí llama a onDiscard
    fireEvent.click(discardBtn);
    const confirmBtn = screen.getByRole('button', { name: /Confirmar descarte|Sí, descartar|Confirmar/i });
    fireEvent.click(confirmBtn);
    expect(onDiscard).toHaveBeenCalled();
  });
});
