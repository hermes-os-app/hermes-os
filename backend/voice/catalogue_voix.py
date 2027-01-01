"""Les voix toutes faites de Kyutai : les lister, les écouter, les ajouter, les retirer (demande de l'opérateur, 2027-01-01).

Une voix est une empreinte de 4 à 8 Mo, tirée pour un modèle précis : chaque langue a la sienne, à la même révision que le
modèle installé. Le clonage n'est pas demandé. Juergen, Rafael et Daan manquent exprès : Kyutai ne dit pas leur licence.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from backend.core import etat
from backend.voice import pocket_tts as p
from backend.voice import taches


@dataclass(frozen=True)
class Voix:
    origine: str
    #: Celle de l'enregistrement (README de kyutai/tts-voices, relevé du 2027-01-01 ; Common Voice pour Giovanni et Lola).
    licence: str
    #: Par langue : octets, sha256.
    empreintes: dict[str, tuple[int, str]]


VOIX: dict[str, Voix] = {
    "estelle": Voix("fr", "CC0", {"fr": (7571256, "d9efd55657f74ba9483caec23f9fd1d155e121b058feef86af3760d54ea8aa15"),
        "en": (7571256, "20c008682e0ffff57fc642fa8c61f711b1789bd0f42c50d0d0c5e55ae09fbc67")}),
    "alba": Voix("en", "CC BY 4.0", {"fr": (6244152, "4c80b1438668290542068bbc9515abd2c267f4cc86764c6633fcde395d1b2681"),
        "en": (6244152, "5850f417028fb2bf6de31e5e395e56ee7a21ac0e52ef31aebd4a6a2847d72e9c")}),
    "anna": Voix("en", "CC BY 4.0", {"fr": (7620408, "7a7fae31e4b0e16102cb2514f96189cdb57c8403f5f7aba2b37aa942e2d03488"),
        "en": (7620408, "626a19a37e3cbf5cac1e6893748c3f0dd2081b26b1ce787ae0deb42cb1ddb7f6")}),
    "azelma": Voix("en", "CC BY 4.0", {"fr": (7178040, "d5f6e1176878323101cecf7595c3a8fd998048a0a5eefb864dbfcc0e453065f8"),
        "en": (7178040, "3073cbb90cd659fbfe15aa38449ddd4588c6d6c1a1de64fa36422bbb95f96b4e")}),
    "bill_boerst": Voix("en", "CC0", {"fr": (6539064, "acf6b6911e12f9e46b35971cdefb5d2a63b9308834a06477b2cc22ec4003ee61"),
        "en": (6539064, "a4510681c5ca6ac978b9fee83fc8a0d6569f7627b380caab0c5d23c53e4c0607")}),
    "caro_davy": Voix("en", "CC0", {"fr": (5064504, "40db2cb5e47bb98f151d7a3591ae269fd437682c08e4762a231009ac516bb66d"),
        "en": (5064504, "90309a130521328aa79f33b5ccc6008ba26163f621967455c0ed5c7b9e2854fd")}),
    "charles": Voix("en", "CC BY 4.0", {"fr": (6195000, "956942f32745023f512ca99a45514648c8bbf4a4edc5bb5fdcb7c1a5dd5fbf97"),
        "en": (6195000, "007c66f069aa3a564139974e5d4e1e1902ae95d91e76963bee64f4309a75cf8f")}),
    "eponine": Voix("en", "CC BY 4.0", {"fr": (6932280, "8e216220a7e8a69f7aa01ec85db2e63a445f9af6b907c43640a53a1889e6125b"),
        "en": (6932280, "ea923ff050147966af1c7ebd0978fd16f099ead813dfcd1fd2f927d709307f50")}),
    "eve": Voix("en", "CC BY 4.0", {"fr": (6145848, "b642a43b786fb60571656814cc66f9c24f8a457ea9f727903ea97d647d5ceedb"),
        "en": (6145848, "4444e6c2671a068ce385bba95fa6dd079e6432e51979ad1bfccd48d618363412")}),
    "fantine": Voix("en", "CC BY 4.0", {"fr": (6440760, "2ebba7baef8586851c589226e58414b21386a20dbac4c45746cd4317e51ff57b"),
        "en": (6440760, "2c3cde0d2324a9bf4d77dc28f9bfb9fe78e8e1f8c29a412f035fb4855b09fda3")}),
    "george": Voix("en", "CC BY 4.0", {"fr": (5900088, "b7513caf686418ec303dfd87dc6ddbcc020df9bf5964cb4afcd0b72b602afa6f"),
        "en": (5900088, "566330f66e20f95efd4fbea1e399e26dd84cf8e3ab1606e0114604e473dbc9fd")}),
    "giovanni": Voix("it", "CC0", {"fr": (4130608, "b43d37b9ac7c48cb47d7d4bb5b320635b31d4e9d2ff036453414f634305c7896"),
        "en": (4130608, "8a5c588994534e440928faf89b441167edcfecd627b5c2198b89202c7968a45f")}),
    "jane": Voix("en", "CC BY 4.0", {"fr": (7325496, "1482685d8a1a22a7294df650f61293bab353445710e26a60ae057cbf4ad85221"),
        "en": (7325496, "f802b7b0ce91578dc5448e1cdf4827695e64a34cc6b2f95989dc335082522887")}),
    "javert": Voix("en", "CC0", {"fr": (6145848, "de53da3263a749289bfed884faab4aba87541133828af506412f88becd3adbc1"),
        "en": (6145848, "2bfe465c053195e9650cbdee889de3c941971ced3f2c69f71ad3e91cde202948")}),
    "lola": Voix("es", "CC0", {"fr": (5457720, "751ff3e4cf0a917cf520e8ece16960d588b350b2dcb7463ce5c2ea1d4ee1666a"),
        "en": (5457720, "52cd47116d987f6d938ae2450eacaeda93ac26d897325939d6db806383bfd19a")}),
    "marius": Voix("en", "CC0", {"fr": (6244152, "f2b741148f2bc01f617e0aedfc5767f477b150b36f98490fa49f8ed0a39556fd"),
        "en": (6244152, "05621a1fa88bfe110063dd6fd206d0262891e374a36a04edc309317e961f14c9")}),
    "mary": Voix("en", "CC BY 4.0", {"fr": (5949240, "8d5d4f03bce7660da0ea81d96f8a0ea0913685b21fbbbd7bba714242822368dc"),
        "en": (5949240, "fc75f7c7cefa8c0b1957ac564037dfaac053dd067ceeffff27982f87314b5a35")}),
    "michael": Voix("en", "CC BY 4.0", {"fr": (7128888, "7dc7c44c71e514fcec8203a310676c410b3a68280dd52f6d60c424d51a8b638a"),
        "en": (7128888, "9f6538650ed3b664ab847d05244f51f04db22ce7ea00e2b285f51d91d6308ce0")}),
    "paul": Voix("en", "CC BY 4.0", {"fr": (6833976, "85d2f623d5de93dbc33b56f7cbdb90bfaf100c1a7a0958848326223bc7cda5ed"),
        "en": (6833976, "940ebd4c051aec0a9f7802f5ba36f3265be68029f5ae01c4b1322d50cfb4e03d")}),
    "peter_yearsley": Voix("en", "CC0", {"fr": (3639088, "ecd54a21b65e9d94964756421b0b2d2742be3075409aeb52806da2ea15b90880"),
        "en": (3639088, "f0eb3f23bb8e2ce5203a27ee4369ebeba07eda564cecebd84ccbdb4d9507cbca")}),
    "stuart_bell": Voix("en", "CC0", {"fr": (5064504, "7d5442a128569a5e81e20e1e43866a7773b989438ee2e0f7e2f0a7904672944d"),
        "en": (5064504, "5f1131db588c711127179a65f9eaaeb23b1ff0f5d460352e066c447858abdeb8")}),
    "vera": Voix("en", "CC BY 4.0", {"fr": (6686520, "dca0db2aa7d5e63dab39a1826f7a4833b6852057eebb1ce21f4cd0945dce9870"),
        "en": (6686520, "fe136ebb9c88b65803e73ab8fc04fcc7faaa5aa790559bdab3d2382826eea44a")}),
    "cosette": Voix("en", "CC BY-NC 4.0", {"fr": (6244152, "e3c3d60c8c494592f03b2e9b1e963a90b6953229b78d6f6889898066129ebc89"),
        "en": (6244152, "5f0a7ce2562a9320f026bd0694c8cc18f14e8140795f46e08eddb4f1fd410aed")}),
    "jean": Voix("en", "CC BY-NC 4.0", {"fr": (6096696, "698dd19a1a4e0ab59f7a82d245caa3130390d1d1d09d49d134c036069b2aceef"),
        "en": (6096696, "61a8e5b72bdffc69d58b6dc070e0b2e46ad9fc70c420916ab19f40fe111287ec")}),
}
_verrou = threading.Lock()


class Refus(ValueError):
    pass


def _libelle(nom: str) -> str:
    return nom.replace("_", " ").title()


def _dossier(langue: str) -> Path:
    return p.dossier_poids() / "synthese" / "languages" / p.DOSSIER_DE_LANGUE[langue] / "embeddings"


def _connue(langue: str, nom: str) -> Voix:
    if langue not in p.DOSSIER_DE_LANGUE or nom not in VOIX:
        raise Refus("cette voix n'est pas au catalogue")
    if langue not in p.langues():
        raise Refus("installe d'abord cette langue")
    return VOIX[nom]


def _recevoir(langue: str, nom: str, dossier: Path) -> Path:
    from installer.modeles import Fichier, telecharger
    from installer.petits_modeles import _POCKET_DEPOT

    octets, sha = _connue(langue, nom).empreintes[langue]
    depot, revision = _POCKET_DEPOT
    url = f"https://huggingface.co/{depot}/resolve/{revision}/languages/{p.DOSSIER_DE_LANGUE[langue]}/embeddings/{nom}.safetensors"
    f = Fichier(local=f"{nom}.safetensors", modele="Pocket TTS", roles=(), licence=VOIX[nom].licence, lien=url, commercial="", octets=octets, sha256=sha)
    with _verrou:
        cible = dossier / f.local
        return cible if cible.is_file() and cible.stat().st_size == octets else telecharger(f, dossier, url=url)


def _apercus(langue: str) -> Path:
    return etat.resoudre_racine() / "voix" / "apercus" / langue


def lister() -> dict[str, Any]:
    from installer.petits_modeles import _POCKET

    la = p.langues()
    lignes = []
    for langue in p.DOSSIER_DE_LANGUE:
        livrees = [(nom, "fr", "CC0", 0) for nom in p.VOIX_EN_PLUS[langue]]
        for nom, origine, licence, octets in [*((n, v.origine, v.licence, v.empreintes[langue][0]) for n, v in VOIX.items()), *livrees]:
            present = p.chemin_voix_toute_faite(nom, langue) is not None
            lignes.append({"id": f"pocket/{nom}", "nom": nom, "libelle": _libelle(nom), "langue": langue, "origine": origine, "licence": licence,
                           "octets": octets, "ajoutee": present,
                           "retirable": present and bool(octets) and nom != p.VOIX_TOUTE_FAITE[langue]})
    # D'abord celles nées dans la langue, puis celles qui sont déjà là.
    lignes.sort(key=lambda l: (l["origine"] != l["langue"], not l["ajoutee"]))
    return {"pret": p.statut()[0] != "dependance_manquante", "voix": lignes,
            "langues": [{"code": c, "installee": c in la, "octets": sum(x[1] for x in _POCKET[c])} for c in p.DOSSIER_DE_LANGUE]}


def ajouter(langue: str, nom: str) -> dict[str, Any]:
    _connue(langue, nom)
    _recevoir(langue, nom, _dossier(langue))
    (_apercus(langue) / f"{nom}.safetensors").unlink(missing_ok=True)
    return lister()


def retirer(langue: str, nom: str) -> dict[str, Any]:
    from backend.voice.preferences import lire

    _connue(langue, nom)
    if nom == p.VOIX_TOUTE_FAITE[langue]:
        raise Refus("c'est la voix de base de cette langue : elle reste")
    if lire().voix_serveur == f"pocket/{nom}":
        raise Refus("c'est la voix utilisée : choisis-en une autre avant de la retirer")
    (_dossier(langue) / f"{nom}.safetensors").unlink(missing_ok=True)
    return lister()


PHRASES = {"fr": "Bonjour, je suis Hermes. Voici ma voix, telle que tu l'entendras.",
           "en": "Hello, I am Hermes. This is my voice, just as you will hear it."}


def ecouter(langue: str, nom: str) -> bytes:
    """La vraie voix dans la vraie langue : l'enregistrement d'origine ne dirait rien de l'accent."""
    empreinte = p.chemin_voix_toute_faite(nom, langue)
    if empreinte is None:
        _connue(langue, nom)
        dossier = _apercus(langue)
        for vieux in dossier.glob("*.safetensors"):  # une seule gardée : écouter n'est pas installer
            if vieux.stem != nom:
                vieux.unlink(missing_ok=True)
        empreinte = _recevoir(langue, nom, dossier)
    with TemporaryDirectory(prefix="voix-") as d:
        sortie = Path(d) / "s.wav"
        r = p._worker_de(langue).appeler({"operation": "synthetiser", "voix": str(empreinte), "texte": PHRASES[langue], "sortie": str(sortie)})
        if not r.get("ok") or not sortie.is_file():
            raise p.GenerationEchouee(str(r.get("erreur", "aucun son produit")))
        return sortie.read_bytes()


def installer_langue(langue: str) -> dict[str, Any]:
    from installer import petits_modeles as pm
    from installer.modeles import telecharger

    if langue not in p.DOSSIER_DE_LANGUE:
        raise Refus("langue inconnue")
    if p.statut()[0] == "dependance_manquante":
        raise Refus("Pocket TTS n'est pas installé")
    petit = next(x for x in pm.PETITS if x.id == "parole")
    dossier = p.dossier_poids() / "synthese"

    def travail() -> None:
        # Le modèle en dernier : c'est lui qui fait dire la langue installée.
        for f, ou, url in sorted(pm._depot(petit, (*pm._POCKET_DEPOT, pm._POCKET[langue]), dossier), key=lambda x: x[0].octets):
            if not (ou / f.local).is_file():
                telecharger(f, ou, url=url)

    return taches.lancer("langue", travail, langue=langue)
