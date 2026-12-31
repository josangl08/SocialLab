import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import CalendarView from '../components/calendar/CalendarView';
import { AuthImage } from '../components/media/AuthImage';
import { MonthlyCampaignBlock } from '../components/planner/MonthlyCampaignBlock';
import PlannerPage from '../components/planner/PlannerPage';
import { apiClient } from '../api/client';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount, MonthlyCampaign, Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const makeToken = (sub: string) => `hdr.${btoa(JSON.stringify({ sub }))}.sig`;

const ACCOUNT_12: InstagramAccount = {
  id: 12,
  username: 'casa.kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  telegram_chat_id: '987654',
  drive_folder_id: 'drv-kuching',
} as InstagramAccount;

const CAMPAIGN_DEC: MonthlyCampaign = {
  id: 'camp-dec-2026',
  account_id: 12,
  month_date: '2026-12-01',
  strategy_mode: 'personal_storyline',
  title: 'Navidad en el río',
  description: 'Historias de diciembre en el mercado.',
  milestones: [],
  weekly_focus: {
    '1': 'Desayunos tempranos',
    '2': 'Artesanos del centro',
    '3': 'Recetas de familia',
    '4': 'Cierre de año',
  },
  status: 'pending_approval',
  generated_by: 'hermes',
};

const POST_DEC_15: Post = {
  id: 501,
  user_id: 'u1',
  instagram_account_id: 12,
  content: 'Post secreto del día 15 en el mercado',
  media_url: 'https://cdn.example.test/satok-15.jpg',
  post_type: 'IMAGE',
  content_format: 'post',
  status: 'scheduled',
  scheduled_at: '2026-12-15T10:00:00+08:00',
  created_at: '2026-12-10T08:00:00Z',
  is_ai_generated: true,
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

describe('Cargando el Calendario y Volver al Calendario (planner-workspace)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    const token = makeToken('u1');
    localStorage.setItem('authToken', token);
    vi.mocked(useAuth).mockReturnValue({
      token,
      syncCompleted: 0,
    } as ReturnType<typeof useAuth>);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-12-15T10:00:00+08:00'));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test('Cargando el Calendario: mientras cuentas, publicaciones y campaña están en vuelo, pinta calendario completo sin cuadrícula de huecos y campaña con su forma sin botones de aprobación', async () => {
    const accountsGate = deferred<Response>();
    const postsGate = deferred<Response>();
    const campaignGate = deferred<Response>();

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/instagram/accounts')) return accountsGate.promise;
      if (url.includes('/api/posts')) return postsGate.promise;
      if (url.includes('/api/agent/campaign')) return campaignGate.promise;
      if (url.includes('/api/agent/proposals')) return jsonRes([]);
      if (url.includes('/api/agent/logs')) return jsonRes([]);
      if (url.includes('/api/agent/status')) return jsonRes({ running: false });
      return jsonRes(null);
    }) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <PlannerPage />
      </MemoryRouter>,
    );

    // Calendario completo desde el primer instante, sin cuadrícula de photo-placeholder
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByLabelText('Leyenda del calendario')).toBeInTheDocument();
    expect(screen.getByText('Cargando publicaciones')).toBeInTheDocument();
    expect(screen.queryByTestId('photo-placeholder')).not.toBeInTheDocument();

    // Campaña con su forma mientras se leen las cuentas, sin botones de acción prematuros
    const campaignRegion = screen.getByRole('region', { name: 'Campaña del mes' });
    expect(campaignRegion).toHaveTextContent(/Campaña de diciembre/i);
    expect(campaignRegion).toHaveTextContent('1–7 dic');
    expect(campaignRegion).toHaveTextContent('8–14 dic');
    expect(campaignRegion).toHaveTextContent('15–21 dic');
    expect(campaignRegion).toHaveTextContent('22–31 dic');
    expect(screen.getByText('Cargando la campaña de diciembre')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Aprobar campaña/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Rechazar campaña/i })).not.toBeInTheDocument();

    // Llegan las cuentas, pero campaña y posts siguen en vuelo: la forma de la campaña se mantiene
    accountsGate.resolve(
      { ok: true, status: 200, json: () => Promise.resolve([ACCOUNT_12]) } as unknown as Response,
    );

    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/agent/campaign?account_id=12&month_date=2026-12-01'),
        expect.anything(),
      );
    });
    expect(screen.getByText('Cargando la campaña de diciembre')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Aprobar campaña/i })).not.toBeInTheDocument();

    // Al resolverse campaña y publicaciones, los avisos de carga desaparecen y aparece el contenido real
    campaignGate.resolve(
      { ok: true, status: 200, json: () => Promise.resolve(CAMPAIGN_DEC) } as unknown as Response,
    );
    postsGate.resolve(
      { ok: true, status: 200, json: () => Promise.resolve([POST_DEC_15]) } as unknown as Response,
    );

    expect(await screen.findByRole('heading', { name: /Navidad en el río/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Aprobar campaña/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByText('Cargando publicaciones')).not.toBeInTheDocument();
      expect(screen.queryByText('Cargando la campaña de diciembre')).not.toBeInTheDocument();
    });
  });

  test('Campaña con cuentas ya leídas pero sin cuentas conectadas no se queda en el estado de carga', () => {
    render(
      <MemoryRouter>
        <MonthlyCampaignBlock
          accountId={null}
          pending={false}
          currentDate={new Date(2026, 11, 15)}
          timezone="Asia/Kuala_Lumpur"
        />
      </MemoryRouter>,
    );

    expect(screen.queryByText(/Cargando la campaña/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Campaña del mes' })).not.toBeInTheDocument();
  });

  test('Cada foto del calendario aparece en su día con la ilustración de espera hasta que se descarga', async () => {
    const postsGate = deferred<Response>();
    const thumbGate = deferred<Response>();
    const origCreateObjectUrl = URL.createObjectURL;
    const origRevokeObjectUrl = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:thumb-501');
    URL.revokeObjectURL = vi.fn();

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/posts?') || url.endsWith('/api/posts')) return postsGate.promise;
      if (url.includes('/thumbnail')) return thumbGate.promise;
      return jsonRes(null);
    }) as unknown as typeof fetch;

    try {
      render(
        <MemoryRouter>
          <CalendarView
            accounts={[ACCOUNT_12]}
            timezone="Asia/Kuala_Lumpur"
            date={new Date(2026, 11, 15)}
            view="month"
          />
        </MemoryRouter>,
      );

      postsGate.resolve(
        { ok: true, status: 200, json: () => Promise.resolve([POST_DEC_15]) } as unknown as Response,
      );

      const tile = await screen.findByTestId(`mosaic-tile-${POST_DEC_15.id}`);
      const img = tile.querySelector('img') as HTMLImageElement;
      expect(img).toBeInTheDocument();
      expect(img).toHaveClass('sl-img-loading');

      thumbGate.resolve({
        ok: true,
        status: 200,
        blob: () => Promise.resolve(new Blob(['img'], { type: 'image/webp' })),
      } as unknown as Response);

      await waitFor(() => {
        expect(img).toHaveAttribute('src', 'blob:thumb-501');
      });
      expect(img).toHaveClass('sl-img-loading');

      fireEvent.load(img);
      expect(img).not.toHaveClass('sl-img-loading');
    } finally {
      URL.createObjectURL = origCreateObjectUrl;
      URL.revokeObjectURL = origRevokeObjectUrl;
    }
  });

  test('AuthImage con placeholderArt conserva la ilustración mientras descarga desde la API y también tras recibir el blob hasta el evento load', async () => {
    const imgGate = deferred<Response>();
    const origCreateObjectUrl = URL.createObjectURL;
    const origRevokeObjectUrl = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:mock-1');
    URL.revokeObjectURL = vi.fn();

    globalThis.fetch = vi.fn().mockImplementation(() => imgGate.promise) as unknown as typeof fetch;

    try {
      const { container, rerender } = render(
        <AuthImage placeholderArt src={apiClient.getUrl('/api/media/thumb/99')} alt="Foto de prueba" />,
      );
      const img = container.querySelector('img') as HTMLImageElement;

      // Mientras la descarga HTTP está pendiente: ilustración activa
      expect(img).toHaveClass('sl-img-loading');

      imgGate.resolve({
        ok: true,
        status: 200,
        blob: () => Promise.resolve(new Blob(['img'], { type: 'image/jpeg' })),
      } as unknown as Response);

      await waitFor(() => {
        expect(img).toHaveAttribute('src', 'blob:mock-1');
      });
      // Incluso con src asignado, sigue en espera hasta que el navegador termina de decodificar (load)
      expect(img).toHaveClass('sl-img-loading');

      fireEvent.load(img);
      expect(img).not.toHaveClass('sl-img-loading');

      // Sin src no deja el marcador de carga ni icono roto sobre ilustración
      rerender(<AuthImage placeholderArt src={null} alt="Sin foto" />);
      expect(container.querySelector('img')).not.toHaveClass('sl-img-loading');
    } finally {
      URL.createObjectURL = origCreateObjectUrl;
      URL.revokeObjectURL = origRevokeObjectUrl;
    }
  });

  test('Volver al Calendario: recuerda los días de la última visita en vista mes sin abrir ni arrastrar, y las marcas desaparecen al llegar la lista', async () => {
    let postsCall = 0;
    const secondPostsGate = deferred<Response>();

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/instagram/accounts')) return jsonRes([ACCOUNT_12]);
      if (url.includes('/api/posts')) {
        postsCall += 1;
        if (postsCall === 1) return jsonRes([POST_DEC_15]);
        return secondPostsGate.promise;
      }
      if (url.includes('/api/agent/campaign')) return jsonRes(CAMPAIGN_DEC);
      if (url.includes('/api/agent/proposals')) return jsonRes([]);
      if (url.includes('/api/agent/logs')) return jsonRes([]);
      if (url.includes('/api/agent/status')) return jsonRes({ running: false });
      return jsonRes(null);
    }) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <PlannerPage />
      </MemoryRouter>,
    );

    // Primera visita: llega la publicación del día 15
    expect(await screen.findByTestId(`mosaic-tile-${POST_DEC_15.id}`)).toBeInTheDocument();

    // Cambiamos a Piezas y volvemos a Calendario mientras la segunda carga sigue pendiente
    fireEvent.click(screen.getByRole('tab', { name: /^Piezas$/i }));
    fireEvent.click(screen.getByRole('tab', { name: /^Calendario$/i }));

    const remembered = await screen.findByTestId('remembered-tile');
    expect(remembered.querySelector('img')).toHaveClass('sl-img-loading');
    // No filtra el texto de la publicación mientras carga
    expect(screen.queryByText(/Post secreto del día 15/)).not.toBeInTheDocument();
    // Esas marcas no se arrastran ni se abren al pulsar
    expect(remembered).not.toHaveAttribute('draggable', 'true');
    fireEvent.click(remembered);
    expect(screen.queryByRole('dialog', { name: 'Detalle de la pieza' })).not.toBeInTheDocument();

    // Al llegar la lista nueva (p. ej. vacía), desaparecen las marcas recordadas
    secondPostsGate.resolve(
      { ok: true, status: 200, json: () => Promise.resolve([]) } as unknown as Response,
    );

    await waitFor(() => {
      expect(screen.queryByTestId('remembered-tile')).not.toBeInTheDocument();
    });
  });

  test('Volver al Calendario: aísla los días recordados por usuario', async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/posts')) return jsonRes([POST_DEC_15]);
      return jsonRes(null);
    }) as unknown as typeof fetch;

    // Visita del usuario u1 guarda sus días recordados
    const { unmount } = render(
      <MemoryRouter>
        <CalendarView
          accounts={[ACCOUNT_12]}
          timezone="Asia/Kuala_Lumpur"
          date={new Date(2026, 11, 15)}
          view="month"
        />
      </MemoryRouter>,
    );
    expect(await screen.findByTestId(`mosaic-tile-${POST_DEC_15.id}`)).toBeInTheDocument();
    unmount();

    // Usuario u2 abre el calendario con la lista aún pendiente: no ve los días de u1
    const tokenU2 = makeToken('u2');
    localStorage.setItem('authToken', tokenU2);
    vi.mocked(useAuth).mockReturnValue({
      token: tokenU2,
      syncCompleted: 0,
    } as ReturnType<typeof useAuth>);
    globalThis.fetch = vi.fn(() => new Promise<Response>(() => {})) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <CalendarView
          accounts={[ACCOUNT_12]}
          timezone="Asia/Kuala_Lumpur"
          date={new Date(2026, 11, 15)}
          view="month"
        />
      </MemoryRouter>,
    );

    expect(screen.getByText('Cargando publicaciones')).toBeInTheDocument();
    expect(screen.queryByTestId('remembered-tile')).not.toBeInTheDocument();
  });
});
