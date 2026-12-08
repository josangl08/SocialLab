-- Migración 047: hermes-studio Fase 7 ter. Idempotente.

-- Recomendaciones del Radar que se aprueban (AD-18) sobre las filas algorithm_directive
ALTER TABLE account_performance_insights
  ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'approved',
  ADD COLUMN IF NOT EXISTS category TEXT NULL,
  ADD COLUMN IF NOT EXISTS fit TEXT NULL,
  ADD COLUMN IF NOT EXISTS fit_reason TEXT NULL,
  ADD COLUMN IF NOT EXISTS action JSONB NULL,
  ADD COLUMN IF NOT EXISTS relation TEXT NULL,
  ADD COLUMN IF NOT EXISTS related_insight_id BIGINT NULL REFERENCES account_performance_insights(id) ON DELETE SET NULL;

ALTER TABLE account_performance_insights DROP CONSTRAINT IF EXISTS account_performance_insights_status_check;
ALTER TABLE account_performance_insights ADD CONSTRAINT account_performance_insights_status_check
  CHECK (status IN ('pending', 'approved', 'discarded', 'superseded'));
ALTER TABLE account_performance_insights DROP CONSTRAINT IF EXISTS account_performance_insights_fit_check;
ALTER TABLE account_performance_insights ADD CONSTRAINT account_performance_insights_fit_check
  CHECK (fit IS NULL OR fit IN ('encaja', 'neutral', 'choca'));
ALTER TABLE account_performance_insights DROP CONSTRAINT IF EXISTS account_performance_insights_relation_check;
ALTER TABLE account_performance_insights ADD CONSTRAINT account_performance_insights_relation_check
  CHECK (relation IS NULL OR relation IN ('sustituye', 'suma'));

-- Las aprobadas no caducan: siguen hasta que otra las sustituya o el usuario las retire
ALTER TABLE account_performance_insights ALTER COLUMN expires_at DROP NOT NULL;

CREATE INDEX IF NOT EXISTS idx_perf_insights_account_type_status
  ON account_performance_insights(account_id, insight_type, status);

-- Directivas antiguas (aprobadas con caducidad = las del modelo anterior): las ya
-- caducadas o descartadas no vuelven; las vigentes pasan a la bandeja como pendientes
-- con 14 días para revisarlas, y dejan de influir hasta que el usuario las apruebe
UPDATE account_performance_insights SET status = 'discarded'
WHERE insight_type = 'algorithm_directive' AND status = 'approved'
  AND expires_at IS NOT NULL AND expires_at < now();
UPDATE account_performance_insights SET status = 'pending', expires_at = now() + interval '14 days'
WHERE insight_type = 'algorithm_directive' AND status = 'approved' AND expires_at IS NOT NULL;

-- Fábrica Telegram (AD-20): ajustes de avisos y revisión por cuenta. NULL = defaults del código
-- (briefing 09:00, avisos de publicación y reconexión activos, Editorial revisa por Telegram)
ALTER TABLE instagram_accounts
  ADD COLUMN IF NOT EXISTS telegram_settings JSONB NULL,
  ADD COLUMN IF NOT EXISTS briefing_last_sent_at TIMESTAMPTZ NULL;
