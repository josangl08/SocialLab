-- Migración 051: Horario programado por fábrica y cuenta (programacion-fabricas, AD-1). Idempotente.
ALTER TABLE instagram_accounts
  ADD COLUMN IF NOT EXISTS studio_schedule JSONB NOT NULL DEFAULT '{}'::jsonb;
