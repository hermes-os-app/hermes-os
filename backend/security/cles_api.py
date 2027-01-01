"""Les clés d'API des fournisseurs cloud, saisies depuis l'interface (§9.4).

## Où elles vivent : chez Hermes Agent, pas chez Hermes OS

Décision de l'opérateur (2026-09-29) : tous les fournisseurs passent par
Hermes Agent, qui les gère nativement. L'agent lit ses clés dans
`$HERMES_HOME/.env` (`~/.hermes/.env`) au démarrage de chaque processus
(`load_hermes_dotenv`, qui écrase les exports du shell). C'est donc là
qu'on les écrit — le seul endroit où l'agent les cherche, et un fichier
déjà en `0600`.

Ce qui en découle, et qui est voulu :

* **Le processus de Hermes OS ne les porte jamais dans son environnement.**
  `os.environ` est hérité par chaque sous-processus que le backend lance —
  serveurs de modèles, bancs, convertisseurs. La leçon des harnais de banc
  (§9.3) est qu'une clé posée là finit chez un enfant qui n'en avait pas
  besoin. Ici, seul l'agent la lit, dans son propre fichier.
* **Les lanceurs d'agent n'ont rien à transmettre.** `environnement_minimal`
  garde sa liste blanche sans un nom de clé de plus.

## Écriture seule

Aucune route ne rend une clé. L'état dit « configurée » et le verdict de
la dernière vérification, avec l'empreinte (12 caractères de SHA-256) de
la clé vérifiée — de quoi savoir si le verdict porte encore sur la clé en
place quand quelqu'un a édité le fichier à la main, sans rien révéler
d'une valeur de cette entropie.

## Pourquoi un catalogue fermé

Le nom de la variable écrite vient d'ici, jamais du client. Une route qui
accepterait un nom de variable arbitraire permettrait d'écrire
`HERMES_MANAGED_DIR` ou `PYTHONPATH` dans le fichier que l'agent charge en
écrasant son environnement — désarmer la politique gouvernée depuis une
page web munie du jeton.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Optional

from backend.core.ecriture_atomique import ecrire_texte

logger = logging.getLogger("hermes_os.security.cles_api")


@dataclass(frozen=True)
class Service:
    """Un fournisseur dont l'opérateur peut saisir la clé."""

    identifiant: str
    nom: str
    #: La variable que Hermes Agent lit (`hermes_cli/auth.py`,
    #: `PROVIDER_REGISTRY[...].api_key_env_vars`).
    variable: str
    #: L'identifiant du fournisseur **pour l'agent** (`--provider`,
    #: préfixe de `session/set_model`). `openai` y est un alias inconnu :
    #: l'agent l'appelle `openai-api` (mesuré sous son interpréteur).
    fournisseur_agent: str
    #: Payant : fermé tant qu'aucun plafond de dépense n'existe (§9.4,
    #: étape 5). OpenRouter ne sert que des modèles `:free`.
    payant: bool
    #: La requête qui dit si la clé est acceptée, sans rien envoyer de
    #: l'utilisateur : un GET authentifié, rien d'autre.
    url_verification: str
    entete: str = "Authorization"
    prefixe_entete: str = "Bearer "
    entetes_fixes: tuple[tuple[str, str], ...] = ()


SERVICES: dict[str, Service] = {s.identifiant: s for s in (
    Service("openrouter", "OpenRouter (modèles gratuits)", "OPENROUTER_API_KEY",
            "openrouter", payant=False,
            url_verification="https://openrouter.ai/api/v1/key"),
    Service("anthropic", "Anthropic (Claude)", "ANTHROPIC_API_KEY",
            "anthropic", payant=True,
            url_verification="https://api.anthropic.com/v1/models",
            entete="x-api-key", prefixe_entete="",
            entetes_fixes=(("anthropic-version", "2023-06-01"),)),
    Service("deepseek", "DeepSeek", "DEEPSEEK_API_KEY", "deepseek", payant=True,
            url_verification="https://api.deepseek.com/models"),
    Service("openai", "OpenAI", "OPENAI_API_KEY", "openai-api", payant=True,
            url_verification="https://api.openai.com/v1/models"),
)}

