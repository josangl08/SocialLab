import { apiClient } from './client';
import type {
  BrandRule,
  ContextBlockStat,
  DecisionContextDetail,
  FactoryMindSummary,
  FactoryType,
  MindDecisionItem,
  PerformanceInsight,
  RadarRecommendation,
  ReviewComment,
  ReviewCommentCreateRequest,
  RuleConflictRef,
  RuleConflictResolution,
  RuleConflictStatus,
  WorkshopAutorunRequest,
  WorkshopContinueRequest,
  WorkshopDispatchRequest,
  WorkshopHubItem,
  WorkshopPatchSubstepRequest,
  WorkshopQueuePatchRequest,
  WorkshopRunSubstepRequest,
  WorkshopScheduleRequest,
  WorkshopScheduleResponse,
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

export interface OverrideDecisionConflict {
  id?: number | string;
  rule_id?: number | string;
  rule_type?: string;
  rule_text?: string;
  conflict_status?: RuleConflictStatus;
  conflicts_with_id?: number | null;
  conflicts_with?: RuleConflictRef | null;
}

export interface OverrideDecisionResponse {
  overridden: boolean;
  correction_id?: number;
  learned_rule?: string;
  conflict?: OverrideDecisionConflict | null;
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

  setSchedule: (
    data: WorkshopScheduleRequest,
    options?: { signal?: AbortSignal }
  ): Promise<WorkshopScheduleResponse> => {
    return apiClient.patch<WorkshopScheduleResponse>('/api/workshops/schedule', data, options);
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

  approveReviewPiece: (
    sessionId: string,
    postId: number,
    options?: { signal?: AbortSignal }
  ): Promise<{ approved: boolean; post_id: number }> => {
    const url = `/api/workshops/${sessionId}/review/pieces/${postId}/approve`;
    return options
      ? apiClient.post<{ approved: boolean; post_id: number }>(url, {}, options)
      : apiClient.post<{ approved: boolean; post_id: number }>(url, {});
  },

  unapproveReviewPiece: (
    sessionId: string,
    postId: number,
    options?: { signal?: AbortSignal }
  ): Promise<{ approved: boolean; post_id: number }> => {
    const url = `/api/workshops/${sessionId}/review/pieces/${postId}/approve`;
    return options
      ? apiClient.delete<{ approved: boolean; post_id: number }>(url, options)
      : apiClient.delete<{ approved: boolean; post_id: number }>(url);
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

  listRadarRecommendations: (
    accountId: number,
    status: 'pending' | 'approved' = 'pending',
    options?: { signal?: AbortSignal }
  ): Promise<RadarRecommendation[]> => {
    return apiClient
      .get<RadarRecommendation[] | { data: RadarRecommendation[] }>(
        `/api/workshops/radar/recommendations/${accountId}?status=${status}`,
        options
      )
      .then((res) => (Array.isArray(res) ? res : ('data' in res && Array.isArray(res.data) ? res.data : [])));
  },

  approveRadarRecommendation: (
    recommendationId: number,
    options?: { signal?: AbortSignal }
  ): Promise<Record<string, unknown>> => {
    return apiClient.post<Record<string, unknown>>(
      `/api/workshops/radar/recommendations/${recommendationId}/approve`,
      {},
      options
    );
  },

  discardRadarRecommendation: (
    recommendationId: number,
    options?: { signal?: AbortSignal }
  ): Promise<Record<string, unknown>> => {
    return apiClient.post<Record<string, unknown>>(
      `/api/workshops/radar/recommendations/${recommendationId}/discard`,
      {},
      options
    );
  },

  withdrawRadarRecommendation: (
    recommendationId: number,
    options?: { signal?: AbortSignal }
  ): Promise<Record<string, unknown>> => {
    return apiClient.post<Record<string, unknown>>(
      `/api/workshops/radar/recommendations/${recommendationId}/withdraw`,
      {},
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
    userMessageOrData: string | { user_message: string; workshop_type?: WorkshopType | string },
    workshopType?: WorkshopType,
    options?: { signal?: AbortSignal }
  ): Promise<OverrideDecisionResponse> => {
    const payload =
      typeof userMessageOrData === 'string'
        ? { user_message: userMessageOrData, workshop_type: workshopType }
        : userMessageOrData;
    return apiClient.post<OverrideDecisionResponse>(
      `/api/agent/decisions/${decisionId}/override`,
      payload,
      options
    );
  },

  getMind: (
    accountId: number,
    options?: { signal?: AbortSignal }
  ): Promise<Record<string, FactoryMindSummary>> => {
    return apiClient.get<Record<string, FactoryMindSummary>>(
      `/api/workshops/mind/${accountId}`,
      options
    );
  },

  listMindDecisions: (
    accountId: number,
    params: { factory: FactoryType | string; influence?: string; limit?: number },
    options?: { signal?: AbortSignal }
  ): Promise<{ data: MindDecisionItem[]; meta: { total: number; limit: number } }> => {
    const query = new URLSearchParams({
      factory: params.factory,
      ...(params.influence ? { influence: params.influence } : {}),
      ...(params.limit ? { limit: String(params.limit) } : {}),
    });
    return apiClient.get<{ data: MindDecisionItem[]; meta: { total: number; limit: number } }>(
      `/api/workshops/mind/${accountId}/decisions?${query.toString()}`,
      options
    );
  },

  getDecisionContext: (
    accountId: number,
    decisionId: number,
    options?: { signal?: AbortSignal }
  ): Promise<DecisionContextDetail> => {
    return apiClient.get<DecisionContextDetail>(
      `/api/workshops/mind/${accountId}/decisions/${decisionId}/context`,
      options
    );
  },

  getMindContextStats: (
    accountId: number,
    factory: FactoryType | string,
    options?: { signal?: AbortSignal }
  ): Promise<{ data: ContextBlockStat[] }> => {
    const query = new URLSearchParams({ factory: String(factory) });
    return apiClient.get<{ data: ContextBlockStat[] }>(
      `/api/workshops/mind/${accountId}/context-stats?${query.toString()}`,
      options
    );
  },

  listRules: (
    accountId: number,
    workshopType?: string | null,
    options?: { signal?: AbortSignal }
  ): Promise<BrandRule[]> => {
    const query = workshopType ? `?workshop_type=${workshopType}` : '';
    return apiClient
      .get<{ data: BrandRule[]; meta: { total: number } } | BrandRule[]>(
        `/api/workshops/rules/${accountId}${query}`,
        options
      )
      .then((res) => (Array.isArray(res) ? res : ('data' in res && Array.isArray(res.data) ? res.data : [])));
  },

  deactivateRule: (
    ruleId: number | string,
    options?: { signal?: AbortSignal }
  ): Promise<{ success?: boolean; is_active?: boolean }> => {
    return apiClient.post<{ success?: boolean; is_active?: boolean }>(
      `/api/workshops/rules/${ruleId}/deactivate`,
      {},
      options
    );
  },

  activateRule: (
    ruleId: number | string,
    options?: { signal?: AbortSignal }
  ): Promise<{ success?: boolean; is_active?: boolean }> => {
    return apiClient.post<{ success?: boolean; is_active?: boolean }>(
      `/api/workshops/rules/${ruleId}/activate`,
      {},
      options
    );
  },

  resolveRule: (
    ruleId: number | string,
    resolution: RuleConflictResolution,
    options?: { signal?: AbortSignal }
  ): Promise<{ resolved?: boolean; resolution?: RuleConflictResolution; deleted?: boolean; is_active?: boolean; conflict_status?: RuleConflictStatus }> => {
    return apiClient.post<{ resolved?: boolean; resolution?: RuleConflictResolution; deleted?: boolean; is_active?: boolean; conflict_status?: RuleConflictStatus }>(
      `/api/workshops/rules/${ruleId}/resolve`,
      { resolution },
      options
    );
  },
};
