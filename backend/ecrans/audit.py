"""L'audit des écrans, rejoué chaque semaine et comparé à la fois d'avant (audit E11).

La Mémoire est restée en panne de la mi-novembre au 23 décembre sans une alerte : chaque écran répondait, son contenu non.
Ici chaque écran est vraiment ouvert, en deux tailles. On ne prévient que de ce qui a empiré : un défaut déjà connu qui
revient toutes les semaines finit par ne plus se lire."""
from __future__ import annotations

import json
import logging
import threading
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Optional

from backend.core import etat
from backend.ecrans import capture as C

logger = logging.getLogger("hermes_os.ecrans")

PRINCIPAUX = ("dashboard", "quotidien", "conversation", "factory", "models", "neural", "studio", "garde", "reglages")
TAILLES = ("moyen", "telephone")
GARDES = 12
LENT_S = 4.0

#: Déclaré dans `event_wiring`.
ECRANS_EVENTS = {"pire": "ecrans.audit.pire"}

MESURE = """() => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden'; };
  const m = document.querySelector('main') || document.body;
  let petits = 0; const w = document.createTreeWalker(m, NodeFilter.SHOW_TEXT);
  for (let n; n = w.nextNode();) { const p = n.parentElement; if (n.textContent.trim() && p && vis(p) && parseFloat(getComputedStyle(p).fontSize) < 12) petits += 1; }
  return { noeuds: document.querySelectorAll('*').length, texte: m.innerText.trim().length, petits,
    deborde: Math.max(0, document.documentElement.scrollWidth - innerWidth), alertes: [...m.querySelectorAll('[role=alert]')].filter(vis).map(e => e.innerText.trim().slice(0, 160)) };
}"""

_verrou = threading.Lock()
_travail: dict[str, Any] = {"etat": "repos"}


def _dossier() -> Path:
    return etat.chemin("audit-ecrans", "x").parent


def _axe() -> Optional[Path]:
    f = Path(__file__).resolve().parents[2] / "frontend/node_modules/axe-core/axe.min.js"
    return f if f.is_file() else None


def mesurer_un(nav: Any, ecran: str, taille: str) -> dict[str, Any]:
    page = C.page_de(nav, taille)
    console: list[str] = []
    refus: Counter[str] = Counter()
    page.on("console", lambda m: console.append(m.text[:200]) if m.type == "error" and "Failed to load resource" not in m.text else None)
    page.on("pageerror", lambda e: console.append(f"erreur de page : {str(e)[:200]}"))
    page.on("response", lambda r: refus.update([f"{r.status} {r.url.split('/api/v1')[-1].split('?')[0]}"]) if r.status >= 400 and "/api/" in r.url else None)
    r: dict[str, Any] = {}
    depart = time.monotonic()
    try:
        page.goto(f"{C.adresse()}/dashboard?vue={ecran}", wait_until="load", timeout=45_000)
        r["charge_s"] = round(time.monotonic() - depart, 2)
        page.wait_for_timeout(C.POSE_MS)
        r.update(page.evaluate(MESURE))
        if (axe := _axe()) is not None:
            page.add_script_tag(path=str(axe))
            r["accessibilite"] = page.evaluate(
                "async () => { const r = await axe.run(document, { resultTypes: ['violations'] });"
                " return Object.fromEntries(r.violations.filter(v => ['serious', 'critical'].includes(v.impact)).map(v => [v.id, v.nodes.length])); }")
    except Exception as exc:  # noqa: BLE001 - un écran qui ne s'ouvre pas est un résultat, pas une panne de l'audit
        r["erreur"] = f"{type(exc).__name__} : {str(exc).splitlines()[0][:200]}"
    finally:
        page.context.close()
    r["console"], r["refus"] = list(dict.fromkeys(console))[:10], dict(refus)
    return r


def comparer(avant: Optional[dict[str, Any]], apres: dict[str, Any]) -> list[dict[str, str]]:
    """Ce qui a empiré, en phrases. Au premier passage, rien n'est « pire » : seulement ce qui ne s'ouvre pas."""
    pires: list[dict[str, str]] = []
    for cle, a in apres["ecrans"].items():
        b = ((avant or {}).get("ecrans") or {}).get(cle)
        ecran, _, taille = cle.partition("@")

        def dire(quoi: str) -> None:
            pires.append({"ecran": ecran, "taille": taille, "quoi": quoi})

        if a.get("erreur"):
            if not (b or {}).get("erreur"):
                dire(f"ne s'ouvre pas ({a['erreur']})")
            continue
        if b is None or b.get("erreur"):
            continue
        for c in a["console"]:
            if c not in b["console"]:
                dire(f"nouvelle erreur : {c}")
        for u in a["refus"]:
            if u not in b["refus"]:
                dire(f"une lecture échoue : {u}")
        for t in a["alertes"]:
            if t not in b["alertes"]:
                dire(f"affiche une alerte : {t}")
        if a["texte"] < b["texte"] * 0.3 and b["texte"] > 400:
            dire(f"presque vide ({a['texte']} caractères, {b['texte']} avant)")
        if a["deborde"] > 2 >= b["deborde"]:
            dire(f"dépasse de l'écran de {a['deborde']} px")
        if a["petits"] > b["petits"] + 5:
            dire(f"{a['petits']} textes sous 12 px, {b['petits']} avant")
        if a["charge_s"] > max(LENT_S, 2 * b["charge_s"]):
            dire(f"s'ouvre en {a['charge_s']} s, {b['charge_s']} avant")
        for regle, n in (a.get("accessibilite") or {}).items():
            if "accessibilite" in b and n > (b["accessibilite"] or {}).get(regle, 0):
                dire(f"accessibilité, {regle} : {n}, {(b['accessibilite'] or {}).get(regle, 0)} avant")
    return pires


