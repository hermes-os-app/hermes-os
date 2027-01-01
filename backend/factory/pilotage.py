"""Ce que l'opérateur décide d'un travail, avant, pendant et après (2026-12-24, vingt propositions acceptées).

Constat de départ, lu dans la base : 80 travaux, tous des essais, aucun projet réel. Un plan qu'on ne voyait pas, des accords demandés
une fois le travail fini (95 min d'attente pour l'un), aucune façon de reprendre un résultat sans tout réexpliquer.

Rien ici n'appelle un modèle ni ne choisit à la place de l'agent : on montre, on demande, on transmet.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from backend.factory.etats import TERMINAUX, Etat

#: Dans `changements`, ce qui vit tout le travail : l'étape de construction réécrit le reste.
CLES_DURABLES = ("origine", "options", "plan_valide", "accords_plan", "suite_de", "jumeau", "remarques", "socle")
PLANS = ("jamais", "questions", "toujours")
#: Ce qu'on peut accorder dès le plan. Ni l'accès, ni le déploiement, ni le schéma : ceux-là se jugent sur le code écrit.
ACCORDABLES = ("dependance",)
_verrou = threading.RLock()


def _ch(t: dict) -> dict[str, Any]:
    return dict(t.get("changements") or {})


def options(t: dict) -> dict[str, Any]:
    return dict(_ch(t).get("options") or {})


def rapide(t: dict) -> bool:
    return bool(options(t).get("rapide"))


def court(t: dict) -> bool:
    """Le parcours court, choisi par l'opérateur : cadrer, construire, une relecture. Le mode rapide, plus court encore, l'emporte."""
    return bool(options(t).get("court")) and not rapide(t)


# ── Le plan, avant le code ───────────────────────────────────────────────


def plan_valide(t: dict) -> bool:
    return bool(_ch(t).get("plan_valide"))


def questions(t: dict) -> list[str]:
    """Ce que la spécification laisse à trancher. Elle l'écrivait déjà ; personne ne le montrait avant la fin."""
    from backend.factory.porte_qualite import decisions_produit_ouvertes

    return decisions_produit_ouvertes(t.get("specification") or "")[:5]


def arret_avant_le_code(t: dict) -> Optional[tuple[str, str]]:
    if plan_valide(t) or rapide(t):
        return None
    mode, ouvertes = options(t).get("plan") or "jamais", questions(t)
    if mode == "toujours":
        return "plan_a_valider", f"{len(t.get('plan') or [])} tâche(s), {len(t.get('criteres') or [])} critère(s)" + (
            f", {len(ouvertes)} question(s)" if ouvertes else "")
    if mode == "questions" and ouvertes:
        return "questions", " ; ".join(ouvertes)
    return None


def accordes(t: dict) -> tuple[str, ...]:
    if not plan_valide(t):
        return ()
    # Le plan validé porte aussi les choix produit que la spécification posait : ils ne se redemandent pas à la fin.
    return ("decision_produit", *(a for a in _ch(t).get("accords_plan") or () if a in ACCORDABLES))


def valider_plan(store: Any, tid: str, *, reponses: str = "", taches: Optional[list[dict]] = None,
                 criteres: Optional[list[str]] = None, accords: Optional[list[str]] = None, remontrer: bool = False) -> dict[str, Any]:
    """Valide le plan, éventuellement corrigé. Une réponse change ce qui est demandé : la spécification est réécrite avec elle."""
    t = store.lire(tid)
    if t["statut"] != Etat.PAUSED.value or t["raison_blocage"] not in ("plan_a_valider", "questions"):
        raise ValueError("ce travail n'attend pas la validation d'un plan")
    ch, champs = _ch(t), {}
    if taches is not None:
        champs["plan"] = _plan_corrige(t["plan"], taches)
    if criteres is not None:
        propres = [c.strip() for c in criteres if c.strip()]
        if not propres:
            raise ValueError("garde au moins un critère : c'est lui qui dit quand le travail est fini")
        champs["criteres"] = propres
    ch["accords_plan"] = [a for a in accords or () if a in ACCORDABLES]
    vers, raison = Etat.SPECIFIED, "plan_valide"
    if reponses.strip():
        champs["contraintes"] = [*t["contraintes"], f"Réponse de l'opérateur aux questions du plan : {reponses.strip()[:4000]}"]
        vers, raison = Etat.TRIAGED, "reponses"
        champs["plan"] = []
        if remontrer:
            ch["options"] = {**(ch.get("options") or {}), "plan": "toujours"}
    ch["plan_valide"] = not (reponses.strip() and remontrer)
    if ch.get("h1"):
        ch["h1"] = {**ch["h1"], "depart": None}  # le temps où il attendait n'est pas du travail
    store.mettre_a_jour(tid, changements=ch, **champs)
    t, _ = store.transitionner(tid, vers, raison=raison, detail=reponses.strip()[:500])
    return t


