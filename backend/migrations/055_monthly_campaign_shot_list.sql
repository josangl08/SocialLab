-- Migración 055: añadir shot_list a monthly_campaigns (campaign-inventory-context, AD-7). Idempotente.
ALTER TABLE monthly_campaigns
  ADD COLUMN IF NOT EXISTS shot_list JSONB NOT NULL DEFAULT '{}'::jsonb;

-- DOWN (reversible; hacer rollback de código antes de quitar la columna):
-- ALTER TABLE monthly_campaigns DROP COLUMN IF EXISTS shot_list;
