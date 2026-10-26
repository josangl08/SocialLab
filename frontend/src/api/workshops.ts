import { apiClient } from './client';
import type {
  PerformanceInsight,
  ReviewComment,
  ReviewCommentCreateRequest,
  WorkshopAutorunRequest,
  WorkshopContinueRequest,
  WorkshopDispatchRequest,
  WorkshopHubItem,
  WorkshopPatchSubstepRequest,
  WorkshopQueuePatchRequest,
  WorkshopRunSubstepRequest,
  WorkshopSession,
  WorkshopStartRequest,
  WorkshopSubstep,
  WorkshopType,
} from '../types';

export interface ReviewCommentResponse {
  comment: ReviewComment;
  rule?: Record<string, unknown> | null;
  regenerating?: boolean;
}

export interface DispatchResponse {
  dispatched: boolean;
  posts_count: number;
  status: string;
}

export interface DiscardResponse {
  status: string;
}

export interface AutorunResponse {
  workshop_type: WorkshopType;
  enabled: boolean;
}

export interface WorkshopQueueItem {
  id: string;
  input: Record<string, unknown>;
  queue_position: number | null;
  status: string;
}

export interface RevertAutoTuningResponse {
  reverted: boolean;
  restored_value: unknown;
}

export const workshopsApi = {
  listWorkshops: (
    accountId: number,
    options?: { signal?: AbortSignal }
  ): Promise<WorkshopHubItem[]> => {
    return apiClient.get<WorkshopHubItem[]>(`/api/workshops?account_id=${accountId}`, options);
  },

  getQueue: (
    accountId: number,
    options?: { signal?: AbortSignal }
  ): Promise<WorkshopQueueItem[]> => {
    return apiClient.get<WorkshopQueueItem[]>(`/api/workshops/queue/${accountId}`, options);
  },

  setAutorun: (
    data: WorkshopAutorunRequest,
    options?: { signal?: AbortSignal }
  ): Promise<AutorunResponse> => {
    return apiClient.patch<AutorunResponse>('/api/workshops/autorun', data, options);
  },

  startWorkshop: (
    data: WorkshopStartRequest,
    options?: { signal?: AbortSignal }
  ): Promise<WorkshopSession> => {
    return apiClient.post<WorkshopSession>('/api/workshops/start', data, options);
  },

  refreshRadar: (
    accountId: number,
    options?: { signal?: AbortSignal }
  ): Promise<WorkshopSession> => {
    return apiClient.post<WorkshopSession>(
      '/api/workshops/radar/refresh',
      { account_id: accountId },
      options
    );
  },

  patchQueue: (
    sessionId: string,
    data: WorkshopQueuePatchRequest,
    options?: { signal?: AbortSignal }
  ): Promise<{ queue: unknown[] }> => {
    return apiClient.patch<{ queue: unknown[] }>(`/api/workshops/queue/${sessionId}`, data, options);
  },

  getSession: (
    sessionId: string,
    options?: { signal?: AbortSignal }
  ): Promise<WorkshopSession> => {
    return apiClient.get<WorkshopSession>(`/api/workshops/${sessionId}`, options);
  },

  continueWorkshop: (
    sessionId: string,
    data?: WorkshopContinueRequest,
    options?: { signal?: AbortSignal }
  ): Promise<WorkshopSession> => {
    return apiClient.post<WorkshopSession>(
      `/api/workshops/${sessionId}/continue`,
      data ?? {},
      options
    );
  },

  runSubstep: (
    sessionId: string,
    stepKey: string,
    data?: WorkshopRunSubstepRequest,
    options?: { signal?: AbortSignal }
  ): Promise<WorkshopSubstep> => {
    return apiClient.post<WorkshopSubstep>(
      `/api/workshops/${sessionId}/substeps/${stepKey}/run`,
      data ?? {},
      options
    );
  },

  patchSubstep: (
    sessionId: string,
    stepKey: string,
    data: WorkshopPatchSubstepRequest,
    options?: { signal?: AbortSignal }
  ): Promise<WorkshopSession> => {
    return apiClient.patch<WorkshopSession>(
      `/api/workshops/${sessionId}/substeps/${stepKey}`,
      data,
      options
    );
  },

  createReviewComment: (
    sessionId: string,
    data: ReviewCommentCreateRequest,
    options?: { signal?: AbortSignal }
  ): Promise<ReviewCommentResponse> => {
    return apiClient.post<ReviewCommentResponse>(
      `/api/workshops/${sessionId}/review/comments`,
      data,
      options
    );
  },

  dispatchWorkshop: (
    sessionId: string,
    data: WorkshopDispatchRequest,
    options?: { signal?: AbortSignal }
  ): Promise<DispatchResponse> => {
    return apiClient.post<DispatchResponse>(
      `/api/workshops/${sessionId}/dispatch`,
      data,
      options
    );
  },

  discardWorkshop: (
    sessionId: string,
    options?: { signal?: AbortSignal }
  ): Promise<DiscardResponse> => {
    return apiClient.post<DiscardResponse>(`/api/workshops/${sessionId}/discard`, {}, options);
  },

  chainToWorkshop: (
    sessionId: string,
    targetType: string,
    index = 0,
    options?: { signal?: AbortSignal }
  ): Promise<WorkshopSession> => {
    return apiClient.post<WorkshopSession>(
      `/api/workshops/${sessionId}/chain-to/${targetType}?index=${index}`,
      {},
      options
    );
  },

  getPerformanceInsights: (
    accountId: number,
    options?: { signal?: AbortSignal }
  ): Promise<PerformanceInsight[]> => {
    return apiClient.get<PerformanceInsight[]>(
      `/api/agent/performance-insights?account_id=${accountId}`,
      options
    );
  },

  dismissPerformanceInsight: (
    insightId: number,
    options?: { signal?: AbortSignal }
  ): Promise<{ dismissed: boolean }> => {
    return apiClient.post<{ dismissed: boolean }>(
      `/api/agent/performance-insights/${insightId}/dismiss`,
      {},
      options
    );
  },

  revertAutoTuning: (
    decisionId: number,
    options?: { signal?: AbortSignal }
  ): Promise<RevertAutoTuningResponse> => {
    return apiClient.post<RevertAutoTuningResponse>(
      `/api/agent/decisions/${decisionId}/revert-auto-tuning`,
      {},
      options
    );
  },

  overrideDecision: (
    decisionId: number,
    userMessage: string,
    workshopType?: WorkshopType,
    options?: { signal?: AbortSignal }
  ): Promise<{ overridden: boolean }> => {
    return apiClient.post<{ overridden: boolean }>(
      `/api/agent/decisions/${decisionId}/override`,
      { user_message: userMessage, workshop_type: workshopType },
      options
    );
  },
};
