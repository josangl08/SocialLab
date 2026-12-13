-- ============================================================================
-- Migración 054: agent_memory.account_id pasa a ON DELETE CASCADE
-- para permitir eliminar cuentas desconectadas con memoria de Billy.
-- ============================================================================

ALTER TABLE agent_memory DROP CONSTRAINT IF EXISTS agent_memory_account_id_fkey;
ALTER TABLE agent_memory ADD CONSTRAINT agent_memory_account_id_fkey
  FOREIGN KEY (account_id) REFERENCES instagram_accounts(id) ON DELETE CASCADE;

-- Verificación de que la FK quedó con confdeltype = 'c' (CASCADE)
DO $$
DECLARE
    del_type CHAR;
BEGIN
    SELECT confdeltype INTO del_type
    FROM pg_constraint
    WHERE conname = 'agent_memory_account_id_fkey'
      AND conrelid = 'public.agent_memory'::regclass;

    IF del_type IS DISTINCT FROM 'c' THEN
        RAISE EXCEPTION 'agent_memory_account_id_fkey no tiene ON DELETE CASCADE (confdeltype=%)', del_type;
    END IF;
END $$;

-- DOWN (reversible: vuelve a NO ACTION sin ON DELETE CASCADE):
-- ALTER TABLE agent_memory DROP CONSTRAINT IF EXISTS agent_memory_account_id_fkey;
-- ALTER TABLE agent_memory ADD CONSTRAINT agent_memory_account_id_fkey
--   FOREIGN KEY (account_id) REFERENCES instagram_accounts(id);
