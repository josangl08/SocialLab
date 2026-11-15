import { apiClient } from './client';

export interface TelegramBriefingSettings {
  enabled: boolean;
  hour: number;
}

export type TelegramReviewMode = 'none' | 'notify' | 'review';

export interface TelegramDestination {
  chat_id: string;
  thread_id?: number | null;
  label?: string;
}

export interface TelegramSettings {
  briefing: TelegramBriefingSettings;
  notify_status: boolean;
  notify_reconnect: boolean;
  review_mode: Record<string, TelegramReviewMode>;
  destinations?: Record<string, TelegramDestination>;
  notify_failures?: Record<string, boolean>;
}

export interface TelegramSettingsPatch {
  briefing?: Partial<TelegramBriefingSettings>;
  notify_status?: boolean;
  notify_reconnect?: boolean;
  review_mode?: Record<string, TelegramReviewMode>;
  destinations?: Record<string, TelegramDestination>;
  notify_failures?: Record<string, boolean>;
}

export interface TelegramLinkTokenResponse {
  token?: string;
  link_token?: string;
  bot_username?: string;
  expires_in?: number;
  expires_at?: string;
}

export const telegramApi = {
  getSettings: (accountId: number, options?: { signal?: AbortSignal }) =>
    apiClient.get<TelegramSettings>(`/api/telegram/settings/${accountId}`, options),

  patchSettings: (accountId: number, patch: TelegramSettingsPatch, options?: { signal?: AbortSignal }) =>
    apiClient.patch<TelegramSettings>(`/api/telegram/settings/${accountId}`, patch, options),

  sendTestMessage: (payload: { account_id?: number; chat_id?: string; thread_id?: number | null; factory?: string }, options?: { signal?: AbortSignal }) =>
    apiClient.post<{ success: boolean; message?: string }>('/api/telegram/test', payload, options),

  generateLinkToken: (options?: { signal?: AbortSignal }) =>
    apiClient.post<TelegramLinkTokenResponse>('/api/telegram/generate-link-token', undefined, options),

  unlinkAccount: (accountId: number, options?: { signal?: AbortSignal }) =>
    apiClient.put(`/instagram/accounts/${accountId}/config`, { telegram_chat_id: null }, options),
};
