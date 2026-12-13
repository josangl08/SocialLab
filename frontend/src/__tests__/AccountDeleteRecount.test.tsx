import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { test, expect, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import AccountsPage from '../components/accounts/AccountsPage';

test('al abrir «Eliminar» se vuelve a contar lo que se borrará, sin usar la cifra de la tarjeta', async () => {
  window.localStorage.setItem('authToken', 'tok-test');
  let published = 14;
  globalThis.fetch = vi.fn().mockImplementation((url: string) => {
    const body = url.includes('/summary')
      ? { data: { published, scheduled: 0, draft: 0, total: published } }
      : url.includes('/instagram/accounts')
        ? [{ id: 9, username: 'billy.pruebas', account_name: 'Pruebas', is_active: false }]
        : {};
    return Promise.resolve({ ok: true, json: () => Promise.resolve(body) });
  });
  render(<MemoryRouter><AccountsPage /></MemoryRouter>);
  await screen.findByText('14 publicaciones');

  published = 15;
  fireEvent.click(screen.getByRole('button', { name: 'Eliminar cuenta y datos' }));

  const dialog = await screen.findByRole('dialog');
  await waitFor(() => expect(within(dialog).getByText('15')).toBeInTheDocument());
});