def passages() -> list[Path]:
    return sorted(_dossier().glob("*.json"))


def _lire(f: Path) -> Optional[dict[str, Any]]:
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        return d if isinstance(d.get("ecrans"), dict) else None
    except (OSError, ValueError):
        return None


def dernier() -> Optional[dict[str, Any]]:
    return next((d for f in reversed(passages()) if (d := _lire(f))), None)


def passer() -> dict[str, Any]:
    """Un passage complet, comparé au précédent, écrit avant toute annonce."""
    avant = dernier()
    ecrans: dict[str, Any] = {}
    with contextmanager(C.navigateur)() as nav:
        for taille in TAILLES:
            for ecran in PRINCIPAUX:
                ecrans[f"{ecran}@{taille}"] = mesurer_un(nav, ecran, taille)
    apres = {"le": time.time(), "ecrans": ecrans}
    # Le cockpit arrêté n'est pas dix-huit défauts d'écran : ce passage ne vaut rien et ne servira pas de référence.
    if all(e.get("erreur") for e in ecrans.values()):
        raise RuntimeError("le cockpit ne répond pas : aucun écran n'a pu être ouvert")
    apres["pires"] = comparer(avant, apres)
    cible = _dossier() / f"{time.strftime('%Y-%m-%d-%H%M%S')}.json"
    provisoire = cible.with_suffix(".tmp")
    provisoire.write_text(json.dumps(apres, ensure_ascii=False), encoding="utf-8")
    provisoire.replace(cible)
    for vieux in passages()[:-GARDES]:
        vieux.unlink(missing_ok=True)
    return apres


def passer_et_prevenir() -> None:
    from backend.core.event_hub import get_event_hub

    try:
        r = passer()
        resultat: dict[str, Any] = {"etat": "repos"}
        if r["pires"]:
            get_event_hub().publish(ECRANS_EVENTS["pire"], {"nombre": len(r["pires"]), "premier": f"{r['pires'][0]['ecran']} : {r['pires'][0]['quoi']}"})
    except Exception as exc:  # noqa: BLE001 - dit à l'écran, repris la semaine suivante
        logger.warning("audit des écrans en échec", exc_info=True)
        resultat = {"etat": "echec", "erreur": str(exc)[:300]}
    with _verrou:
        _travail.clear()
        _travail.update(resultat)


def lancer() -> bool:
    """En arrière-plan. `False` si un passage tourne déjà."""
    with _verrou:
        if _travail.get("etat") == "en_cours":
            return False
        _travail.clear()
        _travail.update(etat="en_cours", depuis=time.time())
    threading.Thread(target=passer_et_prevenir, name="audit-ecrans", daemon=True).start()
    return True


def vue() -> dict[str, Any]:
    d = dernier()
    with _verrou:
        travail = dict(_travail)
    if d is None:
        return {"dernier": None, "travail": travail}
    resume = [{"ecran": c.partition("@")[0], "taille": c.partition("@")[2], "charge_s": e.get("charge_s"),
               "defauts": ([e["erreur"]] if e.get("erreur") else [])
               + e.get("console", []) + list(e.get("refus", {})) + e.get("alertes", [])} for c, e in d["ecrans"].items()]
    return {"dernier": {"le": d["le"], "pires": d.get("pires", []), "ecrans": resume}, "travail": travail}


def du(maintenant: float) -> bool:
    """Un passage par semaine, la nuit du samedi au dimanche ou dès que possible ensuite."""
    d = dernier()
    age = maintenant - d["le"] if d else 8 * 86_400
    heure = time.localtime(maintenant)
    return age > 6.5 * 86_400 and (heure.tm_wday == 6 and 2 <= heure.tm_hour < 5 or age > 9 * 86_400)


async def boucle_audit(*, attente_s: float = 1800.0, periode_s: float = 1800.0) -> None:
    import asyncio

    await asyncio.sleep(attente_s)
    while True:
        try:
            if du(time.time()):
                lancer()
        except Exception:  # noqa: BLE001 - une semaine manquée ne doit pas arrêter les suivantes
            logger.exception("audit des écrans non lancé")
        await asyncio.sleep(periode_s)