def _plan_corrige(plan: list[dict], voulu: list[dict]) -> list[dict]:
    """Titres, objectifs, ordre et suppressions viennent de l'opérateur ; livrables et contrôles restent ceux du planificateur."""
    connues = {x["id"]: x for x in plan or []}
    sortie: list[dict] = []
    for n, v in enumerate(voulu[:12], 1):
        titre = str(v.get("titre") or "").strip()[:200]
        if not titre:
            continue
        base = connues.get(str(v.get("id") or "")) or {"id": f"o{n}", "depend_de": [], "livrables": [], "validation": ""}
        sortie.append({**base, "titre": titre, "objectif": str(v.get("objectif") or base.get("objectif") or titre).strip()[:4000]})
    if not sortie:
        raise ValueError("garde au moins une tâche")
    gardees = {x["id"] for x in sortie}
    return [{**x, "depend_de": [d for d in x.get("depend_de") or [] if d in gardees]} for x in sortie]


# ── Pendant : parler au travail ──────────────────────────────────────────


async def dire(store: Any, tid: str, texte: str) -> dict[str, Any]:
    """La consigne entre dans le tour en cours si l'agent peut la recevoir, et dans tous les tours suivants dans tous les cas."""
    texte = texte.strip()[:4000]
    if not texte:
        raise ValueError("message vide")
    t = store.lire(tid)
    if Etat(t["statut"]) in TERMINAUX:
        raise ValueError("ce travail est fini : demande une suite")
    store.mettre_a_jour(tid, contraintes=[*t["contraintes"], f"Consigne de l'opérateur en cours de travail : {texte}"])
    recue = False
    try:
        from backend.ral.adapters.sessions_de_mission import registre

        reg = registre()
        for s in await reg.sessions_actives():
            if s["cle"].startswith(f"travail:{tid}:") and await reg.orienter(s["cle"], f"Consigne de l'opérateur : {texte}"):
                recue = True
    except Exception:  # noqa: BLE001 — elle vaudra dès l'étape suivante
        pass
    return {"recue": recue, "quand": "tout de suite" if recue else "à la prochaine étape"}


# ── Après : commenter, continuer ─────────────────────────────────────────


def remarques_en_texte(commentaires: list[dict[str, Any]]) -> list[str]:
    sortie = []
    for c in commentaires[:40]:
        texte = " ".join(str(c.get("texte") or "").split())[:1000]
        if not texte:
            continue
        ou = str(c.get("fichier") or "").strip()[:300]
        ligne = f":{int(c['ligne'])}" if str(c.get("ligne") or "").isdigit() else ""
        extrait = str(c.get("extrait") or "").strip()[:200]
        sortie.append((f"{ou}{ligne} — " if ou else "") + texte + (f" (ligne visée : `{extrait}`)" if extrait else ""))
    return sortie


def renvoyer_avec_remarques(store: Any, tid: str, remarques: list[str]) -> dict[str, Any]:
    """Un travail qui attend l'accord repart en réparation avec les remarques, et rien d'autre à refaire."""
    t = store.lire(tid)
    ch = _ch(t)
    ch["remarques"] = [*(ch.get("remarques") or []), *remarques]
    ch["echec"] = "remarques de l'opérateur, à traiter toutes et elles seules : " + " ; ".join(remarques)
    if ch.get("h1"):
        ch["h1"] = {**ch["h1"], "depart": None}
    # Ses remarques ne consomment pas les reprises de la Factory : elles en ouvrent une.
    store.mettre_a_jour(tid, changements=ch, reprises=min(t["reprises"], max(0, t["max_reprises"] - 1)))
    t, _ = store.transitionner(tid, Etat.NEEDS_REPAIR, raison="remarques_operateur", detail=" ; ".join(remarques)[:500])
    return t


