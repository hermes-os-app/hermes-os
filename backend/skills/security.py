r"""Niveaux de confiance des Skills, et signature de l'opérateur (§9.3 Lot C, item 14).

## L'état mesuré avant ce module (2026-09-30)

Hermes OS ne charge pas les Skills : l'agent les charge lui-même
(`skill_view`). Ce que Hermes OS en fait est les **nommer** — la liste
`GET /skills/agent` et le rappel glissé dans chaque brief de mission et de
conversation (`registre.rappel_pour_brief`), qui invite l'agent à aller
les chercher. Sur cette machine : 56 compétences, 54 `systeme_intacte`
(empreinte md5 du `.bundled_manifest` retrouvée sur le disque), 2
`inconnue` (`omarchy` et `diagnose-crash`, liens vers `/usr/share/omarchy`,
qu'aucun magasin de l'agent ne nomme), `lock.json` du hub absent.

Rien n'empêchait une compétence modifiée ou d'origine inconnue d'être
proposée : le brief comptait les 56 sans distinction, et une compétence
altérée n'apparaissait que comme une étiquette `systeme_modifiee` dans un
onglet. Et l'empreinte elle-même ne dit pas **qui** l'a produite : le
manifeste et le verrou sont écrits par l'agent dans son propre dossier ;
qui peut modifier une compétence peut réécrire son empreinte à côté.

## Ce que ce module ajoute

Une référence que seul l'opérateur peut produire : la signature Ed25519
(`security/signing.py`) du couple (nom, empreinte SHA-256 complète),
stockée dans l'état de Hermes OS — jamais chez l'agent, dont Hermes OS lit
le disque sans jamais y écrire. Elle naît de deux gestes, et de deux
seulement, tous deux sous l'autorité d'Aegis :

- une pose par `installation.installer` qui a franchi l'approbation
  `skill_install` et que le disque confirme ;
- une demande `skill_sign` explicite (`POST /skills/signer`), approuvée
  par un humain. L'agent détient le jeton d'API (item 11) : sans la
  validation humaine obligatoire, il pourrait signer ses propres
  compétences.

## Cinq niveaux, bornés, et l'ordre compte

    signee_operateur      signature valide de LA clé de l'opérateur, et
                          le disque porte encore les octets signés
    signature_invalide    une signature existe et ne tient pas : altérée
                          après signature, autre clé, signature corrompue,
                          clé absente — le motif est rendu
    empreinte_divergente  non signée, et le disque contredit l'empreinte
                          que l'agent a enregistrée
    empreinte_connue      non signée, l'empreinte de l'agent est retrouvée
    inconnue              non signée, aucune référence à confronter

Une signature qui échoue ne retombe **jamais** sur le niveau que la
provenance donnerait : une compétence altérée après signature mais encore
conforme au manifeste deviendrait sinon `empreinte_connue`, c'est-à-dire
exactement le repli silencieux que cette passe interdit.

## La transition, dite

Aucune des 56 compétences n'est signée au premier démarrage, et aucune ne
disparaît pour autant : les non-signées gardent le niveau que leur
empreinte justifie, visible dans la liste. Seuls les deux niveaux qui
disent « le disque a changé sous une référence » — `signature_invalide`,
`empreinte_divergente` — retirent la compétence du rappel et l'y nomment
comme à ne pas utiliser. Signer l'existant est un geste de l'opérateur,
par lots, sous une seule approbation qui lie chaque nom à son empreinte.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

logger = logging.getLogger("hermes_os.skills.security")

SIGNEE = "signee_operateur"
SIGNATURE_INVALIDE = "signature_invalide"
EMPREINTE_DIVERGENTE = "empreinte_divergente"
EMPREINTE_CONNUE = "empreinte_connue"
INCONNUE = "inconnue"
#: §9.3 Lot D item 24 : posée par `importer.installer_examen`, conforme à
#: l'examen de quarantaine que l'humain a approuvé — mais non signée.
#: Distincte d'`empreinte_connue` : l'empreinte que l'agent a notée ne dit
#: rien de l'origine, et une Skill tierce doit se lire comme telle.
IMPORTEE_NON_SIGNEE = "importee_non_signee"

NIVEAUX = (SIGNEE, SIGNATURE_INVALIDE, EMPREINTE_DIVERGENTE,
           IMPORTEE_NON_SIGNEE, EMPREINTE_CONNUE, INCONNUE)

#: Les niveaux qui disent « le disque a changé sous une référence ». Ce
#: sont eux, et eux seuls, qui retirent une compétence du rappel.
ALERTES = (SIGNATURE_INVALIDE, EMPREINTE_DIVERGENTE)

#: Pourquoi une signature ne tient pas. Bornés, pour qu'un test et un
#: écran puissent les distinguer sans lire une phrase.
ALTEREE_APRES_SIGNATURE = "alteree_apres_signature"
AUTRE_CLE = "autre_cle"
SIGNATURE_CORROMPUE = "signature_corrompue"
CLE_ABSENTE = "cle_absente"
CLE_ILLISIBLE = "cle_illisible"
DOSSIER_INTROUVABLE = "dossier_introuvable"

#: Le type d'action Aegis. `mandatory_validation: true` dans
#: `config/security.yaml` : signer, c'est déclarer une compétence digne de
#: confiance, et ce geste ne peut appartenir qu'à un humain.
ACTION_AEGIS = "skill_sign"

FORMAT = "hermes-os/skill-signature/1"

#: Déclaré pour la liste blanche de l'EventHub (`collect_known_topics`) :
#: un topic non déclaré est jeté, et l'échec de vérification se tairait.
SKILLS_SECURITY_EVENTS = {"confiance_echec": "skills.confiance.echec"}

# Statuts rendus par `demander_signature`, calqués sur ceux de l'installation.
SIGNEES = "signees"
APPROBATION_REQUISE = "approbation_requise"
REFUSEE = "refusee"
INDISPONIBLE = "indisponible"


@dataclass(frozen=True)
class Confiance:
    niveau: str
    preuve: str
    motif: str = ""
    signee_le: str = ""
    cle: str = ""

    def as_dict(self) -> dict:
        d = {"confiance": self.niveau, "confiance_preuve": self.preuve}
        if self.motif:
            d["confiance_motif"] = self.motif
        if self.signee_le:
            d["signee_le"] = self.signee_le
        if self.cle:
            d["signee_par"] = self.cle
        return d


# ── Le magasin des signatures, chez Hermes OS ─────────────────────────

def _chemin_signatures() -> Path:
    from backend.core import etat

    return etat.chemin("config", "skills_signatures.json")


def _lire_signatures() -> dict[str, dict]:
    try:
        brut = json.loads(_chemin_signatures().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError):
        # Un magasin illisible n'est pas un magasin vide : le rendre vide
        # ferait retomber chaque compétence signée sur sa provenance, sans
        # un mot. On le dit, fort, et chaque signature attendue manquera.
        logger.error("magasin de signatures illisible : %s",
                     _chemin_signatures(), exc_info=True)
        raise
    signatures = brut.get("signatures") if isinstance(brut, dict) else None
    return signatures if isinstance(signatures, dict) else {}


_verrou_ecriture = threading.Lock()


def _ecrire_signatures(signatures: dict[str, dict]) -> None:
    chemin = _chemin_signatures()
    contenu = json.dumps({"format": FORMAT, "signatures": signatures},
                         ensure_ascii=False, indent=2, sort_keys=True)
    fd, tmp = tempfile.mkstemp(dir=chemin.parent, prefix=".signatures-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(contenu)
        os.replace(tmp, chemin)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def message(enregistrement: dict) -> bytes:
    """Les octets signés. Tout ce que l'enregistrement affirme y est — nom,
    empreinte, date, origine — pour qu'aucun champ ne se réécrive sans
    casser la signature. La clé n'y est pas : elle se vérifie par la
    signature elle-même."""
    return json.dumps({"format": FORMAT,
                       "nom": enregistrement.get("nom", ""),
                       "empreinte": enregistrement.get("empreinte", ""),
                       "signee_le": enregistrement.get("signee_le", ""),
                       "origine": enregistrement.get("origine", "")},
                      sort_keys=True, separators=(",", ":")).encode("utf-8")


# ── La vérification ───────────────────────────────────────────────────

def _cle_operateur() -> tuple[Any, str]:
    """`(clé publique ou None, motif si None)`."""
    from backend.security import signing

    try:
        publique = signing.cle_publique()
    except signing.CleIllisible as exc:
        logger.error("clé de signature des Skills illisible : %s", exc)
        return None, CLE_ILLISIBLE
    return publique, ("" if publique else CLE_ABSENTE)


def _verifier_signature(nom: str, dossier: Optional[Path], enr: dict,
                        publique, motif_cle: str) -> Confiance:
    from backend.security import signing
    from backend.skills.gouvernance import empreinte_complete

    signee_le = str(enr.get("signee_le") or "")
    cle_annoncee = str(enr.get("cle") or "")

    def invalide(motif: str, preuve: str) -> Confiance:
        return Confiance(SIGNATURE_INVALIDE, preuve, motif, signee_le,
                         cle_annoncee)

    if publique is None:
        return invalide(motif_cle,
                        "une signature existe, mais la clé de l'opérateur "
                        f"est {'illisible' if motif_cle == CLE_ILLISIBLE else 'absente'}"
                        " : rien ne peut la vérifier")
    # Toujours contre la clé de l'opérateur, jamais contre celle que
    # l'enregistrement annonce : un tiers qui écrirait sa propre clé à côté
    # de sa propre signature se certifierait lui-même.
    if enr.get("nom") != nom or not signing.verifier(
            message(enr), str(enr.get("signature") or ""), publique):
        operateur = signing.empreinte_publique(publique)
        if cle_annoncee and cle_annoncee != operateur:
            return invalide(AUTRE_CLE,
                            f"signée par {cle_annoncee}, la clé de "
                            f"l'opérateur est {operateur}")
        return invalide(SIGNATURE_CORROMPUE,
                        "la signature ne vérifie pas l'enregistrement")
    if dossier is None or not dossier.is_dir():
        return invalide(DOSSIER_INTROUVABLE,
                        "signée, mais son dossier est introuvable")
    try:
        reelle = empreinte_complete(dossier)
    except OSError:
        return invalide(DOSSIER_INTROUVABLE, "dossier illisible")
    attendue = str(enr.get("empreinte") or "")
    if reelle != attendue:
        return invalide(ALTEREE_APRES_SIGNATURE,
                        f"signée sur {attendue[:12]}, le disque porte "
                        f"{reelle[:12]}")
    return Confiance(SIGNEE, f"Ed25519 {cle_annoncee}, sha256 {attendue[:12]}",
                     "", signee_le, cle_annoncee)


def _sans_signature(nom: str, prov, hub: dict,
                    importees: Optional[dict] = None) -> Confiance:
    """Le niveau d'une compétence non signée, tiré de la provenance mesurée."""
    from backend.skills import gouvernance
    from backend.skills import provenance as p

    if prov.categorie == p.SYSTEME_INTACTE:
        return Confiance(EMPREINTE_CONNUE, prov.preuve)
    if prov.categorie == p.SYSTEME_MODIFIEE:
        return Confiance(EMPREINTE_DIVERGENTE, prov.preuve)
    posee = hub.get(nom)
    if posee is not None:
        importee = (importees or {}).get(nom)
        if posee.etat == gouvernance.CONFORME and importee is not None:
            # L'agent a posé autre chose que ce que l'humain a approuvé
            # (amont modifié entre l'examen et la pose) : alerte, pas un
            # niveau neutre.
            if not importee.get("conforme_a_l_examen"):
                return Confiance(EMPREINTE_DIVERGENTE,
                                 "posée ≠ examinée : "
                                 + "; ".join(importee.get("ecarts") or [])[:200])
            return Confiance(IMPORTEE_NON_SIGNEE,
                             f"import {importee.get('source', {}).get('type', '?')} "
                             f"examen {importee.get('examen', '?')}, "
                             f"sha256 {str(importee.get('empreinte_examen', ''))[:12]}")
        if posee.etat == gouvernance.CONFORME:
            return Confiance(EMPREINTE_CONNUE,
                             f".hub/lock.json {posee.empreinte_attendue}")
        return Confiance(EMPREINTE_DIVERGENTE,
                         f".hub/lock.json {posee.empreinte_attendue} / disque "
                         f"« {posee.etat} »")
    return Confiance(INCONNUE, f"non signée ; {prov.preuve}")


