const BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000';

export class ApiError extends Error {
  status: number;
  detail: string;
  /** Cuerpo completo de la respuesta: conserva campos como `code` o `post_ids` */
  data: Record<string, unknown>;

  constructor(status: number, detail: string, data: Record<string, unknown> = {}) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.data = data;
  }

  get code(): string | null {
    return typeof this.data.code === 'string' ? this.data.code : null;
  }
}

async function toApiError(res: Response): Promise<ApiError> {
  try {
    const body = await res.json();
    const data = body && typeof body === 'object' && !Array.isArray(body) ? body : {};
    if (Array.isArray(body?.detail)) {
      return new ApiError(res.status, body.detail.map((e: { msg: string }) => e.msg).join('; '), data);
    }
    return new ApiError(res.status, body?.detail ?? 'Error desconocido', data);
  } catch {
    return new ApiError(res.status, 'Error desconocido');
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = localStorage.getItem('authToken');
  const headers: Record<string, string> = { ...(options.headers as Record<string, string>) };
  if (token) headers['Authorization'] = `Bearer ${token}`;

  const res = await fetch(`${BASE_URL}${path}`, { ...options, headers });

  if (!res.ok) {
    throw await toApiError(res);
  }

  if (res.status === 204) {
    return undefined as T;
  }

  return res.json();
}

function jsonRequest<T>(
  method: string,
  path: string,
  body?: unknown,
  options: { signal?: AbortSignal } = {}
): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  return request<T>(path, {
    ...options,
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
}

export const apiClient = {
  get: <T>(path: string, options?: { signal?: AbortSignal }) => request<T>(path, options),
  post: <T>(path: string, body?: unknown, options?: { signal?: AbortSignal }) =>
    jsonRequest<T>('POST', path, body, options),
  put: <T>(path: string, body?: unknown, options?: { signal?: AbortSignal }) =>
    jsonRequest<T>('PUT', path, body, options),
  patch: <T>(path: string, body?: unknown, options?: { signal?: AbortSignal }) =>
    jsonRequest<T>('PATCH', path, body, options),
  delete: <T>(path: string, options?: { signal?: AbortSignal }) =>
    request<T>(path, { ...options, method: 'DELETE' }),
  postForm: <T>(path: string, formData: FormData) =>
    request<T>(path, { method: 'POST', body: formData }),
  putForm: <T>(path: string, formData: FormData) =>
    request<T>(path, { method: 'PUT', body: formData }),
  postUrlEncoded: <T>(path: string, params: URLSearchParams) =>
    request<T>(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: params.toString(),
    }),
  getUrl: (path: string) => `${BASE_URL}${path}`,
  async postStream<T>(
    path: string,
    body: unknown,
    options: { signal?: AbortSignal; onLine: (line: T) => void }
  ): Promise<void> {
    const token = localStorage.getItem('authToken');
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
    };
    if (token) headers['Authorization'] = `Bearer ${token}`;

    const res = await fetch(`${BASE_URL}${path}`, {
      method: 'POST',
      headers,
      body: JSON.stringify(body),
      signal: options.signal,
    });

    if (!res.ok) {
      throw await toApiError(res);
    }

    const reader = res.body?.getReader();
    if (!reader) return;

    const decoder = new TextDecoder();
    let buffer = '';

    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() ?? '';

        for (const line of lines) {
          const trimmed = line.trim();
          if (trimmed) {
            try {
              const parsed = JSON.parse(trimmed) as T;
              options.onLine(parsed);
            } catch (err) {
              console.error('Error parsing NDJSON line:', err, trimmed);
            }
          }
        }
      }
      const trimmed = buffer.trim();
      if (trimmed) {
        try {
          const parsed = JSON.parse(trimmed) as T;
          options.onLine(parsed);
        } catch (err) {
          console.error('Error parsing remaining NDJSON line:', err, trimmed);
        }
      }
    } finally {
      reader.releaseLock();
    }
  },
};

