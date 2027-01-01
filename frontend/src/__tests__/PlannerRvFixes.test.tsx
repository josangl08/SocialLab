import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { MonthlyCampaignBlock } from '../components/planner/MonthlyCampaignBlock';
import StorySequenceEditor from '../components/planner/StorySequenceEditor';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount, Post } from '../types';
import { mockFetch } from './helpers/mockFetch';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const ACCOUNT: InstagramAccount = {
  id: 12,
  username: 'casa.kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  telegram_chat_id: '987654',
  drive_folder_id: 'drv-kuching',
} as InstagramAccount;

const DICT_FOCUS_CAMPAIGN = {
  id: 'camp-jan-2027',
  account_id: 12,
  month_date: '2027-01-01',
  strategy_mode: 'commercial_campaign',
  title: 'Arranque de enero',
  description: 'Plan de vuelta a la rutina.',
  milestones: [],
  weekly_focus: {
    '1': "{'focus': 'X', 'matrix_role': 'story'}",
    week_2: "{'focus': 'Detrás de escena', 'matrix_role': 'reel'}",
    telemetry_3: '{"focus": "Testimonio real", "matrix_role": "carousel"}',
    '4': "{'focus': '¿Café de mañana?', 'matrix_role': 'post'}",
  },
  status: 'approved',
  generated_by: 'hermes',
};

function makeSeqPost(): Post {
  return {
    id: 201,
    user_id: 'u1',
    instagram_account_id: 12,
    content: 'Secuencia de prueba.',
    media_url: 'https://cdn.example.test/1.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status: 'draft',
    scheduled_at: null,
    created_at: '2026-12-29T00:00:00Z',
    content_structure: {
      topic: 'el mercado matinal',
      delivery: 'instagram',
      frames: [
        {
          index: 1,
          role: 'hook',
          text: 'Primera pantalla con foto.',
          sticker: null,
          media_type: 'image',
          rendered_url: 'https://cdn.example.test/1.jpg?v=1',
          state: 'pending',
        },
        {
          index: 2,
          role: 'body',
          text: 'Segunda pantalla sin foto.',
          sticker: null,
          media_type: null,
          rendered_url: null,
          state: 'pending',
        },
      ],
    } as unknown as Post['content_structure'],
  };
}

function jsonRes(data: unknown, status = 200) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(data) });
}

describe('PlannerRvFixes — bloque de campaña (monthly-campaign-strategy)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    vi.mocked(useAuth).mockReturnValue({ token: 'mock-token', syncCompleted: 0 } as ReturnType<typeof useAuth>);
  });

  test('muestra solo el valor de focus cuando weekly_focus llega como texto de diccionario', async () => {
    mockFetch([
      {
        url: '/api/agent/campaign?account_id=12&month_date=2027-01-01',
        response: DICT_FOCUS_CAMPAIGN,
      },
    ]);

    const { container } = render(
      <MemoryRouter>
        <MonthlyCampaignBlock
          accountId={12}
          currentDate={new Date('2027-01-15T12:00:00Z')}
          timezone="Asia/Kuala_Lumpur"
        />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('Campaña de enero: Arranque de enero')).toBeInTheDocument();
    });

    const weekItems = container.querySelectorAll('.mcb-wk .mcb-txt');
    expect(Array.from(weekItems).map(el => el.textContent?.trim())).toEqual([
      'X',
      'Detrás de escena',
      'Testimonio real',
      '¿Café de mañana?',
    ]);

    const fullText = container.textContent ?? '';
    expect(fullText).not.toMatch(/matrix_role/i);
    expect(fullText).not.toMatch(/['"]focus['"]/i);
    expect(fullText).not.toContain('{');
    expect(fullText).not.toContain('}');
  });

  test('no filtra sintaxis de diccionario si el texto normal se mezcla con repr y con esta semana', async () => {
    mockFetch([
      {
        url: '/api/agent/campaign?account_id=12&month_date=2027-01-01',
        response: {
          ...DICT_FOCUS_CAMPAIGN,
          weekly_focus: {
            '1': "{'focus': 'X', 'matrix_role': 'story'}",
            '2': 'Texto plano sin diccionario',
            '3': "{'matrix_role': 'post', 'focus': 'Orden invertido'}",
            '4': "{'focus': 'Lunes de café'}",
          },
        },
      },
    ]);

    const { container } = render(
      <MemoryRouter>
        <MonthlyCampaignBlock
          accountId={12}
          currentDate={new Date('2027-01-03T12:00:00Z')}
          timezone="Asia/Kuala_Lumpur"
        />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('Campaña de enero: Arranque de enero')).toBeInTheDocument();
    });

    const weekItems = container.querySelectorAll('.mcb-wk .mcb-txt');
    expect(Array.from(weekItems).map(el => el.textContent?.trim())).toEqual([
      'X',
      'Texto plano sin diccionario',
      'Orden invertido',
      'Lunes de café',
    ]);
    expect(container.textContent ?? '').not.toMatch(/matrix_role|['"]focus['"]/i);
  });
});