def contexte_de_suite(t: dict) -> list[str]:
    """Ce qu'une suite doit savoir du travail d'avant, en faits."""
    from backend.factory.porte_qualite import chemins_modifies

    fichiers = chemins_modifies(_ch(t).get("verification"))
    lignes = [f"Suite du travail « {t['titre']} », déjà livré dans ce dossier : garde ce qui marche, ne refais pas ce qui n'est pas demandé.",
              "Demande d'origine, pour contexte seulement : " + " ".join(t["demande"].split())[:1200]]
    if fichiers:
        lignes.append("Fichiers écrits alors : " + ", ".join(fichiers[:30]))
    return lignes


# ── La confiance et le bilan ─────────────────────────────────────────────


def confiance(t: dict) -> dict[str, Any]:
    """Des contrôles passés sur des contrôles faits. Jamais l'avis d'un modèle sur son propre travail, jamais un pourcentage inventé."""
    decision, ch = t.get("decision") or {}, _ch(t)
    faits = [{"nom": c.get("nom") or c.get("cle") or "", "ok": bool(c.get("ok")), "detail": c.get("detail") or ""}
             for c in decision.get("conditions") or []]
    if not faits:
        return {"niveau": "non jugé", "passes": 0, "sur": 0, "manques": []}
    acceptation = ((ch.get("acceptation") or {}).get("dernier") or {})
    faits.append({"nom": "tests d'acceptation", "ok": bool(acceptation.get("passed")),
                  "detail": "" if acceptation else "aucun test écrit pour ce travail"})
    passes = sum(f["ok"] for f in faits)
    manques = [f["nom"] + (f" : {f['detail']}" if f["detail"] else "") for f in faits if not f["ok"]]
    reserves = [str(e) for e in decision.get("escalade") or [] if str(e).startswith(("reserve", "validations"))]
    niveau = "haute" if not manques and not reserves else "moyenne" if len(manques) + len(reserves) <= 2 else "basse"
    return {"niveau": niveau, "passes": passes, "sur": len(faits), "manques": [*manques, *reserves][:6]}


def remplacements(interventions: list[dict]) -> list[dict[str, str]]:
    """Les étapes servies par un autre modèle que celui attendu. Le 2026-12-31, Bonsai a relu une interface à la place du modèle choisi,
    et rien dans le résultat ne le disait. Les travaux d'avant n'ont pas noté le modèle attendu : rien n'en est déduit."""
    vus: dict[tuple[str, str, str], dict[str, str]] = {}
    for e in interventions:
        c = e.get("contexte") or {}
        attendu, servi = str(c.get("modele_attendu") or ""), str(e.get("modele") or "")
        if attendu and servi and attendu not in servi.split(", "):
            vus.setdefault((e["role"], attendu, servi), {"role": e["role"], "attendu": attendu, "servi": servi,
                                                         "raison": str(c.get("refus_modele") or "")[:200]})
    return list(vus.values())


def bilan(t: dict) -> dict[str, str]:
    """Cinq lignes : fait, testé, non vérifié, à décider, ensuite. Lues dans la base, comme le rapport."""
    from backend.factory.porte_qualite import chemins_modifies

    ch, c = _ch(t), confiance(t)
    chemins = chemins_modifies(ch.get("verification"))
    acc = (ch.get("acceptation") or {}).get("dernier") or {}
    statut, escalade = t["statut"], [str(e) for e in (t.get("decision") or {}).get("escalade") or []]
    ouvertes = questions(t) if statut == Etat.PAUSED.value else []
    return {
        "fait": f"{len(chemins)} fichier(s) : " + ", ".join(chemins[:4]) + (" …" if len(chemins) > 4 else "") if chemins else "aucun fichier modifié",
        "teste": "tests d'acceptation verts" if acc.get("passed") else "tests d'acceptation rouges" if acc else
                 {"verifiee": "vérification du projet verte"}.get(ch.get("qualite") or "", "aucun test exécuté"),
        "non_verifie": " ; ".join(c["manques"])[:300] or ("rien de connu" if c["sur"] else "le travail n'a pas été jugé"),
        "a_decider": " ; ".join(ouvertes or (escalade if statut == Etat.WAITING_APPROVAL.value else []))[:300]
                     or (t.get("detail_blocage") or "")[:300] or "rien",
        "ensuite": {"COMPLETED": "regarder le résultat, puis fusionner ou commenter", "WAITING_APPROVAL": "accorder, ou commenter",
                    "BLOCKED": "répondre pour débloquer", "PAUSED": "valider le plan ou reprendre",
                    "CANCELLED": "rien"}.get(statut, "il continue"),
    }


