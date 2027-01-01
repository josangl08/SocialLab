import { ApiError } from './client';

/** El error de Drive que significa «sin conectar», frente a cualquier otro fallo. */
export const driveDisconnected = (err: unknown): boolean =>
  err instanceof ApiError
  && (err.status === 503 || (err.status === 401 && err.detail.startsWith('Drive no conectado')));