describe('PlannerRvFixes — selector de Drive de Stories (story-sequences)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    vi.mocked(useAuth).mockReturnValue({ token: 'mock-token', syncCompleted: 0 } as ReturnType<typeof useAuth>);
  });

  test('Escape cierra el selector de Drive abierto con "Elegir de Drive" y devuelve el foco al botón', async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/drive/images')) {
        return jsonRes([
          { id: 'f1', name: 'foto-1.jpg', mime_type: 'image/jpeg' },
          { id: 'f2', name: 'foto-2.jpg', mime_type: 'image/jpeg' },
        ]);
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <StorySequenceEditor
          sequence={makeSeqPost()}
          account={ACCOUNT}
          timezone={ACCOUNT.primary_timezone ?? 'Asia/Kuala_Lumpur'}
          onUpdated={vi.fn()}
        />
      </MemoryRouter>,
    );

    const openBtn = screen.getByRole('button', { name: 'Elegir de Drive' });
    openBtn.focus();
    fireEvent.click(openBtn);

    const dialog = await screen.findByRole('dialog', { name: /Foto o vídeo de la Story 2/i });
    expect(dialog).toBeInTheDocument();
    await screen.findByRole('button', { name: 'Foto 1' });

    fireEvent.keyDown(dialog, { key: 'Escape' });

    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: /Foto o vídeo de la Story 2/i })).not.toBeInTheDocument();
    });
    expect(openBtn).toHaveFocus();
  });

  test('Escape cierra el selector de Drive abierto con "Cambiar" y devuelve el foco a ese botón', async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/drive/images')) {
        return jsonRes([{ id: 'f1', name: 'foto-1.jpg', mime_type: 'image/jpeg' }]);
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <StorySequenceEditor
          sequence={makeSeqPost()}
          account={ACCOUNT}
          timezone={ACCOUNT.primary_timezone ?? 'Asia/Kuala_Lumpur'}
          onUpdated={vi.fn()}
        />
      </MemoryRouter>,
    );

    const changeBtn = screen.getByRole('button', { name: 'Cambiar' });
    changeBtn.focus();
    fireEvent.click(changeBtn);

    const dialog = await screen.findByRole('dialog', { name: /Foto o vídeo de la Story 1/i });
    fireEvent.keyDown(dialog, { key: 'Escape' });

    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: /Foto o vídeo de la Story 1/i })).not.toBeInTheDocument();
    });
    expect(changeBtn).toHaveFocus();
  });

  test('Escape cierra el selector de Drive incluso mientras sigue cargando y devuelve el foco', async () => {
    globalThis.fetch = vi.fn().mockImplementation(() => new Promise(() => {})) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <StorySequenceEditor
          sequence={makeSeqPost()}
          account={ACCOUNT}
          timezone={ACCOUNT.primary_timezone ?? 'Asia/Kuala_Lumpur'}
          onUpdated={vi.fn()}
        />
      </MemoryRouter>,
    );

    const openBtn = screen.getByRole('button', { name: 'Elegir de Drive' });
    openBtn.focus();
    fireEvent.click(openBtn);

    const dialog = await screen.findByRole('dialog', { name: /Foto o vídeo de la Story 2/i });
    expect(screen.getByRole('status')).toHaveTextContent(/Cargando tus archivos de Drive/i);

    fireEvent.keyDown(dialog, { key: 'Escape' });

    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: /Foto o vídeo de la Story 2/i })).not.toBeInTheDocument();
    });
    expect(openBtn).toHaveFocus();
  });
});