#: Une clé est un jeton : ni espace, ni guillemet, ni `#` (que le lecteur
#: dotenv de l'agent prendrait pour un commentaire), ni retour à la ligne
#: (qui ajouterait une variable de plus au fichier).
_FORME_CLE = re.compile(r"^[A-Za-z0-9._\-:+/=]{8,512}$")

_verrou = threading.RLock()


class CleRefusee(ValueError):
    """La valeur saisie ne peut pas être une clé ; rien n'a été écrit."""


def service(identifiant: str) -> Service:
    try:
        return SERVICES[(identifiant or "").strip().lower()]
    except KeyError:
        raise KeyError(f"service inconnu : {identifiant!r}") from None


# ── Emplacements ──────────────────────────────────────────────────────

def chemin_env() -> Path:
    """Le `.env` que Hermes Agent charge : `$HERMES_HOME/.env`."""
    foyer = os.environ.get("HERMES_HOME", "").strip()
    return (Path(foyer) if foyer else Path.home() / ".hermes") / ".env"


def chemin_etat() -> Path:
    """Les verdicts de vérification — jamais une clé.

    Sous `config/`, qu'une mise à jour préserve (`etat.preserve_set`) : à la
    racine, le fichier était effacé par la suivante.
    """
    from backend.core.etat import racine

    return racine() / "config" / "cles_api.json"


# ── Lecture du fichier de l'agent ─────────────────────────────────────

def _lignes() -> list[str]:
    try:
        return chemin_env().read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def _valeur_dans(lignes: list[str], variable: str) -> str:
    """Dernière affectation de `variable` — celle que dotenv retient."""
    valeur = ""
    for ligne in lignes:
        brut = ligne.strip()
        if brut.startswith("export "):
            brut = brut[len("export "):].lstrip()
        if not brut.startswith(f"{variable}="):
            continue
        v = brut[len(variable) + 1:].strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        else:
            v = re.split(r"\s+#", v, maxsplit=1)[0].strip()
        valeur = v
    return valeur


def valeur(identifiant: str) -> str:
    """La clé que l'agent lira — pour la vérifier. Jamais rendue par une route.

    Ni lue par les clients cloud propres à Hermes OS : `OpenRouterClient`
    et le catalogue du routeur gardent `OPENROUTER_API_KEY` de la
    configuration du dépôt. Leur donner celle-ci réveillerait les replis
    directs de HOS-066C — chat et décomposeur vers OpenRouter, sans agent
    ni accord — dès qu'une clé est saisie pour l'agent.
    """
    s = service(identifiant)
    with _verrou:
        return _valeur_dans(_lignes(), s.variable)


def configuree(identifiant: str) -> bool:
    return bool(valeur(identifiant))


def empreinte(cle: str) -> str:
    return hashlib.sha256(cle.encode("utf-8")).hexdigest()[:12] if cle else ""


# ── Écriture ──────────────────────────────────────────────────────────

