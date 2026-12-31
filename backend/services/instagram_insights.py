"""
Servicio para obtener insights de Instagram Graph API
"""

import logging
import random
import re
import requests
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any
from fastapi import HTTPException
from httpx import ReadError

from utils.encryption import decrypt_token
from utils.redaction import redact_secrets
from utils.graph_api import (
    THROTTLE_CODES,
    InstagramTokenInvalid,
    LoginType,
    graph_base_url,
    graph_error_code,
    parse_usage,
)

logger = logging.getLogger(__name__)

# Presupuesto del sync de métricas (AD-3)
RECENT_DAYS = 7
DAILY_REFRESH_HOURS = 23
INSIGHTS_CALL_BUDGET = 100
# Carruseles a los que se les pide la lista de hijos por sincronización (los demás, en la siguiente)
CHILDREN_CALL_BUDGET = 20
# Hijos de carruseles en colaboración (Business Discovery, 200 llamadas/h compartidas con referentes):
# llamadas por sincronización, páginas por autor y publicaciones por página
DISCOVERY_CALL_BUDGET = 30
DISCOVERY_MAX_PAGES = 10
DISCOVERY_PAGE_SIZE = 50
_IG_USERNAME = re.compile(r"[A-Za-z0-9._]+")
_CHILDREN_FIELDS = "children{id,media_type,media_url,thumbnail_url}"
USAGE_PAUSE_PCT = 80
DEFAULT_PAUSE_MINUTES = 60

# Cuentas en pausa por uso alto o throttling, por id de IG. Memoria del proceso: la comparten el
# sync de posts y el de Stories y se pierde al reiniciar (AD-2)
_PAUSED_UNTIL: Dict[str, datetime] = {}


class InstagramBudgetPaused(HTTPException):
    """La cuenta está en pausa por uso alto de Instagram: no se llama hasta que pase."""

    def __init__(self, detail: str):
        super().__init__(status_code=503, detail=detail)


_STOP_ERRORS = (InstagramTokenInvalid, InstagramBudgetPaused)


def _parse_ig_timestamp(value: Optional[str]) -> Optional[datetime]:
    """Timestamp de Instagram o de BD a datetime UTC consciente; None si falta o no se lee."""
    if not value:
        return None
    ts = str(value).replace("Z", "+00:00")
    # Instagram devuelve +0000 (sin ':'); Python <3.11 requiere +00:00
    if len(ts) >= 5 and ts[-5] in ("+", "-") and ":" not in ts[-5:]:
        ts = ts[:-2] + ":" + ts[-2:]
    try:
        parsed = datetime.fromisoformat(ts)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# Métricas de Story que se piden (navigation va aparte, con breakdown). La API no da `likes` de
# Stories: se deducen de total_interactions (verificado contra la app el 2026-10-18)
STORY_METRICS = ("views", "reach", "replies", "shares", "link_clicks", "total_interactions")


