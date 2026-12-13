# Migraciones de Base de Datos

## Orden de Ejecución

Las migraciones deben ejecutarse en orden cronológico:

1. `001_add_instagram_post_id.sql` - Columna para IDs de Instagram
2. `002_ensure_instagram_columns.sql` - Columnas adicionales para posts
3. `003_create_instagram_accounts_table.sql` - Tabla de cuentas Instagram
4. `004_add_media_product_type.sql` - Tipo de contenido (FEED, REELS, STORY)
5. `005_add_scheduled_publish_time.sql` - Programación de publicaciones
6. `006_add_missing_ids_and_schema.sql` - **Schema completo** (templates, ai_strategy, etc.)
7. `007_add_instagram_accounts_rls_policies.sql` - Políticas RLS (SELECT/INSERT/UPDATE/DELETE) para `instagram_accounts`
8. `008_fix_posts_bucket_policies.sql` - Políticas RLS para el bucket `posts` en Storage
9. `009_create_scheduled_jobs_table.sql` - Tabla `scheduled_jobs` para persistencia de APScheduler
10. `010_add_reach_and_profile_views_to_accounts.sql` - Columnas `reach` y `profile_views` en `instagram_accounts`
11. `011_create_audience_analytics_tables.sql` - Tablas `instagram_account_snapshots`, `audience_demographics`, `online_followers_data` y `daily_account_metrics`
12. `012_add_telegram_and_drive_to_accounts.sql` - Columnas `telegram_chat_id` y `drive_folder_id` en `instagram_accounts`
13. `013_add_telegram_link_token_to_accounts.sql` - Columnas `telegram_link_token` y `telegram_link_token_expires_at` en `instagram_accounts`
14. `014_extend_accounts_and_agent.sql` - Campos de estrategia en `instagram_accounts` y tablas `visual_analyses`, `content_proposals` y `agent_logs`
15. `015_extend_agent_strategy.sql` - Campos de tono, idioma, frecuencia, horarios, pilares y hashtags en `instagram_accounts`
16. `016_add_drive_tokens.sql` - Tabla `drive_tokens` con RLS solo para service role
17. `017_add_drive_file_id_to_posts.sql` - Columna `drive_file_id` en `posts`
18. `018_create_monthly_campaigns.sql` - Tabla `monthly_campaigns` con RLS por propietario
19. `019_add_rls_policies_posts_proposals.sql` - Políticas RLS para `posts`, `content_proposals`, `agent_logs` y `visual_analyses`
20. `020_db_indices_faltantes.sql` - Índices faltantes en content_proposals, visual_analyses, y agent_logs
21. `021_create_agent_memory.sql` - Tabla `agent_memory` con índice por cuenta/sesión y RLS
22. `022_add_monthly_campaign_approval.sql` - Columnas `status`, `generated_by` y `resolved_at` en `monthly_campaigns`
23. `023_add_caption_voice.sql` - Columna `caption_voice` en `instagram_accounts`
24. `024_add_token_invalid_flag.sql` - Columna `token_invalid` en `instagram_accounts`
25. `025_add_agent_memory_summary.sql` - Columnas `agent_memory_summary` y `agent_memory_summary_updated_at` y rol `correction` en `agent_memory`
26. `026_create_drive_watch_channels.sql` - Tabla `drive_watch_channels` para notificaciones push de Google Drive
27. `027_create_agent_skills.sql` - Tabla `agent_skills` para skills dinámicas por cuenta
28. `028_create_niche_insights.sql` - Tabla `niche_insights` compartida por nicho
29. `029_create_agent_decisions_and_rules_tables.sql` - Tablas `account_brand_rules` y `agent_decisions` con índices y RLS
30. `030_hermes_mind_context_expansion.sql` - Versionado/conflictos en `account_brand_rules`, `campaign_id` y estado `suggested` en `agent_decisions`
31. `031_agent_decisions_accepted_status.sql` - Estado `accepted` y columna `accepted_at` en `agent_decisions`
32. `032_backfill_hermes_posts_user_id.sql` - Rellena posts.user_id NULL (posts de Hermes creados sin user_id)
33. `033_content_studio.sql` - Columnas content_format, content_structure, quality_report, matrix_role en posts y humanizer_enabled, banned_phrases en instagram_accounts
34. `034_trial_reels.sql` - Columnas posts.trial_graduation y post_performance.reels_skip_rate para Trial Reels (AD-10)
35. `035_account_growth.sql` - Columnas follows, unfollows y profile_links_taps en instagram_account_snapshots (AD-9)
36. `036_posts_bucket_limits.sql` - Bucket `posts`: límite 300 MB y vídeos MP4/MOV (Reels y Stories)
37. `037_account_timezones.sql` - Opciones de zona horaria por cuenta (primary, secondary, detected) (AD-1)
38. `038_persistent_thumbnails.sql` - Bucket público `thumbnails`, columna posts.thumbnail_url_base y trigger que la anula al cambiar la imagen
39. `039_thumbnail_ignore_url_signature.sql` - El trigger de miniaturas ignora la query (firma) de media_url: el sync de Instagram ya no las invalida
40. `040_post_media_thumbnail_url.sql` - Columna posts.media_thumbnail_url: portada de los vídeos/Reels de Instagram
41. `041_posts_is_collaboration.sql` - Columna posts.is_collaboration: publicaciones de otros autores en las que la cuenta colabora
42. `042_story_insights_and_publish_quota.sql` - Métricas de Stories en post_performance, scheduled_jobs.quota_deferrals y status 'deferred_quota'
43. `043_instagram_accounts_login_type.sql` - Columna login_type en instagram_accounts ('facebook' | 'instagram') (AD-1)
44. `044_agent_strategy_redesign.sql` - Estrategia del agente: default `[]` de best_times ("Usar mis datos"), instagram_accounts.strategy_wizard_answers, status `dismissed` y dismissed_at en agent_decisions, tabla reference_account_snapshots (caché de Business Discovery)
45. `045_create_hermes_studio_and_learning_layer.sql` - Tablas de Hermes Studio y capa de aprendizaje (`account_performance_insights`, talleres y sesiones)
46. `046_review_comment_author.sql` - Columnas `author_user_id` y `author_name` en `workshop_review_comments`
47. `047_radar_recommendations_and_telegram_settings.sql` - Recomendaciones del Radar en `account_performance_insights` y `telegram_settings` / `briefing_last_sent_at` en `instagram_accounts`
48. `048_add_album_message_ids_to_content_proposals.sql` - Columna `album_message_ids` en `content_proposals`
49. `049_decision_context.sql` - Tabla decision_context_blocks (texto exacto enviado al agente, único por cuenta+grupo+hash), agent_decisions.context_refs / confidence_source / thumbnail_path y confidence_score admite NULL
50. `050_rule_conflict_status.sql` - account_brand_rules.conflict_status ('pending' | 'kept_both' | 'replaced'): estado de resolución de una corrección que contradice otra regla
51. `051_studio_schedule.sql` - instagram_accounts.studio_schedule JSONB NOT NULL DEFAULT '{}' para horarios automáticos por fábrica y cuenta
52. `052_posts_collaborators.sql` - Columna `collaborators` (text[]) en `posts`
53. `053_seguridad_storage_search_path.sql` - Restringe escrituras en Storage (`posts`/`templates`) a service-role y fija `search_path = ''` en funciones trigger públicas
54. `054_agent_memory_cascade.sql` - Cambia `agent_memory.account_id` a `ON DELETE CASCADE` para poder eliminar cuentas con memoria de Billy

## Cómo Ejecutar

### Opción 1: Supabase Dashboard (Recomendado)

1. Ve a: https://supabase.com/dashboard
2. Selecciona tu proyecto
3. SQL Editor → New Query
4. Copia el contenido de la migración
5. Ejecuta (Run)

### Opción 2: Script Automatizado

```bash
cd backend
python scripts/apply_migrations.py
```

## Estado Actual

- ✅ Todas las migraciones aplicadas en producción
- ✅ Schema completo funcional
- ✅ 17 tablas creadas
- ✅ RLS policies configuradas

## Próximas Migraciones

Cuando necesites crear una nueva migración:

1. Crear archivo: `00X_descripcion.sql`
2. Seguir numeración secuencial
3. Incluir verificación `DO $$ IF NOT EXISTS...`
4. Documentar en este README
5. Ejecutar en Supabase
6. Actualizar estado
