"""Les règles de l'opérateur « avant une action » (2026-12-27).

Les automatismes réagissent à ce qui vient d'arriver ; rien ne permettait de dire « avant de toucher à ce dossier, demande-moi »
ou « avant une commande docker, rappelle-toi ceci ». Une règle retient ou rappelle, elle n'autorise jamais : ce qu'Aegis refuse
reste refusé, règle ou pas. Seul l'écran en écrit : l'agent n'a aucun outil pour les lire, les changer ni les retirer."""
from __future__ import annotations

import hashlib
import json
import threading
import time
import unicodedata
import uuid
from typing import Any, Optional

from backend.core import etat

REGLES_MAX = 40
SESSIONS_RAPPELEES_MAX = 500
DEMANDER, REFUSER, RAPPELER = "demander", "refuser", "rappeler"

_COMMANDES = frozenset({"terminal", "process", "execute_code"})
_ECRITURES = frozenset({"write_file", "patch", "edit_file", "create_file", "str_replace", "apply_patch", "files_append", "files_apply", "files_copy",
                        "files_delete", "files_mkdir", "files_move", "write_document"})
_WEB = frozenset({"web_search", "web_extract", "research_query", "browser_navigate"})

#: identifiant → phrase de l'écran.
AVANT: dict[str, str] = {
    "commande": "lancer une commande", "fichier": "écrire ou déplacer un fichier", "action": "agir dans Hermes OS",
    "web": "aller sur internet", "tout": "n'importe quelle action",
}
ALORS: dict[str, str] = {DEMANDER: "demander mon accord", REFUSER: "refuser", RAPPELER: "se rappeler une consigne"}

_verrou = threading.Lock()
_rappelees: dict[tuple[str, str], float] = {}


class RegleRefusee(ValueError):
    """Dit à l'opérateur tel quel."""


def _fichier():
    return etat.chemin("automatismes", "avant.json")


def _lire() -> list[dict[str, Any]]:
    try:
        d = json.loads(_fichier().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    return d if isinstance(d, list) else []


def _ecrire(regles: list[dict[str, Any]]) -> None:
    f = _fichier()
    f.parent.mkdir(parents=True, exist_ok=True)
    t = f.with_suffix(".tmp")
    t.write_text(json.dumps(regles, ensure_ascii=False, indent=1), encoding="utf-8")
    t.replace(f)


def phrase(r: dict[str, Any]) -> str:
    quoi = AVANT[r["avant"]] + (f" (contenant « {r['contient']} »)" if r["contient"] else "")
    return f"Avant de {quoi}, {ALORS[r['alors']]}." if r["avant"] != "tout" else f"Avant {quoi}, {ALORS[r['alors']]}."


def lister() -> list[dict[str, Any]]:
    return [{**r, "phrase": phrase(r)} for r in _lire()]


def vue() -> dict[str, Any]:
    return {"regles": lister(), "avant": [{"id": i, "phrase": p} for i, p in AVANT.items()], "alors": [{"id": i, "phrase": p} for i, p in ALORS.items()]}


def ajouter(v: dict[str, Any]) -> dict[str, Any]:
    avant, alors = str(v.get("avant") or ""), str(v.get("alors") or "")
    contient, texte = str(v.get("contient") or "").strip()[:120], str(v.get("texte") or "").strip()[:500]
    if avant not in AVANT:
        raise RegleRefusee("choisis l'action concernée")
    if alors not in ALORS:
        raise RegleRefusee("choisis ce que Hermes doit faire")
    if avant == "tout" and not contient:
        raise RegleRefusee("écris un mot à reconnaître : sans lui, chaque lecture serait retenue")
    if alors == RAPPELER and not texte:
        raise RegleRefusee("écris la consigne à rappeler")
    r = {"id": uuid.uuid4().hex[:10], "avant": avant, "contient": contient, "alors": alors, "texte": texte, "active": True, "cree_le": time.time(),
         "passages": 0, "dernier": None}
    with _verrou:
        regles = _lire()
        if len(regles) >= REGLES_MAX:
            raise RegleRefusee(f"{REGLES_MAX} règles au plus : retires-en une d'abord")
        _ecrire([*regles, r])
    return r


def _changer(id_: str, **champs: Any) -> None:
    with _verrou:
        regles = _lire()
        r = next((x for x in regles if x["id"] == id_), None)
        if r is None:
            raise KeyError(id_)
        r.update(champs)
        _ecrire(regles)


def basculer(id_: str, active: bool) -> None:
    _changer(id_, active=active)


def retirer(id_: str) -> None:
    with _verrou:
        regles = _lire()
        if not any(x["id"] == id_ for x in regles):
            raise KeyError(id_)
        _ecrire([x for x in regles if x["id"] != id_])


# ── Avant chaque outil ──────────────────────────────────────────────


def _plat(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte.lower()) if not unicodedata.combining(c))