class InstagramInsightsService:
    """Servicio para interactuar con Instagram Graph API y obtener insights"""

    def __init__(self, access_token: str, instagram_account_id: str, login_type: LoginType):
        self.access_token = access_token
        self.instagram_account_id = instagram_account_id
        self.login_type = login_type
        self.base_url = graph_base_url(login_type)
        # Carruseles en colaboración vistos en este sync: id de IG → (autor, permalink, fecha)
        self._collab_carousels: Dict[str, tuple] = {}
        self._timed_out = False
        self.calls = 0
        self.last_usage_pct = 0

    def _pause(self, minutes: Optional[int], reason: str) -> None:
        minutes = minutes or DEFAULT_PAUSE_MINUTES
        _PAUSED_UNTIL[self.instagram_account_id] = datetime.now(timezone.utc) + timedelta(
            minutes=minutes
        )
        logger.warning(f"⏸️  Cuenta IG {self.instagram_account_id} en pausa {minutes} min: {reason}")

    def _make_request(self, endpoint: str, params: Dict = None) -> Dict:
        """Hacer petición a Instagram Graph API"""
        if self._timed_out:
            raise HTTPException(
                status_code=500,
                detail="Error al obtener datos de Instagram: tiempo de espera agotado",
            )

        paused_until = _PAUSED_UNTIL.get(self.instagram_account_id)
        if paused_until is not None:
            if datetime.now(timezone.utc) < paused_until:
                raise InstagramBudgetPaused(
                    f"Cuenta de Instagram en pausa por límite de uso hasta {paused_until.isoformat()}"
                )
            _PAUSED_UNTIL.pop(self.instagram_account_id, None)

        if params is None:
            params = {}

        params["access_token"] = self.access_token

        if endpoint.startswith("http://") or endpoint.startswith("https://"):
            url = endpoint
        else:
            url = f"{self.base_url}/{endpoint}"

        regain_minutes: Optional[int] = None
        try:
            self.calls += 1
            response = requests.get(url, params=params, timeout=30)
            usage_pct, regain_minutes = parse_usage(response.headers)
            self.last_usage_pct = usage_pct
            if usage_pct >= USAGE_PAUSE_PCT:
                # La respuesta actual vale; la pausa empieza en la siguiente llamada
                self._pause(regain_minutes, f"uso {usage_pct} %")
            response.raise_for_status()
            data = response.json()
            return data
        except requests.exceptions.HTTPError as e:
            e.args = (redact_secrets(str(e)),)  # la URL lleva el access_token
            code = graph_error_code(e.response)
            if code == 190:
                logger.warning(
                    f"🔑 Instagram rechazó el token de la cuenta IG {self.instagram_account_id}"
                )
                raise InstagramTokenInvalid(f"Instagram rechazó el token: {e}") from e
            if code in THROTTLE_CODES:
                self._pause(regain_minutes, f"throttling (código {code})")
                raise InstagramBudgetPaused(f"Instagram limitó la cuenta (código {code})") from e
            logger.error(f"❌ Error en petición a Instagram API: {str(e)}")
            raise HTTPException(
                status_code=500, detail=f"Error al obtener datos de Instagram: {str(e)}"
            )
        except requests.exceptions.Timeout as e:
            e.args = (redact_secrets(str(e)),)  # la URL lleva el access_token
            self._timed_out = True
            logger.error(f"❌ Timeout en petición a Instagram API: {str(e)}")
            raise HTTPException(
                status_code=500, detail=f"Error al obtener datos de Instagram: {str(e)}"
            )
        except requests.exceptions.RequestException as e:
            e.args = (redact_secrets(str(e)),)  # la URL lleva el access_token
            logger.error(f"❌ Error en petición a Instagram API: {str(e)}")
            raise HTTPException(
                status_code=500, detail=f"Error al obtener datos de Instagram: {str(e)}"
            )

    def get_account_insights(self, period: str = "day", days_back: int = 7) -> Dict:
        """
        Obtiene insights básicos de la cuenta, separando las llamadas por
        compatibilidad de métricas para mayor robustez.

        Args:
            period: Período por defecto (ignorado, se usan los períodos correctos)
            days_back: Días hacia atrás para métricas diarias (default: 7)

        Returns:
            Dict con métricas básicas de la cuenta
        """
        insights = {}

        # 1. Obtener datos básicos del perfil
        try:
            profile_endpoint = f"{self.instagram_account_id}"
            profile_params = {
                "fields": "followers_count,media_count,name,username,profile_picture_url"
            }
            profile_data = self._make_request(profile_endpoint, profile_params)
            insights.update(
                {
                    "follower_count": profile_data.get("followers_count", 0),
                    "media_count": profile_data.get("media_count", 0),
                    "name": profile_data.get("name", ""),
                    "username": profile_data.get("username", ""),
                    "profile_picture_url": profile_data.get("profile_picture_url", ""),
                }
            )
        except _STOP_ERRORS:
            raise
        except Exception as e:
            logger.warning(f"⚠️  No se pudieron obtener datos del perfil: {e}")

        endpoint = f"{self.instagram_account_id}/insights"

        # Calcular rango de fechas para métricas diarias
        until_date = datetime.now()
        since_date = until_date - timedelta(days=days_back)

        # 2. Métricas con period=day y metric_type=total_value
        day_metrics = ["total_interactions"]
        try:
            request_params = {
                "metric": ",".join(day_metrics),
                "period": "day",
                "metric_type": "total_value",
                "since": int(since_date.timestamp()),
                "until": int(until_date.timestamp()),
            }
            data = self._make_request(endpoint, request_params)
            for item in data.get("data", []):
                metric_name = item.get("name")
                # Con metric_type=total_value, la API retorna 'total_value' no 'values'
                if item.get("total_value"):
                    total = item["total_value"].get("value", 0)
                    insights[metric_name] = total
                elif item.get("values"):
                    # Fallback: Si retorna array de valores, sumarlos
                    total = sum(v.get("value", 0) for v in item["values"])
                    insights[metric_name] = total
        except _STOP_ERRORS:
            raise
        except Exception as e:
            logger.warning(
                f"⚠️  No se pudieron obtener métricas diarias ({','.join(day_metrics)}): {e}"
            )

        # 3. Métrica 'reach' con period=days_28
        try:
            request_params = {"metric": "reach", "period": "days_28"}
            data = self._make_request(endpoint, request_params)
            if data.get("data") and data["data"][0].get("values"):
                insights["reach"] = data["data"][0]["values"][0].get("value", 0)
        except _STOP_ERRORS:
            raise
        except Exception as e:
            logger.warning(f"⚠️  No se pudo obtener la métrica 'reach': {e}")

        # 4. Altas/bajas de seguidores y toques en botones de contacto de las últimas 24 h (AD-9).
        # Se guardan en el snapshot diario, así que la serie se reconstruye por fecha.
        day_since = int((until_date - timedelta(days=1)).timestamp())
        day_until = int(until_date.timestamp())
        try:
            data = self._make_request(
                endpoint,
                {
                    "metric": "follows_and_unfollows",
                    "period": "day",
                    "metric_type": "total_value",
                    "breakdown": "follow_type",
                    "since": day_since,
                    "until": day_until,
                },
            )
            by_type = self._parse_breakdown(data)
            insights["follows"] = by_type.get("FOLLOWER", 0)
            insights["unfollows"] = by_type.get("NON_FOLLOWER", 0)
        except _STOP_ERRORS:
            raise
        except Exception as e:
            logger.warning(f"⚠️  No se pudo obtener 'follows_and_unfollows': {e}")

        try:
            data = self._make_request(
                endpoint,
                {
                    "metric": "profile_links_taps",
                    "period": "day",
                    "metric_type": "total_value",
                    "breakdown": "contact_button_type",
                    "since": day_since,
                    "until": day_until,
                },
            )
            insights["profile_links_taps"] = sum(self._parse_breakdown(data).values())
        except _STOP_ERRORS:
            raise
        except Exception as e:
            logger.warning(f"⚠️  No se pudo obtener 'profile_links_taps': {e}")

        # Asegurar que todas las claves esperadas existan para evitar KeyErrors
        expected_metrics = [
            "follower_count",
            "media_count",
            "name",
            "username",
            "profile_picture_url",
            "total_interactions",
            "reach",
            "follows",
            "unfollows",
            "profile_links_taps",
        ]
        for key in expected_metrics:
            if key not in insights:
                if any(k in key for k in ["count", "reach", "interactions", "follows", "taps"]):
                    insights[key] = 0
                else:
                    insights[key] = ""

        logger.info(
            f"✅ Métricas de cuenta obtenidas: followers={insights.get('follower_count')}, "
            f"reach={insights.get('reach')}, profile_views={insights.get('profile_views')}"
        )

        return insights

    def get_profile(self) -> Dict:
        """Campos públicos del perfil que no se guardan en BD (bio, web) para la auditoría."""
        return self._make_request(
            f"{self.instagram_account_id}",
            {"fields": "username,name,biography,website,profile_picture_url"},
        )

    @staticmethod
    def _parse_breakdown(data: Dict) -> Dict[str, int]:
        """Convierte una respuesta total_value con un breakdown en {dimensión: valor}."""
        result: Dict[str, int] = {}
        for item in data.get("data", []):
            for breakdown in (item.get("total_value") or {}).get("breakdowns", []):
                for row in breakdown.get("results", []):
                    key = ",".join(str(v) for v in row.get("dimension_values", []))
                    result[key] = result.get(key, 0) + int(row.get("value", 0) or 0)
        return result

    def get_audience_insights(self) -> Dict:
        """
        Obtiene datos demográficos y de actividad de la audiencia, usando
        los endpoints y parámetros correctos validados con el script de diagnóstico.
        """
        audience_data = {"demographics": {}, "online_hours": {}}
        endpoint = f"{self.instagram_account_id}/insights"

        # 1. Demografía de audiencia con breakdowns
        demographic_breakdowns = {
            "audience_city": "city",
            "audience_country": "country",
            "audience_gender_age": "gender,age",
        }

        for friendly_name, breakdown in demographic_breakdowns.items():
            try:
                params = {
                    "metric": "follower_demographics",
                    "period": "lifetime",
                    "breakdown": breakdown,
                    "metric_type": "total_value",
                }
                data = self._make_request(endpoint, params)
                logger.info(f"📊 DEBUG API Response para {friendly_name}: {data}")

                # Con metric_type=total_value, la API retorna estructura con 'breakdowns'
                if data.get("data") and len(data["data"]) > 0:
                    item = data["data"][0]

                    # La estructura real es: total_value.breakdowns[0].results
                    if item.get("total_value") and item["total_value"].get("breakdowns"):
                        breakdowns = item["total_value"]["breakdowns"]
                        if breakdowns and len(breakdowns) > 0:
                            results = breakdowns[0].get("results", [])

                            # Convertir array de results a diccionario
                            parsed_data = {}
                            for result in results:
                                try:
                                    dimension_values = result.get("dimension_values", [])
                                    # Asegurar que todos los valores son strings
                                    # Para gender_age usar punto, para otros usar coma
                                    if friendly_name == "audience_gender_age":
                                        # Formato: "F.18-24" (punto sin espacios)
                                        key = ".".join(str(v) for v in dimension_values)
                                    else:
                                        # Formato: "London, England" (coma con espacio)
                                        key = ", ".join(str(v) for v in dimension_values)

                                    value = result.get("value", 0)
                                    parsed_data[key] = value
                                except Exception as parse_error:
                                    logger.warning(
                                        f"Error parseando resultado individual: {parse_error}"
                                    )
                                    continue

                            audience_data["demographics"][friendly_name] = parsed_data
                        else:
                            audience_data["demographics"][friendly_name] = {}
                    else:
                        audience_data["demographics"][friendly_name] = {}
                else:
                    audience_data["demographics"][friendly_name] = {}

                logger.info(
                    f"📊 {friendly_name}: {len(audience_data['demographics'][friendly_name])} entradas"
                )
            except _STOP_ERRORS:
                raise
            except Exception as e:
                logger.warning(f"⚠️  No se pudo obtener {friendly_name}: {e}")
                audience_data["demographics"][friendly_name] = {}

        # 2. Engaged audience demographics (who actually interacts, not just follows)
        try:
            params = {
                "metric": "engaged_audience_demographics",
                "period": "lifetime",
                "timeframe": "this_month",  # sin timeframe la API responde "Not enough users"
                "breakdown": "gender,age",
                "metric_type": "total_value",
            }
            data = self._make_request(endpoint, params)
            if data.get("data") and len(data["data"]) > 0:
                item = data["data"][0]
                if item.get("total_value") and item["total_value"].get("breakdowns"):
                    breakdowns = item["total_value"]["breakdowns"]
                    if breakdowns:
                        results = breakdowns[0].get("results", [])
                        parsed_data = {}
                        for result in results:
                            try:
                                dimension_values = result.get("dimension_values", [])
                                key = ".".join(str(v) for v in dimension_values)
                                parsed_data[key] = result.get("value", 0)
                            except Exception:
                                continue
                        audience_data["demographics"]["engaged_audience_demographics"] = parsed_data
                        logger.info(
                            f"📊 engaged_audience_demographics: {len(parsed_data)} entradas"
                        )
                    else:
                        audience_data["demographics"]["engaged_audience_demographics"] = {}
                else:
                    audience_data["demographics"]["engaged_audience_demographics"] = {}
            else:
                audience_data["demographics"]["engaged_audience_demographics"] = {}
        except _STOP_ERRORS:
            raise
        except Exception as e:
            logger.warning(f"⚠️  No se pudo obtener engaged_audience_demographics: {e}")
            audience_data["demographics"]["engaged_audience_demographics"] = {}

        # 3. Horas de actividad de seguidores
        try:
            params = {"metric": "online_followers", "period": "lifetime"}
            data = self._make_request(endpoint, params)
            logger.info(f"📊 DEBUG API Response para online_followers: {data}")

            if data.get("data") and len(data["data"]) > 0:
                item = data["data"][0]
                # online_followers devuelve 'values' (array) no total_value
                if item.get("values"):
                    audience_data["online_hours"] = item["values"][0].get("value", {})
                    logger.info(f"📊 online_followers: {len(audience_data['online_hours'])} horas")
                else:
                    logger.warning(f"⚠️  online_followers estructura: {item.keys()}")
        except _STOP_ERRORS:
            raise
        except Exception as e:
            logger.warning(f"⚠️  No se pudieron obtener datos de actividad de seguidores: {e}")

        return audience_data

    def get_media_insights(self, media_id: str, media_type: str = "") -> Dict:
        endpoint = f"{media_id}/insights"
        base_metrics = ["reach", "saved", "shares", "total_interactions", "views"]
        params = {"metric": ",".join(base_metrics)}
        data = self._make_request(endpoint, params)

        insights = {}
        for item in data.get("data", []):
            metric_name = item.get("name")
            values = item.get("values", [])
            if values:
                insights[metric_name] = values[0].get("value", 0)

        if "total_interactions" in insights:
            insights["engagement"] = insights["total_interactions"]
        if "views" in insights and "impressions" not in insights:
            insights["impressions"] = insights["views"]
        elif "reach" in insights and "impressions" not in insights:
            insights["impressions"] = insights["reach"]

        # Fetch Reels-specific watch time metrics for VIDEO/REEL posts
        if media_type.upper() in ("VIDEO", "REELS"):
            # reels_skip_rate (AD-10) va en la misma llamada; Meta la marca "en desarrollo",
            # así que si la API la rechaza se reintenta solo con las de watch time
            reel_metrics = [
                "ig_reels_avg_watch_time",
                "ig_reels_video_view_total_time",
                "reels_skip_rate",
            ]
            for metrics in (reel_metrics, reel_metrics[:2]):
                try:
                    reel_data = self._make_request(endpoint, {"metric": ",".join(metrics)})
                    for item in reel_data.get("data", []):
                        metric_name = item.get("name")
                        values = item.get("values", [])
                        if values:
                            insights[metric_name] = values[0].get("value", 0)
                    break
                except _STOP_ERRORS:
                    raise
                except Exception as e:
                    logger.debug(f"Reel metrics {metrics} not available for {media_id}: {e}")

        return insights

    def get_live_stories(self, ig_user_id: Optional[str] = None) -> List[Dict]:
        """Stories activas (≤ 24 h) de la cuenta: `/media` no las incluye."""
        data = self._make_request(
            f"{ig_user_id or self.instagram_account_id}/stories",
            {"fields": "id,media_type,media_url,thumbnail_url,permalink,timestamp"},
        )
        return data.get("data", [])

    def get_story_insights(self, media_id: str) -> Dict[str, Any]:
        """Métricas de una Story activa. `navigation` va en una segunda llamada: la API rechaza
        el breakdown `story_navigation_action_type` junto a las demás métricas (#100)."""
        endpoint = f"{media_id}/insights"
        data = self._make_request(endpoint, {"metric": ",".join(STORY_METRICS)})
        insights: Dict[str, Any] = {}
        for item in data.get("data", []):
            values = item.get("values", [])
            if values:
                insights[item.get("name")] = values[0].get("value", 0)

        try:
            navigation = self._make_request(
                endpoint, {"metric": "navigation", "breakdown": "story_navigation_action_type"}
            )
            breakdown = self._parse_breakdown(navigation)
            if breakdown:
                insights["story_navigation"] = breakdown
        except _STOP_ERRORS:
            raise
        except Exception as e:
            logger.warning(f"⚠️  Navegación no disponible para la Story {media_id}: {e}")
        return insights

    @staticmethod
    def _story_likes(insights: Dict[str, Any]) -> Optional[int]:
        """Me gusta de una Story = total_interactions − replies − shares."""
        total = insights.get("total_interactions")
        if total is None:
            return None
        return max(total - (insights.get("replies") or 0) - (insights.get("shares") or 0), 0)

    @staticmethod
    def store_story_thumbnail(post: Dict, story: Dict) -> Optional[str]:
        """Guarda la miniatura de la Story en el bucket `thumbnails` (`posts.thumbnail_url_base`)
        mientras su imagen del CDN sigue disponible. Vídeo → su portada. None si falla."""
        import asyncio
        from services.media_thumbnails import render_all_sizes
        from services.thumbnail_store import save_thumbnails

        source = (
            story.get("thumbnail_url")
            if story.get("media_type") == "VIDEO"
            else story.get("media_url")
        )
        if not source:
            return None

        async def _store() -> Optional[str]:
            sizes = await render_all_sizes("storage", source)
            if sizes is None:
                return None
            return await save_thumbnails(
                str(post["user_id"]),
                post["id"],
                sizes,
                {
                    "media_url": post.get("media_url"),
                    "drive_file_id": post.get("drive_file_id"),
                },
            )

        try:
            return asyncio.run(_store())
        except Exception as e:
            logger.warning(f"⚠️  Miniatura de la Story {story.get('id')} no guardada: {e}")
            return None

    def sync_story_insights(self, account: Dict, db_client) -> int:
        """Da de alta las Stories activas que falten en `posts` (sin tocar las existentes),
        guarda su miniatura si no la tienen y hace upsert de sus métricas. Idempotente.
        Devuelve cuántas Stories quedaron con métricas."""
        try:
            stories = self.get_live_stories(account["instagram_business_account_id"])
        except InstagramBudgetPaused as e:
            logger.warning(f"⏸️  Stories de la cuenta {account['id']} sin sincronizar: {e.detail}")
            return 0
        if not stories:
            return 0

        columns = "id, user_id, instagram_post_id, media_url, drive_file_id, thumbnail_url_base"
        # Sin filtrar por cuenta: las Stories publicadas desde SocialLab pueden no tener instagram_account_id
        existing = (
            db_client.table("posts")
            .select(columns)
            .in_("instagram_post_id", [s["id"] for s in stories])
            .execute()
        )
        rows = {p["instagram_post_id"]: p for p in (existing.data or [])}

        missing = [
            {
                "user_id": account["user_id"],
                "instagram_account_id": account["id"],
                "instagram_post_id": s["id"],
                "content": "",
                "media_url": s.get("media_url"),
                "media_thumbnail_url": s.get("thumbnail_url"),
                "post_type": "story",
                "publication_date": s.get("timestamp"),
                "status": "published",
                "is_collaboration": False,
            }
            for s in stories
            if s["id"] not in rows
        ]
        if missing:
            inserted = db_client.table("posts").insert(missing).execute()
            rows.update({p["instagram_post_id"]: p for p in (inserted.data or [])})

        performance = []
        stop_error: Optional[Exception] = None
        for story in stories:
            post = rows.get(story["id"])
            if not post:
                continue
            if not post.get("thumbnail_url_base"):
                self.store_story_thumbnail(post, story)
            try:
                insights = self.get_story_insights(story["id"])
            except _STOP_ERRORS as e:
                stop_error = e
                break
            except Exception as e:
                logger.warning(f"⚠️  Sin métricas para la Story {story['id']}: {e}")
                continue
            performance.append(
                {
                    "post_id": post["id"],
                    "views": insights.get("views"),
                    "reach": insights.get("reach"),
                    "replies": insights.get("replies"),
                    "shares": insights.get("shares"),
                    "likes": self._story_likes(insights),
                    "link_clicks": insights.get("link_clicks"),
                    "story_navigation": insights.get("story_navigation"),
                    "last_synced_at": datetime.now(timezone.utc).isoformat(),
                }
            )

        if performance:
            db_client.table("post_performance").upsert(performance, on_conflict="post_id").execute()
        logger.info(
            f"📖 Stories de la cuenta {account['id']}: {len(stories)} activas, "
            f"{len(missing)} nuevas, {len(performance)} con métricas"
        )
        if isinstance(stop_error, InstagramTokenInvalid):
            raise stop_error
        return len(performance)

    def sync_carousel_children(
        self, db_client, user_id: str, media: List[Dict], db_posts: Dict[str, int]
    ) -> None:
        """Guarda `posts.carousel_children` de los carruseles propios que no la tienen: una
        llamada `children` por carrusel y sus miniaturas en `thumbnails`. Idempotente; se detiene
        al llegar al 80 % de uso y lo que falte se completa en el siguiente sync. Un fallo de un
        carrusel lo deja como estaba. Con token rechazado (190) se propaga."""
        from services.carousel_children import children_from_instagram

        carousels = {
            post["id"]: db_posts[post["id"]]
            for post in media
            if post.get("media_type") == "CAROUSEL_ALBUM" and post["id"] in db_posts
        }
        if not carousels:
            return
        have_list = self._ids_with_children(db_client, user_id, list(carousels.values()))

        # Al azar: los que fallan siempre no agotan el tope de llamadas en cada sync
        pending = [item for item in carousels.items() if item[1] not in have_list]
        random.shuffle(pending)

        requested = 0
        for ig_id, internal_id in pending:
            if requested >= CHILDREN_CALL_BUDGET or self.last_usage_pct >= USAGE_PAUSE_PCT:
                break
            requested += 1
            try:
                data = self._make_request(ig_id, {"fields": _CHILDREN_FIELDS})
                # Graph devuelve {"children": {"data": [...]}}; se admite también {"data": [...]}
                nested = data.get("children")
                children = (
                    (nested.get("data") if isinstance(nested, dict) else None)
                    or data.get("data")
                    or []
                )
                if not children:
                    continue
                stored = children_from_instagram(user_id, internal_id, children)
                self._save_children(db_client, user_id, internal_id, stored)
            except InstagramTokenInvalid:
                raise
            except InstagramBudgetPaused:
                break
            except Exception as e:  # noqa: BLE001 - un carrusel que falla no frena a los demás
                logger.warning(f"⚠️  Hijos del carrusel {ig_id} no guardados: {e}")

    @staticmethod
    def _ids_with_children(db_client, user_id: str, ids: List[int]) -> set:
        have_list: set = set()
        for i in range(0, len(ids), 100):
            rows = (
                db_client.table("posts")
                .select("id, carousel_children")
                .in_("id", ids[i : i + 100])
                .eq("user_id", user_id)
                .execute()
                .data
                or []
            )
            have_list.update(row["id"] for row in rows if row.get("carousel_children"))
        return have_list

    @staticmethod
    def _save_children(db_client, user_id: str, post_id: int, children: list) -> None:
        db_client.table("posts").update({"carousel_children": children}).eq("id", post_id).eq(
            "user_id", user_id
        ).execute()

    def sync_collaborative_carousel_children(
        self, db_client, user_id: str, db_posts: Dict[str, int]
    ) -> None:
        """Como `sync_carousel_children` para los carruseles en colaboración, cuyos hijos Instagram
        no da por id: se buscan por permalink en la media del autor con Business Discovery (solo
        Facebook Login). Recorre una vez la media de cada autor, con tope de páginas y de llamadas.
        Lo que no se encuentre se queda sin lista. Con token rechazado (190) se propaga."""
        if self.login_type != "facebook":
            return
        pending = {ig_id: db_posts[ig_id] for ig_id in self._collab_carousels if ig_id in db_posts}
        if not pending:
            return
        have_list = self._ids_with_children(db_client, user_id, list(pending.values()))

        # autor → {permalink: (id interno, fecha de publicación)}
        by_author: Dict[str, Dict[str, tuple]] = {}
        for ig_id, internal_id in pending.items():
            username, permalink, published = self._collab_carousels[ig_id]
            if internal_id not in have_list:
                by_author.setdefault(username, {})[permalink] = (internal_id, published)

        # Al azar, como en `sync_carousel_children`: un autor que falla siempre no agota el tope
        authors = list(by_author.items())
        random.shuffle(authors)

        calls = 0
        for username, wanted in authors:
            after = ""
            for _ in range(DISCOVERY_MAX_PAGES):
                if calls >= DISCOVERY_CALL_BUDGET or self.last_usage_pct >= USAGE_PAUSE_PCT:
                    return
                calls += 1
                try:
                    data = self._make_request(
                        self.instagram_account_id,
                        {
                            "fields": f"business_discovery.username({username})"
                            f"{{media{after}.limit({DISCOVERY_PAGE_SIZE})"
                            f"{{id,permalink,timestamp,{_CHILDREN_FIELDS}}}}}"
                        },
                    )
                except InstagramTokenInvalid:
                    raise
                except InstagramBudgetPaused:
                    return
                except Exception as e:  # noqa: BLE001 - p. ej. autor sin cuenta profesional
                    logger.warning(f"⚠️  Carruseles de @{username} no consultados: {e}")
                    break
                media = (data.get("business_discovery") or {}).get("media") or {}
                items = media.get("data") or []
                for item in items:
                    target = wanted.pop(item.get("permalink"), None)
                    if target:
                        self._store_discovered_children(db_client, user_id, target[0], item)
                cursor = ((media.get("paging") or {}).get("cursors") or {}).get("after")
                if not wanted or not cursor:
                    break
                # La media va de más nueva a más antigua: pasado lo buscado no hay que seguir
                oldest = _parse_ig_timestamp(items[-1].get("timestamp")) if items else None
                dates = [published for _, published in wanted.values()]
                if oldest and all(d and oldest < d - timedelta(days=1) for d in dates):
                    break
                after = f".after({cursor})"

    def _store_discovered_children(self, db_client, user_id: str, post_id: int, item: Dict) -> None:
        from services.carousel_children import children_from_instagram

        children = (item.get("children") or {}).get("data") or []
        if not children:
            return
        try:
            stored = children_from_instagram(user_id, post_id, children)
            self._save_children(db_client, user_id, post_id, stored)
        except Exception as e:  # noqa: BLE001 - un carrusel que falla no frena a los demás
            logger.warning(f"⚠️  Hijos del carrusel en colaboración {post_id} no guardados: {e}")

    def _get_all_media_paginated(self, stop_before: Optional[datetime] = None) -> List[Dict]:
        """Media propia, de la más nueva a la más antigua. Con `stop_before` no pide la página
        siguiente a una cuyo último elemento sea anterior a esa fecha."""
        all_media = []
        endpoint = f"{self.instagram_account_id}/media"
        params = {
            "fields": "id,caption,media_type,media_url,thumbnail_url,permalink,timestamp,like_count,comments_count",
            "limit": 100,
        }
        first_page = True
        while endpoint:
            try:
                data = self._make_request(endpoint, params if not all_media else {})
                media = data.get("data", [])
                all_media.extend(media)
                endpoint = data.get("paging", {}).get("next")
                params = {}
                if stop_before is not None and media:
                    last_date = _parse_ig_timestamp(media[-1].get("timestamp"))
                    if last_date is not None and last_date < stop_before:
                        endpoint = None
            except _STOP_ERRORS:
                raise
            except Exception as e:
                # Si falla la primera página (p. ej. token caducado) el sync no es un éxito vacío
                if first_page:
                    raise
                logger.error(f"❌ Error durante la paginación de media: {e}")
                break
            first_page = False
        return all_media

    def get_collaboration_post_rows(self, user_id: str, instagram_account_id_db: int) -> List[Dict]:
        """Filas de `posts` para la media de otros autores en la que la cuenta es colaboradora
        aceptada. Si Instagram falla devuelve lo obtenido hasta entonces, salvo token rechazado (190)
        o cuenta en pausa, que se propagan."""
        media: List[Dict] = []
        endpoint = f"{self.instagram_account_id}/collaborative_media"
        params = {
            "fields": "id,caption,media_type,media_url,thumbnail_url,permalink,timestamp,username",
            "limit": 100,
        }
        while endpoint:
            try:
                data = self._make_request(endpoint, params)
            except _STOP_ERRORS:
                raise
            except Exception as e:
                logger.error(f"❌ Error obteniendo colaboraciones: {e}")
                break
            media.extend(data.get("data", []))
            endpoint = data.get("paging", {}).get("next")
            params = {}
        for item in media:
            username = item.get("username") or ""
            permalink = item.get("permalink")
            if (
                item.get("media_type") == "CAROUSEL_ALBUM"
                and permalink
                and _IG_USERNAME.fullmatch(username)
            ):
                self._collab_carousels[item["id"]] = (
                    username,
                    permalink,
                    _parse_ig_timestamp(item.get("timestamp")),
                )
        return [
            {
                "user_id": user_id,
                "instagram_account_id": instagram_account_id_db,
                "instagram_post_id": item["id"],
                "content": item.get("caption", ""),
                "media_url": item.get("media_url"),
                "media_thumbnail_url": item.get("thumbnail_url"),
                "post_type": item.get("media_type"),
                "publication_date": item.get("timestamp"),
                "status": "published",
                "is_collaboration": True,
            }
            for item in media
        ]

    def link_confirmed_posts(
        self, db_client, instagram_account_id_db: int, media: list[dict]
    ) -> None:
        """Enlaza los posts confirmados a mano como publicados (resultado incierto, sin
        instagram_post_id) con su media real por caption idéntico, para que el upsert no los
        duplique. Solo captions únicos entre la media y aún sin fila propia; best effort."""
        try:
            pending = (
                db_client.table("posts")
                .select("id, content")
                .eq("instagram_account_id", instagram_account_id_db)
                .eq("status", "published")
                .is_("instagram_post_id", "null")
                .execute()
                .data
                or []
            )
            if not pending:
                return
            by_caption: dict[str, list[str]] = {}
            for item in media:
                caption = (item.get("caption") or "").strip()
                if caption:
                    by_caption.setdefault(caption, []).append(item["id"])
            candidates = {
                row["id"]: ids[0]
                for row in pending
                if len(ids := by_caption.get((row.get("content") or "").strip(), [])) == 1
            }
            if not candidates:
                return
            existing = (
                db_client.table("posts")
                .select("instagram_post_id")
                .in_("instagram_post_id", list(candidates.values()))
                .execute()
                .data
                or []
            )
            taken = {r["instagram_post_id"] for r in existing}
            for post_id, ig_id in candidates.items():
                if ig_id in taken:
                    continue
                db_client.table("posts").update({"instagram_post_id": ig_id}).eq("id", post_id).is_(
                    "instagram_post_id", "null"
                ).execute()
                taken.add(ig_id)
                logger.info(f"🔗 Post {post_id} confirmado enlazado con {ig_id}")
        except Exception as e:
            logger.warning(f"⚠️  No se pudieron enlazar los posts confirmados: {e}")

    @staticmethod
    def _upsert_performance(db_client, rows: List[Dict], batch_size: int, max_retries: int) -> int:
        """Upsert de post_performance agrupando las filas por columnas: un lote con columnas
        distintas pondría a NULL las que faltan en cada fila (PostgREST)."""
        groups: Dict[tuple, List[Dict]] = {}
        for row in rows:
            groups.setdefault(tuple(sorted(row.keys())), []).append(row)
        saved_count = 0
        for group in groups.values():
            for i in range(0, len(group), batch_size):
                batch = group[i : i + batch_size]
                for attempt in range(max_retries):
                    try:
                        db_client.table("post_performance").upsert(
                            batch, on_conflict="post_id"
                        ).execute()
                        saved_count += len(batch)
                        time.sleep(0.5)
                        break
                    except (ReadError, Exception) as e:
                        if attempt < max_retries - 1:
                            wait_time = 2**attempt
                            logger.warning(
                                f"⚠️  Error guardando métricas (intento {attempt + 1}): {e}"
                            )
                            time.sleep(wait_time)
                        else:
                            logger.error(f"❌ Fallo definitivo en batch de métricas: {e}")
                            raise
        return saved_count

    def sync_posts_to_database(
        self, db_client, user_id: str, instagram_account_id_db: int, full_history: bool = True
    ) -> None:
        """Sincroniza posts y métricas. Horario (`full_history=False`): solo media de ≤ 90 días,
        sin colaboraciones. Completo: toda la media y las colaboraciones. En los dos modos solo se
        piden insights de los posts pendientes (AD-3), con tope por ejecución."""
        mode = "completo" if full_history else "horario"
        logger.info(f"🚀 Iniciando sincronización de posts (modo {mode})...")
        now = datetime.now(timezone.utc)
        cutoff_date = now - timedelta(days=90)

        # Una pausa al leer la media se propaga: el job no debe darlo por sincronizado
        all_posts_from_api = self._get_all_media_paginated(None if full_history else cutoff_date)
        if not all_posts_from_api:
            logger.warning("⚠️  No se encontraron posts en la API para sincronizar.")
            return
        self.link_confirmed_posts(db_client, instagram_account_id_db, all_posts_from_api)

        posts_to_upsert = []
        for post_data in all_posts_from_api:
            posts_to_upsert.append(
                {
                    "user_id": user_id,
                    "instagram_account_id": instagram_account_id_db,
                    "instagram_post_id": post_data["id"],
                    "content": post_data.get("caption", ""),
                    "media_url": post_data.get("media_url"),
                    "media_thumbnail_url": post_data.get("thumbnail_url"),
                    "post_type": post_data.get("media_type"),
                    "publication_date": post_data.get("timestamp"),
                    "status": "published",
                    "is_collaboration": False,
                }
            )
        # Las métricas de abajo solo recorren la media propia (all_posts_from_api)
        if full_history:
            try:
                posts_to_upsert.extend(
                    self.get_collaboration_post_rows(user_id, instagram_account_id_db)
                )
            except InstagramBudgetPaused as e:
                logger.warning(f"⏸️  Colaboraciones sin sincronizar: {e.detail}")

        BATCH_SIZE = 50
        MAX_RETRIES = 3
        db_posts = {}
        stop_error: Optional[Exception] = None
        pending: List[tuple] = []
        processed: set = set()
        insights_calls = 0
        try:
            for i in range(0, len(posts_to_upsert), BATCH_SIZE):
                batch = posts_to_upsert[i : i + BATCH_SIZE]
                logger.info(
                    f"📦 Procesando lote de posts {i // BATCH_SIZE + 1}/{(len(posts_to_upsert) + BATCH_SIZE - 1) // BATCH_SIZE}"
                )
                for attempt in range(MAX_RETRIES):
                    try:
                        post_response = (
                            db_client.table("posts")
                            .upsert(batch, on_conflict="instagram_post_id")
                            .execute()
                        )
                        if post_response.data:
                            for p in post_response.data:
                                db_posts[p["instagram_post_id"]] = p["id"]
                            time.sleep(0.5)
                            break
                    except (ReadError, Exception) as e:
                        if attempt < MAX_RETRIES - 1:
                            wait_time = 2**attempt
                            logger.warning(
                                f"⚠️  Error en lote de posts, reintentando en {wait_time}s..."
                            )
                            time.sleep(wait_time)
                        else:
                            raise
            # SELECT explícito para completar db_posts — el upsert no devuelve
            # filas sin cambios, por lo que posts ya existentes quedarían fuera
            try:
                all_result = (
                    db_client.table("posts")
                    .select("id, instagram_post_id")
                    .eq("instagram_account_id", instagram_account_id_db)
                    .execute()
                )
                for p in all_result.data or []:
                    db_posts.setdefault(p["instagram_post_id"], p["id"])
                logger.info(f"📊 db_posts completo: {len(db_posts)} posts mapeados")
            except Exception as e:
                logger.warning(f"⚠️  Error al completar db_posts con SELECT: {e}")

            if not db_posts:
                logger.error("❌ No se pudieron procesar posts")
                return

            try:
                self.sync_carousel_children(db_client, user_id, all_posts_from_api, db_posts)
            except InstagramTokenInvalid as e:
                stop_error = e

            # Clasificar la media: ≤ 90 días (candidatos a insights) y más antiguos
            skipped_posts = []
            recent: List[tuple] = []  # (post_data, internal_id, post_date)
            old: List[tuple] = []
            for post_data in all_posts_from_api:
                instagram_post_id = post_data["id"]
                if instagram_post_id not in db_posts:
                    skipped_posts.append(instagram_post_id)
                    continue
                post_date = _parse_ig_timestamp(post_data.get("timestamp"))
                entry = (post_data, db_posts[instagram_post_id], post_date)
                if post_date is not None and post_date > cutoff_date:
                    recent.append(entry)
                else:
                    old.append(entry)

            # Frescura: last_synced_at = última vez que se refrescaron los insights del post
            synced_at: Dict[Any, Optional[datetime]] = {}
            recent_ids = list({entry[1] for entry in recent})
            for i in range(0, len(recent_ids), 100):
                rows = (
                    db_client.table("post_performance")
                    .select("post_id, last_synced_at")
                    .in_("post_id", recent_ids[i : i + 100])
                    .execute()
                    .data
                    or []
                )
                for row in rows:
                    synced_at[row["post_id"]] = _parse_ig_timestamp(row.get("last_synced_at"))

            recent_limit = now - timedelta(days=RECENT_DAYS)
            stale_limit = now - timedelta(hours=DAILY_REFRESH_HOURS)
            for entry in recent:
                _, internal_id, post_date = entry
                last = synced_at.get(internal_id)
                is_recent = post_date > recent_limit
                if internal_id not in synced_at or is_recent or last is None or last < stale_limit:
                    pending.append(entry)

            # Primero los < 7 días, del más nuevo al más antiguo; después el resto, del refresco
            # más viejo al más nuevo (sin fila primero)
            def _priority(entry: tuple) -> tuple:
                _, internal_id, post_date = entry
                if post_date > recent_limit:
                    return (0, 0.0, -post_date.timestamp())
                last = synced_at.get(internal_id)
                return (1, last.timestamp() if last else float("-inf"), -post_date.timestamp())

            pending.sort(key=_priority)

            full_rows: List[Dict] = []
            failed: set = set()
            for post_data, internal_id, _ in pending:
                media_type = post_data.get("media_type", "") or ""
                worst_cost = 3 if media_type.upper() in ("VIDEO", "REELS") else 1
                if insights_calls + worst_cost > INSIGHTS_CALL_BUDGET:
                    break
                calls_before = self.calls
                try:
                    insights = self.get_media_insights(post_data["id"], media_type)
                except _STOP_ERRORS as e:
                    stop_error = e
                    break
                except Exception as e:
                    logger.warning(
                        f"⚠️  No se pudieron obtener insights para post reciente {post_data['id']}: {e}"
                    )
                    failed.add(internal_id)
                    continue
                finally:
                    insights_calls += self.calls - calls_before

                perf_data = {
                    "post_id": internal_id,
                    "likes": post_data.get("like_count", 0),
                    "comments": post_data.get("comments_count", 0),
                    "shares": insights.get("shares", 0),
                    "saves": insights.get("saved", 0),
                    "reach": insights.get("reach", 0),
                    "impressions": insights.get("impressions", 0),
                    "last_synced_at": datetime.now(timezone.utc).isoformat(),
                }
                if "reels_skip_rate" in insights:
                    perf_data["reels_skip_rate"] = insights["reels_skip_rate"]
                # total_interactions es valor derivado; se calcula en lectura, no se persiste
                full_rows.append(perf_data)
                processed.add(internal_id)

            # Solo contadores (llegan gratis con la página de media): posts de ≤ 90 días no
            # procesados que ya tienen fila, o cuyos insights fallaron
            counter_rows = [
                {
                    "post_id": internal_id,
                    "likes": post_data.get("like_count", 0),
                    "comments": post_data.get("comments_count", 0),
                }
                for post_data, internal_id, _ in recent
                if internal_id not in processed
                and (internal_id in synced_at or internal_id in failed)
            ]

            if full_history:
                full_rows.extend(
                    {
                        "post_id": internal_id,
                        "likes": post_data.get("like_count", 0),
                        "comments": post_data.get("comments_count", 0),
                        "last_synced_at": datetime.now(timezone.utc).isoformat(),
                    }
                    for post_data, internal_id, _ in old
                )

            if skipped_posts:
                logger.warning(
                    f"⚠️  {len(skipped_posts)} posts de Instagram API no encontrados "
                    f"en db_posts (instagram_post_id posiblemente null en DB): {skipped_posts[:5]}"
                )

            if counter_rows or full_rows:
                # Contadores antes que filas completas: si coinciden, gana la fila completa
                saved_count = self._upsert_performance(
                    db_client, counter_rows, BATCH_SIZE, MAX_RETRIES
                )
                saved_count += self._upsert_performance(
                    db_client, full_rows, BATCH_SIZE, MAX_RETRIES
                )
                logger.info(f"✅ post_performance guardado para {saved_count} posts")
            else:
                logger.warning("⚠️  Ningún post procesado para métricas")

            # Al final: una pausa o un timeout de Business Discovery no deja el sync sin métricas
            if stop_error is None and not self._timed_out:
                try:
                    self.sync_collaborative_carousel_children(db_client, user_id, db_posts)
                except InstagramTokenInvalid as e:
                    stop_error = e
        except Exception as e:
            logger.error(f"❌ Error durante el guardado en BD: {e}", exc_info=True)

        logger.info(
            f"📊 Sync de posts (modo {mode}): {len(all_posts_from_api)} en la media leída, "
            f"{self.calls} llamadas a Instagram ({insights_calls} de insights), "
            f"{len(pending)} pendientes, {len(processed)} procesados, uso {self.last_usage_pct} %"
        )
        if isinstance(stop_error, InstagramTokenInvalid):
            raise stop_error
        if stop_error is not None:
            logger.warning(f"⏸️  Sync de posts interrumpido: {stop_error}")


def fetch_live_profile(account: Dict) -> Dict:
    """Perfil en vivo (bio, web...) de una fila de instagram_accounts; descifra su token."""
    service = InstagramInsightsService(
        decrypt_token(account.get("long_lived_access_token")),
        account.get("instagram_business_account_id"),
        account["login_type"],
    )
    return service.get_profile()


def fetch_media_comments(account: Dict, instagram_media_id: str) -> List[Dict[str, Any]]:
    """Lee comentarios en vivo de un post publicado (Graph API GET /{media-id}/comments)."""
    raw_token = account.get("long_lived_access_token")
    if not raw_token:
        raise ValueError("Cuenta sin access token configurado")
    token = decrypt_token(raw_token)
    url = f"{graph_base_url(account['login_type'])}/{instagram_media_id}/comments"
    resp = requests.get(
        url,
        params={"fields": "id,text,username,timestamp", "access_token": token},
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()
    return data.get("data", [])
