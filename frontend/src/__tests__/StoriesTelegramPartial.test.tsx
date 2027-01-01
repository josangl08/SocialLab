import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import StorySequenceEditor from '../components/planner/StorySequenceEditor';
import type { InstagramAccount, Post, StoryFrame } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'tok' }),
}));

const ACCOUNT: InstagramAccount = {
  id: 12,
  username: 'casa.kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  telegram_chat_id: '987654',
} as InstagramAccount;

function makeFrames(states: Array<StoryFrame['state']>): StoryFrame[] {
  return states.map((state, i) => ({
    index: i + 1,
    role: i === 0 ? 'hook' : 'body',
    text: `Pantalla ${i + 1}`,
    sticker: 'none',
    media_type: 'image',
    rendered_url: `https://cdn.example.test/frame-${i + 1}.jpg`,
    state,
  }));
}

function makeSequence(delivery: 'telegram' | 'instagram', states: Array<StoryFrame['state']>, status: Post['status'] = 'failed'): Post {
  return {
    id: 77,
    user_id: 'u1',
    instagram_account_id: 12,
    content: 'Satok',
    media_url: 'https://cdn.example.test/frame-1.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status,
    scheduled_at: null,
    created_at: '2026-12-15T00:00:00Z',
    content_structure: {
      topic: 'Satok',
      delivery,
      frames: makeFrames(states),
    },
  };
}

function jsonRes(data: unknown, status = 200): Promise<Response> {
  return Promise.resolve({
    ok: status < 400,
    status,
    json: () => Promise.resolve(data),
    text: () => Promise.resolve(JSON.stringify(data)),
  } as Response);
}

describe('Telegram se agota a mitad (block 14.5)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'tok');
  });

  test('fallo parcial por Telegram (2 de 4 sent) muestra "Faltan 2 Stories" y "Enviarme las que faltan", sin formulario de programar', () => {
    const seq = makeSequence('telegram', ['sent', 'sent', 'pending', 'pending']);
    render(
      <MemoryRouter>
        <StorySequenceEditor
          sequence={seq}
          account={ACCOUNT}
          timezone="Asia/Kuala_Lumpur"
          onUpdated={vi.fn()}
        />
      </MemoryRouter>,
    );

    expect(screen.getByText(/Faltan 2 Stories/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Enviarme las que faltan' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Publicar las que faltan' })).not.toBeInTheDocument();
    // Sin formulario de programar ni selector de canal
    expect(screen.queryByRole('button', { name: 'Programar secuencia' })).not.toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: /Publicar desde SocialLab/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: /Recibirlas en el móvil/i })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Cuándo/i)).not.toBeInTheDocument();
  });

  test('al pulsar "Enviarme las que faltan" programa ya con delivery=telegram (nunca instagram)', async () => {
    const seq = makeSequence('telegram', ['sent', 'sent', 'pending', 'pending']);
    const scheduleSpy = vi.fn((_url: string, init?: RequestInit) => {
      const body = init?.body ? JSON.parse(String(init.body)) : {};
      return jsonRes({ ...seq, status: 'scheduled', content_structure: { ...seq.content_structure, delivery: body.delivery } });
    });
    globalThis.fetch = scheduleSpy as unknown as typeof fetch;

    const onUpdated = vi.fn();
    render(
      <MemoryRouter>
        <StorySequenceEditor
          sequence={seq}
          account={ACCOUNT}
          timezone="Asia/Kuala_Lumpur"
          onUpdated={onUpdated}
        />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Enviarme las que faltan' }));

    await waitFor(() => {
      expect(scheduleSpy).toHaveBeenCalledTimes(1);
    });
    const [url, init] = scheduleSpy.mock.calls[0];
    expect(String(url)).toContain('/api/stories/77/schedule');
    expect(init?.method).toBe('PUT');
    const payload = JSON.parse(String(init?.body));
    expect(payload.delivery).toBe('telegram');
    expect(payload.delivery).not.toBe('instagram');
    expect(payload.scheduled_at).toBeNull();
    expect(onUpdated).toHaveBeenCalled();
  });

  test('fallo parcial por Telegram con 1 de 4 sent indica "Faltan 3 Stories" y reanuda por Telegram', async () => {
    const seq = makeSequence('telegram', ['sent', 'pending', 'pending', 'pending']);
    const scheduleSpy = vi.fn<typeof fetch>(() => jsonRes({ ...seq, status: 'scheduled' }));
    globalThis.fetch = scheduleSpy as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <StorySequenceEditor
          sequence={seq}
          account={ACCOUNT}
          timezone="Asia/Kuala_Lumpur"
          onUpdated={vi.fn()}
        />
      </MemoryRouter>,
    );

    expect(screen.getByText(/Faltan 3 Stories/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Enviarme las que faltan' }));

    await waitFor(() => {
      expect(scheduleSpy).toHaveBeenCalledTimes(1);
    });
    const payload = JSON.parse(String(scheduleSpy.mock.calls[0][1]?.body));
    expect(payload).toEqual({ delivery: 'telegram', scheduled_at: null });
  });

  test('fallo parcial por Instagram sigue mostrando "Publicar las que faltan" y programa con delivery=instagram', async () => {
    const seq = makeSequence('instagram', ['published', 'published', 'pending', 'pending']);
    const scheduleSpy = vi.fn<typeof fetch>(() => jsonRes({ ...seq, status: 'scheduled' }));
    globalThis.fetch = scheduleSpy as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <StorySequenceEditor
          sequence={seq}
          account={ACCOUNT}
          timezone="Asia/Kuala_Lumpur"
          onUpdated={vi.fn()}
        />
      </MemoryRouter>,
    );

    expect(screen.getByText(/Faltan 2 Stories/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Publicar las que faltan' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Enviarme las que faltan' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Publicar las que faltan' }));

    await waitFor(() => {
      expect(scheduleSpy).toHaveBeenCalledTimes(1);
    });
    const payload = JSON.parse(String(scheduleSpy.mock.calls[0][1]?.body));
    expect(payload).toEqual({ delivery: 'instagram', scheduled_at: null });
  });
});
