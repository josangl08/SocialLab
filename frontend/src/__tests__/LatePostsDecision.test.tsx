import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import WeeklyProposalPanel from '../components/planner/WeeklyProposalPanel';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { ApiError } from '../api/client';
import { workshopsApi } from '../api/workshops';
import { useAuth } from '../context/AuthContext';
import type { WorkshopHubItem, WorkshopSession } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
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

vi.mock('../components/studio/zones/InputZone', () => ({
  InputZone: () => <div data-testid="input-zone" />,
}));
vi.mock('../components/studio/zones/FabricationZone', () => ({
  FabricationZone: () => <div data-testid="fabrication-zone" />,
}));
vi.mock('../components/studio/zones/ReviewRoom', () => ({
  ReviewRoom: () => <div data-testid="review-room" />,
}));

function futureIso(daysOffset: number, hour = 19, minute = 0): string {
  const d = new Date(Date.now() + daysOffset * 86_400_000);
  d.setUTCHours(hour, minute, 0, 0);
  return d.toISOString();
}

function pastIso(hoursAgo: number): string {
  return new Date(Date.now() - hoursAgo * 3_600_000).toISOString();
}

function formatDdMmHhMm(date: Date): string {
  const dd = String(date.getUTCDate()).padStart(2, '0');
  const mm = String(date.getUTCMonth() + 1).padStart(2, '0');
  const hh = String(date.getUTCHours()).padStart(2, '0');
  const mi = String(date.getUTCMinutes()).padStart(2, '0');
  return `${dd}/${mm} ${hh}:${mi}`;
}

