"""Les onze parcours qu'un utilisateur vit vraiment, rejouables un par un (lot « preuves », 2026-12-31).

    .venv/bin/python scripts/validation/parcours_reels.py            # la liste, et le dernier résultat de chacun
    .venv/bin/python scripts/validation/parcours_reels.py sans-carte # ceux qui n'ont besoin d'aucun modèle, ~3 min
    .venv/bin/python scripts/validation/parcours_reels.py tous       # tous : jusqu'à une heure de carte graphique
    .venv/bin/python scripts/validation/parcours_reels.py conversation studio

Des milliers de tests verts ne disent pas que les usages tiennent ensemble. Chaque parcours passe par le Hermes OS en service, avec
ses vrais modèles, ou par un Hermes OS neuf dans un bac à sable. Il rend un mot de `backend/preuves.py` et dit ce qu'il a regardé ;
« en partie » quand un morceau reste à essayer à la main. Résultats : `config/parcours.json` du dossier de données.

Un parcours qui prend la carte ne part pas si elle sert déjà. Rien n'est envoyé à personne ; ce qu'un essai crée est retiré.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE))

from backend.core import etat  # noqa: E402
from backend.core.ecriture_atomique import ecrire_texte  # noqa: E402
from backend.preuves import CONTREDIT, LIBELLES, NON_VERIFIE, PARTIEL, VERIFIE  # noqa: E402
from scripts.validation import coupure  # noqa: E402

Resultat = tuple[str, str]
ICI = str(Path(__file__).resolve())


class Refus(RuntimeError):
    """Le parcours n'a pas pu commencer : ni réussi, ni raté."""