_deja_signalees: set[tuple] = set()


def _signaler(nom: str, c: Confiance) -> None:
    """Une vérification qui échoue se voit : journal ET bus, une fois par
    état distinct dans la vie du processus — la liste est relue à chaque
    rafraîchissement d'écran, et une alerte répétée toutes les cinq
    secondes finit ignorée."""
    cle = (nom, c.niveau, c.motif, c.preuve)
    if cle in _deja_signalees:
        return
    _deja_signalees.add(cle)
    logger.warning("Skill %s : %s (%s) — %s", nom, c.niveau, c.motif or "-",
                   c.preuve)
    try:
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(SKILLS_SECURITY_EVENTS["confiance_echec"],
                                {"skill": nom, **c.as_dict()})
    except Exception:  # noqa: BLE001 - le journal ci-dessus reste
        logger.debug("publication skills.confiance.echec impossible",
                      exc_info=True)


def evaluer(competences: Optional[Iterable] = None) -> dict[str, Confiance]:
    """Le niveau de confiance de chaque compétence de `registre.lire()`.

    Lit le magasin de signatures, la clé publique, les trois magasins de
    l'agent et le verrou du hub une fois chacun.
    """
    from backend.skills import gouvernance
    from backend.skills import provenance as p
    from backend.skills import registre

    liste = list(competences) if competences is not None else registre.lire()
    origines = p.par_competence(liste)
    dossiers = p.dossiers_par_nom()
    hub = {x.nom: x for x in gouvernance.posees()}
    from backend.skills import importer

    importees = importer.registre_des_imports()
    try:
        signatures = _lire_signatures()
        magasin_ok = True
    except (OSError, json.JSONDecodeError):
        signatures, magasin_ok = {}, False
    publique, motif_cle = (_cle_operateur() if signatures
                           else (None, CLE_ABSENTE))

    resultat: dict[str, Confiance] = {}
    for c in liste:
        enr = signatures.get(c.nom)
        if isinstance(enr, dict):
            conf = _verifier_signature(c.nom, dossiers.get(c.nom), enr,
                                       publique, motif_cle)
        elif not magasin_ok:
            conf = Confiance(SIGNATURE_INVALIDE,
                             "magasin de signatures illisible : aucune "
                             "signature ne peut être vérifiée",
                             SIGNATURE_CORROMPUE)
        else:
            conf = _sans_signature(
                c.nom, origines.get(c.nom) or p.Provenance(p.INCONNUE, "non calculée"),
                hub, importees)
        if conf.niveau in ALERTES:
            _signaler(c.nom, conf)
        resultat[c.nom] = conf
    return resultat


