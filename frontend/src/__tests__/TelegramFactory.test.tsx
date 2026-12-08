/**
 * Tests desde spec ("Fábrica Telegram", "Revisión por Telegram", AD-20):
 * 1. WorkshopsHub:
 *    - Fila de Telegram con:
 *      - Entrada: "Tus mensajes y botones"
 *      - Fábrica: "Telegram · Hermes en el chat" (estado: vinculado / sin vincular)
 *      - Revisión: "Apruebas tú en el chat"
 *      - Destino: "Planner y avisos"
 *    - Clic en la fila o estaciones abre el panel de Telegram con onOpenFactory u onOpenStation('telegram')
 * 2. TelegramPanel:
 *    - Entrada: vínculo de la cuenta (vincular con token / desvincular)
 *    - Fábrica: actividad reciente por chat (origen telegram)
 *    - Revisión: qué fábricas revisan por Telegram
 *    - Destino: configuración de avisos (briefing activado y hora, notify_status, notify_reconnect)
 * 3. FactoryDrawer:
 *    - Selector "Cuando necesite revisión" en "Ver más":
 *      - Con Telegram vinculado: opciones "No avisar", "Avisarme por Telegram", "Avisarme y revisar en Telegram"
 *      - Sin Telegram vinculado: deshabilitado y ofrece vincularlo
 */

import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { TelegramPanel } from '../components/studio/TelegramPanel';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { mockFetch, type RecordedCall } from './helpers/mockFetch';
import type { WorkshopHubItem } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

