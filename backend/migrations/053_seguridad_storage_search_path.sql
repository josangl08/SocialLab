-- ============================================================================
-- Migración 053: Restringir escrituras en Storage (posts/templates) a service-role
-- y fijar search_path en funciones trigger públicas.
-- ============================================================================

-- 1. Eliminar políticas de escritura para authenticated en storage.objects
--    (se mantienen las políticas SELECT públicas para posts y templates).
DROP POLICY IF EXISTS "Usuarios autenticados pueden subir a posts" ON storage.objects;
DROP POLICY IF EXISTS "Usuarios autenticados pueden actualizar en posts" ON storage.objects;
DROP POLICY IF EXISTS "Usuarios autenticados pueden eliminar en posts" ON storage.objects;

DROP POLICY IF EXISTS "Allow authenticated uploads to templates wrvard_0" ON storage.objects;
DROP POLICY IF EXISTS "Allow authenticated update to templates" ON storage.objects;
DROP POLICY IF EXISTS "Allow authenticated delete from templates" ON storage.objects;

-- 2. Verificar que no queda ninguna política de escritura para authenticated
--    en los buckets posts o templates.
DO $$
DECLARE
    remaining INTEGER;
BEGIN
    SELECT COUNT(*) INTO remaining
    FROM pg_policies
    WHERE schemaname = 'storage'
      AND tablename = 'objects'
      AND cmd IN ('INSERT', 'UPDATE', 'DELETE', 'ALL')
      AND 'authenticated' = ANY(roles)
      AND (
          qual ILIKE '%posts%' OR with_check ILIKE '%posts%'
          OR qual ILIKE '%templates%' OR with_check ILIKE '%templates%'
      );

    IF remaining > 0 THEN
        RAISE EXCEPTION 'Quedan % políticas de escritura para authenticated en storage.objects (posts/templates)', remaining;
    END IF;
END $$;

-- 3. Fijar search_path = '' en las 4 funciones trigger públicas.
ALTER FUNCTION public.update_updated_at_column() SET search_path = '';
ALTER FUNCTION public.calculate_engagement_rate() SET search_path = '';
ALTER FUNCTION public.update_scheduled_jobs_updated_at() SET search_path = '';
ALTER FUNCTION public.posts_invalidate_thumbnail() SET search_path = '';

-- DOWN:
-- CREATE POLICY "Usuarios autenticados pueden subir a posts"
-- ON storage.objects FOR INSERT
-- TO authenticated
-- WITH CHECK (bucket_id = 'posts');
--
-- CREATE POLICY "Usuarios autenticados pueden actualizar en posts"
-- ON storage.objects FOR UPDATE
-- TO authenticated
-- USING (bucket_id = 'posts');
--
-- CREATE POLICY "Usuarios autenticados pueden eliminar en posts"
-- ON storage.objects FOR DELETE
-- TO authenticated
-- USING (bucket_id = 'posts');
--
-- CREATE POLICY "Allow authenticated uploads to templates wrvard_0"
-- ON storage.objects FOR INSERT
-- TO authenticated
-- WITH CHECK (bucket_id = 'templates');
--
-- CREATE POLICY "Allow authenticated update to templates"
-- ON storage.objects FOR UPDATE
-- TO authenticated
-- USING (bucket_id = 'templates');
--
-- CREATE POLICY "Allow authenticated delete from templates"
-- ON storage.objects FOR DELETE
-- TO authenticated
-- USING (bucket_id = 'templates');
--
-- ALTER FUNCTION public.update_updated_at_column() RESET search_path;
-- ALTER FUNCTION public.calculate_engagement_rate() RESET search_path;
-- ALTER FUNCTION public.update_scheduled_jobs_updated_at() RESET search_path;
-- ALTER FUNCTION public.posts_invalidate_thumbnail() RESET search_path;