def genre_de(outil: str) -> str:
    nom = outil.removeprefix("mcp__hermes_ollama__")
    if nom in _COMMANDES:
        return "commande"
    if nom in _ECRITURES:
        return "fichier"
    if nom in _WEB:
        return "web"
    return "action" if nom == "cockpit_do" else ""


def _ce_que_fait(genre: str, outil: str, args: dict[str, Any]) -> str:
    """Le texte où chercher le mot de la règle : la commande, le chemin, l'action. Jamais le contenu d'un fichier écrit : une règle
    sur « docker » ne doit pas retenir une page qui en parle."""
    if genre == "fichier":
        vus = [str(args.get(k) or "") for k in ("path", "file_path", "src", "dst", "source", "destination", "target")]
        vus += [l.split(":", 1)[-1] for l in str(args.get("patch") or "").splitlines() if l.startswith("*** ")]
        return " ".join(x.strip() for x in vus if x.strip())
    if genre == "commande":
        return str(args.get("command") or args.get("cmd") or args.get("code") or "")
    if genre == "action":
        p = args.get("params")
        p = {k: v for k, v in p.items() if k not in ("contenu", "ancien", "nouveau", "html")} if isinstance(p, dict) else p
        return f"{args.get('action') or ''} {json.dumps(p, ensure_ascii=False, default=str) if p else ''}".strip()
    return f"{outil} {json.dumps(args, ensure_ascii=False, default=str)}"


def regle_pour(outil: str, args: dict[str, Any]) -> tuple[Optional[dict[str, Any]], str]:
    """La règle la plus stricte qui vise cet appel (refuser, puis demander, puis rappeler), et ce qu'il fait."""
    genre = genre_de(outil)
    fait = _ce_que_fait(genre, outil, args)
    plat = _plat(fait)
    visees = [r for r in _lire() if r["active"] and r["avant"] in (genre, "tout") and _plat(r["contient"]) in plat]
    return min(visees, key=lambda r: (REFUSER, DEMANDER, RAPPELER).index(r["alors"]), default=None), fait


def examiner(outil: str, args: dict[str, Any], session_id: str) -> dict[str, Any]:
    """`{verdict: allow|deny|attendre, raison, approval_id}` pour un appel d'outil, avant qu'il ait lieu."""
    r, fait = regle_pour(outil, args)
    if r is None:
        return {"verdict": "allow"}
    if r["alors"] == RAPPELER:
        cle = (session_id, r["id"])
        if cle in _rappelees:
            return {"verdict": "allow"}
        if len(_rappelees) >= SESSIONS_RAPPELEES_MAX:
            _rappelees.clear()
        _rappelees[cle] = time.time()
        _noter(r)
        return {"verdict": "deny", "raison": f"PAS UN REFUS : un rappel, une seule fois : refais ton appel à l'identique, tout de suite, il passera. L'opérateur veut "
                                             f"que tu suives cette consigne, dans l'appel ou dans ta réponse : « {r['texte']} »."}
    if r["alors"] == REFUSER:
        _noter(r)
        return {"verdict": "deny", "raison": "refusé par une règle de l'opérateur" + (f" : {r['texte']}" if r["texte"] else "")
                + ". N'essaie pas d'obtenir la même chose autrement, dis-le-lui."}
    from backend.security.porte_execution import accord_ou_demande

    # `fait` peut être long : l'empreinte porte l'appel exact, la carte n'en montre que le début.
    cle = hashlib.sha256(json.dumps([session_id, outil, args], sort_keys=True, default=str).encode()).hexdigest()[:24]
    p = accord_ou_demande(cle=cle, genre="regle", action_type="regle_operateur", cible=None, description=f"{AVANT[r['avant']]} : {fait[:300]}",
                          raison=r["texte"] or phrase(r))
    if p.ouverte:
        return {"verdict": "allow"}
    if p.issue != "en_attente":
        return {"verdict": "deny", "raison": p.raison}
    _noter(r)
    return {"verdict": "attendre", "approval_id": p.approbation_id, "raison": p.raison, "fait": fait[:300]}


def _noter(r: dict[str, Any]) -> None:
    try:
        _changer(r["id"], passages=int(r.get("passages") or 0) + 1, dernier=time.time())
    except (KeyError, OSError):
        pass
