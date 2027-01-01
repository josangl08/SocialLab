import { apiClient } from './client';
import type { Post, StoryFrame, StoryLayout } from '../types';

/** Story publicada en las últimas 24 h. */
export interface ActiveStory {
  id: number;
  text: string | null;
  media_url: string | null;
  published_at: string;
  expires_at: string;
  views: number | null;
  sequence_id?: number | null;
}

/** Un día de la semana en el resumen de Stories. */
export interface StoriesWeekDay {
  date: string;
  is_today?: boolean;
  published: number;
  scheduled: number;
  missing: number;
}

export interface StoriesOverview {
  active: ActiveStory[];
  sequences: Post[];
  week: StoriesWeekDay[];
}

export interface DriveMedia {
  id: string;
  name: string;
  mime_type?: string | null;
  duration_ms?: number | null;
  duration_seconds?: number | null;
}

export type StoryDelivery = 'instagram' | 'telegram';

export const storiesApi = {
  list: (accountId: number): Promise<StoriesOverview> =>
    apiClient.get<StoriesOverview>(`/api/stories?account_id=${accountId}`),

  patchFrame: (
    postId: number,
    index: number,
    body: { text?: string; drive_file_id?: string; layout?: StoryLayout },
  ): Promise<StoryFrame> => apiClient.patch<StoryFrame>(`/api/stories/${postId}/frames/${index}`, body),

  uploadMedia: (postId: number, index: number, file: File, cover?: Blob | null): Promise<StoryFrame> => {
    const form = new FormData();
    form.append('file', file);
    if (cover) form.append('cover', cover, 'cover.jpg');
    return apiClient.postForm<StoryFrame>(`/api/stories/${postId}/frames/${index}/media`, form);
  },

  schedule: (postId: number, delivery: StoryDelivery, scheduledAt: string | null): Promise<Post> =>
    apiClient.put<Post>(`/api/stories/${postId}/schedule`, { delivery, scheduled_at: scheduledAt }),

  unschedule: (postId: number): Promise<Post> => apiClient.delete<Post>(`/api/stories/${postId}/schedule`),

  confirmManual: (postId: number): Promise<Post> =>
    apiClient.post<Post>(`/api/stories/${postId}/confirm-manual`),

  resolveUncertain: (postId: number, published: boolean): Promise<Post> =>
    apiClient.post<Post>(`/api/posts/${postId}/resolve-uncertain`, { published }),

  deleteSequence: (postId: number): Promise<void> => apiClient.delete<void>(`/api/posts/${postId}`),

  driveMedia: (accountId: number): Promise<DriveMedia[]> =>
    apiClient.get<DriveMedia[]>(`/api/drive/images?account_id=${accountId}&include_videos=true`),
};
