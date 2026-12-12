import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import * as mediaApi from '../api/media';
import Dashboard from '../components/dashboard/Dashboard';
import Analytics from '../components/analytics/Analytics';
import { AnalyticsPostDetailModal } from '../components/analytics/panels/AnalyticsPostDetailModal';
import { apiClient } from '../api/client';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    token: 'mock-token',
    isInstagramConnected: true,
    setInstagramConnected: vi.fn(),
    isSyncing: false,
    setSyncing: vi.fn(),
    lastSync: null,
    setLastSync: vi.fn(),
    setSyncCompleted: vi.fn(),
  }),
}));

vi.mock('react-router-dom', () => ({
  useLocation: () => ({ search: '' }),
}));

vi.mock('../features/agent/AgentStatusCard', () => ({
  AgentStatusCard: () => <div data-testid="agent-status-card" />,
}));

vi.mock('../features/agent/CalendarProposalView', () => ({
  CalendarProposalView: () => <div data-testid="calendar-proposal-view" />,
}));

vi.mock('recharts', () => {
  const Box = ({ children }: { children?: React.ReactNode }) => <div>{children}</div>;
  const Empty = () => <div />;
  return {
    ResponsiveContainer: Box,
    LineChart: Box,
    BarChart: Box,
    RadarChart: Box,
    Line: Empty,
    Bar: Empty,
    XAxis: Empty,
    YAxis: Empty,
    CartesianGrid: Empty,
    Tooltip: Empty,
    Legend: Empty,
    Radar: Empty,
    PolarGrid: Empty,
    PolarAngleAxis: Empty,
    PolarRadiusAxis: Empty,
    Cell: Empty,
    PieChart: Box,
    Pie: Empty,
  };
});

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    putForm: vi.fn(),
    delete: vi.fn(),
    getUrl: (p: string) => p,
  },
  ApiError: class ApiError extends Error {},
}));

const CDN_IMG = 'https://scontent.cdninstagram.com/v/t51/story.jpg?oe=6ADA6342';
const CDN_VIDEO = 'https://scontent.cdninstagram.com/v/t51/reel.mp4?oe=6ADA9999';
const CDN_COVER = 'https://scontent.cdninstagram.com/v/t51/cover.jpg?oe=6ADA8888';
const STORAGE_BASE = 'https://p.supabase.co/storage/v1/object/public/thumbnails/u1/59411/abc';

const getAnalyticsThumbnailUrl = () => {
  const fn = (mediaApi as Record<string, unknown>).analyticsThumbnailUrl as
    | ((item: Record<string, unknown>, size?: 160 | 320 | 480 | 640) => string | null)
    | undefined;
  expect(typeof fn).toBe('function');
  return fn!;
};

const imageSources = (container: HTMLElement) =>
  [...container.querySelectorAll('img')].map(img => img.getAttribute('src'));

