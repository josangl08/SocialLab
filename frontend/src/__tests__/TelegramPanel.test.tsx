/**
 * Tests desde specs/telegram-factory-routing/spec.md y design.md (AD-4, AD-11)
 * con adversarial-tests:
 *
 * 1. WorkshopsHub sin fila Telegram (AD-11 / Spec: Hermes Connect en la app):
 *    - WorkshopsHub NO renderiza a Telegram como fábrica en la Planta
 *    - No existe factory-row-telegram
 * 2. Badges de destino en cada fábrica de WorkshopsHub:
 *    - Cada fábrica muestra su badge de canal/tema configurado (#editorial, #reaccion-rapida, Solo si falla, Silente)
 * 3. Dock "Hermes Móvil" en la cabecera (HermesStudioPage):
 *    - Indicador de estado con pulso y resumen de destinos
 *    - Pulsar el dock abre el cajón Hermes Connect (TelegramPanel)
 * 4. Matriz de enrutamiento en TelegramPanel (Hermes Connect):
 *    - Permite configurar nivel de supervisión (Revisar, Solo avisar, Silente / Solo si falla) y destino (chat_id, thread_id)
 *    - Guardar llama a PATCH /api/telegram/settings con destinations y notify_failures
 * 5. Envío de mensaje de prueba desde TelegramPanel:
 *    - Botón para enviar mensaje de prueba al chat/tema seleccionado
 */

import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import { WorkshopsHub } from '../components/studio/WorkshopsHub';
import { TelegramPanel } from '../components/studio/TelegramPanel';
import { HermesStudioPage } from '../components/studio/HermesStudioPage';
import { mockFetch, type RecordedCall } from './helpers/mockFetch';
import type { WorkshopHubItem } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token', user: { id: 'test-user-1' } }),
}));