def _reecrire(variable: str, nouvelle: Optional[str]) -> None:
    """Remplace (ou retire, `None`) toutes les affectations de `variable`,
    garde tout le reste à l'identique, écrit de façon atomique en `0600`.

    Atomique parce que l'agent peut lire ce fichier à tout instant — une
    session qui démarre pendant l'écriture ne doit voir que l'ancien ou le
    nouveau, jamais un fichier tronqué qui aurait perdu `HERMES_OS_API_TOKEN`.
    """
    chemin = chemin_env()
    lignes = [ligne for ligne in _lignes()
              if not re.match(rf"^\s*(export\s+)?{re.escape(variable)}=", ligne)]
    if nouvelle is not None:
        lignes.append(f"{variable}={nouvelle}")
    chemin.parent.mkdir(parents=True, exist_ok=True)
    fd, temporaire = tempfile.mkstemp(prefix=".env.", dir=str(chemin.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(lignes) + ("\n" if lignes else ""))
        os.replace(temporaire, chemin)
    except BaseException:
        try:
            os.unlink(temporaire)
        except OSError:
            pass
        raise


def enregistrer(identifiant: str, cle: str) -> None:
    s = service(identifiant)
    cle = (cle or "").strip()
    if not _FORME_CLE.match(cle):
        raise CleRefusee("forme de clé refusée : 8 à 512 caractères, sans espace, "
                         "guillemet, « # » ni retour à la ligne")
    with _verrou:
        _reecrire(s.variable, cle)
        _noter(s.identifiant, {"configuree_le": _maintenant(), "verdict": "non_verifiee",
                               "detail": "", "verifiee_le": "", "empreinte": empreinte(cle)})
    logger.info("clé %s enregistrée (empreinte %s)", s.identifiant, empreinte(cle))
    apres_changement()


def retirer(identifiant: str) -> None:
    s = service(identifiant)
    with _verrou:
        _reecrire(s.variable, None)
        _noter(s.identifiant, None)
    logger.info("clé %s retirée", s.identifiant)
    apres_changement()


def apres_changement() -> None:
    """Prise en compte sans redémarrage.

    Ce qui tenait l'ancienne clé : les processus d'agent déjà ouverts, qui
    ont lu `.env` à leur démarrage. Ils sont rouverts à leur prochain tour,
    en reprenant leur session : le contexte survit, la clé change.
    """
    try:
        from backend.ral.adapters.sessions_de_mission import registre

        registre().recharger_au_prochain_tour()
    except Exception:  # noqa: BLE001
        logger.debug("sessions d'agent non marquées pour rechargement", exc_info=True)


# ── État des vérifications ────────────────────────────────────────────

def _maintenant() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _lire_etat() -> dict[str, Any]:
    try:
        return json.loads(chemin_etat().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _noter(identifiant: str, entree: Optional[dict[str, Any]]) -> None:
    etat = _lire_etat()
    if entree is None:
        etat.pop(identifiant, None)
    else:
        etat[identifiant] = {**etat.get(identifiant, {}), **entree}
    chemin = chemin_etat()
    chemin.parent.mkdir(parents=True, exist_ok=True)
    ecrire_texte(chemin, json.dumps(etat, ensure_ascii=False, indent=2))


def etat(identifiant: str) -> dict[str, Any]:
    """Ce qu'une route peut dire d'une clé — tout sauf la clé."""
    s = service(identifiant)
    cle = valeur(s.identifiant)
    note = _lire_etat().get(s.identifiant, {})
    verdict = note.get("verdict", "non_verifiee") if cle else "absente"
    if cle and note.get("empreinte") and note["empreinte"] != empreinte(cle):
        # Le fichier a changé hors de l'interface : le verdict portait sur
        # une autre clé.
        verdict = "non_verifiee"
    return {
        "service": s.identifiant, "nom": s.nom, "payant": s.payant,
        "configuree": bool(cle), "verdict": verdict,
        "detail": note.get("detail", "") if verdict == note.get("verdict") else "",
        "verifiee_le": note.get("verifiee_le", "") if verdict == note.get("verdict") else "",
        "empreinte": empreinte(cle),
    }


def etats() -> list[dict[str, Any]]:
    return [etat(i) for i in SERVICES]


async def verifier(identifiant: str, *, transport: Any = None) -> dict[str, Any]:
    """Demande au fournisseur s'il accepte la clé. N'envoie que la clé.

    `valide` sur 2xx, `invalide` sur 401/403 — la clé est refusée —,
    `injoignable` sinon : un fournisseur en panne ne dit rien de la clé, et
    l'écrire « invalide » pousserait l'opérateur à en changer pour rien.
    """
    import httpx

    s = service(identifiant)
    cle = valeur(s.identifiant)
    if not cle:
        return etat(s.identifiant)
    entetes = {s.entete: f"{s.prefixe_entete}{cle}", **dict(s.entetes_fixes)}
    try:
        async with httpx.AsyncClient(timeout=15.0, transport=transport) as client:
            reponse = await client.get(s.url_verification, headers=entetes)
        if 200 <= reponse.status_code < 300:
            verdict, detail = "valide", f"HTTP {reponse.status_code}"
        elif reponse.status_code in (401, 403):
            verdict, detail = "invalide", f"refusée par le fournisseur (HTTP {reponse.status_code})"
        else:
            verdict, detail = "injoignable", f"HTTP {reponse.status_code}"
    except httpx.HTTPError as exc:
        verdict, detail = "injoignable", type(exc).__name__
    with _verrou:
        _noter(s.identifiant, {"verdict": verdict, "detail": detail,
                               "verifiee_le": _maintenant(), "empreinte": empreinte(cle)})
    return etat(s.identifiant)


__all__ = ["CleRefusee", "SERVICES", "Service", "chemin_env", "configuree",
           "enregistrer", "etat", "etats", "retirer", "service", "valeur",
           "verifier"]