describe('Bloque de decisiones para publicaciones pasadas (spec + boceto)', () => {
  const mockOnProposalAction = vi.fn();

  const latePost1 = {
    post_id: 1001,
    scheduled_at: pastIso(5),
    suggested_at: futureIso(4, 11, 0),
  };
  const latePost2 = {
    post_id: 1002,
    scheduled_at: pastIso(2),
    suggested_at: futureIso(5, 11, 0),
  };

  const twoLateProposal = {
    id: 'proposal-late-1',
    account_id: '123',
    week_start: '2026-12-07',
    status: 'pending_approval',
    slots: [
      {
        day: 'Monday',
        theme: 'Así se monta un carrusel',
        caption: 'Caption 1',
        post_type: 'reel',
        post_id: 1001,
        image_id: 'file-1',
        scheduled_at: latePost1.scheduled_at,
      },
      {
        day: 'Tuesday',
        theme: '3 errores al elegir portada',
        caption: 'Caption 2',
        post_type: 'carousel',
        post_id: 1002,
        image_id: 'file-2',
        scheduled_at: latePost2.scheduled_at,
      },
      {
        day: 'Friday',
        theme: 'Detrás del taller',
        caption: 'Caption 3',
        post_type: 'post',
        post_id: 1003,
        image_id: 'file-3',
        scheduled_at: futureIso(4, 18, 0),
      },
    ],
  };

  beforeEach(() => {
    vi.clearAllMocks();
    (useAuth as unknown as ReturnType<typeof vi.fn>).mockReturnValue({ token: 'tok-1' });
  });

  function mockPlannerFetch(
    proposals = [twoLateProposal],
    latePosts = [latePost1, latePost2],
    onApprove?: (body: unknown) => Response | Promise<Response>
  ) {
    globalThis.fetch = vi.fn().mockImplementation(async (url: string, options?: RequestInit) => {
      if (url.includes('/api/agent/proposals?') || url.endsWith('/api/agent/proposals')) {
        return new Response(JSON.stringify(proposals), { status: 200 });
      }
      if (url.includes('/approve')) {
        const parsed = options?.body ? JSON.parse(String(options.body)) : {};
        if (!parsed.decisions || parsed.decisions.length === 0) {
          return new Response(
            JSON.stringify({
              detail: 'Hay publicaciones cuya hora ya ha pasado',
              code: 'late_posts',
              posts: latePosts,
            }),
            { status: 409 }
          );
        }
        if (onApprove) return onApprove(parsed);
        return new Response(JSON.stringify({ updated: true, scheduled: 2 }), { status: 200 });
      }
      return new Response(JSON.stringify({}), { status: 200 });
    }) as unknown as typeof fetch;
  }

  test('muestra título, roles ARIA (group + radiogroup), las 4 opciones con apoyo, siguiente hueco visible y contador desactivado', async () => {
    mockPlannerFetch();

    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
        timezone="UTC"
      />
    );

    const approveBtn = await screen.findByRole('button', { name: /Approve all|Aprobar/i });
    fireEvent.click(approveBtn);

    const group = await screen.findByRole('group', { name: /2 publicaciones ya han pasado de hora/i });
    expect(group).toBeInTheDocument();
    // Sin modal: el bloque vive dentro de la tarjeta, no en role="dialog"
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    const radiogroups = within(group).getAllByRole('radiogroup');
    expect(radiogroups).toHaveLength(2);

    // Las 4 opciones con su texto de apoyo en el primer radiogroup
    const rg1 = radiogroups[0];
    const radios1 = within(rg1).getAllByRole('radio');
    expect(radios1).toHaveLength(4);
    expect(within(rg1).getByText(/Omitir/)).toBeInTheDocument();
    expect(within(rg1).getByText(/Borra el borrador/)).toBeInTheDocument();
    expect(within(rg1).getByText(/Siguiente hueco/)).toBeInTheDocument();
    expect(within(rg1).getByText(/Otra fecha/)).toBeInTheDocument();
    expect(within(rg1).getByText(/La eliges tú/)).toBeInTheDocument();
    expect(within(rg1).getByText(/Publicar ahora/)).toBeInTheDocument();
    expect(within(rg1).getByText(/Al aprobar/)).toBeInTheDocument();

    // Siguiente hueco muestra la fecha visible antes de pulsar
    const sugDate = new Date(latePost1.suggested_at);
    const sugDayNum = String(sugDate.getUTCDate());
    const nextBtn = radios1.find((r) => r.textContent?.includes('Siguiente hueco'));
    expect(nextBtn?.textContent).toMatch(new RegExp(`${sugDayNum}|11:00`));

    // Botón Aprobar semana desactivado mientras falten decisiones
    expect(within(group).getByText(/Faltan 2 por decidir/i)).toBeInTheDocument();
    const confirmBtn = within(group).getByRole('button', { name: /Aprobar semana/i });
    expect(confirmBtn).toBeDisabled();

    // Al elegir una opción, se marca aria-checked="true", cambia el texto de ayuda/estado y actualiza el contador
    fireEvent.click(nextBtn!);
    expect(nextBtn).toHaveAttribute('aria-checked', 'true');
    expect(within(group).getByText(/Faltan 1 por decidir/i)).toBeInTheDocument();
    expect(within(group).getByText(/Se programa para/i)).toBeInTheDocument();
    expect(within(group).getByText(/Se programa para/i)).toBeVisible();
  });

  test('validación de fecha manual con los mensajes del boceto', async () => {
    mockPlannerFetch([twoLateProposal], [latePost1]);

    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
        timezone="UTC"
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: /Approve all|Aprobar/i }));
    const group = await screen.findByRole('group', { name: /1 publicación ya ha pasado de hora/i });

    const manualRadio = within(group).getByRole('radio', { name: /Otra fecha/i });
    fireEvent.click(manualRadio);
    expect(manualRadio).toHaveAttribute('aria-checked', 'true');

    const input = within(group).getByPlaceholderText('11/12 18:30');
    expect(input).toBeInTheDocument();

    // Formato ilegible -> mensaje exacto del boceto + aria-invalid="true"
    fireEvent.change(input, { target: { value: 'mañana' } });
    expect(input).toHaveAttribute('aria-invalid', 'true');
    expect(within(group).getByRole('alert').textContent).toMatch(/No entiendo esa fecha\. Escríbela como 11\/12 18:30\./i);
    expect(within(group).getByRole('button', { name: /Aprobar semana/i })).toBeDisabled();

    // Fecha pasada -> mensaje exacto del boceto
    const pastDate = new Date(Date.now() - 2 * 3_600_000);
    fireEvent.change(input, { target: { value: formatDdMmHhMm(pastDate) } });
    expect(input).toHaveAttribute('aria-invalid', 'true');
    expect(within(group).getByRole('alert').textContent).toMatch(/Esa fecha ya ha pasado\. Elige una posterior/i);
    expect(within(group).getByRole('button', { name: /Aprobar semana/i })).toBeDisabled();

    // Fecha futura válida -> habilita Aprobar semana
    const validDate = new Date(Date.now() + 3 * 86_400_000);
    fireEvent.change(input, { target: { value: formatDdMmHhMm(validDate) } });
    expect(input).toHaveAttribute('aria-invalid', 'false');
    expect(within(group).getByText(/Todo decidido/i)).toBeInTheDocument();
    expect(within(group).getByRole('button', { name: /Aprobar semana/i })).toBeEnabled();
  });

  test('aviso del límite de Instagram con 2 o más "Publicar ahora"', async () => {
    mockPlannerFetch();

    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
        timezone="UTC"
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: /Approve all|Aprobar/i }));
    const group = await screen.findByRole('group', { name: /2 publicaciones ya han pasado de hora/i });
    const nowRadios = within(group).getAllByRole('radio', { name: /Publicar ahora/i });

    fireEvent.click(nowRadios[0]);
    expect(within(group).queryByText(/límite de 100.*Instagram/i)).not.toBeInTheDocument();

    fireEvent.click(nowRadios[1]);
    expect(within(group).getByText(/Saldrán 2 publicaciones a la vez y cuentan para el límite de 100 que permite Instagram en 24 h/i)).toBeInTheDocument();
  });

  test('botón cambia a "Rechazar propuesta" si se omiten todas las publicaciones de la propuesta', async () => {
    const onlyLateProposal = {
      ...twoLateProposal,
      slots: twoLateProposal.slots.slice(0, 2),
    };
    let sentBody: unknown = null;
    mockPlannerFetch([onlyLateProposal], [latePost1, latePost2], (body) => {
      sentBody = body;
      return new Response(JSON.stringify({ updated: true, scheduled: 0 }), { status: 200 });
    });

    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
        timezone="UTC"
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: /Approve all|Aprobar/i }));
    const group = await screen.findByRole('group', { name: /2 publicaciones ya han pasado de hora/i });
    const skipRadios = within(group).getAllByRole('radio', { name: /Omitir/i });

    fireEvent.click(skipRadios[0]);
    fireEvent.click(skipRadios[1]);

    expect(within(group).getByText(/Si omites todas, la propuesta se rechaza/i)).toBeInTheDocument();
    const rejectBtn = within(group).getByRole('button', { name: /Rechazar propuesta/i });
    expect(rejectBtn).toBeEnabled();

    fireEvent.click(rejectBtn);
    await waitFor(() => {
      expect(sentBody).toEqual({
        decisions: [
          { post_id: 1001, action: 'skip' },
          { post_id: 1002, action: 'skip' },
        ],
      });
      expect(mockOnProposalAction).toHaveBeenCalled();
    });
  });

  test('Escape cierra el bloque y mantiene el foco en el radio elegido al seleccionar', async () => {
    mockPlannerFetch();

    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
        timezone="UTC"
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: /Approve all|Aprobar/i }));
    const group = await screen.findByRole('group', { name: /2 publicaciones ya han pasado de hora/i });
    const firstSkip = within(group).getAllByRole('radio', { name: /Omitir/i })[0];

    fireEvent.click(firstSkip);
    expect(firstSkip).toHaveFocus();

    fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => {
      expect(screen.queryByRole('group', { name: /publicaciones ya han pasado de hora/i })).not.toBeInTheDocument();
    });
  });

  test('WeeklyProposalPanel muestra el error de aprobación de forma visible cuando no es 409', async () => {
    globalThis.fetch = vi.fn().mockImplementation(async (url: string) => {
      if (url.includes('/api/agent/proposals?')) {
        return new Response(JSON.stringify([twoLateProposal]), { status: 200 });
      }
      if (url.includes('/approve')) {
        return new Response(JSON.stringify({ detail: 'No se pudo conectar con el calendario' }), { status: 500 });
      }
      return new Response(JSON.stringify({}), { status: 200 });
    }) as unknown as typeof fetch;

    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
        timezone="UTC"
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: /Approve all|Aprobar/i }));
    expect(await screen.findByText(/No se pudo conectar con el calendario/i)).toBeInTheDocument();
    expect(screen.getByText(/para la semana del 7 /i)).toBeInTheDocument();
  });

  test('Studio (DestinationZone en FactoryDrawer): muestra el bloque de decisiones sin modal y envía decisions al confirmar', async () => {
    const session: WorkshopSession = {
      id: 'ws-ed-1',
      workshop_type: 'editorial_planner',
      status: 'ready',
      stage: 'destination',
      trigger: 'manual',
      account_id: 123,
      input: {},
      metadata: { proposal_id: 'proposal-late-1' },
      substeps: [
        {
          id: 1,
          session_id: 'ws-ed-1',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            proposal_id: 'proposal-late-1',
            slots: twoLateProposal.slots,
          },
          decision_ids: [],
          created_at: new Date().toISOString(),
        },
      ],
      review_comments: [],
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };
    const item: WorkshopHubItem = {
      workshop_type: 'editorial_planner',
      state: 'ready',
      session_id: 'ws-ed-1',
      queue_count: 0,
      stored_count: 0,
      autorun: true,
      schedule: { freq: 'weekly', day: 6, hour: 22, timezone: 'UTC' },
    };

    (workshopsApi.getSession as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(session);
    (workshopsApi.dispatchWorkshop as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      async (_id: string, body: { dispatch_action: string; decisions?: unknown[] }) => {
        if (!body.decisions) {
          throw new ApiError(409, 'Hay publicaciones pasadas', {
            code: 'late_posts',
            posts: [latePost1],
          });
        }
        return { dispatched: true, posts_count: 2, status: 'dispatched' };
      }
    );

    render(
      <FactoryDrawer
        item={item}
        station="destination"
        onClose={vi.fn()}
        accountId={123}
        timezone="UTC"
      />
    );

    const calendarBtn = await screen.findByRole('button', { name: /Programar en calendario/i });
    fireEvent.click(calendarBtn);

    const group = await screen.findByRole('group', { name: /1 publicación ya ha pasado de hora/i });
    // El único dialog es el FactoryDrawer; el bloque de decisiones vive inline sin modal propio
    expect(screen.getAllByRole('dialog')).toHaveLength(1);
    expect(within(group).queryByRole('dialog')).not.toBeInTheDocument();

    const nextRadio = within(group).getByRole('radio', { name: /Siguiente hueco/i });
    fireEvent.click(nextRadio);

    const confirmBtn = within(group).getByRole('button', { name: /Aprobar semana/i });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(workshopsApi.dispatchWorkshop).toHaveBeenLastCalledWith(
        'ws-ed-1',
        expect.objectContaining({
          dispatch_action: 'calendar',
          decisions: [
            expect.objectContaining({
              post_id: 1001,
              action: 'reschedule',
              scheduled_at: latePost1.suggested_at,
            }),
          ],
        })
      );
    });
  });
});
