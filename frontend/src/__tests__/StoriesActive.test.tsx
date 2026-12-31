import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import CalendarView from '../components/calendar/CalendarView';
import PlannerPage from '../components/planner/PlannerPage';
import StoriesView from '../components/planner/StoriesView';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const ACCOUNT_12: InstagramAccount = {
  id: 12,
  username: 'casa.kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  telegram_chat_id: '987654',
  drive_folder_id: 'drv-kuching',
} as InstagramAccount;

const ACTIVE_STORY = {
  id: 8,
  text: '¿Laksa o kolo mee?',
  media_url: 'https://cdn.example.test/active-8.jpg',
  published_at: '2026-12-14T14:00:00+08:00',
  expires_at: '2026-12-15T14:00:00+08:00',
  views: 212,
};

const WEEK = [
  { date: '2026-12-14', label: 'lun 14', published: 1, scheduled: 0, missing: 0 },
  { date: '2026-12-15', label: 'mar 15', published: 0, scheduled: 0, missing: 0, is_today: true },
  { date: '2026-12-16', label: 'mié 16', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-17', label: 'jue 17', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-18', label: 'vie 18', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-19', label: 'sáb 19', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-20', label: 'dom 20', published: 0, scheduled: 0, missing: 0 },
];

const OVERVIEW = {
  active: [ACTIVE_STORY],
  sequences: [],
  week: WEEK,
};

function jsonRes(data: unknown, status = 200) {
  return Promise.resolve({
    ok: status < 400,
    status,
    json: () => Promise.resolve(data),
  });
}