# ── La fiche d'un projet ─────────────────────────────────────────────────

FICHE_MAX = 4000


def _fichier(nom: str) -> Path:
    from backend.core import etat

    return etat.racine() / "factory" / nom


def _lire_json(nom: str, defaut: Any) -> Any:
    try:
        return json.loads(_fichier(nom).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaut


def _ecrire_json(nom: str, valeur: Any) -> None:
    f = _fichier(nom)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f".{f.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(valeur, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def fiche(projet_id: str) -> dict[str, Any]:
    from backend.factory import memoire

    f = _lire_json("fiches.json", {}).get(projet_id) or {}
    return {"projet_id": projet_id, "texte": f.get("texte", ""), "maj": f.get("maj"), "refus": memoire.retours(projet_id)[-10:]}


def ecrire_fiche(projet_id: str, texte: str) -> dict[str, Any]:
    with _verrou:
        toutes = _lire_json("fiches.json", {})
        toutes[projet_id] = {"texte": texte.strip()[:FICHE_MAX], "maj": time.time()}
        _ecrire_json("fiches.json", toutes)
    return fiche(projet_id)


def avec_la_fiche(projet_id: str, conventions: str) -> str:
    """La fiche de l'opérateur prime sur ce que le dépôt dit de lui-même."""
    texte = (_lire_json("fiches.json", {}).get(projet_id or "") or {}).get("texte") or ""
    return "\n\n".join(x for x in (f"(fiche du projet, écrite par l'opérateur : elle prime)\n{texte}" if texte else "", conventions) if x)


# ── Les travaux programmés ───────────────────────────────────────────────

_HEURE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def programmations() -> list[dict[str, Any]]:
    return _lire_json("programmations.json", [])


def programmer(*, titre: str, demande: str, projet_id: str, heure: str, jours: list[int], rapide: bool = False) -> dict[str, Any]:
    if not titre.strip() or not demande.strip():
        raise ValueError("donne un titre et une demande")
    if not _HEURE.match(heure):
        raise ValueError("heure attendue : HH:MM")
    propres = sorted({int(j) for j in jours if 0 <= int(j) <= 6})
    if not propres:
        raise ValueError("choisis au moins un jour")
    p = {"id": f"prog_{uuid.uuid4().hex[:8]}", "titre": titre.strip()[:200], "demande": demande.strip()[:20000], "projet_id": projet_id,
         "heure": heure, "jours": propres, "rapide": bool(rapide), "actif": True, "dernier": "", "travail": "", "raison": ""}
    with _verrou:
        _ecrire_json("programmations.json", [*programmations(), p])
    return p


def modifier_programmation(pid: str, **champs: Any) -> dict[str, Any]:
    with _verrou:
        toutes = programmations()
        p = next((x for x in toutes if x["id"] == pid), None)
        if p is None:
            raise LookupError(pid)
        p.update({k: v for k, v in champs.items() if k in ("actif", "dernier", "travail", "raison")})
        _ecrire_json("programmations.json", toutes)
    return p


def supprimer_programmation(pid: str) -> bool:
    with _verrou:
        toutes = programmations()
        reste = [x for x in toutes if x["id"] != pid]
        _ecrire_json("programmations.json", reste)
    return len(reste) < len(toutes)


#: Une machine éteinte à l'heure dite rattrape dans l'heure ; au-delà, le travail tomberait en pleine journée.
RATTRAPAGE_MIN = 60


def dues(maintenant: datetime) -> list[dict[str, Any]]:
    jour, minute = maintenant.strftime("%Y-%m-%d"), maintenant.hour * 60 + maintenant.minute
    sortie = []
    for p in programmations():
        h, m = map(int, p["heure"].split(":"))
        if p["actif"] and maintenant.weekday() in p["jours"] and p["dernier"] != jour and 0 <= minute - (h * 60 + m) < RATTRAPAGE_MIN:
            sortie.append(p)
    return sortie