describe('analyticsThumbnailUrl (AD-2)', () => {
  test('con thumbnail_url_base devuelve <base>_<size>.webp', () => {
    const analyticsThumbnailUrl = getAnalyticsThumbnailUrl();
    expect(analyticsThumbnailUrl({ post_id: 59411, thumbnail_url_base: STORAGE_BASE, media_url: CDN_IMG })).toBe(
      `${STORAGE_BASE}_320.webp`,
    );
    expect(analyticsThumbnailUrl({ post_id: 59411, thumbnail_url_base: STORAGE_BASE, media_url: CDN_IMG }, 640)).toBe(
      `${STORAGE_BASE}_640.webp`,
    );
    expect(analyticsThumbnailUrl({ thumbnail_url_base: STORAGE_BASE, media_url: CDN_IMG }, 320)).toBe(
      `${STORAGE_BASE}_320.webp`,
    );
  });

  test('con post_id sin thumbnail_url_base usa /api/posts/<post_id>/thumbnail y nunca devuelve media_url', () => {
    const analyticsThumbnailUrl = getAnalyticsThumbnailUrl();
    const url320 = analyticsThumbnailUrl({ post_id: 59411, media_url: CDN_IMG }, 320);
    expect(url320).toMatch(/^\/api\/posts\/59411\/thumbnail\?size=320/);
    expect(url320).not.toBe(CDN_IMG);

    const url640 = analyticsThumbnailUrl(
      { post_id: 59412, media_url: CDN_VIDEO, media_thumbnail_url: CDN_COVER },
      640,
    );
    expect(url640).toMatch(/^\/api\/posts\/59412\/thumbnail\?size=640/);
    expect(url640).not.toBe(CDN_VIDEO);
    expect(url640).not.toBe(CDN_COVER);
  });

  test('vídeo .mp4 sin media_thumbnail_url ni base devuelve null (con o sin post_id)', () => {
    const analyticsThumbnailUrl = getAnalyticsThumbnailUrl();
    expect(analyticsThumbnailUrl({ post_id: 77, media_url: CDN_VIDEO, media_thumbnail_url: null })).toBeNull();
    expect(analyticsThumbnailUrl({ media_url: CDN_VIDEO, media_thumbnail_url: null })).toBeNull();
  });

  test('sin post_id ni base devuelve media_url solo si no es vídeo, y nunca contiene undefined', () => {
    const analyticsThumbnailUrl = getAnalyticsThumbnailUrl();
    expect(analyticsThumbnailUrl({ media_url: CDN_IMG })).toBe(CDN_IMG);
    expect(analyticsThumbnailUrl({ media_url: null })).toBeNull();
    expect(analyticsThumbnailUrl({})).toBeNull();
    const result = analyticsThumbnailUrl({ media_url: CDN_IMG });
    expect(String(result)).not.toContain('undefined');
  });
});

