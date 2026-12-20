"""Open-Meteo 100% free weather client for Italian Serie A & Serie B stadiums."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

# Coordinates (lat, lon) for major Italian clubs (Serie A & Serie B)
ITALIAN_STADIUM_COORDS: dict[str, tuple[float, float]] = {
    "Inter": (45.4781, 9.1240),
    "Milan": (45.4781, 9.1240),
    "Juventus": (45.1096, 7.6413),
    "Torino": (45.0418, 7.6500),
    "Napoli": (40.8280, 14.1931),
    "Roma": (41.9341, 12.4547),
    "Lazio": (41.9341, 12.4547),
    "Atalanta": (45.7092, 9.6808),
    "Fiorentina": (43.7808, 11.2826),
    "Bologna": (44.4922, 11.3098),
    "Genoa": (44.4165, 8.9525),
    "Sampdoria": (44.4165, 8.9525),
    "Udinese": (46.0815, 13.2000),
    "Verona": (45.4353, 10.9686),
    "Cagliari": (39.1995, 9.1370),
    "Lecce": (40.3653, 18.2089),
    "Empoli": (43.7263, 10.9549),
    "Monza": (45.5829, 9.3078),
    "Parma": (44.7950, 10.3383),
    "Como": (45.8141, 9.0725),
    "Venezia": (45.4278, 12.3636),
    "Sassuolo": (44.7146, 10.6497),
    "Pisa": (43.7253, 10.4004),
    "Spezia": (44.1016, 9.8087),
    "Cremonese": (45.1404, 10.0349),
    "Palermo": (38.1526, 13.3426),
    "Bari": (41.0847, 16.8400),
    "Salernitana": (40.6451, 14.8235),
    "Frosinone": (41.6352, 13.3227),
    "Brescia": (45.5706, 10.2374),
    "Catanzaro": (38.9182, 16.5882),
    "Cesena": (44.1408, 12.2618),
    "Modena": (44.6537, 10.9225),
    "Mantova": (45.1463, 10.7931),
    "Reggiana": (44.7146, 10.6497),
    "Cittadella": (45.6431, 11.7877),
    "Cosenza": (39.3275, 16.2454),
    "Sudtirol": (46.4893, 11.3358),
    "Carrarese": (44.0723, 10.0908),
    "Juve Stabia": (40.7014, 14.4877),
}


@dataclass
class StadiumWeather:
    temperature_c: float
    precipitation_mm: float
    wind_speed_kmh: float
    is_heavy_weather: bool
    summary: str


def fetch_stadium_weather(home_team: str, timeout: float = 12.0, retries: int = 2) -> StadiumWeather | None:
    coords = ITALIAN_STADIUM_COORDS.get(home_team)
    if not coords:
        return None
    lat, lon = coords
    params = urllib.parse.urlencode(
        {
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,precipitation,wind_speed_10m",
            "timezone": "Europe/Rome",
        }
    )
    url = f"https://api.open-meteo.com/v1/forecast?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "DeepAnalysisBettingAgent/0.1"})
    data: dict | None = None
    last_exc: Exception | None = None
    for attempt in range(max(1, int(retries))):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            break
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt + 1 < max(1, int(retries)):
                time.sleep(1.0)
        except Exception as exc:
            last_exc = exc
            break
    if data is None:
        print(f"[WARN] Weather fetch failed for {home_team}: {last_exc}")
        return None
    cur = data.get("current", {})
    temp = float(cur.get("temperature_2m", 15.0))
    precip = float(cur.get("precipitation", 0.0))
    wind = float(cur.get("wind_speed_10m", 5.0))
    heavy = precip >= 2.5 or wind >= 30.0
    summary = f"{temp:.1f}°C, pioggia {precip:.1f}mm, vento {wind:.1f}km/h"
    if heavy:
        summary += " [METEO AVVERSO]"
    return StadiumWeather(
        temperature_c=temp,
        precipitation_mm=precip,
        wind_speed_kmh=wind,
        is_heavy_weather=heavy,
        summary=summary,
    )