def vue(niveaux: dict[str, Confiance]) -> dict:
    """Le résumé servi avec la liste : comptes par niveau, et la clé.

    Prend les niveaux déjà évalués par l'appelant plutôt que de les
    recalculer : deux évaluations dans une même réponse pourraient se
    contredire si le disque bouge entre les deux. Seule l'empreinte de la
    clé publique sort d'ici, jamais la clé.
    """
    from backend.security import signing

    comptes = {n: 0 for n in NIVEAUX}
    for c in niveaux.values():
        comptes[c.niveau] += 1
    publique, motif = _cle_operateur()
    try:
        orphelines = sorted(set(_lire_signatures()) - set(niveaux))
    except (OSError, json.JSONDecodeError):
        orphelines = []
    return {
        "comptes": comptes,
        "cle_operateur": (signing.empreinte_publique(publique)
                          if publique else None),
        "cle_etat": "presente" if publique else motif,
        # Des signatures dont la compétence n'est plus listée : retirée,
        # renommée. Dites plutôt que tues.
        "signatures_orphelines": orphelines,
    }


# ── Le rappel ─────────────────────────────────────────────────────────

def a_ecarter(competences: Iterable) -> dict[str, Confiance]:
    """Les compétences que le rappel ne doit pas proposer, avec leur raison."""
    return {nom: c for nom, c in evaluer(competences).items()
            if c.niveau in ALERTES}