def _api(methode: str, chemin: str, corps: object = None, delai: float = 60) -> Any:
    from backend.security.jeton_api import jeton

    port = os.environ.get("HERMES_BACKEND_PORT", "8000")
    r = urllib.request.Request(f"http://127.0.0.1:{port}/api/v1{chemin}", method=methode, data=None if corps is None else json.dumps(corps).encode(),
                               headers={"X-Hermes-Token": jeton(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=delai) as rep:
            brut = rep.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{chemin} : {e.code} {e.read().decode(errors='replace')[:200]}") from e
    except OSError as e:
        raise Refus(f"Hermes OS ne répond pas ({e})") from e
    try:
        return json.loads(brut or b"null")
    except ValueError:
        return brut.decode(errors="replace")


def _commande(*args: str, delai: int) -> tuple[int, str]:
    p = subprocess.run([sys.executable, *args], cwd=RACINE, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=delai)
    lignes = (p.stdout + p.stderr).strip().splitlines()
    return p.returncode, lignes[-1][:200] if lignes else ""


def _tour(appel: Callable[..., Any], sid: str, message: str, delai: float = 400) -> tuple[str, str]:
    """La réponse d'un tour, et ce qui a remplacé la réponse s'il n'y en a pas eu."""
    flux, texte, autre = appel("POST", "/conversation/stream", {"session_id": sid, "message": message}, delai), "", ""
    for ligne in str(flux).splitlines():
        try:
            e = json.loads(ligne)
        except ValueError:
            continue
        if e.get("kind") in ("content", "answer", "text", "delta"):
            texte += e.get("text") or ""
        elif e.get("kind") in ("error", "erreur") or e.get("error"):
            autre = str(e.get("text") or e.get("message") or e.get("error"))
    return texte.strip(), autre


def _session(appel: Callable[..., Any]) -> str:
    s = appel("POST", "/conversation/start", {})
    return str(s.get("session_id") or (s.get("session") or {})["session_id"])


# ── Les parcours ─────────────────────────────────────────────────────────

def conversation() -> Resultat:
    sid = _session(_api)
    try:
        texte, erreur = _tour(_api, sid, "Combien font 17 fois 23 ? Réponds en une phrase.")
        if "391" not in texte:
            return CONTREDIT, f"réponse fausse ou absente : {(texte or erreur)[:120]}"
        relue = json.dumps(_api("GET", f"/conversation/{sid}"), ensure_ascii=False)
        return (VERIFIE, "réponse juste, relue dans la conversation enregistrée") if "391" in relue else (CONTREDIT, "réponse juste, mais pas enregistrée")
    finally:
        _api("PATCH", f"/conversation/{sid}", {"archive": True})


def _briques(*ids: str, delai: int) -> dict[str, dict[str, Any]]:
    """Le vrai essai de chaque brique, par la file de la Garde : elle tient la carte et refuse ce qui ne passe pas."""
    debut = time.time()
    # Une brique absente serait téléchargée : un essai ne décide pas de ça.
    if absentes := [e["nom"] for e in _api("GET", "/installation")["elements"] if e["id"] in ids and e["etat"] in ("absent", "impossible", "attente")]:
        raise Refus(f"à installer d'abord depuis la Garde : {', '.join(absentes)}")
    _api("POST", "/installation/installer", {"ids": list(ids)})
    while time.time() - debut < delai:
        time.sleep(3)
        v = _api("GET", "/installation")
        if not v["file"] and not v["courant"]:
            return {e["id"]: e for e in v["elements"] if e["id"] in ids}
    raise RuntimeError(f"pas fini en {delai // 60} min")


def _verdict(lus: dict[str, dict[str, Any]]) -> Resultat:
    rates = [f"{e['nom']} : {e['detail'] or e['etat']}" for e in lus.values() if e["etat"] != "pret"]
    return (CONTREDIT, " ; ".join(rates)[:300]) if rates else (VERIFIE, " ; ".join(e["detail"] for e in lus.values())[:300])


def mission() -> Resultat:
    return _verdict(_briques("agent", delai=1800))


def interrompue() -> Resultat:
    code, dit = _commande("scripts/validation/coupure.py", "1", delai=300)
    return (VERIFIE if code == 0 else CONTREDIT), dit


def changement() -> Resultat:
    avant = _api("GET", "/system/execution-leases")["actifs"]
    lus = _briques("ocr", "principal", "vision", delai=900)
    restes = [b for b in _api("GET", "/system/execution-leases")["actifs"] if b not in avant]
    mot, dit = _verdict(lus)
    return (CONTREDIT, f"la carte n'a pas été rendue : {len(restes)} bail") if restes and mot == VERIFIE else (mot, f"trois modèles l'un après l'autre. {dit}")


def modele_absent() -> Resultat:
    code = coupure.dans_un_bac([ICI, "--sans-modele"], temoin="HERMES_PARCOURS")
    return (VERIFIE, "sans aucun modèle, le chat dit quoi faire au lieu de se taire") if code == 0 else (CONTREDIT, "sans modèle, le chat n'explique pas quoi faire")


def _sans_modele() -> int:
    donnees, journal = Path("/tmp/donnees"), Path("/tmp/journal")
    donnees.mkdir()
    p, _ = coupure.demarrer(donnees, journal)
    try:
        def appel(methode: str, chemin: str, corps: object = None, delai: float = 60) -> Any:
            if not chemin.endswith("/stream"):
                return coupure.appeler(methode, chemin, corps, delai)[1]
            r = urllib.request.Request(coupure.BASE + chemin, method=methode, data=json.dumps(corps).encode(),
                                       headers={"X-Hermes-Token": coupure.JETON, "Content-Type": "application/json"})
            try:
                return urllib.request.urlopen(r, timeout=delai).read().decode()
            except urllib.error.HTTPError as e:
                return json.dumps({"error": e.read().decode(errors="replace")})

        texte, erreur = _tour(appel, _session(appel), "Bonjour", 60)
        dit = texte or erreur
        print(f"réponse sans modèle : {dit[:300]}")
        return 0 if re.search(r"mod[èe]le", dit, re.I) and re.search(r"install|choisi|Arsenal|Garde", dit, re.I) else 1
    finally:
        p.kill()


def interdite() -> Resultat:
    if shutil.which("docker") is None:
        raise Refus("Docker est nécessaire")
    code, dit = _commande("scripts/validation/evasion.py", delai=300)
    return (VERIFIE if code == 0 else CONTREDIT), dit


def nuage() -> Resultat:
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "backend/tests/test_pare_feu_donnees.py",
                        "backend/tests/test_etiquettes_sensibilite.py", "backend/tests/test_frontieres_donnees.py"],
                       cwd=RACINE, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    dit = (p.stdout.strip().splitlines() or [""])[-1]
    return (PARTIEL, f"{dit} ; aucun vrai fournisseur appelé, cela coûterait") if p.returncode == 0 else (CONTREDIT, dit)


def factory() -> Resultat:
    dossier = Path.home() / "Projects" / "essais-factory" / f"parcours-{time.strftime('%Y%m%d-%H%M%S')}"
    dossier.mkdir(parents=True)
    projet = _api("POST", "/projects", {"name": dossier.name, "root_path": str(dossier)})["id"]
    try:
        t = _api("POST", "/factory/travaux", {
            "titre": "Compter les mots", "projet_id": projet, "origine": "banc", "court": True,
            "demande": "Écris `mots.py` : `python mots.py FICHIER` affiche le nombre de mots du fichier, et rien d'autre. Ajoute ses tests.",
            "criteres": ["`python mots.py` sur un fichier de trois mots affiche 3"]})
        tid, debut = t["id"], time.time()
        while time.time() - debut < 5400:
            time.sleep(15)
            t = _api("GET", f"/factory/travaux/{tid}")
            t = t.get("travail", t)
            if t["statut"] in ("COMPLETED", "FAILED", "CANCELLED", "BLOCKED"):
                break
        if t["statut"] != "COMPLETED":
            return CONTREDIT, f"travail {t['statut']} {t.get('raison_blocage') or ''}"
        essai = dossier / "essai.txt"
        essai.write_text("un deux trois\n", encoding="utf-8")
        p = subprocess.run([sys.executable, "-I", str(dossier / "mots.py"), str(essai)], cwd=dossier,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        return (VERIFIE, f"livré, puis exécuté : trois mots comptés, {(time.time() - debut) / 60:.0f} min") if p.stdout.strip() == "3" else (
            CONTREDIT, f"livré, mais rend {p.stdout.strip()[:60]!r} pour trois mots")
    finally:
        _api("DELETE", f"/projects/{projet}")


def mise_a_jour() -> Resultat:
    p = subprocess.run(["git", "log", "-1", "--format=%H", "--before=1 day ago"], cwd=RACINE,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode or not (ancien := p.stdout.strip()):
        raise Refus("aucune version de la veille dans cette copie")
    atelier = etat.chemin("cache", "parcours-ancienne-version")
    subprocess.run(["git", "worktree", "add", "-q", "--detach", "--force", str(atelier), ancien], cwd=RACINE, check=True)
    try:
        code, dit = _commande("scripts/validation/coupure.py", "1", str(atelier), delai=400)
        return (PARTIEL, f"aller-retour avec la version de la veille : {dit}. L'installateur se contrôle à la publication") if code == 0 else (CONTREDIT, dit)
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", str(atelier)], cwd=RACINE, check=False)


def studio() -> Resultat:
    debut = time.time()
    r = _api("POST", "/studio/render", {"gabarit": "krea2_image", "consigne": "A lighthouse at dusk, photograph", "parametres": {"largeur": 768, "hauteur": 768}})
    if not r.get("success"):  # un refus n'est pas un mauvais rendu : la première version de cet essai les confondait
        raise Refus(f"le Studio n'a pas lancé le rendu : {r.get('error')}")
    while time.time() - debut < 900:
        time.sleep(5)
        neufs = [f for f in _api("GET", "/studio/outputs?limite=5").get("fichiers") or [] if f.get("genre") == "image" and (f.get("modifie") or 0) >= debut]
        if neufs:
            return PARTIEL, f"une image rendue en {time.time() - debut:.0f} s, {neufs[0].get('chemin')} ; à regarder"
    return CONTREDIT, f"rendu {r.get('prompt_id')} : aucun fichier neuf en 15 min"


def jarvis() -> Resultat:
    mot, dit = _verdict(_briques("ecoute", "parole", delai=300))
    return (PARTIEL, f"{dit} ; l'action et le micro se jouent au téléphone") if mot == VERIFIE else (mot, dit)


#: nom → (ce qu'il doit démontrer, prend la carte, minutes environ, parcours)
PARCOURS: dict[str, tuple[str, bool, int, Callable[[], Resultat]]] = {
    "conversation": ("une réponse juste, et enregistrée", True, 1, conversation),
    "mission": ("l'agent écrit un vrai fichier", True, 6, mission),
    "interrompue": ("coupé en plein travail, rien de perdu ni de doublé", False, 1, interrompue),
    "changement": ("trois modèles de suite, la carte rendue à la fin", True, 4, changement),
    "modele-absent": ("sans modèle, une explication et pas un silence", False, 1, modele_absent),
    "interdite": ("un projet piégé ne sort pas de son bac à sable", False, 1, interdite),
    "nuage": ("rien de sensible ne part vers un service en ligne", False, 1, nuage),
    "factory": ("un livrable produit, testé, puis exécuté", True, 35, factory),
    "mise-a-jour": ("la version suivante, puis le retour à la précédente", False, 1, mise_a_jour),
    "studio": ("une vraie image, sur le disque", True, 4, studio),
    "jarvis": ("une phrase dite, puis réentendue", True, 1, jarvis),
}


def _fichier() -> Path:
    return etat.chemin("config", "parcours.json")


def _lus() -> dict[str, dict[str, Any]]:
    try:
        return json.loads(_fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _carte_libre() -> None:
    if _api("GET", "/system/execution-leases")["actifs"] or _api("GET", "/factory/etat").get("actifs") or _api("GET", "/studio/queue").get("en_cours"):
        raise Refus("la carte sert déjà : rejouer quand elle est libre")


def jouer(nom: str) -> str:
    _, carte, _, faire = PARCOURS[nom]
    debut = time.time()
    try:
        if carte:
            _carte_libre()
        mot, dit = faire()
    except Refus as e:
        print(f"pas joué             {nom} : {e}", flush=True)
        return NON_VERIFIE
    except Exception as e:  # noqa: BLE001 - un parcours qui casse est un résultat, les suivants se jouent quand même
        mot, dit = CONTREDIT, f"{type(e).__name__} : {e}"[:300]
    ecrire_texte(_fichier(), json.dumps(_lus() | {nom: {"preuve": mot, "detail": dit, "le": debut, "duree_s": round(time.time() - debut, 1)}}, ensure_ascii=False, indent=1))
    print(f"{LIBELLES[mot]:20} {nom} : {dit}", flush=True)
    return mot


def main(demandes: list[str]) -> int:
    if demandes == ["--sans-modele"]:
        return _sans_modele()
    if not demandes:
        for nom, (but, carte, minutes, _) in PARCOURS.items():
            r = _lus().get(nom)
            vu = f"{LIBELLES[r['preuve']]}, {time.strftime('%d/%m %H:%M', time.localtime(r['le']))}" if r else "jamais joué"
            print(f"{nom:14} {but} ({'carte, ' if carte else ''}~{minutes} min) : {vu}")
        return 0
    noms = [n for n, p in PARCOURS.items() if demandes == ["tous"] or (demandes == ["sans-carte"] and not p[1])] or demandes
    if inconnus := [n for n in noms if n not in PARCOURS]:
        raise SystemExit(f"parcours inconnus : {', '.join(inconnus)}. Connus : {', '.join(PARCOURS)}")
    etat.chemin("config").mkdir(parents=True, exist_ok=True)
    return int(CONTREDIT in [jouer(n) for n in noms])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
