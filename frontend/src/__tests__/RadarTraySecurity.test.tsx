/**
 * Tests desde spec (`specs/application-security` § Safe Radar Source Links) y design.md (AD-2):
 * fuentes no http(s) no se pintan como <a href> ejecutables; la segura sigue siendo enlace.
 */
import { render, screen } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { RadarTray } from '../components/studio/RadarTray';
import { mockFetch } from './helpers/mockFetch';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

describe('RadarTray — seguridad de enlaces de fuentes (AD-2)', () => {
  beforeEach(() => {
    mockFetch([
      {
        url: '/api/workshops/radar/recommendations/7?status=pending',
        response: {
          data: [
            {
              id: 501,
              account_id: 7,
              insight_type: 'algorithm_directive',
              insight_key: 'rec-fuentes-mixtas',
              title: 'Recomendación con fuentes mixtas',
              summary: 'Comprueba enlaces seguros e inseguros.',
              status: 'pending',
              category: 'formatos',
              fit: 'encaja',
              fit_reason: 'Encaja con el público.',
              action: { type: 'context', workshops: ['editorial_planner'] },
              sources: [
                {
                  title: 'Fuente XSS peligrosa',
                  domain: '',
                  url: 'javascript:alert(1)',
                },
                {
                  title: 'Fuente data peligrosa',
                  domain: '',
                  url: 'data:text/html,<script>alert(1)</script>',
                },
                {
                  title: 'Fuente HTTPS válida',
                  domain: 'creators.instagram.com',
                  url: 'https://creators.instagram.com/carousel-study',
                },
              ],
            },
          ],
        },
      },
      {
        url: '/api/agent/reference-accounts/7',
        response: { refreshed: false, summary: '', references: [] },
      },
    ]);
  });

  test('no renderiza <a> con javascript:/data:, muestra su texto plano y conserva el enlace https://', async () => {
    const { container } = render(<RadarTray accountId={7} station="review" />);

    expect(await screen.findByText('Recomendación con fuentes mixtas')).toBeInTheDocument();

    const links = Array.from(container.querySelectorAll('a'));
    for (const link of links) {
      const href = (link.getAttribute('href') || '').trim().toLowerCase();
      expect(href.startsWith('javascript:')).toBe(false);
      expect(href.startsWith('data:')).toBe(false);
    }

    // La fuente insegura sigue visible como texto sin enlace
    const unsafeText = screen.getByText('Fuente XSS peligrosa');
    expect(unsafeText.closest('a')).toBeNull();

    // La fuente segura sigue siendo un <a> a https://
    const safeLink = screen.getByRole('link', { name: /creators\.instagram\.com/i });
    expect(safeLink).toHaveAttribute('href', 'https://creators.instagram.com/carousel-study');
  });
});
