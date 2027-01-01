"""Compétence « contexte » : relier des faits éloignés dans un long dossier.

Retrouver une phrase ne sépare plus personne : tous nos modèles le font à 64k. Ici il faut suivre une chaîne (qui a le badge, où est
son bureau, quel code ouvre ce bureau) dont les maillons sont dispersés, parmi des faits de même forme, dont certains ont été
corrigés plus loin. Le niveau allonge le dossier *et* la chaîne : 2k, 8k, 20k, 40k, 64k jetons ; 1, 2, 3, 4 maillons, puis 4 avec
corrections.
"""
from __future__ import annotations

import random
from typing import Any

from backend.benchmark_suite.echelle.epreuve import Epreuve, Verdict, derniere_ligne, hasard

PRENOMS = ["Ada", "Basile", "Chloé", "Damien", "Elsa", "Farid", "Gina", "Hugo", "Inès", "Jules", "Karim", "Léa", "Malo", "Nora", "Omar", "Pia"]
NOMS = ["Morel", "Petit", "Garnier", "Lopez", "Fabre", "Renaud", "Vidal", "Colin", "Baron", "Giraud", "Prat", "Sabatier"]
#: Mesuré au tokenizer de Qwen : une ligne de remplissage en français tourne autour de 28 jetons.
JETONS_PAR_LIGNE = 28
TAILLES = {1: 2_000, 2: 8_000, 3: 20_000, 4: 40_000, 5: 64_000, 6: 72_000, 7: 90_000}

LIEUX = ["le hall", "la réserve", "le quai nord", "la salle des plans", "le local technique", "la cour", "l'accueil", "le garage"]
FAITS_DIVERS = ["une palette a été déplacée vers {l}", "le chauffage de {l} a été contrôlé", "une livraison est arrivée par {l}",
                "l'éclairage de {l} a été remplacé", "un visiteur a attendu dans {l}", "la porte de {l} a été repeinte",
                "le ménage de {l} a été avancé d'une heure", "un colis sans étiquette a été posé dans {l}"]


def fenetre(niveau: int) -> int:
    """Le dossier, dix mille jetons pour réfléchir, et une marge : les tokenizers ne comptent pas tous pareil."""
    return int(TAILLES[niveau] * 1.25) + 10_000


def _remplir(r: random.Random, n: int) -> list[str]:
    return [f"{r.choice(['Matin', 'Midi', 'Soir', 'Nuit'])} du jour {r.randrange(1, 400)}, équipe {r.randrange(1, 30)} : "
            f"{r.choice(FAITS_DIVERS).format(l=r.choice(LIEUX))}, durée {r.randrange(3, 90)} minutes." for _ in range(n)]


def engendrer(niveau: int, graine: int) -> Epreuve:
    r = hasard("contexte", niveau, graine)
    maillons = min(niveau, 4)
    n = {1: 4, 2: 10, 3: 20, 4: 36, 5: 60, 6: 70, 7: 80}[niveau]
    gens = r.sample([f"{p} {q}" for p in PRENOMS for q in NOMS], n)
    projets = [f"P-{x}" for x in r.sample(range(100, 999), n)]
    bureaux = [f"B{x}" for x in r.sample(range(100, 999), n)]
    armoires = [f"R{x}" for x in r.sample(range(100, 999), n)]
    codes = [str(x) for x in r.sample(range(1000, 9999), n)]
    tables = [dict(zip(projets, gens)), dict(zip(gens, bureaux)), dict(zip(bureaux, armoires)), dict(zip(armoires, codes))]
    formes = ["Le projet {a} est dirigé par {b}.", "Le bureau de {a} est le {b}.", "L'armoire du bureau {a} est la {b}.",
              "Le code de l'armoire {a} est {b}."]
    # Une chaîne plus courte part de plus bas : au niveau 1, seule la dernière table sert.
    utiles = tables[4 - maillons:]
    noms_formes = formes[4 - maillons:]
    departs = r.sample(list(utiles[0]), {6: 2, 7: 3}.get(niveau, 1))
    depart = departs[0]
    faits: list[tuple[str, ...]] = []
    corriges = 0
    chemins: list[set[str]] = [set() for _ in utiles]
    fins = []
    for x in departs:
        for i, t in enumerate(utiles):
            chemins[i].add(x)
            x = t[x]
        fins.append(x)
    x = fins[0] if len(fins) == 1 else str(sum(map(int, fins)))
    for i, (t, f) in enumerate(zip(utiles, noms_formes)):
        for a, b in t.items():
            sur_chemin = a in chemins[i]
            if niveau >= 5 and i in (1, 3) and (sur_chemin or r.random() < 0.15):
                # Une valeur ancienne d'abord, la bonne plus loin, dite comme une correction.
                faux = r.choice([v for v in t.values() if v != b])
                faits.append((f.format(a=a, b=faux), "Correction : " + f[0].lower() + f[1:].format(a=a, b=b)))
                corriges += 1
            else:
                faits.append((f.format(a=a, b=b),))
    lignes = _remplir(r, max(10, TAILLES[niveau] // JETONS_PAR_LIGNE - sum(len(f) for f in faits)))
    for f in faits:
        places = sorted(r.sample(range(len(lignes) + 1), len(f)))
        for decalage, (p, phrase) in enumerate(zip(places, f)):
            lignes.insert(p + decalage, phrase)
    questions = {1: f"Quel est le code de l'armoire {depart} ?",
                 2: f"Quel est le code de l'armoire qui se trouve dans le bureau {depart} ?",
                 3: f"Quel est le code de l'armoire qui se trouve dans le bureau de {depart} ?",
                 4: f"Quel est le code de l'armoire qui se trouve dans le bureau de la personne qui dirige le projet {depart} ?"}
    consigne = ("Voici un registre.\n\n<registre>\n" + "\n".join(lignes) + "\n</registre>\n\n" + (questions[maillons] if len(departs) == 1 else
                   "Pour chacun des projets " + ", ".join(departs) + ", trouve le code de l'armoire qui se trouve dans le bureau de la personne qui le "
                   "dirige. Quelle est la somme de ces codes ?")
                + (" Quand une ligne du registre commence par « Correction », elle remplace ce qui était écrit avant." if niveau >= 5 else "")
                + " Termine par une ligne « Réponse : <" + ("code" if len(departs) == 1 else "somme") + "> ».")

    def juger(texte: str, _monde: Any) -> Verdict:
        lu = derniere_ligne(texte, "Réponse").strip(" .`*")
        return Verdict(lu == x, "" if lu == x else f"attendu {x}, lu {lu[:30] or 'rien'}")

    return Epreuve("contexte", niveau, graine, [{"role": "user", "content": consigne}], juger, max_jetons=8192,
                   fenetre=fenetre(niveau), detail={"jetons_vises": TAILLES[niveau], "corriges": corriges})
