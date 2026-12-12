# SocialLab

Planificador de contenido para Instagram: genera textos y piezas con IA, programa las publicaciones, las publica y mide sus resultados.

## Qué hace

- Planifica en un calendario y publica en Instagram de forma programada.
- Prepara contenido en el Studio, con fábricas editoriales, de stories, reacción rápida y reciclaje.
- Muestra analíticas de la cuenta y sus publicaciones.
- Avisa y permite revisar y aprobar desde Telegram.

## Stack

| Parte | Tecnología |
|---|---|
| Backend | Python 3.13, FastAPI, Uvicorn, APScheduler, Pillow |
| Datos | Supabase (PostgreSQL, Auth y Storage), sin ORM en las consultas |
| IA | Google Gemini (API de pago) |
| Frontend | React 19, TypeScript, Vite 7, Bootstrap 5 con CSS por componente, Recharts |
| Integraciones | Instagram Graph API, Google Drive, Telegram |
| Producción | Backend en Docker sobre un VPS, frontend en Cloudflare Pages |

## Arranque en local

Requisitos: Python 3.13, Node 22 y un proyecto de Supabase.

```bash
# Backend
cd backend
python3.13 -m venv venv
source venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # rellenar con tus credenciales

# Frontend
cd ../frontend
npm ci
```

Aplica en el SQL Editor de Supabase las migraciones de `backend/migrations/`, siguiendo su [README](backend/migrations/README.md).

Después, desde la raíz:

```bash
python start.py
```

- Frontend: http://localhost:5173
- Backend: http://localhost:8000
- Documentación de la API: http://localhost:8000/docs (con `API_DOCS_ENABLED=true`)

El frontend usa `http://localhost:8000` salvo que se defina `VITE_API_URL`.

> **Importante:** si el entorno local comparte base de datos con producción, deja `SCHEDULER_ENABLED=false`. En ese modo el backend local no programa ni publica.

## Tests

```bash
# Backend, desde backend/
pytest tests/ -m "not integration"

# Frontend, desde frontend/
npm run test -- --run
npm run lint
npm run build
```

## Documentación

- [Guía de uso](docs/GUIA_USO.md)
- [Despliegue en producción](docs/despliegue/produccion.md)
- [Migraciones](backend/migrations/README.md)
- [Arquitectura y flujos](docs/index.html) (HTML, abrir en el navegador)
- [Plan maestro original](docs/historico/MASTER_PLAN_INSTAGRAM_PLANNER.md) (histórico, no actualizado)
