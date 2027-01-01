"""La météo par Open-Meteo, sans clé. Seul le nom de la ville quitte le PC (D19), jamais une position."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Optional

import httpx

_GEO = "https://geocoding-api.open-meteo.com/v1/search"
_PREVISIONS = "https://api.open-meteo.com/v1/forecast"
_CACHE_S = 600.0
#: Codes WMO, regroupés : à l'oreille, « bruine dense » n'apprend rien de plus que « bruine ».
_TEMPS = {0: "ciel dégagé", 1: "plutôt dégagé", 2: "partiellement nuageux", 3: "couvert", 45: "brouillard", 48: "brouillard",
          51: "bruine", 53: "bruine", 55: "bruine", 56: "bruine verglaçante", 57: "bruine verglaçante", 61: "pluie faible",
          63: "pluie", 65: "forte pluie", 66: "pluie verglaçante", 67: "pluie verglaçante", 71: "neige faible", 73: "neige",
          75: "forte neige", 77: "neige", 80: "averses", 81: "averses", 82: "fortes averses", 85: "averses de neige",
          86: "averses de neige", 95: "orage", 96: "orage avec grêle", 99: "orage avec grêle"}
_cache: dict[str, tuple[float, "Previsions"]] = {}


class MeteoIndisponible(RuntimeError):
    pass


@dataclass(frozen=True)
class Jour:
    temps: str
    mini: int
    maxi: int
    pluie: int


@dataclass(frozen=True)
class Previsions:
    ville: str
    temperature: int
    temps: str
    vent: int
    jours: tuple[Jour, ...]

    def phrase(self, jour: int) -> str:
        j = self.jours[jour]
        if jour == 0:
            return (f"À {self.ville}, {self.temperature} degrés, {self.temps}. Aujourd'hui, de {j.mini} à {j.maxi} degrés, "
                    f"{j.pluie} % de risque de pluie.")
        nom = "Demain" if jour == 1 else "Après-demain"
        return f"{nom} à {self.ville} : {j.temps}, de {j.mini} à {j.maxi} degrés, {j.pluie} % de risque de pluie."


async def _json(client: httpx.AsyncClient, url: str, params: dict[str, Any]) -> dict[str, Any]:
    r = await client.get(url, params=params)
    r.raise_for_status()
    return r.json()


async def previsions(ville: str) -> Previsions:
    if not ville.strip():
        raise MeteoIndisponible("aucune ville choisie")
    cle = ville.lower()
    if (trouve := _cache.get(cle)) and time.monotonic() - trouve[0] < _CACHE_S:
        return trouve[1]
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            lieux = (await _json(client, _GEO, {"name": ville, "count": 10, "language": "fr"})).get("results") or []
            # Un même nom existe souvent des deux côtés de l'Atlantique : la France d'abord.
            lieu: Optional[dict[str, Any]] = next((x for x in lieux if x.get("country_code") == "FR"),
                                                  lieux[0] if lieux else None)
            if lieu is None:
                raise MeteoIndisponible(f"ville introuvable : {ville}")
            d = await _json(client, _PREVISIONS, {
                "latitude": lieu["latitude"], "longitude": lieu["longitude"], "timezone": "auto", "forecast_days": 3,
                "current": "temperature_2m,weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"})
    except httpx.HTTPError as exc:
        raise MeteoIndisponible(str(exc)) from exc
    c, q = d["current"], d["daily"]
    p = Previsions(lieu["name"], round(c["temperature_2m"]), _TEMPS.get(c["weather_code"], "temps incertain"),
                   round(c["wind_speed_10m"]), tuple(
                       Jour(_TEMPS.get(q["weather_code"][i], "temps incertain"), round(q["temperature_2m_min"][i]),
                            round(q["temperature_2m_max"][i]), int(q["precipitation_probability_max"][i] or 0))
                       for i in range(3)))
    _cache[cle] = (time.monotonic(), p)
    return p
