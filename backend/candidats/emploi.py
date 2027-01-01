"""Employer un modèle essayé : il entre dans un catalogue personnel, lu avec celui du dépôt, et se propose alors partout où un
modèle se choisit (conversation, rôles, bancs). Le dépôt, lui, ne change pas : une mise à jour ne l'efface pas."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from backend.core import etat

GIO = 1024**3


class EmploiRefuse(ValueError):
    """Dit à l'opérateur tel quel."""


def _fichier() -> Path:
    return etat.chemin("candidats", "employes.json")


_lus: dict[str, Any] = {"cle": None, "fiches": {}}


def fiches() -> dict[str, dict[str, Any]]:
    """tag → fiche, au format de `llamacpp:` dans `config/models.yaml`. Relu seulement quand le fichier change."""
    f = _fichier()
    try:
        s = f.stat()
    except FileNotFoundError:
        return {}
    cle = (str(f), s.st_mtime_ns, s.st_size)
    if _lus["cle"] != cle:
        try:
            _lus.update(fiches=json.loads(f.read_text(encoding="utf-8")), cle=cle)
        except (OSError, ValueError):  # un fichier abîmé ne doit pas empêcher Hermes de démarrer
            return {}
    return dict(_lus["fiches"])


def _ecrire(f: dict[str, dict[str, Any]]) -> None:
    cible = _fichier()
    t = cible.with_suffix(".tmp")
    t.write_text(json.dumps(f, ensure_ascii=False, indent=1), encoding="utf-8")
    t.replace(cible)


def tag_de(nom: str, pris: set[str]) -> str:
    base = re.sub(r"[^a-z0-9.]+", "-", Path(nom).name.lower().removesuffix(".gguf")).strip("-.")[:60] + "-perso"
    return next(t for t in (base, *(f"{base}-{i}" for i in range(2, 99))) if t not in pris)


def employer(c: dict[str, Any]) -> str:
    """`c` : un candidat essayé. Rend son tag."""
    from backend.core.config import load_models_config
    from backend.runtime.gguf_metadata import chat_template, thinking_control, validated_efforts

    m, chemin = c.get("mesure"), Path(str(c.get("modele") or ""))
    if not m:
        raise EmploiRefuse("essaie-le d'abord : ses réglages viennent de l'essai")
    if not chemin.is_file():
        raise EmploiRefuse("son fichier n'est plus sur le disque")
    gabarit = chat_template(chemin)
    carte = m.get("carte_gio") or round(min(c["choisi"]["gio"] + 2, m.get("place_gio") or 99), 1)
    fiche: dict[str, Any] = {
        "vram_gb": round(carte, 2), "placement": "auto", "thinking_control": thinking_control(gabarit), "gguf": chemin.name, "gguf_dir": str(chemin.parent),
        "ctk": m["kv"], "ctv": m["kv"], "context": m["fenetre"], "context_max": m["fenetre"], "context_native": m.get("fenetre_native") or m["fenetre"],
        "vitesse": {"texte": m["ecriture_tok_s"], "le": time.strftime("%Y-%m-%d")}, "personnel": c["id"],
        "note": f"Ajouté depuis {c['fiche']['depot']}, licence {c['fiche']['licence']['nom']}"}
    if (ram := round(c["choisi"]["gio"] - carte, 1)) > 0.5:
        fiche["ram_gb"] = ram
    if efforts := validated_efforts(gabarit):
        fiche["reasoning_efforts"] = efforts
    if m.get("images"):
        fiche["mmproj"] = m["images"]
    tag = tag_de(chemin.name, set(load_models_config().get("llamacpp") or {}))
    _ecrire({**fiches(), tag: fiche})
    return tag


def cesser(tag: str) -> None:
    """Le retirer du catalogue. Ses fichiers restent : ils partent avec le sujet."""
    from backend.core.config import load_models_config

    f = fiches()
    if tag not in f:
        return
    roles = [r for r, s in (load_models_config().get("roles") or {}).items() if s.get("model") == tag]
    if roles:
        raise EmploiRefuse(f"il sert encore ({', '.join(sorted(roles))}) : donne d'abord un autre modèle à ce travail")
    f.pop(tag)
    _ecrire(f)
