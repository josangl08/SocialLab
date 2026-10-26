import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, test, vi, beforeEach } from 'vitest';
import { HermesMind } from '../HermesMind';
import { apiClient } from '../../../api/client';

vi.mock('../../../api/client', () => ({ apiClient: { get: vi.fn() } }));
vi.mock('../../../context/AuthContext', () => ({ useAuth: () => ({ token: 't' }) }));
vi.mock('../rio/RioDeInfluencia', () => ({ RioDeInfluencia: () => <div /> }));
vi.mock('../orbita/OrbitaPanel', () => ({ OrbitaPanel: () => <div /> }));

describe('Pestaña Lecciones', () => {
  beforeEach(() => {
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url.includes('/performance-insights')) {
        return Promise.resolve([{ id: 1, title: 'Lección', summary: 'Resumen', confidence_score: 0.9, expires_at: '2026-11-01T00:00:00Z' }]);
      }
      if (url.includes('/decisions?')) {
        return Promise.resolve({ data: [] });
      }
      if (url.includes('/context-graph?')) {
        return Promise.resolve({ nodes: [], edges: [] });
      }
      if (url.includes('/proposals?')) {
        return Promise.resolve([]);
      }
      return Promise.resolve({});
    });
  });

  test('muestra confianza y caducidad de cada lección', async () => {
    render(<HermesMind accountId={7} />);
    fireEvent.click(await screen.findByText('Lecciones'));
    expect(await screen.findByText('Lección')).toBeInTheDocument();
    expect(screen.getByText(/Confianza: 90%/)).toBeInTheDocument();
    expect(screen.getByText(/Caduca:/)).toBeInTheDocument();
  });
});
