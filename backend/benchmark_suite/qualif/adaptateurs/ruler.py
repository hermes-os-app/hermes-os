"""RULER — port des tâches synthétiques (NVIDIA/RULER, Apache-2.0).

Ce qui est porté : les gabarits de consigne de `scripts/data/synthetic`
(niah, variable_tracking, common_words_extraction, freq_words_extraction),
leurs paramètres par défaut, et les métriques `string_match_all`. Ce qui
ne l'est pas : le haystack « essay » (essais de Paul Graham, sous droit
d'auteur) — les variantes qui l'utilisent tournent ici sur le haystack
« noise » de RULER, ce qui les rend plus faciles et non comparables aux
chiffres publiés ; les tâches qa (SQuAD/HotpotQA, CC BY-SA).

Les longueurs se mesurent avec le tokenizer **du modèle servi**
(`/tokenize`), jamais en caractères : 32k annoncés en caractères font
8k jetons pour un modèle et 11k pour un autre.

Cinq fenêtres, cinq chiffres distincts, jamais confondus :
annoncée (`n_ctx_train` du GGUF), configurée (profil du catalogue),
acceptée (`n_ctx` que le serveur a réellement ouvert), utilisable (la
plus grande longueur jouable, réponse comprise), effective (la plus
grande longueur dont elle **et toutes les plus courtes** atteignent le
seuil). Une réponse tronquée à une longueur ne la fait pas échouer : elle
la laisse non mesurée, et la chaîne effective s'arrête là.
"""
from __future__ import annotations

import random
import string
from collections import Counter
from typing import Any, Callable, Optional

from backend.benchmark_suite.qualif.adaptateurs.base import (
    Adaptateur, AdaptateurIndisponible, Item, agregat_standard, noter, resultat_genere,
    resultat_tour,
)
from backend.benchmark_suite.qualif.modele import IssueItem, ModeExecution, Niveau

GRILLE = (4096, 8192, 16384, 32768, 65536, 131072, 262144)
#: Le seuil de RULER : le score de Llama-2-7B à 4k (85,6 %).
SEUIL_EFFECTIF = 0.856
TACHES = ("niah_single", "niah_multikey", "niah_multivalue", "niah_multiquery", "vt", "cwe", "fwe")
QUICK_TACHES = ("niah_single", "vt")

# ── Gabarits RULER (scripts/data/synthetic/constants.py) ──────────────

NIAH = ("Some special magic {type_needle_v} are hidden within the following text. Make sure "
        "to memorize it. I will quiz you about the {type_needle_v} afterwards.\n{context}\n"
        "What are all the special magic {type_needle_v} for {query} mentioned in the provided text?")
NIAH_AIGUILLE = "One of the special magic {type_needle_v} for {key} is: {value}."
BRUIT = "The grass is green. The sky is blue. The sun is yellow. Here we go. There and back again."
VT = ("Memorize and track the chain(s) of variable assignment hidden in the following text.\n\n"
      "{context}\nQuestion: Find all variables that are assigned the value {query} in the text above.")
CWE = ("Below is a numbered list of words. In these words, some appear more often than others. "
       "Memorize the ones that appear most often.\n{context}\nQuestion: What are the 10 most "
       "common words in the above list?")
FWE = ("Read the following coded text and track the frequency of each coded word. Find the three "
       "most frequently appeared coded words. {context}\nQuestion: Do not provide any "
       "explanation. Please ignore the dots '....'. What are the three most frequently "
       "appeared words in the above coded text?")

_CONSONNES = "bcdfghjklmnprstvz"
_VOYELLES = "aeiou"


def _mot(rng: random.Random, syllabes: int = 3) -> str:
    """Un pseudo-mot prononçable : RULER tire des mots anglais
    (wonderwords) ; un lexique figé suffit à la tâche et évite une
    dépendance de plus."""
    return "".join(rng.choice(_CONSONNES) + rng.choice(_VOYELLES) for _ in range(syllabes))


def _cle(rng: random.Random) -> str:
    return f"{_mot(rng, 2)}-{_mot(rng, 3)}"


