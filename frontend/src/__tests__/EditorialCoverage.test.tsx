import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { apiClient } from '../api/client';
import { InputZone } from '../components/studio/zones/InputZone';

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    putForm: vi.fn(),
    delete: vi.fn(),
    getUrl: (path: string) => path,
  },
  ApiError: class ApiError extends Error {},
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    getQueue: vi.fn().mockResolvedValue([]),
    patchQueue: vi.fn().mockResolvedValue({}),
  },
}));

describe('EditorialCoverage (InputZone)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('preview con déficit muestra "4 de 6", "0 de 1", "Faltan 2 fotos y 1 vídeo" y conserva huecos y fotos', async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      week_start: '2026-12-21',
      week_end: '2026-12-27',
      pieces_per_week: 5,
      mix: '2 post, 1 carrusel, 1 story, 1 reel',
      days: ['Lunes', 'Martes', 'Miércoles', 'Viernes', 'Domingo'],
      free_slots: 5,
      drive_candidates: 4,
      coverage: {
        pieces: { post: 2, carousel: 1, story: 1, reel: 1 },
        photos_needed: 6,
        videos_needed: 1,
        photos_available: 4,
        videos_available: 0,
        missing_photos: 2,
        missing_videos: 1,
      },
      campaign_week: null,
      shot_list: [],
    });

    render(<InputZone workshopType="editorial_planner" accountId={1} onStart={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText('4 de 6')).toBeInTheDocument();
    });
    expect(screen.getByText('0 de 1')).toBeInTheDocument();
    expect(screen.getByText(/Faltan 2 fotos y 1 vídeo/i)).toBeInTheDocument();
    expect(screen.getByText('5 huecos libres')).toBeInTheDocument();
    expect(screen.getByText('4 fotos')).toBeInTheDocument();
  });

  test('material suficiente muestra "Hay material para toda la semana."', async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      week_start: '2026-12-21',
      week_end: '2026-12-27',
      pieces_per_week: 5,
      mix: '2 post, 1 carrusel, 1 story, 1 reel',
      days: ['Lunes', 'Martes', 'Miércoles', 'Viernes', 'Domingo'],
      free_slots: 5,
      drive_candidates: 7,
      coverage: {
        pieces: { post: 2, carousel: 1, story: 1, reel: 1 },
        photos_needed: 6,
        videos_needed: 1,
        photos_available: 7,
        videos_available: 1,
        missing_photos: 0,
        missing_videos: 0,
      },
      campaign_week: null,
      shot_list: [],
    });

    render(<InputZone workshopType="editorial_planner" accountId={1} onStart={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText('Hay material para toda la semana.')).toBeInTheDocument();
    });
    expect(screen.queryByText(/Faltan/i)).not.toBeInTheDocument();
  });

  test('coverage con *_available=null muestra "Drive sin conectar" y sin cifras de déficit', async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      week_start: '2026-12-21',
      week_end: '2026-12-27',
      pieces_per_week: 5,
      mix: '2 post, 1 carrusel, 1 story, 1 reel',
      days: ['Lunes', 'Martes', 'Miércoles', 'Viernes', 'Domingo'],
      free_slots: 5,
      drive_candidates: null,
      coverage: {
        pieces: { post: 2, carousel: 1, story: 1, reel: 1 },
        photos_needed: 6,
        videos_needed: 1,
        photos_available: null,
        videos_available: null,
        missing_photos: null,
        missing_videos: null,
      },
      campaign_week: null,
      shot_list: [],
    });

    render(<InputZone workshopType="editorial_planner" accountId={1} onStart={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText(/Drive sin conectar/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/Faltan \d+/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/\d+ de \d+/)).not.toBeInTheDocument();
  });

  test('con shot_list muestra "Fotos que pide la campaña · semana 3" y sus items', async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      week_start: '2026-12-15',
      week_end: '2026-12-21',
      pieces_per_week: 5,
      mix: '2 post, 1 carrusel, 1 story, 1 reel',
      days: ['Lunes', 'Martes', 'Miércoles', 'Viernes', 'Domingo'],
      free_slots: 5,
      drive_candidates: 4,
      coverage: {
        pieces: { post: 2, carousel: 1, story: 1, reel: 1 },
        photos_needed: 6,
        videos_needed: 1,
        photos_available: 4,
        videos_available: 0,
        missing_photos: 2,
        missing_videos: 1,
      },
      campaign_week: 3,
      shot_list: [
        { format: 'reel', brief: 'Manos montando la mesa, 10 s, cámara fija' },
        { format: 'post', brief: 'Vista general de la mesa antes de cenar' },
      ],
    });

    render(<InputZone workshopType="editorial_planner" accountId={1} onStart={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText('Fotos que pide la campaña · semana 3')).toBeInTheDocument();
    });
    expect(screen.getByText('Manos montando la mesa, 10 s, cámara fija')).toBeInTheDocument();
    expect(screen.getByText('Vista general de la mesa antes de cenar')).toBeInTheDocument();
  });

  test('preview antiguo sin campos nuevos se renderiza como hoy sin errores', async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      week_start: '2026-11-16',
      week_end: '2026-11-22',
      pieces_per_week: 4,
      mix: '3 post, 1 reel',
      days: ['Lunes', 'Miércoles', 'Viernes', 'Domingo'],
      free_slots: 4,
      drive_candidates: 8,
    });

    render(<InputZone workshopType="editorial_planner" accountId={1} onStart={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText('4 piezas')).toBeInTheDocument();
    });
    expect(screen.getByText('4 huecos libres')).toBeInTheDocument();
    expect(screen.getByText('8 fotos')).toBeInTheDocument();
    expect(screen.queryByText(/Cobertura de la semana/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Fotos que pide la campaña/i)).not.toBeInTheDocument();
  });
});