def avertissement_pour_brief(ecartees: dict[str, Confiance]) -> str:
    if not ecartees:
        return ""
    noms = ", ".join(f"{nom} ({c.motif or c.niveau})"
                     for nom, c in sorted(ecartees.items()))
    return (f"\nNE CHARGE PAS ces competences : leur contenu ne correspond "
            f"plus a la reference verifiee par Hermes OS — {noms}. "
            f"Signale-le a l'operateur si la tache en a besoin.")


# ── La signature ──────────────────────────────────────────────────────

def signer_une(nom: str, empreinte: str, origine: str) -> dict:
    """Écrire la signature de `(nom, empreinte)`. **Aucune porte ici** :
    les deux appelants — `demander_signature` et `installation.installer`
    — ont chacun franchi Aegis avant d'arriver là."""
    from backend.security import signing

    enr = {"nom": nom, "empreinte": empreinte, "origine": origine,
           "signee_le": datetime.now(timezone.utc).strftime(
               "%Y-%m-%dT%H:%M:%SZ")}
    enr["signature"], enr["cle"] = signing.signer(message(enr))
    with _verrou_ecriture:
        # `_lire_signatures` lève sur un magasin corrompu, et c'est voulu :
        # réécrire par-dessus effacerait les autres signatures sans le dire.
        signatures = _lire_signatures()
        signatures[nom] = enr
        _ecrire_signatures(signatures)
    return enr


