import { render, screen } from '@testing-library/react';
import { expect, test, vi } from 'vitest';
import { apiClient } from '../api/client';
import { InputZone } from '../components/studio/zones/InputZone';

vi.mock('../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), getUrl: (path: string) => path },
  ApiError: class ApiError extends Error {},
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: { getQueue: vi.fn().mockResolvedValue([]) },
}));

test('con una sola pieza de material que falta, el veredicto va en singular', async () => {
  vi.mocked(apiClient.get).mockResolvedValue({
    week_start: '2026-12-21',
    week_end: '2026-12-27',
    drive_candidates: 3,
    coverage: {
      pieces: { post: 1, reel: 1 },
      photos_needed: 1,
      videos_needed: 1,
      photos_available: 3,
      videos_available: 0,
      missing_photos: 0,
      missing_videos: 1,
    },
    shot_list: [],
  });

  render(<InputZone workshopType="editorial_planner" accountId={1} onStart={vi.fn()} />);

  expect(await screen.findByText(/Falta 1 vídeo/)).toBeInTheDocument();
});
