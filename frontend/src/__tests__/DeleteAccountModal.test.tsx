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

describe('DeleteAccountModal (desde AccountsPage)', () => {
  const disconnectedAccount = {
    id: 9,
    username: 'Billy.Pruebas',
    account_name: 'Cuenta de pruebas',
    login_type: 'instagram',
    profile_picture_url: null,
    followers_count: 38,
    expires_at: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString(),
    is_active: false,
    token_invalid: true,
    telegram_chat_id: null,
    drive_folder_id: 'folder-9',
  };

  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.setItem('authToken', 'tok-test');
    window.confirm = vi.fn();
  });

  function setupFetch({
    summaryHandler,
    deleteHandler,
  }: {
    summaryHandler?: () => Promise<Response>;
    deleteHandler?: () => Promise<Response>;
  } = {}) {
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/instagram/accounts/9/summary')) {
        if (summaryHandler) return summaryHandler();
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ data: { published: 14, scheduled: 0, draft: 5, total: 19 } }),
        });
      }
      if (url.endsWith('/instagram/accounts/9') && init?.method === 'DELETE') {
        if (deleteHandler) return deleteHandler();
        return Promise.resolve({ ok: true, status: 204, json: () => Promise.resolve(undefined) });
      }
      if (url.includes('/instagram/accounts')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve([disconnectedAccount]),
        });
      }
      if (url.includes('/api/drive/status')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ connected: false }),
        });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    });
    globalThis.fetch = fetchMock;
    return fetchMock;
  }

  test('muestra esqueleto con aria-busy="true" mientras carga el resumen y desactiva el campo', async () => {
    const pendingSummary = deferred<Response>();
    setupFetch({ summaryHandler: () => pendingSummary.promise });
    renderPage();

    await screen.findByText('@Billy.Pruebas');
    fireEvent.click(screen.getByRole('button', { name: 'Eliminar cuenta y datos' }));

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('¿Eliminar @Billy.Pruebas y todos sus datos?')).toBeInTheDocument();
    expect(
      within(dialog).getByText(
        'Se borra la cuenta de SocialLab con todo lo que cuelga de ella. Tu cuenta de Instagram no cambia.'
      )
    ).toBeInTheDocument();

    const busy = within(dialog).getByLabelText('Contando publicaciones');
    expect(busy).toHaveAttribute('aria-busy', 'true');

    const input = within(dialog).getByLabelText('Escribe @Billy.Pruebas para confirmar');
    expect(input).toBeDisabled();
    expect(within(dialog).getByRole('button', { name: 'Eliminar cuenta' })).toBeDisabled();

    pendingSummary.resolve({
      ok: true,
      json: () => Promise.resolve({ data: { published: 14, scheduled: 0, draft: 5, total: 19 } }),
    } as Response);

    await waitFor(() => {
      expect(input).not.toBeDisabled();
    });
  });

  test('muestra recuentos por estado, lista de pérdidas, aviso "No se puede deshacer." y enfoca "Conservar cuenta"', async () => {
    setupFetch();
    renderPage();

    await screen.findByText('@Billy.Pruebas');
    fireEvent.click(screen.getByRole('button', { name: 'Eliminar cuenta y datos' }));

    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByText('14');

    const pub = within(dialog).getByText('Publicadas');
    const prog = within(dialog).getByText('Programadas');
    const bor = within(dialog).getByText('Borradores');
    expect(pub.compareDocumentPosition(prog) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(prog.compareDocumentPosition(bor) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(dialog).getByText('14')).toBeInTheDocument();
    expect(within(dialog).getByText('0')).toBeInTheDocument();
    expect(within(dialog).getByText('5')).toBeInTheDocument();

    expect(within(dialog).getByText('Métricas, audiencia e historial de seguidores')).toBeInTheDocument();
    expect(within(dialog).getByText('Estrategia, campañas y referentes')).toBeInTheDocument();
    expect(within(dialog).getByText('Memoria de Billy, decisiones y lecciones')).toBeInTheDocument();
    expect(within(dialog).getByText('Sesiones y propuestas de Studio')).toBeInTheDocument();
    expect(within(dialog).getByText('No se puede deshacer.')).toBeInTheDocument();

    const input = within(dialog).getByLabelText('Escribe @Billy.Pruebas para confirmar');
    expect(input).toHaveAttribute('placeholder', '@Billy.Pruebas');
    expect(input).toHaveAttribute('autocomplete', 'off');
    expect(input).toHaveAttribute('spellcheck', 'false');

    const keepBtn = within(dialog).getByRole('button', { name: 'Conservar cuenta' });
    expect(document.activeElement).toBe(keepBtn);
  });

  test('si falla el resumen, muestra aviso rojo con "Volver a contar", campo desactivado y reintenta al pulsarlo', async () => {
    let calls = 0;
    setupFetch({
      summaryHandler: () => {
        calls += 1;
        if (calls === 1) {
          return Promise.resolve({
            ok: false,
            status: 500,
            json: () => Promise.resolve({ detail: 'Error' }),
          } as Response);
        }
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ data: { published: 14, scheduled: 0, draft: 5, total: 19 } }),
        } as Response);
      },
    });
    renderPage();

    await screen.findByText('@Billy.Pruebas');
    fireEvent.click(screen.getByRole('button', { name: 'Eliminar cuenta y datos' }));

    const dialog = await screen.findByRole('dialog');
    const alert = await within(dialog).findByRole('alert');
    expect(alert).toHaveTextContent(
      'No se ha podido contar lo que se borrará. Vuelve a intentarlo antes de eliminar.'
    );

    const input = within(dialog).getByLabelText('Escribe @Billy.Pruebas para confirmar');
    expect(input).toBeDisabled();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Volver a contar' }));

    await within(dialog).findByText('14');
    expect(input).not.toBeDisabled();
  });

  test('el botón "Eliminar cuenta" sigue desactivado hasta escribir @usuario exacto (distingue mayúsculas y exige @)', async () => {
    setupFetch();
    renderPage();

    await screen.findByText('@Billy.Pruebas');
    fireEvent.click(screen.getByRole('button', { name: 'Eliminar cuenta y datos' }));

    const dialog = await screen.findByRole('dialog');
    const input = await within(dialog).findByLabelText('Escribe @Billy.Pruebas para confirmar');
    await waitFor(() => expect(input).not.toBeDisabled());
    const deleteBtn = within(dialog).getByRole('button', { name: 'Eliminar cuenta' });

    expect(deleteBtn).toBeDisabled();

    fireEvent.change(input, { target: { value: 'Billy.Pruebas' } });
    expect(deleteBtn).toBeDisabled();

    fireEvent.change(input, { target: { value: '@billy.pruebas' } });
    expect(deleteBtn).toBeDisabled();

    fireEvent.change(input, { target: { value: '@Billy.Pruebas_x' } });
    expect(deleteBtn).toBeDisabled();

    fireEvent.change(input, { target: { value: '  @Billy.Pruebas  ' } });
    expect(deleteBtn).not.toBeDisabled();

    fireEvent.change(input, { target: { value: '@Billy.Pruebas' } });
    expect(deleteBtn).not.toBeDisabled();
  });

  test('Escape, clic en fondo y "Conservar cuenta" cierran sin llamar a DELETE y devuelven el foco', async () => {
    const fetchMock = setupFetch();
    renderPage();

    await screen.findByText('@Billy.Pruebas');
    const openBtn = screen.getByRole('button', { name: 'Eliminar cuenta y datos' });

    fireEvent.click(openBtn);
    await screen.findByRole('dialog');
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(document.activeElement).toBe(openBtn);

    fireEvent.click(openBtn);
    const d2 = await screen.findByRole('dialog');
    fireEvent.click(d2.parentElement as HTMLElement);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(document.activeElement).toBe(openBtn);

    fireEvent.click(openBtn);
    const d3 = await screen.findByRole('dialog');
    fireEvent.click(within(d3).getByRole('button', { name: 'Conservar cuenta' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(document.activeElement).toBe(openBtn);

    expect(
      fetchMock.mock.calls.some(([url, init]) => url.endsWith('/instagram/accounts/9') && init?.method === 'DELETE')
    ).toBe(false);
  });

  test('mientras trabaja ("Eliminando…"), desactiva botones y Escape/fondo no cierran', async () => {
    const pendingDelete = deferred<Response>();
    setupFetch({ deleteHandler: () => pendingDelete.promise });
    renderPage();

    await screen.findByText('@Billy.Pruebas');
    fireEvent.click(screen.getByRole('button', { name: 'Eliminar cuenta y datos' }));

    const dialog = await screen.findByRole('dialog');
    const input = await within(dialog).findByLabelText('Escribe @Billy.Pruebas para confirmar');
    await waitFor(() => expect(input).not.toBeDisabled());
    fireEvent.change(input, { target: { value: '@Billy.Pruebas' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Eliminar cuenta' }));

    expect(within(dialog).getByRole('button', { name: 'Eliminando…' })).toBeDisabled();
    expect(within(dialog).getByRole('button', { name: 'Conservar cuenta' })).toBeDisabled();

    fireEvent.keyDown(window, { key: 'Escape' });
    fireEvent.click(dialog.parentElement as HTMLElement);
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    pendingDelete.resolve({ ok: true, status: 204 } as Response);
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
  });

  test('al confirmar, llama a DELETE, la tarjeta desaparece, avisa y enfoca el título de la página', async () => {
    const fetchMock = setupFetch();
    renderPage();

    await screen.findByText('@Billy.Pruebas');
    fireEvent.click(screen.getByRole('button', { name: 'Eliminar cuenta y datos' }));

    const dialog = await screen.findByRole('dialog');
    const input = await within(dialog).findByLabelText('Escribe @Billy.Pruebas para confirmar');
    await waitFor(() => expect(input).not.toBeDisabled());
    fireEvent.change(input, { target: { value: '@Billy.Pruebas' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Eliminar cuenta' }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        'http://localhost:8000/instagram/accounts/9',
        expect.objectContaining({ method: 'DELETE' })
      );
    });

    await waitFor(() => {
      expect(screen.queryByText('@Billy.Pruebas')).not.toBeInTheDocument();
    });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('@Billy.Pruebas eliminada');
    expect(document.activeElement).toBe(screen.getByRole('heading', { name: /Cuentas de Instagram/i }));
  });

  test('si falla DELETE, el modal sigue abierto con "No se ha eliminado la cuenta. Vuelve a intentarlo."', async () => {
    setupFetch({
      deleteHandler: () =>
        Promise.resolve({
          ok: false,
          status: 500,
          json: () => Promise.resolve({ detail: 'DB error' }),
        } as Response),
    });
    renderPage();

    await screen.findByText('@Billy.Pruebas');
    fireEvent.click(screen.getByRole('button', { name: 'Eliminar cuenta y datos' }));

    const dialog = await screen.findByRole('dialog');
    const input = await within(dialog).findByLabelText('Escribe @Billy.Pruebas para confirmar');
    await waitFor(() => expect(input).not.toBeDisabled());
    fireEvent.change(input, { target: { value: '@Billy.Pruebas' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Eliminar cuenta' }));

    const alert = await within(dialog).findByRole('alert');
    expect(alert).toHaveTextContent('No se ha eliminado la cuenta. Vuelve a intentarlo.');
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText('@Billy.Pruebas')).toBeInTheDocument();
  });
});