describe('Miniaturas en Dashboard y Analytics (spec + AD-3)', () => {
  const fetchMock = vi.fn();
  const originalCreateObjectURL = URL.createObjectURL;
  const originalRevokeObjectURL = URL.revokeObjectURL;

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    let objCount = 0;
    URL.createObjectURL = vi.fn(() => `blob:http://localhost/thumb-${++objCount}`);
    URL.revokeObjectURL = vi.fn();
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      blob: () => Promise.resolve(new Blob(['webp'], { type: 'image/webp' })),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;
  });

  afterEach(() => {
    URL.createObjectURL = originalCreateObjectURL;
    URL.revokeObjectURL = originalRevokeObjectURL;
    vi.restoreAllMocks();
  });

  const mockDashboardApi = ({
    recentPosts,
    topPosts,
  }: {
    recentPosts: Record<string, unknown>[];
    topPosts: Record<string, unknown>[];
  }) => {
    vi.mocked(apiClient.get).mockImplementation(((url: string) => {
      if (url.includes('/instagram/status')) {
        return Promise.resolve([{ id: 1, username: 'testuser', account_name: 'testuser', connected: true, expired: false }]);
      }
      if (url.includes('/api/analytics/overview')) {
        return Promise.resolve({
          success: true,
          last_sync_at: '2026-12-10T10:00:00Z',
          data: {
            overview: { follower_count: 1000, profile_views: 50, reach: 500, impressions: 1000, avg_interactions_per_post: 10, engagement_rate: 2.0, total_posts: 2 },
            top_posts: topPosts,
            recent_posts: recentPosts,
            engagement_trend: [],
            best_posting_times: [],
            best_times_by_weekday: {},
          },
        });
      }
      if (url.includes('/api/posts')) return Promise.resolve([]);
      return Promise.resolve(null);
    }) as (url: string) => Promise<unknown>);
  };

  const mockAnalyticsApi = ({
    topPosts,
    topPostsByOutlier,
  }: {
    topPosts: Record<string, unknown>[];
    topPostsByOutlier?: Record<string, unknown>[];
  }) => {
    vi.mocked(apiClient.get).mockImplementation(((url: string) => {
      if (url.includes('/api/analytics/overview')) {
        return Promise.resolve({
          success: true,
          data: {
            overview: {
              total_posts: 2, follower_count: 1000, reach: 5000, views: 3000,
              total_interactions: 20, total_likes: 20, total_comments: 2, total_saves: 0,
              engagement_rate: 1.5, avg_sends_per_reach: 0.02, median_views: 1000,
              contact_button_taps: 0, strategy_mode: 'personal_storyline', follower_growth: null,
            },
            by_content_type: {},
            top_posts: topPosts,
            top_posts_by_outlier: topPostsByOutlier ?? topPosts,
            engagement_trend: [],
            best_posting_times: [],
            insights: [],
            audience: {
              follower_growth: [], demographics: {}, engaged_demographics: {},
              online_hours: {}, top_locations: { countries: [], cities: [] },
            },
          },
        });
      }
      return Promise.resolve(null);
    }) as (url: string) => Promise<unknown>);
  };

  test('Dashboard: con thumbnail_url_base pinta Storage 320/640 y nunca usa la URL del CDN', async () => {
    mockDashboardApi({
      recentPosts: [{
        id: 'ig-rec-1', post_id: 59411, caption: 'Story expirada', media_url: CDN_IMG,
        thumbnail_url_base: STORAGE_BASE, likes: 12, comments: 1, has_stats: true,
      }],
      topPosts: [{
        id: 'ig-top-1', post_id: 59412, caption: 'Destacado', media_url: CDN_IMG,
        thumbnail_url_base: `${STORAGE_BASE}-top`, permalink: 'https://instagram.com/p/1',
        timestamp: '2026-12-01T10:00:00Z', likes: 99, comments: 8, engagement: 5.5, impressions: 1200,
      }],
    });

    const { container } = render(<Dashboard />);

    await waitFor(() => {
      expect(imageSources(container)).toContain(`${STORAGE_BASE}_320.webp`);
      expect(imageSources(container)).toContain(`${STORAGE_BASE}-top_640.webp`);
    });
    expect(imageSources(container)).not.toContain(CDN_IMG);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test('Dashboard: sin thumbnail_url_base pide /api/posts/<post_id>/thumbnail con Bearer y nunca pinta CDN', async () => {
    mockDashboardApi({
      recentPosts: [{
        id: 'ig-rec-2', post_id: 601, caption: 'Reciente sin base', media_url: CDN_IMG,
        thumbnail_url_base: null, likes: 5, comments: 0, has_stats: true,
      }],
      topPosts: [{
        id: 'ig-top-2', post_id: 602, caption: 'Destacado sin base', media_url: CDN_IMG,
        thumbnail_url_base: null, permalink: 'https://instagram.com/p/2',
        timestamp: '2026-12-01T10:00:00Z', likes: 50, comments: 4, engagement: 4.0, impressions: 900,
      }],
    });

    const { container } = render(<Dashboard />);

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    const calls = fetchMock.mock.calls.map(([u, init]) => ({
      url: String(u),
      auth: ((init as RequestInit)?.headers as Record<string, string>)?.Authorization,
    }));
    expect(calls.some(c => /^\/api\/posts\/601\/thumbnail\?size=320/.test(c.url) && /^Bearer /.test(c.auth ?? ''))).toBe(true);
    expect(calls.some(c => /^\/api\/posts\/602\/thumbnail\?size=640/.test(c.url) && /^Bearer /.test(c.auth ?? ''))).toBe(true);
    expect(imageSources(container)).not.toContain(CDN_IMG);
  });

  test('Analytics: tarjetas (320) y modal de detalle (640) con base y orden por outlier, sin CDN', async () => {
    const engPost = {
      id: 'ig-eng', post_id: 701, caption: 'Card engagement', media_url: CDN_IMG,
      thumbnail_url_base: `${STORAGE_BASE}-eng`, permalink: 'https://instagram.com/p/eng',
      post_type: 'IMAGE', likes: 30, comments: 2, saved: 1, views: 500, reach: 400,
      avg_watch_time_ms: 0, total_watch_time_ms: 0, timestamp: '2026-12-01T10:00:00Z',
      outlier_multiple: 1.5, sends_per_reach: 0.01,
    };
    const outlierPost = {
      ...engPost,
      id: 'ig-out', post_id: 702, caption: 'Card outlier viral',
      thumbnail_url_base: `${STORAGE_BASE}-out`, outlier_multiple: 6.2,
    };
    mockAnalyticsApi({ topPosts: [engPost], topPostsByOutlier: [outlierPost] });

    const { container } = render(<Analytics />);
    fireEvent.click(await screen.findByText('Contenido'));

    await waitFor(() => {
      expect(imageSources(container)).toContain(`${STORAGE_BASE}-eng_320.webp`);
    });
    expect(imageSources(container)).not.toContain(CDN_IMG);

    fireEvent.click(screen.getByText('Outlier Multiple'));
    await waitFor(() => {
      expect(imageSources(container)).toContain(`${STORAGE_BASE}-out_320.webp`);
    });
    expect(imageSources(container)).not.toContain(CDN_IMG);

    fireEvent.click(screen.getByText('Card outlier viral'));
    await waitFor(() => {
      expect(screen.getByText('Detalle del Post')).toBeInTheDocument();
      expect(imageSources(container)).toContain(`${STORAGE_BASE}-out_640.webp`);
    });
    expect(imageSources(container)).not.toContain(CDN_IMG);
  });

  test('Analytics: sin thumbnail_url_base pide /thumbnail?size=320 en tarjeta y size=640 en modal con Bearer', async () => {
    mockAnalyticsApi({
      topPosts: [{
        id: 'ig-nobase', post_id: 801, caption: 'Card sin base', media_url: CDN_IMG,
        thumbnail_url_base: null, permalink: 'https://instagram.com/p/nb',
        post_type: 'IMAGE', likes: 15, comments: 1, saved: 0, views: 300, reach: 200,
        avg_watch_time_ms: 0, total_watch_time_ms: 0, timestamp: '2026-12-01T10:00:00Z',
        outlier_multiple: 2.0, sends_per_reach: 0.02,
      }],
    });

    const { container } = render(<Analytics />);
    fireEvent.click(await screen.findByText('Contenido'));

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/^\/api\/posts\/801\/thumbnail\?size=320/);
    expect((fetchMock.mock.calls[0][1] as RequestInit).headers).toMatchObject({
      Authorization: expect.stringMatching(/^Bearer /),
    });
    expect(imageSources(container)).not.toContain(CDN_IMG);

    fireEvent.click(screen.getByText('Card sin base'));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u]) => /^\/api\/posts\/801\/thumbnail\?size=640/.test(String(u))),
      ).toBe(true);
    });
    expect(imageSources(container)).not.toContain(CDN_IMG);
  });

  test('Fallo 502 en /thumbnail: Dashboard muestra marcador en recientes y oculta imagen en destacado', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 502 });
    mockDashboardApi({
      recentPosts: [{
        id: 'ig-fail-rec', post_id: 901, caption: 'Reciente roto', media_url: CDN_IMG,
        thumbnail_url_base: null, likes: 1, comments: 0, has_stats: true,
      }],
      topPosts: [{
        id: 'ig-fail-top', post_id: 902, caption: 'Destacado roto', media_url: CDN_IMG,
        thumbnail_url_base: null, permalink: 'https://instagram.com/p/fail',
        timestamp: '2026-12-01T10:00:00Z', likes: 10, comments: 1, engagement: 2.0, impressions: 100,
      }],
    });

    const { container } = render(<Dashboard />);

    await waitFor(() => {
      expect(container.querySelector('.sl-post-thumb-placeholder i.bi-image')).toBeInTheDocument();
      expect(container.querySelector('img.sl-post-thumb-img')).not.toBeInTheDocument();
      expect(container.querySelector('img.sl-featured-img')).not.toBeInTheDocument();
    });
    expect(imageSources(container)).not.toContain(CDN_IMG);
  });

  test('Fallo 502 en /thumbnail: tarjeta de Analytics muestra bi-image y modal no pinta imagen', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 502 });
    mockAnalyticsApi({
      topPosts: [{
        id: 'ig-fail-an', post_id: 903, caption: 'Analytics roto', media_url: CDN_IMG,
        thumbnail_url_base: null, permalink: 'https://instagram.com/p/fail-an',
        post_type: 'IMAGE', likes: 5, comments: 0, saved: 0, views: 50, reach: 40,
        avg_watch_time_ms: 0, total_watch_time_ms: 0, timestamp: '2026-12-01T10:00:00Z',
        outlier_multiple: null, sends_per_reach: null,
      }],
    });

    const { container } = render(<Analytics />);
    fireEvent.click(await screen.findByText('Contenido'));

    await waitFor(() => {
      expect(container.querySelector('.an-post-card-thumb i.bi-image')).toBeInTheDocument();
      expect(container.querySelector('img.an-post-card-thumb')).not.toBeInTheDocument();
    });

    const { container: modalContainer } = render(
      <AnalyticsPostDetailModal
        isOpen={true}
        onClose={vi.fn()}
        post={{
          id: 'ig-fail-an',
          post_id: 903,
          caption: 'Analytics roto',
          media_url: CDN_IMG,
          thumbnail_url_base: null,
        } as Record<string, unknown>}
      />,
    );

    await waitFor(() => {
      expect(modalContainer.querySelector('img.an-post-preview-img')).not.toBeInTheDocument();
      expect(modalContainer.querySelector('.an-post-preview-container')).not.toBeInTheDocument();
    });
  });

  test('Reel sin portada: Dashboard y Analytics muestran marcador y nunca <img src="...mp4">', async () => {
    mockDashboardApi({
      recentPosts: [{
        id: 'ig-reel-rec', post_id: 950, caption: 'Reel sin portada', media_url: CDN_VIDEO,
        media_thumbnail_url: null, thumbnail_url_base: null, likes: 10, comments: 1, has_stats: true,
      }],
      topPosts: [],
    });

    const { container: dashContainer } = render(<Dashboard />);
    await waitFor(() => {
      expect(dashContainer.querySelector('.sl-post-thumb-placeholder i.bi-image')).toBeInTheDocument();
    });
    expect(dashContainer.querySelector('img.sl-post-thumb-img')).not.toBeInTheDocument();
    expect(imageSources(dashContainer).some(s => s?.includes('.mp4'))).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();

    mockAnalyticsApi({
      topPosts: [{
        id: 'ig-reel-an', post_id: 951, caption: 'Reel analytics sin portada', media_url: CDN_VIDEO,
        media_thumbnail_url: null, thumbnail_url_base: null, permalink: 'https://instagram.com/p/reel',
        post_type: 'VIDEO', likes: 10, comments: 1, saved: 0, views: 100, reach: 80,
        avg_watch_time_ms: 0, total_watch_time_ms: 0, timestamp: '2026-12-01T10:00:00Z',
        outlier_multiple: null, sends_per_reach: null,
      }],
    });

    const { container: anContainer } = render(<Analytics />);
    fireEvent.click(await screen.findByText('Contenido'));
    await waitFor(() => {
      expect(anContainer.querySelector('.an-post-card-thumb i.bi-image')).toBeInTheDocument();
    });
    expect(anContainer.querySelector('img.an-post-card-thumb')).not.toBeInTheDocument();
    expect(imageSources(anContainer).some(s => s?.includes('.mp4'))).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
