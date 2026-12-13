import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import AccountsPage from '../components/accounts/AccountsPage';

const renderPage = () => render(<MemoryRouter><AccountsPage /></MemoryRouter>);

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe('DisconnectAccountModal (desde AccountsPage)', () => {
  const activeAccount = {
    id: 7,
    username: 'ceramica.kuching',
    account_name: 'Taller de Cerámica',
    login_type: 'facebook',
    profile_picture_url: 'https://img.example.com/7.jpg',
    followers_count: 4820,
    expires_at: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString(),
    is_active: true,
    telegram_chat_id: 'chat-7',
    drive_folder_id: 'folder-7',
  };

  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.setItem('authToken', 'tok-test');
    window.confirm = vi.fn();
  });

  function setupFetch({
    summary = { published: 212, scheduled: 3, draft: 9, total: 224 },
    summaryOk = true,
    disconnectResult,
  }: {
    summary?: { published: number; scheduled: number; draft: number; total: number };
    summaryOk?: boolean;
    disconnectResult?: () => Promise<Response>;
  } = {}) {
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/instagram/accounts/7/summary')) {
        if (!summaryOk) {
          return Promise.resolve({
            ok: false,
            status: 500,
            json: () => Promise.resolve({ detail: 'Error' }),
          });
        }
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ data: summary }),
        });
      }
      if (url.includes('/instagram/accounts/7/connection') && init?.method === 'DELETE') {
        if (disconnectResult) return disconnectResult();
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ data: { cancelled_posts: summary.scheduled, not_cancelled_posts: 0 } }),
        });
      }
      if (url.includes('/instagram/accounts')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve([activeAccount]),
        });
      }
      if (url.includes('/api/drive/status')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ connected: true }),
        });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    });
    globalThis.fetch = fetchMock;
    return fetchMock;
  }

  test('muestra textos exactos, aviso ámbar cuando scheduled > 0 y enfoca "Conservar conexión"', async () => {
    setupFetch({ summary: { published: 212, scheduled: 3, draft: 9, total: 224 } });
    renderPage();

    await screen.findByText('@ceramica.kuching');
    fireEvent.click(screen.getAllByRole('button', { name: /^Desconectar$/i })[0]);

    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    const labelledBy = dialog.getAttribute('aria-labelledby');
    expect(labelledBy).toBeTruthy();
    const title = document.getElementById(labelledBy as string);
    expect(title).toHaveTextContent('¿Desconectar @ceramica.kuching?');

    expect(
      within(dialog).getByText(
        'SocialLab dejará de publicar, sincronizar y avisar por esta cuenta. Puedes reconectarla cuando quieras.'
      )
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText(
        'Se conservan las 224 publicaciones, las métricas, la estrategia y la memoria de Billy.'
      )
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText('3 publicaciones programadas volverán a borrador y no se publicarán.')
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText('Telegram se desvincula. Tendrás que vincularlo de nuevo al reconectar.')
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText('La carpeta de Drive deja de vigilarse hasta que reconectes.')
    ).toBeInTheDocument();

    const keepBtn = within(dialog).getByRole('button', { name: 'Conservar conexión' });
    const confirmBtn = within(dialog).getByRole('button', { name: 'Desconectar cuenta' });
    expect(keepBtn).toBeInTheDocument();
    expect(confirmBtn).toBeInTheDocument();
    expect(document.activeElement).toBe(keepBtn);
  });

  test('oculta el aviso ámbar de programados cuando scheduled === 0', async () => {
    setupFetch({ summary: { published: 10, scheduled: 0, draft: 2, total: 12 } });
    renderPage();

    await screen.findByText('@ceramica.kuching');
    fireEvent.click(screen.getAllByRole('button', { name: /^Desconectar$/i })[0]);

    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText(
        'Se conservan las 12 publicaciones, las métricas, la estrategia y la memoria de Billy.'
      )
    ).toBeInTheDocument();
    expect(within(dialog).queryByText(/volverán a borrador/i)).not.toBeInTheDocument();
  });

  test('si falla el resumen, abre igualmente sin cifra y con aviso genérico de programados', async () => {
    setupFetch({ summaryOk: false });
    renderPage();

    await screen.findByText('@ceramica.kuching');
    fireEvent.click(screen.getAllByRole('button', { name: /^Desconectar$/i })[0]);

    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText(
        'Se conservan las publicaciones, las métricas, la estrategia y la memoria de Billy.'
      )
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText('Las publicaciones programadas volverán a borrador y no se publicarán.')
    ).toBeInTheDocument();
  });

  test('Escape, clic en el fondo y "Conservar conexión" cierran sin llamar a DELETE y devuelven el foco', async () => {
    const fetchMock = setupFetch();
    renderPage();

    await screen.findByText('@ceramica.kuching');
    const disconnectBtn = screen.getAllByRole('button', { name: /^Desconectar$/i })[0];

    // 1. Escape
    fireEvent.click(disconnectBtn);
    await screen.findByRole('dialog');
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(document.activeElement).toBe(disconnectBtn);

    // 2. Clic en el fondo (scrim)
    fireEvent.click(disconnectBtn);
    const dialog2 = await screen.findByRole('dialog');
    const scrim = dialog2.parentElement as HTMLElement;
    fireEvent.click(scrim);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(document.activeElement).toBe(disconnectBtn);

    // 3. Botón "Conservar conexión"
    fireEvent.click(disconnectBtn);
    const dialog3 = await screen.findByRole('dialog');
    fireEvent.click(within(dialog3).getByRole('button', { name: 'Conservar conexión' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(document.activeElement).toBe(disconnectBtn);

    expect(
      fetchMock.mock.calls.some(([url, init]) => url.includes('/connection') && init?.method === 'DELETE')
    ).toBe(false);
  });

  test('mientras trabaja ("Desconectando…"), desactiva botones y Escape/fondo no cierran', async () => {
    const pending = deferred<Response>();
    setupFetch({ disconnectResult: () => pending.promise });
    renderPage();

    await screen.findByText('@ceramica.kuching');
    fireEvent.click(screen.getAllByRole('button', { name: /^Desconectar$/i })[0]);

    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Desconectar cuenta' }));

    const workingBtn = within(dialog).getByRole('button', { name: 'Desconectando…' });
    const keepBtn = within(dialog).getByRole('button', { name: 'Conservar conexión' });
    expect(workingBtn).toBeDisabled();
    expect(keepBtn).toBeDisabled();

    fireEvent.keyDown(window, { key: 'Escape' });
    fireEvent.click(dialog.parentElement as HTMLElement);
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    pending.resolve({
      ok: true,
      json: () => Promise.resolve({ data: { cancelled_posts: 3, not_cancelled_posts: 0 } }),
    } as Response);

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
  });

  test('al terminar, muestra el aviso "@ceramica.kuching desconectada" y mueve el foco a "Reconectar"', async () => {
    setupFetch();
    renderPage();

    await screen.findByText('@ceramica.kuching');
    fireEvent.click(screen.getAllByRole('button', { name: /^Desconectar$/i })[0]);

    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Desconectar cuenta' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    expect(screen.getByRole('status')).toHaveTextContent('@ceramica.kuching desconectada');
    const reconnectBtn = screen.getByRole('button', { name: /^Reconectar$/i });
    expect(document.activeElement).toBe(reconnectBtn);
  });

  test('si falla la desconexión, el modal sigue abierto con el aviso de error', async () => {
    setupFetch({
      disconnectResult: () =>
        Promise.resolve({
          ok: false,
          status: 500,
          json: () => Promise.resolve({ detail: 'Server error' }),
        } as Response),
    });
    renderPage();

    await screen.findByText('@ceramica.kuching');
    fireEvent.click(screen.getAllByRole('button', { name: /^Desconectar$/i })[0]);

    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Desconectar cuenta' }));

    const alert = await within(dialog).findByRole('alert');
    expect(alert).toHaveTextContent('No se ha desconectado la cuenta. Vuelve a intentarlo.');
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Desconectar cuenta' })).not.toBeDisabled();
    expect(within(dialog).getByRole('button', { name: 'Conservar conexión' })).not.toBeDisabled();
  });

  test('Tab y Shift+Tab quedan atrapados dentro del modal', async () => {
    setupFetch();
    renderPage();

    await screen.findByText('@ceramica.kuching');
    fireEvent.click(screen.getAllByRole('button', { name: /^Desconectar$/i })[0]);

    const dialog = await screen.findByRole('dialog');
    const keepBtn = within(dialog).getByRole('button', { name: 'Conservar conexión' });
    const confirmBtn = within(dialog).getByRole('button', { name: 'Desconectar cuenta' });

    // Desde el primer foco (Conservar conexión), Shift+Tab vuelve al último (Desconectar cuenta)
    keepBtn.focus();
    fireEvent.keyDown(dialog, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(confirmBtn);

    // Desde el último (Desconectar cuenta), Tab vuelve al primero (Conservar conexión)
    fireEvent.keyDown(dialog, { key: 'Tab' });
    expect(document.activeElement).toBe(keepBtn);
  });
});
