"""Donner des yeux à la Factory sans lui donner une seconde boucle d'agent.

## L'incident

Même modèle (Qwen3.8-27B Q3), même demande de site vitrine : le chat rend un site nettement plus
abouti que la Factory (2026-10-22). Le chat analysait les captures fournies (11 `vision_analyze`),
ouvrait la page dans un navigateur (9 `browser_exec`) et se corrigeait. Les rôles de la Factory, eux,
écrivaient à l'aveugle : le spécifieur disait « Vision is blocked… j'infère depuis les noms de
fichiers », le constructeur n'a vu aucune image, la revue d'interface a rendu un verdict sans
ouvrir la page (0 appel d'outil).

`vision_analyze` reste refusé aux rôles à modèle texte : il retombe sur un fournisseur de vision hors
du local (`roles.OUTILS_DE_VISION`). Ce n'est pas ce module qui le rouvre. Il fait ce qu'un système
d'exploitation fait : **mesurer et décrire**, sous bail comme toute inférence, puis mettre le texte
dans le contexte du rôle. Aucun rôle n'appelle Hermes Eyes lui-même ; l'agent reste seul à raisonner.

* `decrire_images` : les images présentes dans le workspace, décrites une fois (cache sur disque)
  pour le spécifieur, le planificateur, le constructeur et la revue d'interface.
* `decrire_rendu` : le site touché, ouvert dans Chromium et photographié (bureau en tranches,
  mobile), chaque capture décrite avec une grille de critique de design.

Une description manquée est **dite** (« Hermes Eyes indisponible : … »), jamais remplacée par une
description inventée : le rôle ne juge pas ce qu'il n'a pas vu (CLAUDE.md, « Ne jamais croire un
succès sur parole »).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from pathlib import Path
from typing import Awaitable, Callable, Iterable, Optional

logger = logging.getLogger(__name__)

EXTENSIONS_IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_IGNORES = {".hermes", "node_modules", ".git", "dist", "build", ".venv", "__pycache__"}
MAX_IMAGES = 12
MAX_OCTETS = 6 * 1024 * 1024
PROFONDEUR_MAX = 3
CACHE = ".hermes/images.json"

PROMPT_IMAGE = (
    "Décris cette image pour quelqu'un qui doit l'intégrer dans un site web sans pouvoir la voir. "
    "En français, en 4 à 6 phrases : ce qu'elle montre (si c'est une capture d'interface : quel écran, "
    "quelles fonctions visibles), le texte lisible cité mot pour mot, les couleurs dominantes (codes "
    "hexadécimaux approximatifs), et l'usage qui lui conviendrait dans une page."
)
PROMPT_RENDU = (
    "Voici une capture d'une page web que nous venons de construire ({vue}). Critique-la comme un directeur "
    "artistique, en français, en 6 à 9 phrases courtes, sur des faits visibles seulement : hiérarchie visuelle "
    "(où l'œil va d'abord), typographie (tailles, lisibilité, contraste), espacement et alignements, palette, "
    "images (présentes, nettes, bien cadrées ?), et DÉFAUTS visibles : texte coupé, éléments qui se "
    "chevauchent, zones vides, images manquantes ou cassées, débordement horizontal. Cite le texte "
    "lisible des titres mot pour mot. Ne décris pas ce que tu ne vois pas ; dis « rien à signaler » plutôt "
    "que d'inventer."
)

#: Décrit une image : (chemin, prompt, contexte) → (description, modèle) ou (``, raison).
Descripteur = Callable[[Path, str, str], Awaitable[tuple[str, str]]]


def images_du_workspace(racine: str | Path) -> list[Path]:
    """Les images que le travail peut utiliser : dans le workspace, hors dossiers de travail,
    sous une taille qu'un site servirait telle quelle. Triées pour un résultat stable."""
    base = Path(racine)
    if not base.is_dir():
        return []
    trouvees: list[Path] = []
    for chemin in sorted(base.rglob("*")):
        rel = chemin.relative_to(base)
        if len(rel.parts) > PROFONDEUR_MAX or set(rel.parts) & _IGNORES:
            continue
        if chemin.suffix.lower() in EXTENSIONS_IMAGE and chemin.is_file():
            try:
                if chemin.stat().st_size <= MAX_OCTETS:
                    trouvees.append(chemin)
            except OSError:
                continue
    return trouvees[:MAX_IMAGES]