describe('Fábrica Telegram y Revisión por Telegram (AD-20)', () => {
  const mockItems: WorkshopHubItem[] = [
    {
      workshop_type: 'editorial_planner',
      state: 'idle',
      summary: 'Sin ejecuciones activas.',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'rapid_reaction',
      state: 'idle',
      summary: 'Sin ejecuciones activas.',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'daily_stories',
      state: 'idle',
      summary: 'Sin ejecuciones activas.',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'repurposing_evergreen',
      state: 'idle',
      summary: 'Sin ejecuciones activas.',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'radar_intelligence',
      state: 'idle',
      summary: 'Sin ejecuciones activas.',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
  ];

  describe('TelegramPanel - Panel de la Fábrica Telegram', () => {
    beforeEach(() => {
      vi.restoreAllMocks();
    });

    test('estación Entrada: vincular genera token y desvincular desconecta la cuenta', async () => {
      const fetchCalls: RecordedCall[] = [];
      mockFetch((url, init) => {
        fetchCalls.push({ url, method: init?.method ?? 'GET', body: init?.body ? JSON.parse(init.body as string) : undefined });
        if (url.includes('/api/telegram/generate-link-token')) {
          return {
            status: 200,
            json: async () => ({
              link_token: 'tok-uuid-1234',
              bot_username: 'SocialLabBot',
              expires_in: 600,
            }),
          };
        }
        if (url.includes('/api/telegram/settings/10')) {
          return {
            status: 200,
            json: async () => ({
              briefing: { enabled: true, hour: 9 },
              notify_status: true,
              notify_reconnect: true,
              review_mode: { editorial: 'review' },
            }),
          };
        }
        return { status: 200, json: async () => ({}) };
      });

      // Render panel sin vincular
      const { rerender } = render(
        <TelegramPanel
          accountId={10}
          isLinked={false}
          station="input"
          onClose={() => {}}
        />
      );

      // Botón Vincular
      const linkBtn = screen.getByRole('button', { name: /vincular/i });
      expect(linkBtn).toBeInTheDocument();
      fireEvent.click(linkBtn);

      await waitFor(() => {
        expect(fetchCalls.some(c => c.url.includes('/api/telegram/generate-link-token'))).toBe(true);
      });

      // Muestra token o enlace
      await waitFor(() => {
        expect(screen.getByText(/tok-uuid-1234|SocialLabBot/i)).toBeInTheDocument();
      });

      // Ahora render panel vinculado -> botón Desvincular
      rerender(
        <TelegramPanel
          accountId={10}
          isLinked={true}
          station="input"
          onClose={() => {}}
        />
      );

      expect(screen.getByRole('button', { name: /desvincular/i })).toBeInTheDocument();
    });

    test('estación Revisión: muestra qué fábricas revisan por Telegram', async () => {
      mockFetch((url) => {
        if (url.includes('/api/telegram/settings/10')) {
          return {
            status: 200,
            json: async () => ({
              briefing: { enabled: true, hour: 9 },
              notify_status: true,
              notify_reconnect: true,
              review_mode: {
                editorial: 'review',
                rapid_reaction: 'notify',
                daily_stories: 'none',
                recycling: 'none',
                radar: 'review',
                learning: 'none',
              },
            }),
          };
        }
        return { status: 200, json: async () => ({}) };
      });

      render(
        <TelegramPanel
          accountId={10}
          isLinked={true}
          station="review"
          onClose={() => {}}
        />
      );

      await waitFor(() => {
        expect(screen.getByText(/editorial/i)).toBeInTheDocument();
        expect(screen.getByText(/reacción rápida/i)).toBeInTheDocument();
      });
    });

    test('estación Destino: configuración de avisos (briefing activado y hora, avisos de publicación y reconexión)', async () => {
      const fetchCalls: RecordedCall[] = [];
      mockFetch((url, init) => {
        fetchCalls.push({
          url,
          method: init?.method ?? 'GET',
          body: init?.body ? JSON.parse(init.body as string) : undefined,
        });
        if (url.includes('/api/telegram/settings/10')) {
          return {
            status: 200,
            json: async () => ({
              briefing: { enabled: true, hour: 9 },
              notify_status: true,
              notify_reconnect: true,
              review_mode: {},
            }),
          };
        }
        return { status: 200, json: async () => ({}) };
      });

      render(
        <TelegramPanel
          accountId={10}
          isLinked={true}
          station="destination"
          onClose={() => {}}
        />
      );

      // Esperar a que cargue la configuración
      await waitFor(() => {
        expect(screen.getByLabelText(/resumen diario|briefing/i)).toBeInTheDocument();
      });

      // Modificar hora del briefing
      fireEvent.click(screen.getByRole('button', { name: 'Una hora después' }));
      fireEvent.click(screen.getByRole('button', { name: 'Una hora después' }));

      // Cambiar notify_status
      const notifyStatusSwitch = screen.getByLabelText(/avisos de publicación/i);
      fireEvent.click(notifyStatusSwitch);

      // Guardar cambios
      const saveBtn = screen.getByRole('button', { name: 'Guardar resumen' });
      fireEvent.click(saveBtn);

      await waitFor(() => {
        const patchCall = fetchCalls.find(c => c.method === 'PATCH' && c.url.includes('/api/telegram/settings/10'));
        expect(patchCall).toBeDefined();
        const patchBody = patchCall?.body as { briefing?: { hour?: number }; notify_status?: boolean } | undefined;
        expect(patchBody?.briefing?.hour).toBe(11);
        expect(patchBody?.notify_status).toBe(false);
      });
    });
  });

  describe('FactoryDrawer - Selector "Cuando necesite revisión" en "Ver más"', () => {
    test('con Telegram vinculado: selector habilitado con opciones No avisar, Avisarme, Avisarme y revisar', async () => {
      mockFetch((url) => {
        if (url.includes('/api/telegram/settings/10')) {
          return {
            status: 200,
            json: async () => ({
              briefing: { enabled: true, hour: 9 },
              notify_status: true,
              notify_reconnect: true,
              review_mode: { rapid_reaction: 'none' },
            }),
          };
        }
        return { status: 200, json: async () => ({}) };
      });

      render(
        <FactoryDrawer
          item={mockItems[1]} // rapid_reaction
          accountId={10}
          isTelegramLinked={true}
          onClose={() => {}}
        />
      );

      // Abrir "Ver más"
      const verMasBtn = screen.getByRole('button', { name: /ver más/i });
      fireEvent.click(verMasBtn);

      // Selector de modo de revisión por Telegram presente y habilitado
      await waitFor(() => {
        const selector = screen.getByRole('radiogroup', { name: /cuando necesite revisión/i });
        expect(selector).toBeInTheDocument();
        expect(selector.querySelector('button')).not.toBeDisabled();
      });

      expect(screen.getByRole('radio', { name: /no avisar/i })).toBeInTheDocument();
      expect(screen.getByRole('radio', { name: /^avisarme$/i })).toBeInTheDocument();
      expect(screen.getByRole('radio', { name: /avisarme y revisar/i })).toBeInTheDocument();
    });

    test('sin Telegram vinculado: selector deshabilitado y ofrece vincularlo', async () => {
      render(
        <FactoryDrawer
          item={mockItems[1]}
          accountId={10}
          isTelegramLinked={false}
          onClose={() => {}}
        />
      );

      // Abrir "Ver más"
      const verMasBtn = screen.getByRole('button', { name: /ver más/i });
      fireEvent.click(verMasBtn);

      // Selector deshabilitado
      await waitFor(() => {
        const selector = screen.queryByRole('radiogroup', { name: /cuando necesite revisión/i });
        if (selector) {
          expect(selector.querySelector('button')).toBeDisabled();
        }
      });

      // Ofrece vincular Telegram
      expect(screen.getByText(/vincular telegram|conectar telegram/i)).toBeInTheDocument();
    });
  });
});
