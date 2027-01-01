import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { MonthlyCampaignBlock } from '../components/planner/MonthlyCampaignBlock';
import StoriesView from '../components/planner/StoriesView';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const ACCOUNT: InstagramAccount = {
  id: 12,
  username: 'casa.kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  telegram_chat_id: '987654',
} as InstagramAccount;

function jsonRes(data: unknown, status = 200) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(data) });
}

describe('Stories partial Telegram failure & active ring (block 13.4)', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-12-15T06:00:00Z'));
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue({ token: 'tok' } as ReturnType<typeof useAuth>);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test('partial Telegram failure (2 of 4 sent) says how many arrived without blaming Instagram', async () => {
    const seq = {
      id: 77,
      user_id: 'u1',
      instagram_account_id: 12,
      content: 'Satok',
      media_url: 'https://cdn.example.test/1.jpg',
      post_type: 'STORIES',
      content_format: 'story',
      status: 'failed',
      scheduled_at: null,
      created_at: '2026-12-15T00:00:00Z',
      content_structure: {
        topic: 'Satok',
        delivery: 'telegram',
        frames: [1, 2, 3, 4].map(idx => ({
          index: idx,
          role: idx === 1 ? 'hook' : 'body',
          text: `Pantalla ${idx}`,
          sticker: null,
          media_type: 'image',
          rendered_url: `https://cdn.example.test/${idx}.jpg`,
          state: idx <= 2 ? 'sent' : 'pending',
        })),
      },
    };
    globalThis.fetch = vi.fn(() =>
      jsonRes({ active: [], sequences: [seq], week: [] }),
    ) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <StoriesView accountId={12} accounts={[ACCOUNT]} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );

    const heading = await screen.findByRole('heading', { name: /2 de 4/i });
    expect(heading).toBeInTheDocument();
    const headerContainer = heading.closest('.sv-head');
    expect(headerContainer?.textContent ?? '').not.toMatch(/instagram/i);
    expect(headerContainer?.textContent ?? '').toMatch(/telegram/i);
  });

  test('active Story ring stroke-dasharray is proportional to time remaining', async () => {
    // now = 2026-12-15T06:00:00Z
    const fourHoursLeft = {
      id: 1,
      text: 'Quedan 4 h',
      media_url: 'https://cdn.example.test/s1.jpg',
      published_at: '2026-12-14T10:00:00Z',
      expires_at: '2026-12-15T10:00:00Z',
      views: 40,
    };
    const twentyHoursLeft = {
      id: 2,
      text: 'Quedan 20 h',
      media_url: 'https://cdn.example.test/s2.jpg',
      published_at: '2026-12-15T02:00:00Z',
      expires_at: '2026-12-16T02:00:00Z',
      views: 10,
    };
    globalThis.fetch = vi.fn(() =>
      jsonRes({ active: [twentyHoursLeft, fourHoursLeft], sequences: [], week: [] }),
    ) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <StoriesView accountId={12} accounts={[ACCOUNT]} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );

    const btn4 = await screen.findByRole('button', { name: /Quedan 4 h/i });
    const btn20 = screen.getByRole('button', { name: /Quedan 20 h/i });

    const dash4 = parseFloat(
      btn4.querySelector('.sv-ring-bar')?.getAttribute('stroke-dasharray') ?? '0',
    );
    const dash20 = parseFloat(
      btn20.querySelector('.sv-ring-bar')?.getAttribute('stroke-dasharray') ?? '0',
    );
    const circumference = 2 * Math.PI * 24;

    expect(dash4).toBeCloseTo(circumference * (4 / 24), 0);
    expect(dash20).toBeCloseTo(circumference * (20 / 24), 0);
    expect(dash4).toBeLessThan(dash20);
  });
});

describe('MonthlyCampaignBlock shot list photo count (block 13.4)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue({ token: 'tok' } as ReturnType<typeof useAuth>);
  });

  test('counts multi-photo briefs like "3 fotos de platos" in Billy pide N fotos', async () => {
    const campaign = {
      id: 'c-shots',
      account_id: 12,
      month_date: '2026-12-01',
      strategy_mode: 'commercial_campaign',
      title: 'Navidad en Satok',
      description: 'Menú especial de diciembre.',
      milestones: [],
      weekly_focus: { '1': 'Menú' },
      shot_list: {
        '1': [
          { format: 'carousel', brief: '3 fotos de platos sobre la mesa' },
          { format: 'post', brief: '2 fotos del local abierto' },
        ],
        '2': [
          { format: 'post', brief: 'Detalle de la barra' },
          { format: 'reel', brief: 'Vídeo del servicio' },
        ],
      },
      status: 'approved',
      generated_by: 'hermes',
    };

    globalThis.fetch = vi.fn(() => jsonRes(campaign)) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <MonthlyCampaignBlock
          accountId={12}
          currentDate={new Date(2026, 11, 15)}
          timezone="Asia/Kuala_Lumpur"
        />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('Billy pide 6 fotos y 1 reel')).toBeInTheDocument();
    });
  });

  test('handles singular "1 foto" when shot list has a single photo brief', async () => {
    const campaign = {
      id: 'c-one',
      account_id: 12,
      month_date: '2026-12-01',
      strategy_mode: 'personal_brand',
      title: 'Cierre',
      description: 'Una foto.',
      milestones: [],
      weekly_focus: { '1': 'Resumen' },
      shot_list: {
        '1': [{ format: 'post', brief: '1 foto de la fachada' }],
      },
      status: 'approved',
      generated_by: 'hermes',
    };

    globalThis.fetch = vi.fn(() => jsonRes(campaign)) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <MonthlyCampaignBlock
          accountId={12}
          currentDate={new Date(2026, 11, 15)}
          timezone="Asia/Kuala_Lumpur"
        />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('Billy pide 1 foto')).toBeInTheDocument();
    });
  });
});
