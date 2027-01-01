"""Les constats d'une tâche : la seule matière dont Jarvis a le droit de parler (D14).

Un rôle reste en lecture seule : il rend ses constats dans sa réponse, et c'est Hermes OS qui les écrit sur le disque.
Écarté : un fichier écrit par l'agent lui-même, qui aurait exigé d'ouvrir une exception d'écriture à des rôles que rien
d'autre n'autorise à écrire.
"""
from __future__ import annotations

import json
import re
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

MARQUE = re.compile(r"^#+\s*constats?\s*:?\s*$", re.IGNORECASE | re.MULTILINE)
PUCE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+(.+?)\s*$")
FORMAT = ("Termine ta réponse par une section `## Constats` : une puce par fait, sous la forme "
          "`- le fait | la source` (URL, ou fichier:ligne). N'y mets que ce que tu as lu toi-même.")
FORMAT_VERIFICATEUR = ("Termine ta réponse par une section `## Constats` : une puce par affirmation, jamais un tableau, sous la forme "
                       "`- VRAI : l'affirmation | la source`, `- FAUX : ce qui est juste à la place | la source` ou "
                       "`- INCERTAIN : l'affirmation | ce que tu as cherché`.")
FORMAT_REDACTEUR = ("Réponds directement par le résultat, en français, sans annoncer ce que tu vas faire et sans section "
                    "`## Constats`.")
#: Relevé sur deux tâches réelles : au-dessus, des reformulations. Dessous, il reste des doublons, mais fusionner deux
#: défauts en perd un, alors qu'un doublon coûte une ligne.
RESSEMBLANCE = 0.75
_NARRATION = re.compile(r"^\s*(I'll|I will|I have|I am|I'm|Let me|Now\b|Next\b|First\b|Je vais|Maintenant|Voici les constats)\b",
                        re.IGNORECASE)
_RACINE = re.compile(r"/workspace/")
#: Le modèle signale lui-même ses doublons (« même que #7 ») sans les retirer.
_REDITE = re.compile(r"[—(]\s*(?:même|meme) (?:que|remarque que|problème que) #?\d+", re.IGNORECASE)
#: `[3] Titre : https://…`, la liste que les chercheurs placent sous leurs constats au lieu de `| la source`.
_NOTE = re.compile(r"^\s*\[(\d+)\][^\n]*?(https?://\S+)", re.MULTILINE)
_RENVOI = re.compile(r"\s*\[(\d+)\]")
_SEPARATEUR = re.compile(r"^[\s|:-]+$")
#: La consigne l'interdit, et LFM3 le fait quand même sur chaque ligne d'un résultat.
_VERDICT_FINAL = re.compile(r"\s+[—-]\s+\**(?:VRAI|FAUX|INCERTAIN)\**\.?\s*$")
_ADRESSE = re.compile(r"(?:https?://)?(?:[a-z0-9-]+\.)+(?:com|org|net|io|dev|ai|fr|me|co)(?:/[^\s)\]`|]*)?", re.IGNORECASE)
_VERDICT = re.compile(r"(VRAI|FAUX|INCERTAIN)\b")
_PANNE = re.compile(r"didn't answer after \d+ attempts|^Provider said: HTTP \d+", re.MULTILINE)


def _cellules(ligne: str) -> list[str]:
    return [c.strip().strip("*").strip() for c in ligne.strip().strip("|").split("|")]


def _ligne_de_tableau(cellules: list[str], entete: list[str]) -> dict[str, str] | None:
    """2026-11-06 : quinze verdicts rendus en tableau, jetés, et la synthèse a repris les erreurs qu'ils corrigeaient."""
    colonne = lambda *mots: next((i for i, e in enumerate(entete) if any(m in e for m in mots) and i < len(cellules)), None)  # noqa: E731
    fait, verdict, source = colonne("affirmation", "fait", "constat"), colonne("verdict"), colonne("source")
    if fait is None or not cellules[fait]:
        return None
    prefixe = f"{cellules[verdict]} : " if verdict is not None and cellules[verdict] else ""
    return {"fait": prefixe + cellules[fait], "source": cellules[source] if source is not None else ""}


def _avec_ses_sources(constat: dict[str, str], notes: dict[str, str]) -> dict[str, str]:
    """2026-11-06 : sept constats sur sept citaient `[1]` et arrivaient sans source au vérificateur."""
    renvois = _RENVOI.findall(constat["fait"])
    adresses = [notes[r] for r in renvois if r in notes]
    if constat["source"] or not adresses:
        return constat
    return {"fait": _RENVOI.sub("", constat["fait"]).strip(), "source": " ".join(dict.fromkeys(adresses))}