def _aegis():
    from backend.core.agent_registry import get_agent_registry

    return get_agent_registry().get("aegis")


def demander_signature(noms: Iterable[str]) -> dict[str, Any]:
    """Signer une ou plusieurs compétences, après approbation humaine.

    Même contrat qu'`installation.installer` : le premier appel rend
    `approbation_requise` et n'écrit rien ; l'approbation autorise la
    prochaine tentative **identique**, une fois. Chaque nom entre dans les
    discriminants **avec son empreinte** : si une compétence change entre
    l'approbation et le second appel, l'empreinte d'approbation change
    aussi, et l'accord donné ne couvre pas les nouveaux octets.
    """
    from backend.security.aegis_engine import ActionRequest, Verdict
    from backend.skills import provenance as p
    from backend.skills import registre
    from backend.skills.gouvernance import empreinte_complete

    demandes = sorted({(n or "").strip() for n in noms} - {""})
    if not demandes:
        return {"statut": REFUSEE, "raison": "aucun nom de compétence"}

    connues = {c.nom: c for c in registre.lire()}
    dossiers = p.dossiers_par_nom()
    inconnus = [n for n in demandes if n not in connues or n not in dossiers]
    if inconnus:
        return {"statut": REFUSEE,
                "raison": f"compétence introuvable sur le disque : "
                          f"{', '.join(inconnus)}"}

    niveaux = evaluer([connues[n] for n in demandes])
    empreintes: dict[str, str] = {}
    for n in demandes:
        try:
            empreintes[n] = empreinte_complete(dossiers[n])
        except OSError as exc:
            return {"statut": REFUSEE, "raison": f"{n} illisible : {exc}"}

    # Le niveau actuel est dans la description : l'humain doit voir qu'il
    # signe une compétence `empreinte_divergente`, pas le découvrir après.
    resume = ", ".join(f"{n} [{niveaux[n].niveau}, sha256 {empreintes[n][:12]}]"
                       for n in demandes)
    action = ActionRequest(
        action_type=ACTION_AEGIS,
        description=f"Sign skills with the operator key: {resume}",
        requesting_agent="hermes-os.cockpit",
        discriminants=tuple((f"skill:{n}", empreintes[n]) for n in demandes),
    )
    try:
        decision = _aegis().evaluate(action)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Aegis injoignable", exc_info=True)
        return {"statut": INDISPONIBLE,
                "raison": f"Aegis injoignable : {type(exc).__name__}: {exc}"}
    if decision.verdict is Verdict.REQUIRE_HUMAN_VALIDATION:
        return {"statut": APPROBATION_REQUISE, "raison": decision.reason,
                "action_type": ACTION_AEGIS}
    if decision.verdict is not Verdict.ALLOW:
        return {"statut": REFUSEE, "raison": decision.reason}

    for n in demandes:
        signer_une(n, empreintes[n], "approbation_operateur")
    # Le résultat vient d'une relecture, pas de l'écriture qu'on vient de
    # faire : si le disque a bougé entre-temps, c'est ce qu'on rend.
    apres = evaluer([connues[n] for n in demandes])
    return {"statut": SIGNEES,
            "skills": {n: apres[n].as_dict() for n in demandes}}
