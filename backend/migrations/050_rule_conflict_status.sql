-- Estado de resolución de una corrección que contradice otra regla (AD-13).
-- NULL = sin conflicto, o conflicto anterior a esta migración sin resolver.
ALTER TABLE account_brand_rules
  ADD COLUMN IF NOT EXISTS conflict_status TEXT
  CHECK (conflict_status IN ('pending','kept_both','replaced'));