def extraire(sortie: str) -> list[dict[str, str]]:
    """Les puces, ou les lignes de tableau, de la dernière section `Constats`. Sans section, rien : un récit n'est pas un constat."""
    marques = list(MARQUE.finditer(sortie or ""))
    if not marques:
        return []
    notes = {n: url.rstrip(").,") for n, url in _NOTE.findall(sortie)}
    constats = []
    entete: list[str] = []
    for ligne in sortie[marques[-1].end():].splitlines():
        if ligne.lstrip().startswith("#"):
            break
        if ligne.lstrip().startswith("|"):
            if _SEPARATEUR.match(ligne):
                continue
            cellules = _cellules(ligne)
            if not entete:
                entete = [c.lower() for c in cellules]
            elif (rangee := _ligne_de_tableau(cellules, entete)) is not None:
                constats.append(_avec_ses_sources(rangee, notes))
            continue
        m = PUCE.match(ligne)
        if m:
            fait, _, source = m.group(1).partition(" | ")
            fait = fait.replace("**", "").strip().strip("`")
            if fait:
                constats.append(_avec_ses_sources({"fait": fait, "source": source.strip().strip("`")}, notes))
    return constats


def verdicts(constats: list[dict[str, str]]) -> list[dict[str, str]]:
    """2026-11-06 : le vérificateur redit sa liste trois fois, dont une en résumé anglais sans verdict : 14 points, 42 constats."""
    return [c for c in constats if _VERDICT.match(c["fait"])] or constats


def adresses(constats: list[dict[str, Any]]) -> list[str]:
    """Les chercheurs citent dans le texte du fait (`Source: x.org/a`, `[x](https://x.org)`), et le vérificateur ne les redit pas."""
    trouvees = _ADRESSE.findall(" ".join(f"{c.get('fait', '')} {c.get('source', '')}" for c in constats))
    return list(dict.fromkeys(a.rstrip(".,;:)]") for a in trouvees))


def est_une_panne(sortie: str) -> bool:
    """2026-11-04 : « custom didn't answer after 3 attempts » est sorti en réussite et s'est affiché comme synthèse."""
    return bool(_PANNE.search(sortie or ""))


def _plat(c: dict[str, Any]) -> str:
    return re.sub(r"[^\w]+", " ", str(c.get("fait", "")).lower()).strip()


def uniques(constats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Le premier énoncé d'un fait. 2026-11-04 : 13 doublons sur 48 points, la vérification relisait deux fois les mêmes."""
    gardes: list[dict[str, Any]] = []
    for c in constats:
        plat = _plat(c)
        if not any(SequenceMatcher(None, plat, _plat(g)).ratio() >= RESSEMBLANCE for g in gardes):
            gardes.append(c)
    return gardes


def nettoyer_synthese(sortie: str) -> str:
    """Ce que voit l'opérateur : ni le récit de travail du modèle, ni le chemin de son bac à sable.

    2026-11-04 : « I'll inspect the actual project files… » ouvrait une synthèse, et `/workspace/` n'existe que pour lui."""
    corps = (sortie or "").strip()
    marques = list(MARQUE.finditer(corps))
    if marques and corps[:marques[-1].start()].strip():
        corps = corps[:marques[-1].start()].rstrip()
    lignes = corps.splitlines()
    while lignes and (not lignes[0].strip() or _NARRATION.match(lignes[0])):
        lignes.pop(0)
    while lignes and (not lignes[-1].strip() or _NARRATION.match(lignes[-1])):
        lignes.pop()
    lignes = [_VERDICT_FINAL.sub("", l) for l in lignes if not _REDITE.search(l)]
    # Les tâches d'avant le 2026-12-31 s'appelaient « Jarvis · … ».
    if lignes and re.search(r"(?:Hermes|Jarvis) · ", lignes[0]):
        lignes[0] = re.sub(r"(?:Hermes|Jarvis) · Synthèse", "", lignes[0]).strip(" —-*:")
    return _RACINE.sub("", "\n".join(lignes)).strip()


def ajouter(dossier: Path, etape: str, role: str, constats: list[dict[str, str]]) -> None:
    dossier.mkdir(parents=True, exist_ok=True)
    with (dossier / "constats.jsonl").open("a", encoding="utf-8") as f:
        for c in constats:
            f.write(json.dumps({"t": time.time(), "etape": etape, "role": role, **c}, ensure_ascii=False) + "\n")


def lire(dossier: Path) -> list[dict[str, Any]]:
    """Depuis le disque, jamais depuis la mémoire d'un tour."""
    chemin = dossier / "constats.jsonl"
    if not chemin.is_file():
        return []
    return [json.loads(l) for l in chemin.read_text(encoding="utf-8").splitlines() if l.strip()]
