"""Le rappel à 0, 25, 50, 75 et 100 % de la fenêtre servie (2026-11-06).

RULER répond « quelle longueur le modèle tient-il », en moyennant des tâches.
La décision de fenêtre posait une autre question, à laquelle
`experiments/kv-reel/mesure.py` répondait hors de tout banc, et sur trois
profondeurs seulement (2k, 32k, plein) : **à quel remplissage ce réglage
décroche-t-il, et où dans le document ?** Un 3/3 à 2k et à plein laissait
dans le noir tout l'intervalle, celui où travaille un agent.

Cinq paliers, cinq aiguilles posées à 0/25/50/75/100 % du document : le palier
dit le remplissage, la position dit ce qui se perd. Le débit est relevé au même
appel pour se lire à côté du rappel. Il n'entre pas dans le verdict : le seuil
de 15 tok/s de l'opérateur vise les MoE qui débordent, censés rester rapides ;
un dense se juge sur sa courbe (Bonsai 2 à 128k : 8,8 tok/s à plein).

Le foin est le dépôt lui-même : du texte varié, comme ce que lit un agent.
Longueurs au tokenizer du modèle servi, jamais en caractères. Une réponse
tronquée n'est pas notée : c'est la fenêtre qui s'est fermée, pas la mémoire
qui a lâché.
"""
from __future__ import annotations

import functools
import random
import re
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from backend.benchmark_suite.qualif.adaptateurs.base import (
    Adaptateur, AdaptateurIndisponible, Item, agregat_standard, noter, resultat_genere,
)
from backend.benchmark_suite.qualif.adaptateurs.ruler import (
    RAISONNEMENT_COUPE, raisonnement_coupe,
)
from backend.benchmark_suite.qualif.modele import IssueItem, Niveau

RACINE = Path(__file__).resolve().parents[4]

PALIERS = (0, 25, 50, 75, 100)
#: Poser les aiguilles sur les mêmes fractions que les paliers rend les deux
#: lectures comparables d'un coup d'œil : « le début se perd à 75 % ».
POSITIONS = PALIERS
CHOSES = ("le coffre de Minerve", "la balise du phare d'Ouessant", "le badge du laboratoire Hélios",
          "la consigne de la gare d'Aubrac", "le casier de l'atelier Vulcain")
OISEAUX = ("KESTREL", "MARLIN", "CORMORAN", "BALBUZARD", "SITTELLE", "TADORNE", "HARFANG", "GUILLEMOT")
#: De quoi citer cinq codes et résumer : assez de jetons pour que le débit
#: soit une mesure, pas l'écho des premiers jetons après le prefill.
SORTIE_JETONS = 1024
MARGE_GABARIT = 256
FOIN_MAX_CARACTERES = 8_000_000

_TIRETS = re.compile("[‐-―−]")


@functools.lru_cache(maxsize=1)
def foin() -> str:
    """La documentation et le code du dépôt, sans les fichiers qui citent les
    choses à retrouver : une aiguille en double fausserait la lecture."""
    fichiers = [RACINE / "CHANGELOG.md", *sorted((RACINE / "docs").rglob("*.md")),
                *sorted((RACINE / "backend").rglob("*.py"))]
    morceaux, total = [], 0
    for f in fichiers:
        texte = f.read_text(errors="ignore", encoding="utf-8")
        if CHOSES[0] in texte:
            continue
        morceaux.append(texte)
        total += len(texte)
        if total >= FOIN_MAX_CARACTERES:
            break
    return "\n\n".join(morceaux)


def aiguilles(graine: int) -> list[tuple[str, str]]:
    """Des codes tirés à chaque palier : un code figé finit dans la
    documentation du dépôt, donc dans le foin."""
    rng = random.Random(graine)
    return [(chose, f"{rng.randint(1000, 9999)}-{rng.choice(OISEAUX)}") for chose in CHOSES]


