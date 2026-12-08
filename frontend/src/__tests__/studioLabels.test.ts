import { describe, expect, it } from 'vitest';
import { sessionStatusLabel } from '../components/studio/studioLabels';

describe('sessionStatusLabel', () => {
  it('traduce todos los estados de sesión del backend (WorkshopSessionStatus)', () => {
    const backendStatuses = ['queued', 'running', 'paused', 'review', 'ready', 'stored', 'dispatched', 'failed', 'discarded'];
    for (const status of backendStatuses) {
      expect(sessionStatusLabel(status)).not.toBe(status);
    }
  });
});
