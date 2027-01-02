# Despliegue a producción

Backend FastAPI en un VPS Hetzner CX23 con Docker Compose, expuesto con Tailscale Funnel (`https://<nodo>.<tailnet>.ts.net`). Frontend estático en Cloudflare Pages. Local y producción comparten la misma Supabase: **local trabaja en modo pasivo** (`SCHEDULER_ENABLED=false`) y nunca deja posts en `scheduled`.

Referencias: `backend/.env.example`, `docker-compose.yml`, `deploy/deploy.sh`, `deploy/watchdog.sh`.

## Reglas que no se negocian

- **Un solo proceso y un solo worker** (`--workers 1`, una réplica). `PostScheduler` vive en memoria: dos procesos duplican cron jobs y publicaciones.
- **Solo producción programa.** Producción: `SCHEDULER_ENABLED=true`. Local: `false`. Cualquier valor distinto de `false`, `0`, `no` u `off` cuenta como activo.
- **Solo producción recibe el webhook de Telegram.** Telegram admite una URL por bot: en local, `TELEGRAM_WEBHOOK_URL` vacía (o un segundo bot de `@BotFather` para pruebas).
- **Misma clave de cifrado.** `TOKENS_ENCRYPTION_KEY` es obligatoria y debe ser idéntica en local y en el VPS; si no, los tokens de Instagram y Drive guardados en Supabase no se descifran. Para cambiarla, sigue [Rotación de la clave de cifrado](#rotación-de-la-clave-de-cifrado).

## Checklist (en este orden)

### 1. (Opcional) Validar `ts.net` desde el Mac
`tailscale funnel 8000` con el backend local arrancado y prueba a registrar una Redirect URI `https://<mac>.<tailnet>.ts.net/...` en Meta y Google. Si se omite, la validación real es el paso **8 bis**; el plan B es dominio propio + Cloudflare Tunnel.

### 2. Crear el VPS
Hetzner CX23 (Ubuntu LTS). En el cortafuegos de Hetzner, **ninguna regla de entrada pública** (ni 22, ni 80, ni 443): el acceso entra por Tailscale.

### 3. Instalar Docker y Tailscale
```bash
curl -fsSL https://get.docker.com | sh
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --ssh
```
Desde aquí, SSH solo por Tailscale (`ssh <usuario>@<nodo>`).

### 4. Clonar el repo y crear `backend/.env.production`
```bash
git clone <repo> sociallab && cd sociallab
cp backend/.env.example backend/.env.production   # fuera de git
```
Rellena (sin comillas, sin `/` final en las URLs):

| Grupo | Variables |
|---|---|
| Core / BD | `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `DATABASE_URL` (**Session Pooler IPv4**, `aws-0-<región>.pooler.supabase.com:5432`; la conexión directa resuelve a IPv6 y falla), `TOKENS_ENCRYPTION_KEY` (obligatoria, mismo valor que en local), `TOKENS_ENCRYPTION_KEY_PREVIOUS` (solo durante una rotación) |
| OAuth | `OAUTH_STATE_KEY` (obligatoria; clave Fernet distinta de la de cifrado) |
| Modo | `SCHEDULER_ENABLED=true`, `API_DOCS_ENABLED=false`, `APP_TIMEZONE=Asia/Kuching` (hora de los cron jobs; el contenedor corre en UTC; sin valor por defecto: si falta, error en el log y `UTC`) |
| URLs / CORS | `APP_BASE_URL=https://<nodo>.<tailnet>.ts.net`, `TELEGRAM_WEBHOOK_URL=https://<nodo>.<tailnet>.ts.net`, `FRONTEND_URL=https://<proyecto>.pages.dev`, `CORS_ORIGINS` (orígenes extra, opcional) |
| Instagram | `INSTAGRAM_APP_ID`, `INSTAGRAM_APP_SECRET`, `INSTAGRAM_LOGIN_APP_ID`, `INSTAGRAM_LOGIN_APP_SECRET`, `INSTAGRAM_REDIRECT_URI=https://<nodo>.<tailnet>.ts.net/callback/instagram`, `INSTAGRAM_GRAPH_API_VERSION` |
| Google | `GOOGLE_API_KEY`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI=https://<nodo>.<tailnet>.ts.net/api/drive/callback/google`, `GOOGLE_DRIVE_PROJECT1_FOLDER_ID`, `GOOGLE_DRIVE_TEMPLATES_FOLDER_ID` |
| Telegram | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` (obligatorio: sin él no se registra el webhook; `python -c 'import secrets; print(secrets.token_urlsafe(32))'`) |

**Cambia `SCHEDULER_ENABLED` a `true` y `API_DOCS_ENABLED` a `false`:** `.env.example` trae los valores de local (`false` / `true`) y, si se copian tal cual, producción arranca en modo pasivo y no publica nada.

`chmod 600 backend/.env.production`.

### 5. Pasar local a modo pasivo **antes** de arrancar producción
En el `backend/.env` del Mac:
```
SCHEDULER_ENABLED=false
TELEGRAM_WEBHOOK_URL=
APP_BASE_URL=http://localhost:8000
```
Para cualquier backend local que esté corriendo y vuelve a arrancarlo: el log debe decir `⏸️ Scheduler desactivado (SCHEDULER_ENABLED=false)`. Con `TELEGRAM_WEBHOOK_URL` vacía, `start.py` tampoco lanza ngrok.

### 6. Auditar la Supabase compartida antes del primer arranque
Producción, al arrancar, **recupera y publica** todo post en `scheduled` y todo job `pending` con fecha futura (y trata como huérfanos los `scheduled` sin job). Revisa con el usuario:
```sql
select id, instagram_account_id, status, scheduled_at, left(content, 60)
from posts where status = 'scheduled' order by scheduled_at;

select job_id, post_id, status, scheduled_time
from scheduled_jobs where status = 'pending' order by scheduled_time;
```
Los de prueba se limpian desde local (modo pasivo): cancelar deja el post en `draft` y el job en `cancelled`, o directamente:
```sql
update posts set status = 'draft' where id in (...);
update scheduled_jobs set status = 'cancelled' where post_id in (...);
```

### 7. Desplegar y activar el watchdog
**Publicaciones próximas:** no reinicies `backend` con una publicación en curso o prevista en los próximos 10 minutos. Parar el contenedor entre `media_publish` y el guardado de `published` puede dejar el post `scheduled` y provocar una doble publicación al reiniciar. `deploy.sh` lo comprueba solo; antes de un reinicio manual, lanza la comprobación desde la raíz del repo:
```bash
docker compose exec -T backend python - < deploy/publicaciones_proximas.py
```
Sin salida y con código 0, se puede reiniciar. Si muestra filas o falla, no reinicies. Bloquean los `scheduled_jobs` `running` (sea cual sea su hora) y los `pending`, `retrying` o `deferred_quota` previstos hasta dentro de 10 minutos, también con la hora ya pasada. Espera a que terminen. Una fila antigua que se quedó `pending` bloquea siempre: revisa su causa y resuélvela, no te la saltes.

Como salvaguarda adicional, `docker-compose.yml` fija `stop_grace_period: 3m` y `watchdog.sh` reinicia con `-t 180` para dar tiempo a que termine una publicación en curso.

`deploy.sh` hace, en este orden, y se para en el primer fallo:
1. Comprueba que Backend CI está verde para el contenido de `origin/main` (`.github/scripts/ci_verde.py`; necesita `python3` y salida a `api.github.com`).
2. Adelanta `main` a ese commit y compila la imagen.
3. Con el backend en marcha, comprueba las publicaciones próximas.
4. Levanta el contenedor y espera hasta 3 minutos a que `/health/scheduler` diga `running`.

**Primer despliegue con la puerta de CI** (el VPS aún tiene el `deploy.sh` antiguo, que no comprueba nada): ejecuta antes `git pull --ff-only` y después `./deploy/deploy.sh`.

```bash
./deploy/deploy.sh
crontab -e
# */5 * * * * /home/<usuario>/sociallab/deploy/watchdog.sh
```
El watchdog reinicia `backend` (`docker compose restart -t 180 backend`) si `/health` falla dos veces seguidas (30 s entre intentos); lo registra en syslog con la etiqueta `sociallab-watchdog`. El healthcheck de Compose solo marca `unhealthy`, no reinicia.

### 8. Activar Funnel
```bash
sudo tailscale funnel --bg 8000
tailscale funnel status
```
Da `https://<nodo>.<tailnet>.ts.net` con certificado válido hacia `127.0.0.1:8000`.

### 8 bis. Puerta `ts.net`
**Enseguida**, añade las Redirect URIs con `ts.net`:
- Meta, **las dos apps** (Facebook Login e Instagram Login): `https://<nodo>.<tailnet>.ts.net/callback/instagram`.
- Google Cloud Console: `https://<nodo>.<tailnet>.ts.net/api/drive/callback/google`.

Si alguna consola las rechaza: **para** y pasa a dominio propio + Cloudflare Tunnel (paso 14) antes de seguir. Solo cambian variables y URIs, no código.

### 9. Cloudflare Pages
Conecta el repo: directorio raíz `frontend`, comando `npm run build`, salida `dist`, rama `main`. Variables: `VITE_API_URL=https://<nodo>.<tailnet>.ts.net` y `NODE_VERSION=22`. `frontend/public/_redirects` ya da el fallback SPA. Si el dominio de Pages no coincide con el `FRONTEND_URL` del paso 4, corrígelo y vuelve a ejecutar `deploy.sh`.

**Puerta previa al push de `main` (hook `pre-push`):** como Pages despliega `main` automáticamente al subirla, `.github/scripts/hooks/pre-push` comprueba con `.github/scripts/ci_verde.py --commit <sha>` que los tres workflows de CI tienen ese contenido en verde antes de dejar subir `refs/heads/main`. Bloquea si algún workflow no está en verde (rojo, en curso, cancelado o sin ejecución) y también si no se puede comprobar (p. ej. GitHub caído o cuota agotada). Ignora el resto de ramas, etiquetas, borrados y subidas sin cambios.

- **Activación (una vez por clon):**
  ```bash
  git config core.hooksPath .github/scripts/hooks
  ```
  En el VPS no hace falta, porque desde allí no se sube.
- **Límite con ramas antiguas:** si se sube `main` desde una rama que todavía no tenga la carpeta `.github/scripts/hooks/` (p. ej. `change/hermes-studio` o `change/lint-cleanup`), git no encuentra el hook y sube `main` sin comprobar ni avisar. Hasta que esas ramas integren `main`, sube `main` desde `main`.
- **Emergencias (`--no-verify`):** `git push --no-verify` salta el hook y publica el frontend sin comprobar el CI. Los merges hechos desde la web de GitHub tampoco pasan por este hook local.

### 10. Redirect URIs de producción
Comprueba en Meta y Google que quedan las de producción **y se conservan las de localhost** (`http://localhost:8000/callback/instagram`, `http://localhost:8000/api/drive/callback/google`), para seguir desarrollando en local.

### 11. Supabase Auth
- Desactiva los registros nuevos (Authentication → Sign In / Providers → *Allow new users to sign up* off). `/api/auth/register` sigue en el código, pero Supabase lo rechazará.
- Añade el dominio de Pages a *Site URL* / *Redirect URLs*.

### 12. Comprobaciones tras el despliegue
- Scheduler activo: `docker compose logs backend | grep -E "PostScheduler inicializado|Scheduler desactivado"` debe mostrar `✅ PostScheduler inicializado correctamente` y **no** `⏸️ Scheduler desactivado`.
- `curl -fsS https://<nodo>.<tailnet>.ts.net/health` → `{"status":"ok"}`; `/docs` → 404.
- `curl -fsS https://<nodo>.<tailnet>.ts.net/health/scheduler` → `{"status":"running"}` (`/health` responde 200 aunque el planificador no haya arrancado).
- Webhook: `curl "https://api.telegram.org/bot<TOKEN>/getWebhookInfo"` apunta a `ts.net` y sin `last_error_message`.
- Zona de los cron jobs: `docker compose logs backend | grep "Cron jobs registrados en la zona"` debe nombrar `Asia/Kuching` (no `UTC`). Si la zona de una cuenta cambia de desfase, el job diario de las 07:00 avisa por Telegram cada día hasta que se cambie `APP_TIMEZONE` en `.env.production` y se reinicie (`docker compose up -d`).
- Login en Pages y carga del dashboard (CORS correcto).
- Un briefing de Telegram (a su hora, o forzado desde el panel).
- Renovación de canales de Drive: en los logs, `renew_drive_channels` sin errores.
- Logs de la **primera hora en punto**: a `:00` coinciden métricas, briefings y fábricas programadas (Gemini Pro 25 RPM / 250 RPD).
  ```bash
  docker compose logs -f --since 70m backend
  ```

### 13. Vía manual y rollback

**Si la puerta de CI bloquea** (GitHub caído, o un aviso de `pip-audit` que no afecta), confirma a mano que el contenido es bueno y repite los pasos de `deploy.sh`:
```bash
git fetch origin
git checkout main && git merge --ff-only origin/main
docker compose build
docker compose exec -T backend python - < deploy/publicaciones_proximas.py   # solo si sale con 0:
docker compose up -d
curl -sS http://127.0.0.1:8000/health/scheduler                              # {"status":"running"}
```

**Rollback:** `deploy.sh` siempre vuelve a `main`, así que no sirve para fijar un sha anterior. Hazlo a mano, sin saltarte la comprobación de publicaciones (salvo emergencia con el contenedor ya caído). El commit anterior puede no tener el script, así que se lee de `main`:
```bash
git log --oneline -5
git checkout <sha anterior> && docker compose build
git show main:deploy/publicaciones_proximas.py | docker compose exec -T backend python -   # solo si sale con 0:
docker compose up -d
curl -fsS http://127.0.0.1:8000/health
docker compose logs --tail 50 backend
```
Una versión anterior a `/health/scheduler` responde 404 ahí: comprueba el planificador en los logs (paso 12). Cuando el arreglo esté mergeado en `main`, vuelve con `git checkout main && git pull --ff-only && ./deploy/deploy.sh`. El `pull` va primero porque el commit anterior puede tener el `deploy.sh` antiguo, que no comprueba nada.

### 14. Migración futura a dominio propio + Cloudflare Tunnel
1. Compra el dominio (Cloudflare Registrar, ~10 €/año) e instala `cloudflared` en el VPS con un túnel hacia `http://127.0.0.1:8000`.
2. Cambia `APP_BASE_URL`, `TELEGRAM_WEBHOOK_URL`, `INSTAGRAM_REDIRECT_URI` y `GOOGLE_REDIRECT_URI` al dominio nuevo y ejecuta `deploy.sh` (el arranque vuelve a registrar el webhook).
3. Añade las Redirect URIs nuevas en Meta y Google; `VITE_API_URL` nuevo en Pages y redeploy.
4. `sudo tailscale funnel --bg off` cuando todo funcione. SSH sigue por Tailscale.

## Rotación de la clave de cifrado
Claves Fernet: `python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`. Escríbelas directamente en los ficheros de entorno y pásalas al VPS por `scp` sobre Tailscale, nunca por chat.

**No ejecutes código que no soporte `TOKENS_ENCRYPTION_KEY_PREVIOUS` con la clave nueva:** las versiones anteriores a la rotación devuelven el texto cifrado sin avisar cuando no pueden descifrar. En local, actualiza `main` antes de tocar `backend/.env`. Antes del paso 3, el backend local tiene que estar parado o actualizado y con las claves nuevas.

1. En `backend/.env.production` (VPS) y `backend/.env` (local), con los mismos valores: `TOKENS_ENCRYPTION_KEY` = clave nueva y `TOKENS_ENCRYPTION_KEY_PREVIOUS` = clave actual. Si falta `OAUTH_STATE_KEY`, añádela también. Si hasta ahora no había `TOKENS_ENCRYPTION_KEY`, la clave actual es `base64url(sha256(SUPABASE_KEY))`.
2. Pasa la comprobación previa del paso 7 y ejecuta `./deploy/deploy.sh`.
3. Recifra y comprueba (el segundo comando debe terminar con código 0):
   ```bash
   docker compose exec backend python -m services.token_rotation
   docker compose exec backend python -m services.token_rotation --check
   ```
   Desde local: `cd backend && python -m services.token_rotation [--check]`. La salida solo muestra contadores; si hay algún `undecryptable`, no sigas.
4. Quita `TOKENS_ENCRYPTION_KEY_PREVIOUS` de ambos ficheros, reinicia (`docker compose up -d` en el VPS, previa comprobación del paso 7, y el backend local) y repite `--check`.

Cambiar `OAUTH_STATE_KEY` no requiere recifrar nada: solo invalida los inicios de sesión OAuth en curso (10 minutos como máximo).

**Rollback:** después del recifrado, el código anterior descifra con la clave nueva. Antes del recifrado, quita `TOKENS_ENCRYPTION_KEY` del entorno para volver a la clave anterior (si era la derivada de `SUPABASE_KEY`).

## Desarrollo en local después del despliegue
- Trabajo en ramas `change/<nombre>`; `main` es producción (Pages y VPS despliegan desde ella).
- Desde local no se puede programar ni editar un post ya `scheduled`: la API responde 409 `scheduling_disabled` y Telegram contesta «La programación está desactivada en este entorno». Esos posts se gestionan en producción.
- Migraciones SQL antes del merge: solo aditivas, porque la BD es la de producción.