async def _eyes(chemin: Path, prompt: str, contexte: str) -> tuple[str, str]:
    """Hermes Eyes via le même chemin que les images jointes à une mission : sous bail, une à la fois."""
    from backend.runs.pieces_jointes import ImageDeposee, _decrire_une

    image = ImageDeposee(chemin_relatif=chemin.name, chemin_absolu=chemin, format=chemin.suffix[1:],
                         largeur=0, hauteur=0, octets=chemin.stat().st_size)
    await _decrire_une(image, contexte, prompt)
    return (image.description or "", image.modele) if image.description else ("", image.raison or "sans raison")


def _empreinte(chemin: Path) -> str:
    st = chemin.stat()
    return hashlib.sha1(f"{chemin.name}:{st.st_size}:{int(st.st_mtime)}".encode()).hexdigest()[:16]


def _lire_cache(base: Path) -> dict:
    try:
        return json.loads((base / CACHE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _ecrire_cache(base: Path, cache: dict) -> None:
    try:
        cible = base / CACHE
        cible.parent.mkdir(parents=True, exist_ok=True)
        cible.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        logger.debug("cache des descriptions non écrit dans %s", base, exc_info=True)


async def decrire_images(workspace: str | Path, demande: str, *, decrire: Descripteur | None = None) -> str:
    """Le segment « images » : chaque image du workspace avec sa description, ou la raison de son
    absence. Vide s'il n'y a aucune image. Les descriptions déjà faites ne sont pas refaites."""
    base = Path(workspace)
    images = images_du_workspace(base)
    if not images:
        return ""
    decrire = decrire or _eyes
    cache = _lire_cache(base)
    contexte = f"L'image accompagne cette demande :\n{demande[:1500]}"
    lignes = [f"{len(images)} image(s) dans le workspace. Elles sont à utiliser dans le résultat, par leur chemin "
              "relatif. Le modèle qui exécute la tâche ne lit pas les images : ces descriptions tiennent lieu de "
              "vue — ne les ouvre pas, ne les convertis pas (base64…)."]
    modifie, muet = False, ""
    for img in images:
        rel = img.relative_to(base).as_posix()
        cle = _empreinte(img)
        entree = cache.get(rel)
        if muet and (not entree or entree.get("cle") != cle or not entree.get("description")):
            # m11 du 2026-11-13 : Eyes, sur une instance dégénérée, a laissé expirer les 12 images, 240 s chacune. Après un
            # silence, les suivantes ne sont pas demandées ; rien n'est mis en cache, un rôle suivant redemandera.
            entree = {"description": "", "raison": f"non demandée, l'image précédente est restée sans réponse ({muet})"}
        elif not entree or entree.get("cle") != cle or not entree.get("description"):
            texte, info = await decrire(img, PROMPT_IMAGE, contexte)
            if not texte and "pas répondu" in info:
                muet = info
            entree = {"cle": cle, "description": texte, "modele": info if texte else "",
                      "raison": "" if texte else info}
            cache[rel] = entree
            modifie = True
        lignes += ["", f"### `{rel}` ({img.stat().st_size / 1024:.0f} Ko)",
                   (f"Description (Hermes Eyes, {entree['modele']}) : {entree['description']}"
                    if entree.get("description") else f"Pas de description : {entree.get('raison') or 'inconnue'}.")]
    if modifie:
        _ecrire_cache(base, cache)
    return "\n".join(lignes)


PROMPT_BANDEAU = (
    "Give the bounding box of the website's top navigation bar (or page header) as [x1, y1, x2, y2], "
    "coordinates normalized between 0 and 1000. If there is none, answer: none.")
#: Un bandeau de navigation est une barre : au-delà de cette part de la hauteur de la capture, c'est autre chose.
BANDEAU_TROP_HAUT = 0.40


async def _perception(chemin: Path, prompt: str, contexte: str) -> tuple[str, str]:
    """Le rôle `perception` (WeVisOne : boîtes et comptages, `routing.perception` retombe sur `vision`) par le même
    chemin et le même bail que Hermes Eyes. Il **mesure** ; il ne rend aucun verdict (essai du 2026-11-01 : en
    rapporteur d'interface il répondait une phrase et aucun verdict, la revue tombait en `verdict_invalide`)."""
    from backend.runs.pieces_jointes import ImageDeposee, _decrire_une

    image = ImageDeposee(chemin_relatif=chemin.name, chemin_absolu=chemin, format=chemin.suffix[1:],
                         largeur=0, hauteur=0, octets=chemin.stat().st_size)
    await _decrire_une(image, contexte, prompt, tache="perception")
    return (image.description or "", image.modele) if image.description else ("", image.raison or "sans raison")


def lire_boite(texte: str) -> Optional[tuple[float, float, float, float]]:
    """`[x1, y1, x2, y2]` normalisé 0-1000 → fractions 0-1 de la capture ; `None` si illisible ou incohérent."""
    import re

    nombres = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", texte or "")][:4]
    if len(nombres) < 4 or any(n < 0 or n > 1000 for n in nombres):
        return None
    x1, y1, x2, y2 = (n / 1000 for n in nombres)
    return (x1, y1, x2, y2) if x2 > x1 and y2 > y1 else None


async def percevoir_rendu(workspace: str | Path, captures: list[dict], *, percevoir: Descripteur | None = None) -> str:
    """Où est le bandeau de navigation sur la première capture de chaque vue, d'après le modèle de perception.
    Un fait chiffré, jamais un verdict : la revue d'interface le lit avec les mesures exactes du navigateur.
    Une perception manquée est **dite**, pas inventée."""
    percevoir = percevoir or _perception
    lignes: list[str] = []
    vues: set[str] = set()
    for c in captures:
        if c.get("vue") in vues or c.get("y"):
            continue
        vues.add(c.get("vue"))
        texte, info = await percevoir(Path(c["fichier"]), PROMPT_BANDEAU, "Capture d'un site web fraîchement construit.")
        nom = f"{c['vue']} {c['largeur']} px (`{Path(c['fichier']).name}`)"
        if not texte:
            lignes.append(f"- {nom} : perception indisponible ({info}).")
        elif texte.strip().lower().startswith("none"):
            lignes.append(f"- {nom} : aucun bandeau de navigation perçu.")
        else:
            boite = lire_boite(texte)
            if boite is None:
                lignes.append(f"- {nom} : réponse de perception illisible (« {texte.strip()[:60]} »).")
                continue
            l, h = boite[2] - boite[0], boite[3] - boite[1]
            alerte = (f" **Le bandeau occupe plus de {BANDEAU_TROP_HAUT:.0%} de la hauteur : ce n'est pas une barre.**"
                      if h > BANDEAU_TROP_HAUT else "")
            lignes.append(f"- {nom} : bandeau perçu sur {l:.0%} de la largeur et {h:.0%} de la hauteur.{alerte}")
    if not lignes:
        return ""
    return ("### Perception (modèle de perception, boîtes 0-1000 ; une estimation, à recouper avec les mesures du navigateur)\n"
            + "\n".join(lignes))


async def decrire_rendu(workspace: str | Path, touches: Iterable[str], demande: str, *,
                        capturer: Callable[[str, Iterable[str]], Optional[dict]] | None = None,
                        decrire: Descripteur | None = None,
                        percevoir: Descripteur | None = None) -> dict:
    """Le site touché, photographié puis décrit. Rend `{"texte", "captures", "ran", "raison"}` ;
    `texte` est vide quand il n'y a pas de page ou que Chromium manque (et `raison` le dit).
    La perception ne tourne qu'en production (`decrire` non injecté) ou si `percevoir` est fourni."""
    if capturer is None:
        from backend.mission import site_statique

        capturer = site_statique.capturer
    # Chromium synchrone : dans un fil, la boucle du backend continue de servir.
    prises = await asyncio.to_thread(capturer, str(workspace), list(touches))
    if not prises:
        return {"texte": "", "captures": [], "ran": False, "raison": "aucune page touchée"}
    if not prises.get("ran"):
        raison = prises.get("reason") or "Chromium indisponible"
        return {"texte": f"Le rendu n'a pas pu être photographié ({raison}). Ne juge pas ce que tu n'as pas vu.",
                "captures": [], "ran": False, "raison": raison}
    avec_perception = decrire is None or percevoir is not None
    decrire = decrire or _eyes
    base = Path(workspace)
    lignes = ["La page a été ouverte dans Chromium (réseau coupé) puis photographiée ; chaque capture est décrite "
              "par Hermes Eyes. Ce sont des faits mesurés sur le résultat réel, pas le récit du constructeur."]
    captures = []
    for c in prises["captures"]:
        vue = (f"{c['vue']} {c['largeur']} px, position {c['y']}/{c['page_hauteur']} px de la page "
               f"`{c['page']}`")
        texte, info = await decrire(Path(c["fichier"]), PROMPT_RENDU.format(vue=vue),
                                    f"Capture du rendu de la demande :\n{demande[:800]}")
        rel = Path(c["fichier"]).relative_to(base).as_posix()
        captures.append({"fichier": rel, "vue": c["vue"], "decrite": bool(texte)})
        lignes += ["", f"### {vue} (`{rel}`)",
                   texte or f"Pas de description : {info}."]
    if avec_perception:
        try:
            perception = await percevoir_rendu(base, prises["captures"], percevoir=percevoir)
        except Exception:  # noqa: BLE001 — une perception qui plante ne prive pas la revue de ses captures
            logger.warning("perception du rendu impossible", exc_info=True)
            perception = ""
        if perception:
            lignes += ["", perception]
    bloc = formater_mesures(prises.get("mesures") or [])
    if bloc:
        lignes += ["", bloc]
    return {"texte": "\n".join(lignes), "captures": captures, "ran": True, "raison": "",
            "mesures": prises.get("mesures") or []}


_COMPARABLES = (("contrastes_faibles", "textes sous le contraste WCAG"), ("images_cassees", "images cassées"),
                ("images_sans_alt", "images sans alt"), ("boutons_sans_nom", "boutons sans nom"),
                ("cibles_tactiles_petites", "cibles tactiles < 24 px"), ("h1", "titres h1"))


def comparer_mesures(avant: list[dict], apres: list[dict]) -> str:
    """Ce que la réparation a changé, en chiffres : le relecteur de suivi juge l'évolution, pas une page qu'il croit
    découvrir. Vide s'il n'y avait rien à comparer ; seuls les écarts de valeur sont listés."""
    anciennes = {(m.get("page"), m.get("vue")): m for m in avant or []}
    lignes = []
    for m in apres or []:
        old = anciennes.get((m.get("page"), m.get("vue")))
        if not old:
            continue
        deltas = [f"{nom} {old.get(cle, 0)} → {m.get(cle, 0)}" for cle, nom in _COMPARABLES
                  if old.get(cle, 0) != m.get(cle, 0)]
        if bool(old.get("debordement_horizontal")) != bool(m.get("debordement_horizontal")):
            deltas.append("débordement horizontal " + ("résolu" if old.get("debordement_horizontal") else "apparu"))
        if deltas:
            lignes.append(f"- {m['page']} ({m['vue']}) : " + "; ".join(deltas))
    if not lignes:
        return ""
    return "### Évolution depuis le cycle précédent (mesures du navigateur)\n" + "\n".join(lignes)


def formater_mesures(mesures: list[dict]) -> str:
    """Les mesures du navigateur, en faits chiffrés pour les revues : exactes, là où une description d'image estime.
    Seuls les écarts sont détaillés ; une mesure conforme tient en une ligne."""
    if not mesures:
        return ""
    lignes = ["### Mesures du navigateur (exactes, prises dans la page ouverte)"]
    for m in mesures:
        ecarts = []
        if m.get("debordement_horizontal"):
            sources = ", ".join(f"`{e['element']}` {e['largeur']} px" for e in m.get("elements_debordants") or [])
            ecarts.append(f"débordement horizontal (contenu {m.get('largeur_contenu')} px pour {m.get('largeur')} px"
                          + (f", à la source : {sources}" if sources else "") + ")")
        if m.get("images_cassees"):
            ecarts.append(f"{m['images_cassees']} image(s) cassée(s) sur {m.get('images')}")
        if m.get("contrastes_faibles"):
            ex = ", ".join(f"« {e['texte']} » {e['ratio']}:1" for e in m.get("exemples_contraste") or [])
            ecarts.append(f"{m['contrastes_faibles']} texte(s) sous le contraste WCAG sur {m.get('textes_mesures')} mesurés ({ex})")
        if m.get("police_min_px") and m["police_min_px"] < 12:
            ecarts.append(f"police minimale {m['police_min_px']:.0f} px")
        if m.get("images_sans_alt"):
            ecarts.append(f"{m['images_sans_alt']} image(s) sans attribut alt")
        if m.get("boutons_sans_nom"):
            ecarts.append(f"{m['boutons_sans_nom']} bouton(s)/lien(s) sans nom accessible")
        if m.get("h1") != 1:
            ecarts.append(f"{m.get('h1')} titre(s) h1 (un seul attendu)")
        if not m.get("langue"):
            ecarts.append("attribut lang absent")
        if not m.get("viewport"):
            ecarts.append("balise meta viewport absente")
        for b in m.get("bandeaux_envahissants") or []:
            ecarts.append(f"bandeau fixe `{b['balise']}` de {b['largeur']}×{b['hauteur']} px sur une fenêtre de "
                          f"{b['fenetre']} px de haut : ce n'est pas une barre, il masque la page")
        if m.get("vue") == "mobile" and m.get("cibles_tactiles_petites"):
            ecarts.append(f"{m['cibles_tactiles_petites']} cible(s) tactile(s) sous 24 px")
        tete = f"- {m.get('page')} ({m.get('vue')} {m.get('largeur')} px) : "
        lignes.append(tete + ("; ".join(ecarts) if ecarts else "aucun écart mesuré"))
    return "\n".join(lignes)