describe('Hermes Connect y Enrutamiento por Fábrica (AD-4, AD-11)', () => {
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

  // -------------------------------------------------------------------------
  // 1. WorkshopsHub sin fila Telegram
  // -------------------------------------------------------------------------
  describe('WorkshopsHub - Eliminación del cubo de Telegram', () => {
    test('no presenta a Telegram como una fábrica en la Planta', () => {
      render(
        <WorkshopsHub
          items={mockItems}
          isTelegramLinked={true}
        />
      );

      // No debe existir fila ni cubo de Telegram en la lista de manufactura
      expect(screen.queryByTestId('factory-row-telegram')).not.toBeInTheDocument();
      expect(screen.queryByText(/telegram · hermes en el chat/i)).not.toBeInTheDocument();
    });

    test('muestra badges de destino y nivel en cada fábrica', () => {
      const mockSettings = {
        destinations: {
          editorial: { chat_id: '-100111', thread_id: 1, label: '#editorial' },
          rapid_reaction: { chat_id: '-100222', thread_id: 2, label: '#reaccion-rapida' },
        },
        notify_failures: {
          daily_stories: true,
        },
        review_mode: {
          daily_stories: 'none',
          repurposing_evergreen: 'none',
        },
      };

      render(
        <WorkshopsHub
          items={mockItems}
          isTelegramLinked={true}
          telegramSettings={mockSettings as any}
        />
      );

      // Badges visibles en las fábricas correspondientes
      expect(screen.getByText('#editorial')).toBeInTheDocument();
      expect(screen.getByText('#reaccion-rapida')).toBeInTheDocument();
      expect(screen.getByText(/solo si falla/i)).toBeInTheDocument();
      expect(screen.getByText(/silente/i)).toBeInTheDocument();
    });
  });

  // -------------------------------------------------------------------------
  // 2. Servicio Buzón en HermesStudioPage
  // -------------------------------------------------------------------------
  describe('Servicio Buzón en Studio', () => {
    test('el servicio Buzón abre el panel de Telegram', async () => {
      mockFetch((url) => {
        if (url.includes('/instagram/accounts')) {
          return {
            status: 200,
            json: async () => [
              { id: 1, username: 'tu_cuenta', account_name: 'Tu Cuenta', telegram_chat_id: '-1001', is_active: true, expires_at: '' },
            ],
          };
        }
        if (url.includes('/api/telegram/settings/')) {
          return {
            status: 200,
            json: async () => ({
              briefing: { enabled: true, hour: 9 },
              notify_status: true,
              notify_reconnect: true,
              review_mode: { editorial: 'review' },
              destinations: { editorial: { chat_id: '-1001', thread_id: 10, label: '#editorial' } },
              notify_failures: {},
            }),
          };
        }
        return { status: 200, json: async () => (url.includes('/api/workshops') ? mockItems : []) };
      });

      render(<HermesStudioPage />);

      // El Buzón es un servicio de Studio, no un botón de la cabecera
      const services = await screen.findByRole('region', { name: /Servicios del estudio/i });
      const buzonBtn = within(services).getByRole('button', { name: /Buzón/i });

      fireEvent.click(buzonBtn);
      expect(await screen.findByRole('dialog', { name: /Buzón/i })).toBeInTheDocument();
    });
  });

  // -------------------------------------------------------------------------
  // 3. Matriz de enrutamiento en TelegramPanel (Hermes Connect)
  // -------------------------------------------------------------------------
  describe('TelegramPanel - Matriz de enrutamiento y guardado', () => {
    test('permite configurar destinos por fábrica y guarda en telegram_settings', async () => {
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
              review_mode: { editorial: 'review', daily_stories: 'none' },
              destinations: {
                editorial: { chat_id: '-100111', thread_id: 42, label: '#editorial' },
              },
              notify_failures: { daily_stories: true },
            }),
          };
        }
        return { status: 200, json: async () => ({}) };
      });

      render(
        <TelegramPanel
          accountId={10}
          isLinked={true}
          onClose={() => {}}
        />
      );

      // Esperar a que cargue la sección de qué te cuenta cada fábrica
      await waitFor(() => {
        expect(screen.getByText(/qué te cuenta cada fábrica/i)).toBeInTheDocument();
      });

      // Modificar destino de la fábrica Reacción Rápida
      const rrTopicInput = screen.getByLabelText(/tema de reacción rápida|destino de reacción rápida/i);
      fireEvent.change(rrTopicInput, { target: { value: '#reaccion-urgente' } });

      // Guardar cambios
      const saveBtn = screen.getByRole('button', { name: /guardar enrutamiento|guardar cambios/i });
      fireEvent.click(saveBtn);

      await waitFor(() => {
        const patchCall = fetchCalls.find(c => c.method === 'PATCH' && c.url.includes('/api/telegram/settings/10'));
        expect(patchCall).toBeDefined();
        const patchBody = patchCall?.body as any;
        expect(patchBody?.destinations).toBeDefined();
      });
    });

    test('botón para enviar mensaje de prueba al destino', async () => {
      let testMessageSent = false;
      mockFetch((url, init) => {
        if (url.includes('/api/telegram/test') && init?.method === 'POST') {
          testMessageSent = true;
          return { status: 200, json: async () => ({ success: true }) };
        }
        if (url.includes('/api/telegram/settings/10')) {
          return {
            status: 200,
            json: async () => ({
              briefing: { enabled: true, hour: 9 },
              notify_status: true,
              notify_reconnect: true,
              review_mode: {},
              destinations: {},
              notify_failures: {},
            }),
          };
        }
        return { status: 200, json: async () => ({}) };
      });

      render(
        <TelegramPanel
          accountId={10}
          isLinked={true}
          onClose={() => {}}
        />
      );

      const testBtn = await screen.findByRole('button', { name: /probar destino|enviar prueba/i });
      fireEvent.click(testBtn);

      await waitFor(() => {
        expect(testMessageSent).toBe(true);
      });
    });
  });
});