function deferred<T>() {
  let resolve!: (val: T) => void;
  let reject!: (err?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe('Stories activas y estados de carga (story-sequences + planner-workspace)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    vi.mocked(useAuth).mockReturnValue({
      token: 'mock-token',
      syncCompleted: 0,
    } as ReturnType<typeof useAuth>);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-12-15T10:00:00+08:00'));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test('Ampliar una Story activa: vista ampliada al pasar el ratón y desaparece al salir; táctil no la abre', async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/stories')) return jsonRes(OVERVIEW);
      return jsonRes({});
    }) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <StoriesView accountId={12} accounts={[ACCOUNT_12]} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );

    const storyBtn = await screen.findByRole('button', { name: /¿Laksa o kolo mee\?/i });

    fireEvent.pointerEnter(storyBtn, { pointerType: 'touch' });
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    fireEvent.pointerEnter(storyBtn, { pointerType: 'mouse' });
    expect(screen.getByRole('tooltip')).toHaveTextContent('¿Laksa o kolo mee?');

    fireEvent.pointerLeave(storyBtn, { pointerType: 'mouse' });
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  test('Ampliar una Story activa: vista ampliada al llegar con el teclado y desaparece al salir del foco', async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/stories')) return jsonRes(OVERVIEW);
      return jsonRes({});
    }) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <StoriesView accountId={12} accounts={[ACCOUNT_12]} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );

    const storyBtn = await screen.findByRole('button', { name: /¿Laksa o kolo mee\?/i });

    // Un foco sin :focus-visible (p. ej. clic) no abre la vista ampliada
    fireEvent.focus(storyBtn);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    fireEvent.blur(storyBtn);

    // Al llegar con el teclado (:focus-visible activo), sí aparece y desaparece al salir
    const origMatches = storyBtn.matches.bind(storyBtn);
    vi.spyOn(storyBtn, 'matches').mockImplementation((sel: string) =>
      sel === ':focus-visible' ? true : origMatches(sel),
    );
    fireEvent.focus(storyBtn);

    expect(screen.getByRole('tooltip')).toHaveTextContent('¿Laksa o kolo mee?');

    fireEvent.blur(storyBtn);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  test('Abrir una Story activa: pulsar abre su detalle y oculta la vista ampliada', async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/stories')) return jsonRes(OVERVIEW);
      if (url.endsWith('/api/posts/8')) {
        return jsonRes({
          id: 8,
          user_id: 'u1',
          instagram_account_id: 12,
          content: '¿Laksa o kolo mee?',
          media_url: 'https://cdn.example.test/active-8.jpg',
          post_type: 'STORIES',
          content_format: 'story',
          status: 'published',
          scheduled_at: null,
          publication_date: '2026-12-14T14:00:00+08:00',
          created_at: '2026-12-14T14:00:00+08:00',
          story_metrics: { views: 212, reach: 190, likes: 14, replies: 3, link_clicks: 0 },
        });
      }
      return jsonRes(null);
    }) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <StoriesView accountId={12} accounts={[ACCOUNT_12]} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );

    const storyBtn = await screen.findByRole('button', { name: /¿Laksa o kolo mee\?/i });
    fireEvent.pointerEnter(storyBtn, { pointerType: 'mouse' });
    expect(screen.getByRole('tooltip')).toBeInTheDocument();

    fireEvent.click(storyBtn);

    const dialog = await screen.findByRole('dialog', { name: 'Detalle de la pieza' });
    expect(dialog).toHaveTextContent('¿Laksa o kolo mee?');
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  test('Abrir una Story activa: si falla la lectura del detalle no abre el modal y recarga la lista', async () => {
    let storiesCalls = 0;
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/stories')) {
        storiesCalls += 1;
        return jsonRes(OVERVIEW);
      }
      if (url.endsWith('/api/posts/8')) {
        return jsonRes({ detail: 'Not found' }, 404);
      }
      return jsonRes(null);
    }) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <StoriesView accountId={12} accounts={[ACCOUNT_12]} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );

    const storyBtn = await screen.findByRole('button', { name: /¿Laksa o kolo mee\?/i });
    fireEvent.click(storyBtn);

    await waitFor(() => expect(storiesCalls).toBe(2));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  test('Cargando en StoriesView: con cuentas leyéndose muestra esqueleto y al llegar la cuenta se sustituye por el contenido', async () => {
    const storiesGate = deferred<Response>();
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/stories')) return storiesGate.promise;
      return jsonRes({});
    }) as unknown as typeof fetch;

    const { rerender } = render(
      <MemoryRouter>
        <StoriesView accountId={null} accounts={[]} accountsPending timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );

    expect(screen.getByRole('status')).toHaveTextContent('Cargando tus Stories');
    expect(screen.getAllByTestId('photo-placeholder').length).toBeGreaterThan(0);

    rerender(
      <MemoryRouter>
        <StoriesView accountId={12} accounts={[ACCOUNT_12]} accountsPending={false} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );

    expect(screen.getByRole('status')).toHaveTextContent('Cargando tus Stories');

    storiesGate.resolve(
      { ok: true, status: 200, json: () => Promise.resolve(OVERVIEW) } as unknown as Response,
    );

    expect(await screen.findByText('Ahora en tu perfil')).toBeInTheDocument();
    expect(screen.queryByText('Cargando tus Stories')).not.toBeInTheDocument();
  });

  test('Cargando en StoriesView: sin cuentas y sin lectura pendiente no deja el esqueleto fijo', () => {
    const { container } = render(
      <MemoryRouter>
        <StoriesView accountId={null} accounts={[]} accountsPending={false} timezone="UTC" />
      </MemoryRouter>,
    );

    expect(screen.queryByText('Cargando tus Stories')).not.toBeInTheDocument();
    expect(screen.queryByTestId('photo-placeholder')).not.toBeInTheDocument();
    expect(container).toBeEmptyDOMElement();
  });

  test('Cargando en PlannerPage (Stories): muestra esqueleto mientras se leen las cuentas y desaparece si no hay cuentas', async () => {
    const accountsGate = deferred<Response>();
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/instagram/accounts')) return accountsGate.promise;
      if (url.includes('/api/posts')) return jsonRes([]);
      return jsonRes(null);
    }) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <PlannerPage />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole('tab', { name: /^Stories$/i }));
    expect(screen.getByRole('status')).toHaveTextContent('Cargando tus Stories');
    expect(screen.getAllByTestId('photo-placeholder').length).toBeGreaterThan(0);

    accountsGate.resolve(
      { ok: true, status: 200, json: () => Promise.resolve([]) } as unknown as Response,
    );

    await waitFor(() => {
      expect(screen.queryByText('Cargando tus Stories')).not.toBeInTheDocument();
    });
  });

  test('Cargando en Calendario: muestra el calendario completo al instante, sin cuadrícula de huecos, y el aviso se va al llegar los datos', async () => {
    const postsGate = deferred<Response>();
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/posts')) return postsGate.promise;
      return jsonRes(null);
    }) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <CalendarView accounts={[ACCOUNT_12]} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );

    expect(screen.getByRole('status')).toHaveTextContent('Cargando publicaciones');
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByLabelText('Leyenda del calendario')).toBeInTheDocument();
    expect(screen.queryByTestId('photo-placeholder')).not.toBeInTheDocument();

    postsGate.resolve(
      { ok: true, status: 200, json: () => Promise.resolve([]) } as unknown as Response,
    );

    await waitFor(() => {
      expect(screen.queryByText('Cargando publicaciones')).not.toBeInTheDocument();
    });
    expect(screen.getByLabelText('Leyenda del calendario')).toBeInTheDocument();
  });
});