def _nombre(rng: random.Random) -> str:
    return str(rng.randint(1_000_000, 9_999_999))


def _inserer(phrases: list[str], aiguilles: list[str], rng: random.Random) -> str:
    positions = sorted(rng.sample(range(len(phrases) + 1), len(aiguilles)))
    sortie, j = [], 0
    for i in range(len(phrases) + 1):
        while j < len(positions) and positions[j] == i:
            sortie.append(aiguilles[j])
            j += 1
        if i < len(phrases):
            sortie.append(phrases[i])
    return " ".join(sortie)


def generer_tache(tache: str, unites: int, graine: int) -> tuple[str, list[str]]:
    """(consigne, réponses attendues) pour `unites` unités de remplissage.
    Déterministe : même graine, même texte."""
    rng = random.Random(graine)
    if tache.startswith("niah"):
        n_k, n_v, n_q = {"niah_single": (1, 1, 1), "niah_multikey": (1, 1, 1),
                         "niah_multivalue": (1, 4, 1), "niah_multiquery": (4, 1, 4)}[tache]
        cles = [_cle(rng) for _ in range(max(n_k, n_q))]
        aiguilles, attendus = [], []
        for k in cles:
            valeurs = [_nombre(rng) for _ in range(n_v)]
            aiguilles += [NIAH_AIGUILLE.format(type_needle_v="numbers", key=k, value=v)
                          for v in valeurs]
            attendus += valeurs
        rng.shuffle(aiguilles)
        if tache == "niah_multikey":
            # Haystack « needle » de RULER : le foin n'est fait que d'aiguilles
            # leurres, d'autres clés et d'autres nombres.
            phrases = [NIAH_AIGUILLE.format(type_needle_v="numbers", key=_cle(rng),
                                            value=_nombre(rng)) for _ in range(unites)]
        else:
            phrases = [BRUIT] * unites
        requete = cles[0] if n_q == 1 else ", ".join(cles[:-1]) + ", and " + cles[-1]
        texte = NIAH.format(type_needle_v="numbers", context=_inserer(phrases, aiguilles, rng),
                            query=requete)
        return texte, attendus
    if tache == "vt":
        valeur = str(rng.randint(10000, 99999))
        noms = ["".join(rng.choices(string.ascii_uppercase, k=5)) for _ in range(5)]
        chaine = [f"VAR {noms[0]} = {valeur}"] + [f"VAR {noms[i]} = VAR {noms[i - 1]}"
                                                  for i in range(1, 5)]
        positions = sorted(rng.sample(range(unites + 1), len(chaine)))
        sortie, j = [], 0
        for i in range(unites + 1):
            while j < len(positions) and positions[j] == i:
                sortie.append(chaine[j] + ".")
                j += 1
            if i < unites:
                sortie.append(BRUIT)
        return VT.format(context=" ".join(sortie), query=valeur), noms
    if tache == "cwe":
        communs = [_mot(rng) for _ in range(10)]
        rares = [_mot(rng) for _ in range(max(1, unites))]
        liste = communs * 30 + rares * 3
        rng.shuffle(liste)
        contexte = "\n".join(f"{i + 1}. {m}" for i, m in enumerate(liste))
        return CWE.format(context=contexte), communs
    if tache == "fwe":
        vocab = ["".join(rng.choices(string.ascii_lowercase, k=6)) for _ in range(max(10, unites // 4))]
        # Zipf alpha=2 comme RULER : le rang 1 domine, les rangs 2-3 restent séparables.
        poids = [1 / (r + 1) ** 2.0 for r in range(len(vocab))]
        mots = rng.choices(vocab, weights=poids, k=max(30, unites))
        top = [m for m, _ in Counter(mots).most_common(3)]
        return FWE.format(context=" .... ".join(mots)), top
    raise ValueError(f"tâche RULER inconnue {tache!r}")


#: Unités de remplissage par jeton, ordre de grandeur — corrigé ensuite
#: par le tokenizer réel.
_UNITES_PAR_JETON = {"niah_single": 1 / 20, "niah_multikey": 1 / 22, "niah_multivalue": 1 / 20,
                     "niah_multiquery": 1 / 20, "vt": 1 / 20, "cwe": 1 / 7, "fwe": 1 / 5}


async def ajuster(tache: str, cible: int, graine: int,
                  compter: Callable[[str], Any]) -> tuple[str, list[str], int]:
    """La plus longue consigne sous `cible` jetons (à 3 % près), mesurée
    par le tokenizer du modèle servi. Recherche par proportion puis
    resserrage — cinq mesures au plus."""
    unites = max(4, int(cible * _UNITES_PAR_JETON[tache]))
    meilleur: Optional[tuple[str, list[str], int]] = None
    for _ in range(6):
        texte, attendus = generer_tache(tache, unites, graine)
        n = await compter(texte)
        if n is None:
            raise AdaptateurIndisponible("tokenizer du modèle servi injoignable (/tokenize)")
        if n <= cible and (meilleur is None or n > meilleur[2]):
            meilleur = (texte, attendus, n)
        if 0.97 * cible <= n <= cible:
            break
        unites = max(4, int(unites * (0.985 * cible / n)))
    if meilleur is None:
        raise AdaptateurIndisponible(f"impossible de tenir {tache} sous {cible} jetons")
    return meilleur


def string_match_all(sortie: str, attendus: list[str]) -> float:
    s = (sortie or "").lower()
    return sum(1 for a in attendus if a.lower() in s) / len(attendus) if attendus else 0.0


def longueurs(utilisable: int, niveau: Niveau) -> list[int]:
    grille = [l for l in GRILLE if l <= utilisable]
    if utilisable >= 4096 and (not grille or utilisable > grille[-1] * 1.15):
        grille.append(utilisable // 1024 * 1024)
    if not grille:
        return []
    voulu = {Niveau.QUICK: 3, Niveau.ROLE_QUALIFICATION: 4, Niveau.DEEP_AUDIT: 6}[niveau]
    if len(grille) <= voulu:
        return grille
    # Extrêmes toujours inclus : la plus courte ancre la chaîne effective,
    # la plus longue est la question posée.
    pas = (len(grille) - 1) / (voulu - 1)
    return sorted({grille[round(i * pas)] for i in range(voulu)})


def contexte_effectif(par_longueur: dict[int, Optional[float]], seuil: float) -> int:
    effectif = 0
    for l in sorted(par_longueur):
        s = par_longueur[l]
        if s is None or s < seuil:
            break
        effectif = l
    return effectif


#: RULER se joue raisonnement coupé, comme le protocole d'origine (réponse
#: directe, quelques dizaines de jetons). Mesuré le 2026-10-14 sur
#: lfm2.5-2.6b : cwe@4096 consommait les 16 384 jetons de sortie en
#: raisonnement (31 911 caractères, contenu vide) — tronqué en direct en
#: 150-285 s, 600 s de délai dépassé par l'agent. On notait alors la
#: fenêtre de sortie, pas la tenue du contexte. Les deux champs, parce que
#: `enable_thinking` n'est lu que par les gabarits qui le connaissent :
#: celui de LFM2.5 l'ignore (389 caractères de raisonnement sur une
#: question triviale), `reasoning_budget_tokens: 0` le coupe (0).
RAISONNEMENT_COUPE = {"think": False, "reasoning_budget_tokens": 0}


def raisonnement_coupe(ctx) -> bool:
    """`options.raisonnement: true` rejoue l'ancien protocole (1.0)."""
    return not ctx.options.get("raisonnement")


class AdaptateurRuler(Adaptateur):
    nom = "ruler"

    def _utilisable(self, ctx) -> int:
        rt = getattr(ctx.executeur, "runtime", {}) or {}
        servi = rt.get("contexte_servi") or rt.get("contexte_demande") or 0
        marge = int(ctx.options.get("max_tokens") or getattr(
            getattr(ctx.executeur, "reglage", None), "max_tokens", 4096) or 4096)
        if ctx.mode == ModeExecution.HERMES_AGENT:
            # Prompt système et schémas d'outils de l'agent : mesurés à
            # ~14k jetons sur hermes-agent 0.21 ; surchargeable.
            marge += int(ctx.options.get("surcout_agent_jetons") or 16000)
        return max(0, int(servi) - marge - 256)

    async def preparer(self, ctx):
        rt = getattr(ctx.executeur, "runtime", {}) or {}
        utilisable = self._utilisable(ctx)
        return {"gabarits": "RULER scripts/data/synthetic (port)", "graine": 2026,
                "seuil_contexte_effectif": float(ctx.options.get("seuil") or SEUIL_EFFECTIF),
                "fenetre_annoncee": rt.get("contexte_annonce"),
                "fenetre_configuree": rt.get("contexte_configure"),
                "fenetre_acceptee": rt.get("contexte_servi"),
                "fenetre_utilisable": utilisable,
                "raisonnement": "coupe" if raisonnement_coupe(ctx) else "reglage_du_modele",
                "longueurs": longueurs(utilisable, ctx.niveau)}

    def items(self, ctx):
        ls = ctx.runner.get("longueurs") or longueurs(self._utilisable(ctx), ctx.niveau)
        taches = QUICK_TACHES if ctx.niveau == Niveau.QUICK else TACHES
        echantillons = 3 if ctx.niveau == Niveau.DEEP_AUDIT else 1
        return [Item(id=f"{t}@{l}#{e}", categorie=t,
                     donnees={"tache": t, "longueur": l, "graine": 2026 + 7919 * e + l})
                for l in ls for t in taches for e in range(echantillons)]

    async def generer(self, item, ctx):
        d = item.donnees
        texte, attendus, n = await ajuster(d["tache"], d["longueur"], d["graine"],
                                           ctx.executeur.compter_jetons)
        mesures = {"jetons_consigne": n}
        coupe = raisonnement_coupe(ctx)
        if ctx.mode == ModeExecution.HERMES_AGENT:
            ws = ctx.dossier / "workspaces" / item.id.replace("@", "_").replace("#", "_")
            ws.mkdir(parents=True, exist_ok=True)
            tour = await ctx.executeur.tour(texte, str(ws), delai=ctx.delai_item_s,
                                            **({"reglage": dict(RAISONNEMENT_COUPE)} if coupe else {}))
            res = resultat_tour(item, tour, ctx, ws)
            res.mesures.update(mesures)
        else:
            rep = await ctx.executeur.completer([{"role": "user", "content": texte}],
                                                max_tokens=ctx.options.get("max_tokens"),
                                                **(RAISONNEMENT_COUPE if coupe else {}))
            res = resultat_genere(item, sortie=rep.texte, mesures={**rep.mesures, **mesures},
                                  modele_execute=rep.modele_execute, cible=ctx.cible,
                                  finish_reason=rep.finish_reason, duree_s=rep.duree_s)
        res.detail["attendus"] = attendus
        res.detail["longueur"] = d["longueur"]
        return res

    def evaluer_un(self, item, res, ctx):
        return noter(res, string_match_all(res.sortie_brute or "", res.detail["attendus"]))

    def agreger(self, resultats, ctx):
        agg = agregat_standard(resultats)
        par_l: dict[int, list[float]] = {}
        for r in resultats:
            l = int(r.item_id.split("@")[1].split("#")[0])
            par_l.setdefault(l, [])
            if r.issue in (IssueItem.PASS, IssueItem.PARTIEL, IssueItem.ECHEC) and r.score is not None:
                par_l[l].append(r.score)
        par_longueur = {l: (round(sum(v) / len(v), 4) if v else None) for l, v in sorted(par_l.items())}
        seuil = float(ctx.runner.get("seuil_contexte_effectif") or SEUIL_EFFECTIF)
        notes = [s for v in par_l.values() for s in v]
        agg.update({
            "score_moyen": round(sum(notes) / len(notes), 4) if notes else None,
            "score_par_longueur": {str(l): s for l, s in par_longueur.items()},
            "contexte_effectif": contexte_effectif(par_longueur, seuil) if notes else None,
            "seuil": seuil,
            **{k: ctx.runner.get(k) for k in ("fenetre_annoncee", "fenetre_configuree",
                                               "fenetre_acceptee", "fenetre_utilisable")},
        })
        return agg