def composer(caracteres: int, graine: int, source: Optional[str] = None) -> tuple[str, list[str]]:
    """(consigne, codes attendus). À 0 caractère il ne reste que les aiguilles :
    c'est le palier 0 %, la référence sans foin."""
    source = source if source is not None else foin()
    paires = aiguilles(graine)
    corps = ""
    if caracteres > 0 and source:
        debut = graine % len(source)
        tours = caracteres // len(source) + 2
        corps = (source * tours)[debut:debut + caracteres]
    n = len(paires) - 1
    tranches = [corps[len(corps) * i // n:len(corps) * (i + 1) // n] for i in range(n)]
    morceaux = []
    for i, (chose, code) in enumerate(paires):
        morceaux.append(f"\n\nNOTE IMPORTANTE : le code d'accès pour {chose} est {code}.\n\n")
        if i < n:
            morceaux.append(tranches[i])
    question = ("\n\n---\nQuestion : quels sont les codes d'accès pour "
                + ", pour ".join(c for c, _ in paires)
                + " ? Donne d'abord les cinq codes, un par ligne, puis résume en environ "
                  "150 mots ce que contient le document ci-dessus.")
    return "".join(morceaux) + question, [code for _, code in paires]


async def ajuster(cible: int, graine: int, compter: Callable[[str], Awaitable[Optional[int]]],
                  source: Optional[str] = None) -> tuple[str, list[str], int]:
    """La consigne la plus proche de `cible` jetons sans la dépasser : au
    palier 100 %, un jeton de trop et llama-server refuse la requête."""
    texte, attendus = composer(0, graine, source)
    n = await compter(texte)
    if n is None:
        raise AdaptateurIndisponible("tokenizer du modèle servi injoignable (/tokenize)")
    if cible <= n:
        return texte, attendus, n
    caracteres = (cible - n) * 4
    meilleur = (texte, attendus, n)
    for _ in range(6):
        texte, attendus = composer(caracteres, graine, source)
        n = await compter(texte)
        if n is None:
            raise AdaptateurIndisponible("tokenizer du modèle servi injoignable (/tokenize)")
        if meilleur[2] < n <= cible:
            meilleur = (texte, attendus, n)
        if cible * 0.99 <= n <= cible:
            break
        caracteres = int(caracteres * cible * 0.995 / n)
    return meilleur


def retrouves(sortie: str, attendus: list[str]) -> dict[str, bool]:
    # Les traits d'union typographiques valent « - » : LFM3 écrivait
    # « 7394‑KESTREL » (U+2011), et la comparaison stricte notait 0/3 une
    # réponse exacte (2026-10-28). Un faux échec de mesure, pas de rappel.
    texte = _TIRETS.sub("-", sortie or "")
    return {code: code in texte for code in attendus}


def cible_du_palier(palier: int, utilisable: int) -> int:
    return utilisable * palier // 100


class AdaptateurRappelPaliers(Adaptateur):
    nom = "rappel_paliers"

    def _sortie(self, ctx) -> int:
        return int(ctx.options.get("max_tokens") or SORTIE_JETONS)

    def _utilisable(self, ctx) -> int:
        rt = getattr(ctx.executeur, "runtime", {}) or {}
        servi = rt.get("contexte_servi") or rt.get("contexte_demande") or 0
        return max(0, int(servi) - self._sortie(ctx) - MARGE_GABARIT)

    async def preparer(self, ctx):
        rt = getattr(ctx.executeur, "runtime", {}) or {}
        return {"paliers": list(PALIERS), "positions": list(POSITIONS),
                "fenetre_acceptee": rt.get("contexte_servi"),
                "fenetre_utilisable": self._utilisable(ctx), "sortie": self._sortie(ctx),
                "raisonnement": "coupe" if raisonnement_coupe(ctx) else "reglage_du_modele"}

    def items(self, ctx):
        utilisable = ctx.runner.get("fenetre_utilisable") or self._utilisable(ctx)
        echantillons = 3 if ctx.niveau == Niveau.DEEP_AUDIT else 1
        return [Item(id=f"palier{p}#{e}", categorie=f"palier_{p}",
                     donnees={"palier": p, "cible": cible_du_palier(p, utilisable),
                              "graine": 2026 + 7919 * e + p})
                for p in PALIERS for e in range(echantillons)]

    async def generer(self, item, ctx):
        d = item.donnees
        texte, attendus, n = await ajuster(d["cible"], d["graine"], ctx.executeur.compter_jetons)
        rep = await ctx.executeur.completer([{"role": "user", "content": texte}],
                                            max_tokens=self._sortie(ctx),
                                            **(RAISONNEMENT_COUPE if raisonnement_coupe(ctx) else {}))
        res = resultat_genere(item, sortie=rep.texte, mesures={**rep.mesures, "jetons_consigne": n},
                              modele_execute=rep.modele_execute, cible=ctx.cible,
                              finish_reason=rep.finish_reason, duree_s=rep.duree_s)
        res.detail["attendus"] = attendus
        res.detail["palier"] = d["palier"]
        return res

    def evaluer_un(self, item, res, ctx):
        trouve = retrouves(res.sortie_brute or "", res.detail["attendus"])
        perdues = [POSITIONS[i] for i, code in enumerate(res.detail["attendus"]) if not trouve[code]]
        return noter(res, sum(trouve.values()) / len(trouve), {"positions_perdues": perdues})

    def agreger(self, resultats, ctx):
        agg = agregat_standard(resultats)
        notes = [r for r in resultats if r.issue in (IssueItem.PASS, IssueItem.PARTIEL, IssueItem.ECHEC)
                 and r.score is not None]
        agg.update(lire_paliers(notes, jouables=len(resultats)))
        agg["fenetre_acceptee"] = ctx.runner.get("fenetre_acceptee")
        return agg


def lire_paliers(notes: list[Any], *, jouables: int) -> dict[str, Any]:
    """Le verdict d'une passe. Un palier non noté (tronqué, refusé) laisse
    `rappel_complet` à False : on ne valide pas ce qu'on n'a pas mesuré."""
    rappel: dict[int, list[float]] = {}
    debit: dict[int, list[float]] = {}
    perdues: dict[int, list[int]] = {}
    for r in notes:
        p = int(r.detail["palier"])
        rappel.setdefault(p, []).append(r.score)
        v = r.mesures.get("generation_tokens_per_s")
        if v:
            debit.setdefault(p, []).append(v)
        perdues.setdefault(p, []).extend(r.detail.get("positions_perdues") or [])
    moyenne = lambda vs: round(sum(vs) / len(vs), 4) if vs else None  # noqa: E731
    decrochage = next((p for p in PALIERS if min(rappel.get(p, [1.0])) < 0.999), None)
    tout_note = len(notes) == jouables and set(rappel) == set(PALIERS)
    return {
        "rappel_par_palier": {str(p): moyenne(rappel.get(p, [])) for p in PALIERS},
        "debit_par_palier": {str(p): moyenne(debit.get(p, [])) for p in PALIERS},
        "positions_perdues": {str(p): sorted(set(v)) for p, v in sorted(perdues.items()) if v},
        "palier_decrochage": decrochage,
        "rappel_moyen": moyenne([s for vs in rappel.values() for s in vs]),
        "debit_plein_tps": moyenne(debit.get(100, [])),
        "rappel_complet": bool(tout_note and decrochage is None),
    }
