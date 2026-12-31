import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import StoriesView from '../components/planner/StoriesView';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount, Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const ACCOUNT: InstagramAccount = {
  id: 7,
  username: 'casa.kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  telegram_chat_id: '987654',
  drive_folder_id: 'drv-kuching',
} as InstagramAccount;

function makeWeek(todayMissing = 0, fridayScheduled = 0) {
  return [
    { date: '2026-12-28', published: 0, scheduled: 0, missing: 0 },
    { date: '2026-12-29', published: 0, scheduled: 0, missing: todayMissing, is_today: true },
    { date: '2026-12-30', published: 0, scheduled: 0, missing: 0 },
    { date: '2026-12-31', published: 0, scheduled: 0, missing: 0 },
    { date: '2027-01-01', published: 0, scheduled: fridayScheduled, missing: 0 },
    { date: '2027-01-02', published: 0, scheduled: 0, missing: 0 },
    { date: '2027-01-03', published: 0, scheduled: 0, missing: 0 },
  ];
}

function makeUndatedDraft(id: number, missingFrames: number): Post {
  return {
    id,
    user_id: 'u1',
    instagram_account_id: 7,
    content: 'Secuencia sin fecha de publicación',
    media_url: missingFrames < 3 ? 'https://cdn.example.test/1.jpg' : undefined,
    post_type: 'STORIES',
    content_format: 'story',
    status: 'draft',
    scheduled_at: null,
    publication_date: null,
    created_at: '2026-12-29T08:00:00+08:00',
    content_structure: {
      topic: 'El mercado de Satok',
      delivery: 'instagram',
      frames: [1, 2, 3].map(idx => {
        const hasPhoto = idx <= 3 - missingFrames;
        return {
          index: idx,
          role: idx === 1 ? 'hook' : idx === 3 ? 'cta' : 'body',
          text: `Pantalla ${idx}`,
          sticker: 'none',
          media_type: hasPhoto ? 'image' : undefined,
          rendered_url: hasPhoto ? `https://cdn.example.test/${idx}.jpg` : null,
          state: 'pending',
        };
      }),
    },
  } as Post;
}

function jsonRes(data: unknown, status = 200) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(data) });
}

const renderStories = () =>
  render(
    <MemoryRouter>
      <StoriesView accountId={ACCOUNT.id} accounts={[ACCOUNT]} timezone={ACCOUNT.primary_timezone ?? 'Asia/Kuala_Lumpur'} />
    </MemoryRouter>,
  );

describe('StoriesWeekStrip (bloque 21.1)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    vi.mocked(useAuth).mockReturnValue({ token: 'mock-token', syncCompleted: 0 } as ReturnType<typeof useAuth>);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-12-29T10:00:00+08:00'));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test('un borrador sin fecha mostrado como secuencia de hoy también sale en la tira del día de hoy', async () => {
    // El borrador se creó hoy sin publication_date ni scheduled_at; la cabecera lo trata
    // como la secuencia de hoy, aunque la tira devuelta por GET /api/stories traiga missing: 0.
    const draft = makeUndatedDraft(132119, 3);
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [draft], week: makeWeek(0) });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStories();

    expect(await screen.findByRole('heading', { level: 2, name: /Me faltan 3 fotos para la secuencia de hoy/i })).toBeInTheDocument();

    const weekRegion = screen.getByRole('region', { name: 'Stories de la semana' });
    const todayCell = within(weekRegion).getByText(/Mar 29/i).closest('.sv-day') as HTMLElement;
    expect(todayCell).not.toBeNull();
    expect(todayCell).not.toHaveTextContent(/Sin secuencia/i);
    expect(todayCell).toHaveTextContent(/Faltan 3 fotos/i);
  });

  test('la tira semanal se actualiza al poner la última foto sin recargar la página', async () => {
    let seq = makeUndatedDraft(132119, 1);
    let week = makeWeek(1);

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/api/drive/images')) {
        return jsonRes([{ id: 'drive-photo-3', name: 'satok-3.jpg', mime_type: 'image/jpeg' }]);
      }
      if (url.includes('/api/stories/132119/frames/3') && init?.method === 'PATCH') {
        const updatedFrame = {
          index: 3,
          role: 'cta',
          text: 'Pantalla 3',
          sticker: 'none',
          media_type: 'image',
          rendered_url: 'https://cdn.example.test/3.jpg',
          state: 'pending',
        };
        seq = {
          ...seq,
          content_structure: {
            ...seq.content_structure,
            frames: seq.content_structure!.frames!.map(f => (f.index === 3 ? updatedFrame : f)),
          },
        } as Post;
        week = makeWeek(0);
        return jsonRes(updatedFrame);
      }
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [seq], week });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStories();

    expect(await screen.findByRole('heading', { level: 2, name: /Me falta 1 foto para la secuencia de hoy/i })).toBeInTheDocument();

    const weekRegion = screen.getByRole('region', { name: 'Stories de la semana' });
    const todayBefore = within(weekRegion).getByText(/Mar 29/i).closest('.sv-day') as HTMLElement;
    expect(todayBefore).toHaveTextContent(/Falta 1 foto/i);

    fireEvent.click(screen.getByRole('button', { name: 'Elegir de Drive' }));
    const pick = await screen.findByRole('button', { name: /Foto 1/i });
    fireEvent.click(pick);

    expect(await screen.findByRole('heading', { level: 2, name: /Tengo lista la secuencia de hoy/i })).toBeInTheDocument();

    const todayAfter = within(weekRegion).getByText(/Mar 29/i).closest('.sv-day') as HTMLElement;
    expect(todayAfter).not.toHaveTextContent(/Falta 1 foto/i);
  });

  test('una secuencia programada para otro día no se suma como pendiente de hoy', async () => {
    const scheduled = {
      ...makeUndatedDraft(132120, 0),
      status: 'scheduled',
      scheduled_at: '2027-01-01T18:00:00+08:00',
    } as Post;
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [scheduled], week: makeWeek(0, 1) });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStories();

    const weekRegion = await screen.findByRole('region', { name: 'Stories de la semana' });
    const todayCell = within(weekRegion).getByText(/Mar 29/i).closest('.sv-day') as HTMLElement;
    const fridayCell = within(weekRegion).getByText(/Vie 1/i).closest('.sv-day') as HTMLElement;
    expect(todayCell).toHaveTextContent(/Sin secuencia/i);
    expect(fridayCell).toHaveTextContent(/1 programada/i);
  });
});
