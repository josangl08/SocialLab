import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import WeeklyProposalPanel from '../components/planner/WeeklyProposalPanel';
import { useAuth } from '../context/AuthContext';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

describe('WeeklyProposalPanel Component', () => {
  const mockToken = 'mock-token-123';
  const mockOnProposalAction = vi.fn();

  const nextMonday = (() => {
    const d = new Date();
    const delta = ((8 - d.getDay()) % 7) || 7;
    d.setDate(d.getDate() + delta);
    d.setHours(10, 0, 0, 0);
    return d;
  })();
  const nextMondayIso = nextMonday.toISOString();
  const nextMondayWeekStart = `${nextMonday.getFullYear()}-${String(nextMonday.getMonth() + 1).padStart(2, '0')}-${String(nextMonday.getDate()).padStart(2, '0')}`;

  const mockProposals = [
    {
      id: 'proposal-1',
      account_id: '123',
      week_start: nextMondayWeekStart,
      status: 'pending_approval',
      slots: [
        {
          day: 'Monday',
          theme: 'Monday motivation',
          caption: "Let's go!",
          post_type: 'post',
          post_id: 1001,
          image_id: 'file-abc',
          scheduled_at: nextMondayIso,
        },
      ],
    },
  ];

  beforeEach(() => {
    vi.clearAllMocks();
    (useAuth as any).mockReturnValue({ token: mockToken });

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/agent/proposals/proposal-1/slots/0/regenerate')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ caption: 'Regenerated caption!' }),
        });
      }
      if (url.includes('/api/agent/proposals?account_id=')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(mockProposals),
        });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    }) as unknown as typeof fetch;
  });

  // Helper: wait for proposals to load then click the Monday day box to open detail panel
  async function openMondayPanel() {
    await waitFor(() => expect(screen.queryByText(/Cargando propuesta/i)).not.toBeInTheDocument());
    const lunLabel = screen.getByText(/lun/i);
    const dayBox = lunLabel.closest('button, div[class*="wpp-day-box"]') as HTMLElement;
    fireEvent.click(dayBox);
  }

  test('renders loading state first, then 7-box week row with day labels and badge', async () => {
    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
      />
    );

    expect(screen.getByText(/Cargando propuesta/i)).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.queryByText(/Cargando propuesta/i)).not.toBeInTheDocument();
    });

    expect(screen.getByRole('heading', { level: 2, name: /Tengo 1 pieza para la semana/i })).toBeInTheDocument();

    // All 7 day abbreviations should be present in Spanish
    expect(screen.getByText(/lun/i)).toBeInTheDocument();
    expect(screen.getByText(/mar/i)).toBeInTheDocument();
    expect(screen.getByText(/mié/i)).toBeInTheDocument();

    // Post type badge appears directly in the day box
    expect(screen.getByText(/Post/i)).toBeInTheDocument();
  });

  test('approve proposal action triggers API call and onProposalAction callback', async () => {
    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
      />
    );

    await waitFor(() => expect(screen.getByRole('button', { name: 'Aprobar semana' })).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: 'Aprobar semana' }));

    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/agent/proposals/proposal-1/approve'),
        expect.objectContaining({ method: 'POST' })
      );
      expect(mockOnProposalAction).toHaveBeenCalled();
    });
  });

  test('reject proposal action triggers API call and onProposalAction callback', async () => {
    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
      />
    );

    await waitFor(() => expect(screen.getByRole('button', { name: 'Rechazar propuesta' })).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: 'Rechazar propuesta' }));

    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/agent/proposals/proposal-1/reject'),
        expect.objectContaining({ method: 'POST' })
      );
      expect(mockOnProposalAction).toHaveBeenCalled();
    });
  });

  test('clicking a day box expands detail panel; regenerate updates caption', async () => {
    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
      />
    );

    await openMondayPanel();

    // Detail panel is now visible
    expect(screen.getByText("Let's go!")).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Regenerar texto' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Regenerar texto' }));

    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/agent/proposals/proposal-1/slots/0/regenerate'),
        expect.objectContaining({ method: 'POST' })
      );
      expect(screen.getByText('Regenerated caption!')).toBeInTheDocument();
    });
  });

  test('clicking a day box expands detail panel; omit slot triggers API call', async () => {
    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
      />
    );

    await openMondayPanel();

    expect(screen.getByRole('button', { name: 'Omitir pieza' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Omitir pieza' }));

    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/agent/proposals/proposal-1/slots/0/skip'),
        expect.objectContaining({ method: 'POST' })
      );
    });
  });

  test('does not fetch anything when accountId is null', () => {
    render(
      <WeeklyProposalPanel
        accountId={null}
        refreshSignal={0}
        onProposalAction={mockOnProposalAction}
      />
    );
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  test('calls onProposalsFound when proposal count increases during polling', async () => {
    let callCount = 0;
    globalThis.fetch = vi.fn().mockImplementation(() => {
      callCount++;
      const data = callCount === 1 ? [] : mockProposals;
      return Promise.resolve({ ok: true, json: () => Promise.resolve(data) });
    }) as unknown as typeof fetch;

    const onProposalsFound = vi.fn();
    const { rerender } = render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={0}
        onProposalAction={vi.fn()}
        onProposalsFound={onProposalsFound}
      />
    );

    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalledTimes(1));
    expect(onProposalsFound).not.toHaveBeenCalled();

    rerender(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={vi.fn()}
        onProposalsFound={onProposalsFound}
      />
    );

    await waitFor(() => expect(onProposalsFound).toHaveBeenCalledTimes(1));
  });

  test('clicking a day box expands detail panel; change type triggers API call', async () => {
    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
      />
    );

    await openMondayPanel();

    expect(screen.getByRole('button', { name: 'Cambiar formato' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Cambiar formato' }));

    // Dropdown options appear
    expect(screen.getByText('Reel')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Reel'));

    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/agent/proposals/proposal-1/slots/0/type'),
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({ post_type: 'reel' }),
        })
      );
    });
  });

  test('renders badge with matrix_role and format [Rol · Formato]', async () => {
    const proposalsWithRole = [
      {
        id: 'proposal-role',
        account_id: '123',
        week_start: '2026-06-29',
        status: 'pending_approval',
        slots: [
          {
            day: 'Monday',
            theme: 'Proof of work',
            caption: 'Resultados reales',
            post_type: 'reel',
            matrix_role: 'proof',
            post_id: 1001,
            image_id: 'file-abc',
          },
          {
            day: 'Tuesday',
            theme: 'Educational carousel',
            caption: 'Paso a paso',
            post_type: 'carousel',
            matrix_role: 'teach',
            post_id: 1002,
            image_id: 'file-def',
          },
        ],
      },
    ];

    (globalThis.fetch as any).mockImplementation((url: string) => {
      if (url.includes('/api/agent/proposals?account_id=')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(proposalsWithRole),
        });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    });

    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
      />
    );

    await waitFor(() => {
      expect(screen.queryByText(/Cargando propuesta/i)).not.toBeInTheDocument();
    });

    // Badge combina matrix_role y formato en español: [Proof · Reel] y [Teach · Carrusel]
    expect(screen.getByText(/Proof\s*·\s*Reel/i)).toBeInTheDocument();
    expect(screen.getByText(/Teach\s*·\s*Carrusel/i)).toBeInTheDocument();
  });

  test('renders selector between 3 hook candidates and selecting one updates caption', async () => {
    const hookCandidates = [
      'El 78% de las cuentas cometen este error',
      '¿Y si todo lo que sabes sobre Reels fuera falso?',
      'Dejé de buscar la perfección y mis ventas subieron un 40%'
    ];

    const proposalsWithHooks = [
      {
        id: 'proposal-hooks',
        account_id: '123',
        week_start: '2026-06-29',
        status: 'pending_approval',
        slots: [
          {
            day: 'Monday',
            theme: 'Hook test Reel',
            caption: `${hookCandidates[0]}\n\nAquí va el resto del contenido.`,
            post_type: 'reel',
            matrix_role: 'proof',
            hook_candidates: hookCandidates,
            post_id: 1001,
            image_id: 'file-abc',
          },
        ],
      },
    ];

    const newCaption = `${hookCandidates[1]}\n\nAquí va el resto del contenido.`;
    (globalThis.fetch as any).mockImplementation((url: string) => {
      if (url.includes('/api/agent/proposals?account_id=')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(proposalsWithHooks),
        });
      }
      if (url.includes('/slots/0/hook')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve({ caption: newCaption }) });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    });

    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
      />
    );

    await waitFor(() => {
      expect(screen.queryByText(/Cargando propuesta/i)).not.toBeInTheDocument();
    });

    const lunLabel = screen.getByText(/lun/i);
    const dayBox = lunLabel.closest('button, div[class*="wpp-day-box"]') as HTMLElement;
    fireEvent.click(dayBox);

    // Los 3 ganchos candidatos están presentes en el panel
    expect(screen.getByText(hookCandidates[0])).toBeInTheDocument();
    expect(screen.getByText(hookCandidates[1])).toBeInTheDocument();
    expect(screen.getByText(hookCandidates[2])).toBeInTheDocument();

    // Seleccionar el segundo gancho candidato lo persiste y actualiza el caption visible
    fireEvent.click(screen.getByText(hookCandidates[1]));

    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/agent/proposals/proposal-hooks/slots/0/hook'),
        expect.objectContaining({
          method: 'PATCH',
          body: JSON.stringify({ hook: hookCandidates[1] }),
        })
      );
    });
    await waitFor(() => {
      const caption = document.querySelector('.wpp-detail-caption');
      expect(caption?.textContent?.startsWith(hookCandidates[1])).toBe(true);
    });
    expect(screen.getByText(hookCandidates[1]).closest('button')).toHaveAttribute('aria-pressed', 'true');
  });
  test('slot con foto adjuntada por Telegram muestra su miniatura en vez de la de Drive', async () => {
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:http://localhost/wpp-thumb');
    URL.revokeObjectURL = vi.fn();
    localStorage.setItem('authToken', mockToken);

    const baseFetch = vi.mocked(globalThis.fetch).getMockImplementation()!;
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (String(url).includes('/api/posts/1001/thumbnail')) {
        return Promise.resolve({
          ok: true,
          blob: () => Promise.resolve(new Blob(['thumb'])),
        });
      }
      return baseFetch(url);
    }) as unknown as typeof fetch;

    mockProposals[0].slots[0] = { ...mockProposals[0].slots[0], image_id: null as any, media_url: 'https://storage.test/telegram/p1_0.jpg' } as any;
    try {
      const { container } = render(
        <WeeklyProposalPanel accountId={123} refreshSignal={1} onProposalAction={mockOnProposalAction} />
      );
      await waitFor(() => expect(screen.queryByText(/Cargando propuesta/i)).not.toBeInTheDocument());

      const thumb = container.querySelector('img.wpp-day-thumb') as HTMLImageElement;
      await waitFor(() => {
        expect(thumb.getAttribute('src')).toBe('blob:http://localhost/wpp-thumb');
      });
      const fetchedUrls = vi.mocked(globalThis.fetch).mock.calls.map(([u]) => String(u));
      expect(fetchedUrls.some(u => u.includes('/api/posts/1001/thumbnail?size=480') && !u.includes('token='))).toBe(true);
      expect(fetchedUrls.some(u => u.includes('/api/drive/files/'))).toBe(false);
      expect(thumb).toHaveAttribute('loading', 'lazy');
    } finally {
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
      mockProposals[0].slots[0] = { ...mockProposals[0].slots[0], image_id: 'file-abc', media_url: undefined } as any;
    }
  });

  test('el post 2026-10-14T18:00Z con Europe/Madrid cae el miercoles 14 a las 20:00', async () => {
    const tzProposals = [
      {
        id: 'prop-tz-1',
        account_id: '123',
        week_start: '2026-10-12',
        status: 'pending_approval',
        slots: [
          {
            day: 'Wednesday',
            theme: 'Consejo semanal',
            caption: 'Contenido del miércoles',
            post_id: 53946,
            scheduled_at: '2026-10-14T18:00:00Z',
          },
        ],
      },
    ];

    (globalThis.fetch as any).mockImplementation((url: string) => {
      if (url.includes('/api/agent/proposals?account_id=')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(tzProposals),
        });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    });

    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
        timezone="Europe/Madrid"
        secondaryTimezone="Asia/Kuching"
      />
    );

    await waitFor(() => expect(screen.queryByText(/Cargando propuesta/i)).not.toBeInTheDocument());
    expect(screen.getByText(/mié/i)).toBeInTheDocument();
    expect(screen.getByText('14')).toBeInTheDocument();
  });

  test('coloca el slot por el instante de su post en la zona, no por el día guardado', async () => {
    // Guardado como Thursday, pero el post es el miércoles 14 a las 20:00 en Madrid
    const tzProposals = [{
      id: 'prop-tz-2', account_id: '123', week_start: '2026-10-12', status: 'pending_approval',
      slots: [{ day: 'Thursday', theme: 'Tema', caption: 'Caption del slot', post_id: 53946, scheduled_at: '2026-10-14T18:00:00Z' }],
    }];
    (globalThis.fetch as any).mockImplementation((url: string) => Promise.resolve({
      ok: true,
      json: () => Promise.resolve(url.includes('/api/agent/proposals?account_id=') ? tzProposals : {}),
    }));

    const { container } = render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
        timezone="Europe/Madrid"
        secondaryTimezone="Asia/Kuching"
      />
    );

    await waitFor(() => expect(screen.queryByText(/Cargando propuesta/i)).not.toBeInTheDocument());
    const boxes = container.querySelectorAll('.wpp-day-box');
    expect(boxes[2].className).toContain('wpp-day-box--slot');
    expect(boxes[3].className).not.toContain('wpp-day-box--slot');

    fireEvent.click(boxes[2]);
    const timeInput = container.querySelector('.wpp-time-input') as HTMLInputElement;
    expect(timeInput.value).toBe('2026-10-14T20:00');
    expect(screen.getByText(/Hora de Madrid\. En Kuching son las 02:00\./)).toBeInTheDocument();
  });

  test('sin zona principal coloca el slot en el día y la hora de la zona del navegador', async () => {
    const spy = vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions')
      .mockReturnValue({ timeZone: 'America/New_York' } as Intl.ResolvedDateTimeFormatOptions);
    const tzProposals = [{
      id: 'prop-tz-3', account_id: '123', week_start: '2026-10-12', status: 'pending_approval',
      slots: [{ day: 'Wednesday', theme: 'Tema', caption: 'Caption del slot', post_id: 53946, scheduled_at: '2026-10-14T18:00:00Z' }],
    }];
    (globalThis.fetch as any).mockImplementation((url: string) => Promise.resolve({
      ok: true,
      json: () => Promise.resolve(url.includes('/api/agent/proposals?account_id=') ? tzProposals : {}),
    }));

    const { container } = render(
      <WeeklyProposalPanel accountId={123} refreshSignal={1} onProposalAction={mockOnProposalAction} />
    );

    await waitFor(() => expect(screen.queryByText(/Cargando propuesta/i)).not.toBeInTheDocument());
    // Guardado como Wednesday; 18:00 UTC es el miércoles 14 a las 14:00 en Nueva York
    const boxes = container.querySelectorAll('.wpp-day-box');
    expect(boxes[2].className).toContain('wpp-day-box--slot');
    fireEvent.click(boxes[2]);
    const timeInput = container.querySelector('.wpp-time-input') as HTMLInputElement;
    expect(timeInput.value).toBe('2026-10-14T14:00');
    spy.mockRestore();
  });

  test('reorder envia timezone en el cuerpo de la peticion', async () => {
    let reorderBody: any = null;
    (globalThis.fetch as any).mockImplementation((url: string, options: any) => {
      if (url.includes('/slots/reorder')) {
        reorderBody = JSON.parse(options.body);
        return Promise.resolve({ ok: true, json: () => Promise.resolve({ success: true }) });
      }
      if (url.includes('/api/agent/proposals?account_id=')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(mockProposals),
        });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    });

    render(
      <WeeklyProposalPanel
        accountId={123}
        refreshSignal={1}
        onProposalAction={mockOnProposalAction}
        timezone="Europe/Madrid"
      />
    );

    await waitFor(() => expect(screen.queryByText(/Cargando propuesta/i)).not.toBeInTheDocument());

    // Arrastra el primer slot con post a una columna vacía
    const boxes = Array.from(document.querySelectorAll('.wpp-day-box'));
    const from = boxes.find(b => b.getAttribute('draggable') === 'true') as HTMLElement;
    const to = boxes.find(b => b.querySelector('.wpp-day-empty')) as HTMLElement;
    const dataTransfer = { effectAllowed: '', setData: () => {} };
    fireEvent.dragStart(from, { dataTransfer });
    fireEvent.dragOver(to, { dataTransfer });
    fireEvent.drop(to, { dataTransfer });

    await waitFor(() => expect(reorderBody).not.toBeNull());
    expect(reorderBody.timezone).toBe('Europe/Madrid');
  });

  test('fallo al cambiar formato muestra error visible y conserva el formato anterior', async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/slots/0/type')) {
        return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({ detail: 'error formato' }) });
      }
      if (url.includes('/api/agent/proposals?account_id=')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve(mockProposals) });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    }) as unknown as typeof fetch;

    render(
      <WeeklyProposalPanel accountId={123} refreshSignal={1} onProposalAction={mockOnProposalAction} />
    );

    await openMondayPanel();
    fireEvent.click(screen.getByRole('button', { name: 'Cambiar formato' }));
    fireEvent.click(screen.getByText('Reel'));

    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.getByText(/^Post$/i)).toBeInTheDocument();
  });

  test('fallo al cambiar fecha muestra error visible y conserva la hora anterior', async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/scheduler/reschedule/')) {
        return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({ detail: 'error fecha' }) });
      }
      if (url.includes('/api/agent/proposals?account_id=')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve(mockProposals) });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    }) as unknown as typeof fetch;

    const { container } = render(
      <WeeklyProposalPanel accountId={123} refreshSignal={1} onProposalAction={mockOnProposalAction} timezone="UTC" />
    );

    await openMondayPanel();
    const input = container.querySelector('.wpp-time-input, input[type="datetime-local"]') as HTMLInputElement;
    const prevValue = input.value;
    fireEvent.change(input, { target: { value: '2030-06-29T18:00' } });
    fireEvent.click(screen.getByRole('button', { name: 'Guardar hora' }));

    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(input.value).toBe(prevValue);
  });

  test('fallo al cambiar foto muestra error visible y conserva la foto anterior', async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/drive/images')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve([{ id: 'new-img', name: 'nueva.jpg' }]),
        });
      }
      if (url.includes('/slots/0/image')) {
        return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({ detail: 'error foto' }) });
      }
      if (url.includes('/api/agent/proposals?account_id=')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve(mockProposals) });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    }) as unknown as typeof fetch;

    render(
      <WeeklyProposalPanel accountId={123} refreshSignal={1} onProposalAction={mockOnProposalAction} />
    );

    await openMondayPanel();
    fireEvent.click(screen.getByRole('button', { name: 'Cambiar imagen' }));
    const option = await screen.findByText('nueva.jpg');
    fireEvent.click(option);

    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });

  test('LatePostsDecision sigue funcionando dentro de la propuesta ante 409 late_posts', async () => {
    const lateAt = new Date(Date.now() - 3600_000).toISOString();
    const lateProp = [{
      ...mockProposals[0],
      slots: [{ ...mockProposals[0].slots[0], scheduled_at: lateAt }],
    }];

    globalThis.fetch = vi.fn().mockImplementation((url: string, options?: RequestInit) => {
      if (url.includes('/api/agent/proposals?account_id=')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve(lateProp) });
      }
      if (url.includes('/approve')) {
        const body = options?.body ? JSON.parse(String(options.body)) : {};
        if (!body.decisions) {
          return Promise.resolve({
            ok: false,
            status: 409,
            json: () => Promise.resolve({
              detail: 'Hay publicaciones cuya hora ya ha pasado',
              code: 'late_posts',
              posts: [{ post_id: 1001, scheduled_at: lateAt, suggested_at: new Date(Date.now() + 86400_000).toISOString() }],
            }),
          });
        }
        return Promise.resolve({ ok: true, json: () => Promise.resolve({ updated: true }) });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    }) as unknown as typeof fetch;

    render(
      <WeeklyProposalPanel accountId={123} refreshSignal={1} onProposalAction={mockOnProposalAction} timezone="UTC" />
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Aprobar semana' }));
    const group = await screen.findByRole('group', { name: /1 publicación ya ha pasado de hora/i });
    expect(group).toBeInTheDocument();
  });
});
