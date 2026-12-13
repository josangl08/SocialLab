import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import AccountsPage from '../components/accounts/AccountsPage';

const renderPage = () => render(<MemoryRouter><AccountsPage /></MemoryRouter>);

describe('AccountsPage Component', () => {
  const mockToken = 'mock-auth-token-xyz';
  const mockAccounts = [
    {
      id: 1,
      username: 'active_user',
      account_name: 'Active Account',
      profile_picture_url: 'http://img/1.png',
      followers_count: 5000,
      expires_at: new Date(Date.now() + 10 * 24 * 60 * 60 * 1000).toISOString(), // 10 days in future -> valid
      is_active: true,
      telegram_chat_id: '12345',
      drive_folder_id: 'folder-1'
    },
    {
      id: 2,
      username: 'expired_user',
      account_name: 'Expired Account',
      profile_picture_url: null,
      followers_count: 10,
      expires_at: new Date(Date.now() - 2 * 24 * 60 * 60 * 1000).toISOString(), // 2 days in past -> expired
      is_active: true,
      telegram_chat_id: null,
      drive_folder_id: null
    },
    {
      id: 3,
      username: 'revoked_user',
      account_name: 'Revoked Account',
      profile_picture_url: null,
      followers_count: 20,
      expires_at: new Date(Date.now() + 20 * 24 * 60 * 60 * 1000).toISOString(), // 20 days in future
      token_invalid: true, // but Meta already invalidated it (e.g. password change)
      is_active: true,
      telegram_chat_id: null,
      drive_folder_id: null
    }
  ];

  beforeEach(() => {
    vi.clearAllMocks();
    
    // Mock localStorage
    const store: Record<string, string> = {};
    const mockLocalStorage = {
      getItem: (key: string) => store[key] || null,
      setItem: (key: string, value: string) => { store[key] = value; },
      removeItem: (key: string) => { delete store[key]; },
      clear: () => { for (const k in store) delete store[k]; }
    };
    Object.defineProperty(window, 'localStorage', {
      value: mockLocalStorage,
      writable: true
    });
    
    window.localStorage.setItem('authToken', mockToken);
    
    // Mock global fetch
    globalThis.fetch = vi.fn().mockImplementation((url: string, options?: any) => {
      if (url.includes('/instagram/accounts') && (!options || (options.method !== 'DELETE' && options.method !== 'PATCH' && options.method !== 'PUT'))) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(mockAccounts),
        });
      }
      if (url.includes('/api/telegram/generate-link-token')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ token: 'mock-link-token-abc', expires_at: '2026-06-01T00:00:00Z' }),
        });
      }
      if (url.includes('/api/drive/status')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ connected: false, scopes: [], connected_at: null }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({ success: true }),
      });
    });
    
    // Mock window.confirm
    window.confirm = vi.fn().mockReturnValue(true);
    // Mock window.alert
    window.alert = vi.fn();
  });

  test('renders page title and list of accounts with badges', async () => {
    renderPage();

    // Wait for loading to finish and accounts to show
    await waitFor(() => {
      expect(screen.getByText('@active_user')).toBeInTheDocument();
    });

    // Verify page header is rendered
    expect(screen.getByText(/Cuentas de Instagram/i)).toBeInTheDocument();

    expect(screen.getByText('@expired_user')).toBeInTheDocument();

    // Check status badges
    expect(screen.getByText(/Conectada/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Reconectar/i).length).toBeGreaterThan(0);

    // Verify followers count is displayed correctly
    expect(screen.getByText(/5.000 seguidores/i)).toBeInTheDocument();
    expect(screen.getByText(/10 seguidores/i)).toBeInTheDocument();
  });

  test('shows "Reconectar" for a token_invalid account even with a future expires_at', async () => {
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('@revoked_user')).toBeInTheDocument();
    });

    const revokedCard = screen.getByText('@revoked_user').closest('.st-account-card') as HTMLElement;
    expect(within(revokedCard).getAllByText(/Reconectar/i).length).toBeGreaterThan(0);
    expect(within(revokedCard).queryByText(/Conectada/i)).not.toBeInTheDocument();
  });

  test('opens disconnect modal instead of window.confirm and transitions card to disconnected', async () => {
    const fetchMock = vi.fn().mockImplementation((url: string, options?: RequestInit) => {
      if (url.includes('/instagram/accounts/1/summary')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ data: { published: 4, scheduled: 1, draft: 2, total: 7 } }),
        });
      }
      if (url.includes('/instagram/accounts/1/connection') && options?.method === 'DELETE') {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ data: { cancelled_posts: 1, not_cancelled_posts: 0 } }),
        });
      }
      if (url.includes('/instagram/accounts')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(mockAccounts),
        });
      }
      if (url.includes('/api/drive/status')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ connected: false, scopes: [], connected_at: null }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({ success: true }),
      });
    });
    globalThis.fetch = fetchMock;

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('@active_user')).toBeInTheDocument();
    });

    const activeUserCard = screen.getByText('@active_user').closest('.st-account-card') as HTMLElement;
    const disconnectBtn = within(activeUserCard).getByRole('button', { name: /^Desconectar$/i });

    fireEvent.click(disconnectBtn);

    // Nunca se usa window.confirm
    expect(window.confirm).not.toHaveBeenCalled();

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('¿Desconectar @active_user?')).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Desconectar cuenta' }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        'http://localhost:8000/instagram/accounts/1/connection',
        expect.objectContaining({ method: 'DELETE' })
      );
    });

    // La tarjeta sigue en pantalla en estado Desconectada
    expect(screen.getByText('@active_user')).toBeInTheDocument();
    expect(screen.getByText('Desconectada')).toBeInTheDocument();
    expect(screen.getByText('@expired_user')).toBeInTheDocument();
  });

  test('displays info alert if accounts list is empty', async () => {
    // Override fetch to return empty list
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: () => Promise.resolve([]),
    });

    renderPage();

    await waitFor(() => {
      expect(screen.getByText(/No tienes cuentas de Instagram conectadas/i)).toBeInTheDocument();
    });
  });

  test('renders Telegram section: Link Telegram when chat ID is null, Linked badge when chat ID is set', async () => {
    renderPage();

    // Wait for accounts to load
    await waitFor(() => {
      expect(screen.getByText('@active_user')).toBeInTheDocument();
    });

    const activeUserCard = screen.getByText('@active_user').closest('.st-account-card') as HTMLElement;
    const expiredUserCard = screen.getByText('@expired_user').closest('.st-account-card') as HTMLElement;

    // Active user has telegram_chat_id: '12345' -> shows "Vinculado" and "Unlink"
    expect(within(activeUserCard).getAllByText(/Vinculado/i).length).toBeGreaterThan(0);
    expect(within(activeUserCard).getAllByRole('button', { name: /Unlink/i }).length).toBeGreaterThan(0);

    // Expired user has telegram_chat_id: null -> should show Link Telegram button
    expect(within(expiredUserCard).getByRole('button', { name: /Link Telegram/i })).toBeInTheDocument();
  });

  test('clicking Link Telegram calls generate-link-token and displays the linking token', async () => {
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('@expired_user')).toBeInTheDocument();
    });

    const expiredUserCard = screen.getByText('@expired_user').closest('.st-account-card') as HTMLElement;
    const linkBtn = within(expiredUserCard).getByRole('button', { name: /Link Telegram/i });

    fireEvent.click(linkBtn);

    // Should call generate-link-token endpoint
    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        'http://localhost:8000/api/telegram/generate-link-token',
        expect.objectContaining({ method: 'POST' })
      );
    });

    // Should display the generated token 'mock-link-token-abc' on the screen
    await waitFor(() => {
      expect(screen.getByText(/mock-link-token-abc/i)).toBeInTheDocument();
    });
  });

  test('clicking Unlink calls API to clear telegram_chat_id and updates state', async () => {
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('@active_user')).toBeInTheDocument();
    });

    const activeUserCard = screen.getByText('@active_user').closest('.st-account-card') as HTMLElement;
    const unlinkBtn = within(activeUserCard).getAllByRole('button', { name: /Unlink/i })[0];

    // Mock confirm dialog
    window.confirm = vi.fn().mockReturnValue(true);

    fireEvent.click(unlinkBtn);

    // Should call update endpoint
    await waitFor(() => {
      const call = (globalThis.fetch as any).mock.calls.find(([url]: any) => url.includes('/accounts/1'));
      expect(call).toBeDefined();
      const [, options] = call;
      expect(options.method === 'PATCH' || options.method === 'PUT').toBe(true);
      const body = JSON.parse(options.body);
      expect(body.telegram_chat_id).toBeNull();
    });
  });

  // --- Google Drive OAuth Extension Tests ---

  test('renders "Conectar Drive" button placeholder when driveConnected is false', async () => {
    renderPage();
    await waitFor(() => {
      expect(screen.getByText('@active_user')).toBeInTheDocument();
    });

    expect(screen.getAllByRole('button', { name: /Conectar Drive/i }).length).toBeGreaterThan(0);
  });

  test('renders "Drive conectado" placeholder when driveConnected is true', async () => {
    // Mock drive status as connected
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/drive/status')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ connected: true, scopes: ['drive'], connected_at: '2026-06-30T10:00:00Z' }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve(mockAccounts),
      });
    });

    renderPage();
    await waitFor(() => {
      expect(screen.getByText('@active_user')).toBeInTheDocument();
    });

    expect(screen.getAllByText(/Drive conectado/i).length).toBeGreaterThan(0);
  });

  test('handles drive_connected=true URL search parameter', async () => {
    const originalLocation = window.location;
    delete (window as any).location;
    window.location = {
      ...originalLocation,
      search: '?drive_connected=true',
    } as any;

    const replaceStateSpy = vi.spyOn(window.history, 'replaceState');

    renderPage();

    await waitFor(() => {
      expect(replaceStateSpy).toHaveBeenCalled();
    });

    (window as any).location = originalLocation;
  });

  test('?instagram_error=no_linked_page explica que falta vincular Instagram a una Página', async () => {
    const originalLocation = window.location;
    delete (window as any).location;
    window.location = { ...originalLocation, search: '?instagram_error=no_linked_page' } as any;
    const replaceStateSpy = vi.spyOn(window.history, 'replaceState');

    renderPage();

    expect(await screen.findByRole('alert')).toHaveTextContent(/cuenta profesional de Instagram vinculada/);
    expect(replaceStateSpy).toHaveBeenCalled();
    (window as any).location = originalLocation;
  });

  const mixedAccounts = [
    {
      id: 1,
      username: 'fb_user',
      account_name: 'FB Connected',
      login_type: 'facebook',
      profile_picture_url: null,
      expires_at: new Date(Date.now() + 10 * 24 * 60 * 60 * 1000).toISOString(),
      is_active: true,
    },
    {
      id: 2,
      username: 'ig_user',
      account_name: 'IG Connected',
      login_type: 'instagram',
      profile_picture_url: null,
      expires_at: new Date(Date.now() - 2 * 24 * 60 * 60 * 1000).toISOString(),
      is_active: true,
    },
  ];

  const renderMixed = async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/instagram/login-url') && init?.method === 'POST') {
        const body = init.body ? JSON.parse(String(init.body)) : {};
        const acc = body.account_id ? `&account_id=${body.account_id}` : '';
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ url: `https://oauth.meta.test/authorize?method=${body.method}${acc}` }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve(url.includes('/api/drive/status') ? { connected: false } : mixedAccounts),
      });
    });
    renderPage();
    await waitFor(() => expect(screen.getByText('@fb_user')).toBeInTheDocument());
  };

  const withMockLocation = async (fn: () => Promise<void> | void) => {
    const originalLocation = window.location;
    const setLocation = (value: unknown) =>
      Object.defineProperty(window, 'location', { value, writable: true, configurable: true });
    setLocation({ href: '' });
    try { await fn(); } finally { setLocation(originalLocation); }
  };

  test('cada tarjeta muestra con qué login está conectada y lo que no incluye', async () => {
    await renderMixed();

    const fbCard = screen.getByText('@fb_user').closest('.st-account-card') as HTMLElement;
    const igCard = screen.getByText('@ig_user').closest('.st-account-card') as HTMLElement;
    expect(within(fbCard).getByText(/Conectada con Facebook/)).toBeInTheDocument();
    expect(within(fbCard).getByText(/reconectar cada 90 días/i)).toBeInTheDocument();
    expect(within(igCard).getByText(/Conectada con Instagram/)).toBeInTheDocument();
    expect(within(igCard).getByText(/No importa colaboraciones/)).toBeInTheDocument();
  });

  test('"Conectar cuenta" abre el selector con las dos opciones y redirige con el método elegido', async () => {
    await renderMixed();

    fireEvent.click(screen.getByRole('button', { name: /Conectar cuenta/i }));
    const dialog = screen.getByRole('dialog');
    const facebook = within(dialog).getByRole('region', { name: 'Facebook' });
    expect(within(facebook).getByText(/Importar Stories/)).toBeInTheDocument();
    expect(within(facebook).getByText(/Ser administrador de esa Página/)).toBeInTheDocument();
    const instagram = within(dialog).getByRole('region', { name: 'Instagram' });
    expect(within(instagram).getByText(/Importar Stories/).closest('li')).toHaveClass('lm-yes');
    expect(within(instagram).getByText(/Importar colaboraciones/).closest('li')).toHaveClass('lm-no');
    expect(within(dialog).getByText(/Stories de mejores amigos no se importan/)).toBeInTheDocument();

    await withMockLocation(async () => {
      fireEvent.click(within(facebook).getByRole('button', { name: /Conectar con Facebook/i }));
      await waitFor(() => {
        expect(window.location.href).toContain('https://oauth.meta.test/authorize');
      });
      expect(window.location.href).toContain('method=facebook');
      expect(window.location.href).not.toContain('account_id');
      expect(window.location.href).not.toContain('token=');
    });
  });

  test('"Cambiar" abre el selector marcando el login actual y reconecta la misma cuenta', async () => {
    await renderMixed();

    const fbCard = screen.getByText('@fb_user').closest('.st-account-card') as HTMLElement;
    fireEvent.click(within(fbCard).getByRole('button', { name: 'Cambiar' }));
    const dialog = screen.getByRole('dialog');
    expect(within(within(dialog).getByRole('region', { name: 'Facebook' })).getByText('Actual')).toBeInTheDocument();

    await withMockLocation(async () => {
      fireEvent.click(within(dialog).getByRole('button', { name: /Conectar con Instagram/i }));
      await waitFor(() => {
        expect(window.location.href).toContain('https://oauth.meta.test/authorize');
      });
      expect(window.location.href).toContain('method=instagram');
      expect(window.location.href).toContain('account_id=1');
      expect(window.location.href).not.toContain('token=');
    });
  });

  test('Escape cierra el selector', async () => {
    await renderMixed();

    fireEvent.click(screen.getByRole('button', { name: /Conectar cuenta/i }));
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  test('"Reconectar" reutiliza el login de la cuenta sin abrir el selector', async () => {
    await renderMixed();

    const igCard = screen.getByText('@ig_user').closest('.st-account-card') as HTMLElement;
    await withMockLocation(async () => {
      fireEvent.click(within(igCard).getByRole('button', { name: /^Reconectar$/i }));
      await waitFor(() => {
        expect(window.location.href).toContain('https://oauth.meta.test/authorize');
      });
      expect(window.location.href).toContain('method=instagram');
      expect(window.location.href).toContain('account_id=2');
      expect(window.location.href).not.toContain('token=');
    });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  test('cada tarjeta enlaza a su página de estrategia', async () => {
    renderPage();
    const links = await screen.findAllByRole('link', { name: /Estrategia →/ });
    expect(links[0].getAttribute('href')).toMatch(/^\/strategy\?account=\d+$/);
  });

  // --- Desconectar y eliminar cuenta (desconectar-cuenta) ---

  test('pide /instagram/accounts?include_inactive=true al cargar la página', async () => {
    renderPage();
    await waitFor(() => {
      expect(screen.getByText('@active_user')).toBeInTheDocument();
    });

    expect(globalThis.fetch).toHaveBeenCalledWith(
      'http://localhost:8000/instagram/accounts?include_inactive=true',
      expect.any(Object)
    );
  });

  test('la cuenta conectada no muestra "Eliminar cuenta y datos" y su botón "Desconectar" no es de peligro', async () => {
    renderPage();
    await waitFor(() => {
      expect(screen.getByText('@active_user')).toBeInTheDocument();
    });

    const activeCard = screen.getByText('@active_user').closest('.st-account-card') as HTMLElement;
    expect(within(activeCard).queryByRole('button', { name: /Eliminar/i })).not.toBeInTheDocument();

    const disconnectBtn = within(activeCard).getByRole('button', { name: /^Desconectar$/i });
    expect(disconnectBtn.className).not.toMatch(/danger/);
    expect(disconnectBtn.querySelector('.bi-trash')).toBeNull();
  });

  test('tarjeta desconectada muestra solo los bloques del diseño en orden, sin conexión ni controles de Telegram o Drive', async () => {
    const accountsWithDisconnected = [
      {
        id: 9,
        username: 'billy.pruebas',
        account_name: 'Cuenta de pruebas',
        login_type: 'instagram',
        profile_picture_url: 'https://img.example.com/9.jpg',
        followers_count: 38,
        expires_at: new Date(Date.now() + 20 * 24 * 60 * 60 * 1000).toISOString(),
        is_active: false,
        token_invalid: true,
        telegram_chat_id: null,
        drive_folder_id: 'folder-9',
      },
    ];

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/instagram/accounts/9/summary')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ data: { published: 14, scheduled: 0, draft: 5, total: 19 } }),
        });
      }
      if (url.includes('/instagram/login-url') && init?.method === 'POST') {
        const body = init.body ? JSON.parse(String(init.body)) : {};
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({ url: `https://oauth.meta.test/authorize?method=${body.method}&account_id=${body.account_id}` }),
        });
      }
      if (url.includes('/instagram/accounts')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(accountsWithDisconnected),
        });
      }
      if (url.includes('/api/drive/status')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve({ connected: true }) });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    });

    renderPage();

    const handle = await screen.findByText('@billy.pruebas');
    const card = handle.closest('.st-account-card') as HTMLElement;

    // 1. Cabecera: @usuario y account_name (sin "Conectada con...")
    const accountName = within(card).getByText('Cuenta de pruebas');
    expect(within(card).queryByText(/Conectada con/i)).not.toBeInTheDocument();
    expect(within(card).queryByRole('button', { name: 'Cambiar' })).not.toBeInTheDocument();
    expect(within(card).queryByText(/seguidores/i)).not.toBeInTheDocument();
    expect(within(card).queryByRole('link', { name: /Estrategia/i })).not.toBeInTheDocument();

    // 2. Estado: Desconectada
    const statusPill = within(card).getByText('Desconectada');

    // 3. Nota con total de publicaciones
    const note = await within(card).findByText((_, el) =>
      el?.tagName !== 'BODY' &&
      el?.textContent ===
        'Sus 19 publicaciones, las métricas y la configuración se conservan. No aparece en el resto de la app hasta que la reconectes.'
    );

    // 4. Acciones: Reconectar y Eliminar cuenta y datos
    const reconnectBtn = within(card).getByRole('button', { name: 'Reconectar' });
    const deleteBtn = within(card).getByRole('button', { name: 'Eliminar cuenta y datos' });

    // 5. Telegram: etiqueta TELEGRAM y texto atenuado, sin controles Link/Unlink
    expect(within(card).getByText(/^Telegram$/i)).toBeInTheDocument();
    const telegramRow = within(card).getByText('Vincúlalo de nuevo al reconectar');
    expect(within(card).queryByRole('button', { name: /Link Telegram/i })).not.toBeInTheDocument();
    expect(within(card).queryByRole('button', { name: /Unlink/i })).not.toBeInTheDocument();

    // 6. Google Drive: Carpeta guardada, sin vigilar (sin Conectar Drive ni input)
    expect(within(card).getByText(/^Google Drive$/i)).toBeInTheDocument();
    const driveRow = within(card).getByText('Carpeta guardada, sin vigilar');
    expect(within(card).queryByRole('button', { name: /Conectar Drive/i })).not.toBeInTheDocument();
    expect(within(card).queryByRole('textbox')).not.toBeInTheDocument();

    // Orden exacto en el DOM
    const ordered = [handle, accountName, statusPill, note, reconnectBtn, deleteBtn, telegramRow, driveRow];
    for (let i = 0; i < ordered.length - 1; i++) {
      expect(
        ordered[i].compareDocumentPosition(ordered[i + 1]) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
    }

    // "Reconectar" abre el flujo OAuth con el login_type y account_id de la cuenta
    await withMockLocation(async () => {
      fireEvent.click(reconnectBtn);
      await waitFor(() => {
        expect(window.location.href).toContain('method=instagram');
        expect(window.location.href).toContain('account_id=9');
      });
    });
  });

  test('tarjeta desconectada omite fila de Drive si no tiene carpeta y muestra nota sin cifra si falla el resumen', async () => {
    const noDriveAccount = [
      {
        id: 10,
        username: 'sin.drive',
        account_name: 'Sin carpeta',
        login_type: 'facebook',
        profile_picture_url: null,
        is_active: false,
        telegram_chat_id: null,
        drive_folder_id: null,
      },
    ];

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/instagram/accounts/10/summary')) {
        return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({}) });
      }
      if (url.includes('/instagram/accounts')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve(noDriveAccount) });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ connected: false }) });
    });

    renderPage();

    const handle = await screen.findByText('@sin.drive');
    const card = handle.closest('.st-account-card') as HTMLElement;

    expect(
      await within(card).findByText(
        'Sus publicaciones, las métricas y la configuración se conservan. No aparece en el resto de la app hasta que la reconectes.'
      )
    ).toBeInTheDocument();
    expect(within(card).queryByText('Carpeta guardada, sin vigilar')).not.toBeInTheDocument();
    expect(within(card).queryByText(/GOOGLE DRIVE/i)).not.toBeInTheDocument();
  });
});
