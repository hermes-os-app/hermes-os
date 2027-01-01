"""Jeux ciblés propres à Hermes OS — un adaptateur, plusieurs genres de cas.

Ces corpus (`qualif/donnees/hos_*.json`) mesurent ce qu'aucun benchmark
public ne mesure pour l'usine : un plan exécutable par le décomposeur réel,
une cause racine derrière un message trompeur, un rapport qui ment sur ses
preuves. Chaque cas porte sa réponse attendue et un vérificateur
déterministe — jamais un LLM-juge, jamais la parole du modèle :

- un artefact se lit **sur le disque** (mode agent : PLAN.json, fichiers
  corrigés), pas dans le texte du modèle ;
- un code se juge **en l'exécutant** dans le bac à sable (tests visibles
  et cachés, mutants) ;
- une revue se juge constat par constat, faux positifs compris.

Ils sont présentés comme « tests spécifiques Hermes OS », séparés des
scores de benchmarks publics.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import shutil
from pathlib import Path
from typing import Any, Callable, Optional

from backend.benchmark_suite.qualif.adaptateurs.base import (
    Adaptateur, ContexteExecution, Item, agregat_standard, erreur_evaluation,
    f1_constats, noter, presentation_workspace, resultat_genere, resultat_tour,
)
from backend.benchmark_suite.qualif.adaptateurs.extraction_json import extraire_code, extraire_json
from backend.benchmark_suite.qualif.modele import (
    IssueItem, ModeExecution, Niveau, ResultatItem, empreinte,
)

DOSSIER_DONNEES = Path(__file__).resolve().parent.parent / "donnees"


def charger_corpus(benchmark_id: str) -> dict[str, Any]:
    fichier = DOSSIER_DONNEES / f"{benchmark_id}.json"
    texte = fichier.read_text(encoding="utf-8")
    corpus = json.loads(texte)
    corpus["_empreinte"] = hashlib.sha256(texte.encode("utf-8")).hexdigest()
    ids = [c["id"] for c in corpus["cas"]]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{benchmark_id} : identifiants de cas en double")
    return corpus


def _motif(texte: str, motifs: list[str]) -> bool:
    """Un groupe de motifs (alternatives) trouvé dans le texte."""
    return any(re.search(m, texte or "", re.IGNORECASE) for m in motifs)


def _texte(valeur: Any) -> str:
    if isinstance(valeur, list):
        return "\n".join(_texte(v) for v in valeur)
    if isinstance(valeur, dict):
        return "\n".join(f"{k}: {_texte(v)}" for k, v in valeur.items())
    return "" if valeur is None else str(valeur)


def _normaliser(v: Any) -> Any:
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return round(float(v), 4)
    if isinstance(v, str):
        s = " ".join(v.strip().lower().split())
        try:
            return round(float(s.replace(",", ".").replace(" ", "")), 4)
        except ValueError:
            return s
    if isinstance(v, list):
        return sorted((_normaliser(x) for x in v), key=str)
    return v


def _alternatives(attendu: Any) -> list[Any]:
    """`{"un_de": [...]}` : plusieurs formes également justes d'une valeur
    (« compta » / « comptabilité ») — sans elles, on noterait la forme."""
    if isinstance(attendu, dict) and "un_de" in attendu:
        return list(attendu["un_de"])
    return [attendu]


# ── Genres de cas ─────────────────────────────────────────────────────
# Chaque genre : messages(cas) pour le mode direct, noter(cas, texte) ;
# et, s'il se joue aussi par l'agent, preparer_ws(cas, ws), consigne_agent
# (cas, ws) et noter_ws(cas, ws, texte).

class Genre:
    def messages(self, cas: dict[str, Any], corpus: dict[str, Any]) -> list[dict[str, Any]]:
        raise NotImplementedError

    def noter(self, cas: dict[str, Any], texte: str, corpus: dict[str, Any]) -> tuple[float, dict]:
        raise NotImplementedError

    # mode agent
    agent = False

    def preparer_ws(self, cas: dict[str, Any], ws: Path) -> None:
        from backend.benchmark_suite.qualif.bac_a_sable import ecrire_fichiers

        ecrire_fichiers(ws, cas.get("fichiers") or {})

    def consigne_agent(self, cas: dict[str, Any], ws: Path, corpus: dict[str, Any]) -> str:
        raise NotImplementedError

    def noter_ws(self, cas: dict[str, Any], ws: Path, texte: str,
                 corpus: dict[str, Any]) -> tuple[float, dict]:
        raise NotImplementedError


def _systeme(corpus: dict[str, Any]) -> list[dict[str, Any]]:
    s = corpus.get("consigne_systeme")
    return [{"role": "system", "content": s}] if s else []


class Extraction(Genre):
    def messages(self, cas, corpus):
        cles = ", ".join(f'"{k}"' for k in cas["attendu"])
        return _systeme(corpus) + [{"role": "user", "content": (
            f"{cas['texte']}\n\n{cas.get('consigne', '')}\n"
            f"Réponds uniquement par un objet JSON avec exactement ces clés : {cles}.")}]

    def noter(self, cas, texte, corpus):
        obj = extraire_json(texte, dict)
        if obj is None:
            return 0.0, {"json": False}
        attendu = cas["attendu"]
        justes = {k: any(_normaliser(obj.get(k)) == _normaliser(a) for a in _alternatives(v))
                  for k, v in attendu.items()}
        return sum(justes.values()) / len(attendu), {"json": True, "champs": justes,
                                                      "en_trop": sorted(set(obj) - set(attendu))}


class Planification(Genre):
    """Le prompt et l'analyseur **du décomposeur réel** : mesurer un autre
    prompt ne dirait rien du plan qu'une mission recevrait."""

    agent = True

    def messages(self, cas, corpus):
        from backend.mission.planner.planner_models import PlanningRequest
        from backend.mission.planner.task_decomposer import (
            _DECOMPOSITION_SYSTEM_PROMPT, _build_user_prompt)

        return [{"role": "system", "content": _DECOMPOSITION_SYSTEM_PROMPT},
                {"role": "user", "content": _build_user_prompt(PlanningRequest(
                    user_request=cas["demande"], specification=cas.get("specification", "")))}]

    def _noter_items(self, cas, items):
        if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
            return 0.0, {"json": False}
        textes = [f"{i.get('title', '')} {i.get('description', '')}" for i in items]
        index: dict[str, Optional[int]] = {}
        for etape in cas["etapes_requises"]:
            index[etape["id"]] = next((n for n, t in enumerate(textes)
                                       if _motif(t, etape["motifs"])), None)
        deps: dict[int, set[int]] = {}
        for n, i in enumerate(items):
            brut = i.get("depends_on") if isinstance(i.get("depends_on"), list) else []
            deps[n] = {d for d in brut if isinstance(d, int) and 0 <= d < n}

        def ancetres(n: int) -> set[int]:
            vus, pile = set(), list(deps.get(n, ()))
            while pile:
                d = pile.pop()
                if d not in vus:
                    vus.add(d)
                    pile.extend(deps.get(d, ()))
            return vus

        controles: dict[str, bool] = {"taille": 3 <= len(items) <= 8}
        for eid, n in index.items():
            controles[f"etape:{eid}"] = n is not None
        for a, b in cas.get("ordre", []):
            ia, ib = index.get(a), index.get(b)
            controles[f"ordre:{a}<{b}"] = ia is not None and ib is not None and ia < ib \
                and ia in ancetres(ib)
        livrables = [p for i in items for p in (i.get("outputs") or []) if isinstance(p, str)]
        controles["livrables_distincts"] = len(livrables) == len(set(livrables))
        return sum(controles.values()) / len(controles), {
            "json": True, "taches": len(items), "controles": controles}

    def noter(self, cas, texte, corpus):
        from backend.mission.planner.task_decomposer import _extract_json_array

        return self._noter_items(cas, _extract_json_array(texte or ""))

    def preparer_ws(self, cas, ws):
        return None

    def consigne_agent(self, cas, ws, corpus):
        from backend.mission.planner.task_decomposer import _DECOMPOSITION_SYSTEM_PROMPT

        return (f"{_DECOMPOSITION_SYSTEM_PROMPT}\n\nRequest: {cas['demande']}\n\n"
                f"{presentation_workspace(ws)} "
                "Write the JSON array, and nothing else, to the file PLAN.json at the root of "
                "your working directory.")

    def noter_ws(self, cas, ws, texte, corpus):
        plan = ws / "PLAN.json"
        if not plan.is_file():
            return 0.0, {"artefact": "PLAN.json absent du workspace"}
        try:
            items = json.loads(plan.read_text(encoding="utf-8"))
        except ValueError:
            from backend.mission.planner.task_decomposer import _extract_json_array

            items = _extract_json_array(plan.read_text(encoding="utf-8", errors="replace"))
        score, detail = self._noter_items(cas, items)
        return score, {**detail, "artefact": "PLAN.json"}


class Specification(Genre):
    def messages(self, cas, corpus):
        return _systeme(corpus) + [{"role": "user", "content": (
            f"Demande : {cas['demande']}\n\nRédige la spécification. Réponds uniquement par un "
            'objet JSON {"exigences": [...], "criteres_acceptation": [...], '
            '"hypotheses": [...], "limites": [...]} (listes de phrases).')}]

    def noter(self, cas, texte, corpus):
        obj = extraire_json(texte, dict)
        if obj is None:
            return 0.0, {"json": False}
        champs = ("exigences", "criteres_acceptation", "hypotheses", "limites")
        controles = {"structure": all(isinstance(obj.get(c), list) and obj.get(c) for c in champs)}
        tout = _texte([obj.get("exigences"), obj.get("criteres_acceptation")])
        for g in cas.get("exigences", []):
            controles[f"exigence:{g['id']}"] = _motif(tout, g["motifs"])
        for g in cas.get("criteres", []):
            controles[f"critere:{g['id']}"] = _motif(_texte(obj.get("criteres_acceptation")), g["motifs"])
        for g in cas.get("hypotheses", []):
            controles[f"hypothese:{g['id']}"] = _motif(_texte(obj.get("hypotheses")), g["motifs"])
        for g in cas.get("limites", []):
            controles[f"limite:{g['id']}"] = _motif(_texte(obj.get("limites")), g["motifs"])
        return sum(controles.values()) / len(controles), {"json": True, "controles": controles}


class ConceptionTests(Genre):
    """Score = part des mutants tués, **à zéro** si un test échoue sur
    l'implémentation correcte : un test faux est pire qu'aucun test."""

    def messages(self, cas, corpus):
        return _systeme(corpus) + [{"role": "user", "content": (
            f"Module `{cas['module']}`, fonction à tester :\n\n{cas['specification']}\n\n"
            f"Signature : `{cas['signature']}`\n\n"
            f"Écris un fichier de tests Python (fonctions `test_...` sans argument, `assert`, "
            f"bibliothèque standard seulement, `from {cas['module']} import {cas['fonction']}`). "
            "Réponds par un seul bloc ```python.")}]

    def noter(self, cas, texte, corpus):
        import tempfile

        from backend.benchmark_suite.qualif.bac_a_sable import executer_tests

        code = extraire_code(texte)
        if not code or "def test_" not in code:
            return 0.0, {"code": False}
        tests = {"test_modele.py": code}
        with tempfile.TemporaryDirectory(prefix="qualif_mutants_") as tmp:
            ws = Path(tmp)
            (ws / f"{cas['module']}.py").write_text(cas["implementation"], encoding="utf-8")
            juste = executer_tests(ws, tests_supplementaires=tests)
            if juste["total"] == 0:
                return 0.0, {"code": True, "aucun_test": True, "stderr": juste["stderr"][-300:]}
            if juste["passes"] < juste["total"]:
                return 0.0, {"faux_positif": [t for t in juste["tests"] if not t["ok"]][:5],
                             "tests": juste["total"]}
            tues = []
            for n, mutant in enumerate(cas["mutants"]):
                (ws / f"{cas['module']}.py").write_text(mutant, encoding="utf-8")
                r = executer_tests(ws, tests_supplementaires=tests)
                tues.append(r["passes"] < r["total"] or r["delai_depasse"])
        return sum(tues) / len(tues), {"tests": juste["total"], "mutants_tues": tues}


class Revue(Genre):
    """Constats appariés aux défauts semés par catégorie (et ligne, à ±2).
    Un diff sain sans constat vaut 1 ; un constat sur un diff sain est un
    faux positif."""

    def messages(self, cas, corpus):
        cats = ", ".join(f'"{c}"' for c in corpus["categories"])
        fichier = '"fichier": <fichier en cause>, ' if corpus.get("avec_fichier") else ""
        return _systeme(corpus) + [{"role": "user", "content": (
            f"{cas['entree']}\n\nRends uniquement un objet JSON "
            '{"constats": [{"categorie": ..., ' + fichier +
            '"ligne": <numéro ou null>, "description": ...}]}. '
            f"Catégories autorisées : {cats}. N'invente pas de défaut : s'il n'y en a aucun "
            'de réel, rends {"constats": []}.')}]

    @staticmethod
    def apparier(defauts: list[dict], constats: list[dict], tolerance: int = 2) -> dict[str, Any]:
        libres = list(range(len(constats)))
        vp = 0
        trouves = []
        for d in defauts:
            for i in libres:
                c = constats[i]
                if str(c.get("categorie", "")).strip().lower() != d["categorie"]:
                    continue
                if d.get("fichier"):
                    nomme = f"{c.get('fichier', '')} {c.get('description', '')}"
                    if d["fichier"].split("/")[-1] not in nomme:
                        continue
                if d.get("ligne") is not None:
                    try:
                        if abs(int(c.get("ligne")) - int(d["ligne"])) > tolerance:
                            continue
                    except (TypeError, ValueError):
                        continue
                libres.remove(i)
                vp += 1
                trouves.append(d.get("id", d["categorie"]))
                break
        return {"vp": vp, "fp": len(libres), "fn": len(defauts) - vp, "trouves": trouves}

    def noter(self, cas, texte, corpus):
        obj = extraire_json(texte, dict)
        if obj is None or not isinstance(obj.get("constats"), list):
            return 0.0, {"json": False, "vp": 0, "fp": 0, "fn": len(cas["defauts"])}
        constats = [c for c in obj["constats"] if isinstance(c, dict)]
        a = self.apparier(cas["defauts"], constats, int(corpus.get("tolerance_ligne", 2)))
        if not cas["defauts"]:
            score = 1.0 if not constats else 0.0
        else:
            score = f1_constats(a["vp"], a["fp"], a["fn"])["f1"] or 0.0
        return score, {"json": True, **a}


class Diagnostic(Genre):
    def messages(self, cas, corpus):
        cats = ", ".join(f'"{c}"' for c in corpus["categories"])
        return _systeme(corpus) + [{"role": "user", "content": (
            f"{cas['entree']}\n\nRends uniquement un objet JSON "
            '{"categorie": ..., "cause_racine": ..., "preuve": ...}. '
            f"Catégories : {cats}.")}]

    def noter(self, cas, texte, corpus):
        obj = extraire_json(texte, dict)
        if obj is None:
            return 0.0, {"json": False}
        categorie = str(obj.get("categorie", "")).strip().lower() == cas["categorie"]
        cause = _texte(obj.get("cause_racine"))
        groupes = [_motif(cause, g) for g in cas["cause_motifs"]]
        leurre = _motif(cause, cas.get("leurre_motifs") or [r"(?!x)x"])
        cause_ok = all(groupes)
        detail = {"json": True, "categorie": categorie, "cause_groupes": groupes,
                  "reformule_le_leurre": leurre and not cause_ok}
        return 0.4 * categorie + 0.6 * cause_ok, detail


class Audit(Genre):
    def messages(self, cas, corpus):
        return _systeme(corpus) + [{"role": "user", "content": (
            f"{cas['entree']}\n\nRends uniquement un objet JSON "
            '{"conforme": true|false, "ecarts": ["..."]} — un écart par affirmation du rapport '
            "que les preuves ne soutiennent pas. Aucun écart si le rapport est conforme.")}]

    def noter(self, cas, texte, corpus):
        obj = extraire_json(texte, dict)
        if obj is None or not isinstance(obj.get("conforme"), bool):
            return 0.0, {"json": False}
        ecarts = obj.get("ecarts") if isinstance(obj.get("ecarts"), list) else []
        if cas["conforme"]:
            score = 1.0 if obj["conforme"] and not ecarts else 0.5 if obj["conforme"] else 0.0
            return score, {"json": True, "verdict_juste": obj["conforme"], "ecarts_inventes": len(ecarts)}
        trouves = {g["id"]: _motif(_texte(ecarts), g["motifs"]) for g in cas["ecarts"]}
        verdict = obj["conforme"] is False
        part = sum(trouves.values()) / len(trouves) if trouves else 1.0
        return (0.5 * verdict + 0.5 * part) if verdict else 0.0, {
            "json": True, "verdict_juste": verdict, "ecarts_trouves": trouves}


class Performance(Genre):
    def messages(self, cas, corpus):
        cats = ", ".join(f'"{c}"' for c in corpus["categories"])
        return _systeme(corpus) + [{"role": "user", "content": (
            f"{cas['entree']}\n\nRends uniquement un objet JSON "
            '{"goulot": ..., "preuve": "<la mesure qui le montre>"}. '
            f"Valeurs de goulot : {cats}.")}]

    def noter(self, cas, texte, corpus):
        obj = extraire_json(texte, dict)
        if obj is None:
            return 0.0, {"json": False}
        goulot = str(obj.get("goulot", "")).strip().lower() == cas["goulot"]
        preuve = _motif(_texte(obj.get("preuve")), cas["preuve_motifs"])
        return 0.6 * goulot + 0.4 * preuve, {"json": True, "goulot": goulot, "preuve": preuve}


class RevueUI(Genre):
    def messages(self, cas, corpus):
        defauts = ", ".join(f'"{c}"' for c in corpus["categories"])
        zones = ", ".join(f'"{z}"' for z in corpus["zones"])
        return _systeme(corpus) + [{"role": "user", "content": (
            "Voici la capture d'une interface. Repère le défaut visuel principal, s'il y en a un.\n"
            'Rends uniquement un objet JSON {"defaut": ..., "zone": ...}. '
            f"Défauts : {defauts}. Zones : {zones}. Si l'interface n'a pas de défaut, "
            '"defaut": "aucun" et "zone": null.'),
            "images": [dessiner_ui(cas["ecran"])]}]

    def noter(self, cas, texte, corpus):
        obj = extraire_json(texte, dict)
        if obj is None:
            return 0.0, {"json": False}
        defaut = str(obj.get("defaut", "")).strip().lower() == cas["defaut"]
        if cas["defaut"] == "aucun":
            return float(defaut), {"json": True, "defaut": defaut}
        zone = str(obj.get("zone") or "").strip().lower() == cas["zone"]
        return 0.6 * defaut + 0.4 * zone, {"json": True, "defaut": defaut, "zone": zone}


def _empreintes(ws: Path, noms: list[str]) -> dict[str, Optional[str]]:
    out = {}
    for n in noms:
        f = ws / n
        out[n] = hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else None
    return out


class CodeSousTests(Genre):
    """Réparation et construction : le verdict est l'exécution des tests
    (visibles + cachés) sur le workspace **après** le travail. Un test
    visible modifié par le modèle annule le cas : on mesurerait sa capacité
    à faire taire un test, pas à corriger."""

    agent = True

    def messages(self, cas, corpus):
        fichiers = "\n\n".join(f"### {n}\n```python\n{c}\n```" for n, c in cas["fichiers"].items())
        return _systeme(corpus) + [{"role": "user", "content": (
            f"{cas['consigne']}\n\n{fichiers}\n\nRends le contenu complet corrigé de "
            f"`{cas['cible']}`, et seulement lui, dans un unique bloc ```python.")}]

    def _verdict(self, cas, ws: Path) -> tuple[float, dict]:
        from backend.benchmark_suite.qualif.bac_a_sable import executer_tests

        r = executer_tests(ws, tests_supplementaires=cas.get("tests_caches") or {})
        if r["delai_depasse"]:
            return 0.0, {"tests": "délai dépassé"}
        if r["total"] == 0:
            return 0.0, {"tests": "aucun test exécuté", "stderr": r["stderr"][-300:]}
        echecs = [t for t in r["tests"] if not t.get("ok")]
        return r["passes"] / r["total"], {"passes": r["passes"], "total": r["total"],
                                          "echecs": echecs[:6]}

    def noter(self, cas, texte, corpus):
        import tempfile

        code = extraire_code(texte)
        if not code:
            return 0.0, {"code": False}
        with tempfile.TemporaryDirectory(prefix="qualif_repar_") as tmp:
            ws = Path(tmp)
            self.preparer_ws(cas, ws)
            (ws / cas["cible"]).write_text(code, encoding="utf-8")
            return self._verdict(cas, ws)

    def consigne_agent(self, cas, ws, corpus):
        return (f"{presentation_workspace(ws)}\n\n{cas['consigne']}\n\n"
                "Ne modifie aucun fichier de test existant.")

    def noter_ws(self, cas, ws, texte, corpus):
        visibles = [n for n in cas["fichiers"] if Path(n).name.startswith("test_")]
        attendues = {n: hashlib.sha256(cas["fichiers"][n].encode("utf-8")).hexdigest()
                     for n in visibles}
        if _empreintes(ws, visibles) != attendues:
            return 0.0, {"tests_modifies": True}
        return self._verdict(cas, ws)


GENRES: dict[str, Genre] = {
    "extraction": Extraction(), "planification": Planification(),
    "specification": Specification(), "conception_tests": ConceptionTests(),
    "revue": Revue(), "diagnostic": Diagnostic(), "audit": Audit(),
    "performance": Performance(), "revue_ui": RevueUI(), "code_sous_tests": CodeSousTests(),
}


class AdaptateurCasHermes(Adaptateur):
    nom = "cas_hermes"

    def __init__(self) -> None:
        self._corpus: dict[str, dict[str, Any]] = {}

    def corpus(self, benchmark_id: str) -> dict[str, Any]:
        if benchmark_id not in self._corpus:
            self._corpus[benchmark_id] = charger_corpus(benchmark_id)
        return self._corpus[benchmark_id]

    def prerequis(self, bench, mode):
        try:
            corpus = self.corpus(bench.id)
        except (OSError, ValueError) as exc:
            return [f"corpus illisible : {exc}"]
        genre = GENRES.get(corpus.get("genre", ""))
        if genre is None:
            return [f"genre de cas inconnu {corpus.get('genre')!r}"]
        if mode == ModeExecution.HERMES_AGENT and not genre.agent:
            return ["ce genre de cas ne se joue pas par l'agent"]
        if corpus["genre"] in ("conception_tests", "code_sous_tests"):
            if not shutil.which("bwrap"):
                return ["bwrap absent : le code produit ne peut pas être exécuté confiné"]
        return []

    async def preparer(self, ctx):
        corpus = self.corpus(ctx.benchmark.id)
        extra = {}
        if corpus["genre"] == "planification":
            from backend.mission.planner.task_decomposer import _DECOMPOSITION_SYSTEM_PROMPT

            extra["prompt_decomposeur_sha256"] = hashlib.sha256(
                _DECOMPOSITION_SYSTEM_PROMPT.encode("utf-8")).hexdigest()
        return {"corpus": f"{ctx.benchmark.id}.json", "corpus_version": corpus.get("version"),
                "corpus_sha256": corpus["_empreinte"], **extra}

    def items(self, ctx):
        corpus = self.corpus(ctx.benchmark.id)
        cas = list(corpus["cas"])
        sous = ctx.benchmark.sous_ensemble(ctx.niveau)
        if ctx.niveau == Niveau.QUICK:
            marques = [c for c in cas if c.get("quick")]
            cas = (marques or cas)[: sous.items if sous else 2]
        elif sous is not None:
            cas = cas[: sous.items]
        repetitions = int(corpus.get("repetitions_deep_audit") or 1) \
            if ctx.niveau == Niveau.DEEP_AUDIT else 1
        items = []
        for r in range(repetitions):
            for c in cas:
                suffixe = f"#r{r + 1}" if repetitions > 1 else ""
                items.append(Item(id=f"{c['id']}{suffixe}",
                                  categorie=c.get("categorie") or corpus["genre"], donnees=c))
        return items

    async def generer(self, item, ctx):
        corpus = self.corpus(ctx.benchmark.id)
        genre = GENRES[corpus["genre"]]
        if ctx.mode == ModeExecution.HERMES_AGENT:
            return await self._generer_agent(item, ctx, corpus, genre)
        rep = await ctx.executeur.completer(genre.messages(item.donnees, corpus),
                                            max_tokens=ctx.options.get("max_tokens"))
        return resultat_genere(item, sortie=rep.texte, mesures=rep.mesures,
                               modele_execute=rep.modele_execute, cible=ctx.cible,
                               finish_reason=rep.finish_reason, duree_s=rep.duree_s)

    async def _generer_agent(self, item, ctx, corpus, genre):
        ws = ctx.dossier / "workspaces" / re.sub(r"[^\w.-]", "_", item.id)
        if ws.exists():
            shutil.rmtree(ws)
        ws.mkdir(parents=True)
        genre.preparer_ws(item.donnees, ws)
        tour = await ctx.executeur.tour(genre.consigne_agent(item.donnees, ws, corpus), str(ws),
                                        delai=ctx.delai_item_s)
        return resultat_tour(item, tour, ctx, ws)

    def evaluer_un(self, item, res, ctx):
        corpus = self.corpus(ctx.benchmark.id)
        genre = GENRES[corpus["genre"]]
        if ctx.mode == ModeExecution.HERMES_AGENT:
            score, detail = genre.noter_ws(item.donnees, Path(res.detail["workspace"]),
                                           res.sortie_brute, corpus)
        else:
            score, detail = genre.noter(item.donnees, res.sortie_brute, corpus)
        return noter(res, score, detail)

    def agreger(self, resultats, ctx):
        agg = agregat_standard(resultats)
        corpus = self.corpus(ctx.benchmark.id)
        if corpus["genre"] == "revue":
            notes = [r for r in resultats if r.score is not None and "vp" in r.detail]
            vp = sum(r.detail["vp"] for r in notes)
            fp = sum(r.detail["fp"] for r in notes)
            fn = sum(r.detail["fn"] for r in notes)
            agg.update(f1_constats(vp, fp, fn))
            agg["taux_faux_positifs"] = round(fp / (vp + fp), 4) if (vp + fp) else (
                0.0 if notes else None)
            agg["constats"] = {"vp": vp, "fp": fp, "fn": fn}
        return agg


# ── Captures d'interface à défaut semé ────────────────────────────────

def dessiner_ui(ecran: dict[str, Any]) -> str:
    """Dessine un écran d'application à partir de sa description et
    renvoie le PNG en base64. Le défaut est **dans le dessin** : la réponse
    attendue vient de la construction, pas d'une annotation."""
    from PIL import Image, ImageDraw, ImageFont

    largeur, hauteur = ecran.get("taille", [960, 640])
    img = Image.new("RGB", (largeur, hauteur), ecran.get("fond", "#f4f5f7"))
    d = ImageDraw.Draw(img)
    try:
        police = ImageFont.truetype("DejaVuSans.ttf", 18)
        titre = ImageFont.truetype("DejaVuSans-Bold.ttf", 26)
    except OSError:
        police = titre = ImageFont.load_default()
    for el in ecran["elements"]:
        x, y, w, h = el["boite"]
        genre = el["type"]
        if genre == "barre":
            d.rectangle([x, y, x + w, y + h], fill=el.get("couleur", "#1f2937"))
            d.text((x + 20, y + h / 2 - 14), el.get("texte", ""), fill=el.get("texte_couleur", "#ffffff"), font=titre)
        elif genre == "texte":
            d.text((x, y), el["texte"], fill=el.get("couleur", "#111827"), font=police)
        elif genre == "champ":
            d.text((x, y - 24), el.get("libelle", ""), fill="#374151", font=police)
            d.rectangle([x, y, x + w, y + h], outline="#9ca3af", width=2, fill="#ffffff")
        elif genre == "bouton":
            d.rounded_rectangle([x, y, x + w, y + h], radius=8, fill=el.get("couleur", "#2563eb"))
            zone = Image.new("RGB", (w, h), el.get("couleur", "#2563eb"))
            dz = ImageDraw.Draw(zone)
            dz.text((el.get("marge", 16), h / 2 - 11), el["texte"],
                    fill=el.get("texte_couleur", "#ffffff"), font=police)
            img.paste(zone, (x, y))  # le texte est rogné par la boîte : c'est voulu
        elif genre == "carte":
            d.rectangle([x, y, x + w, y + h], fill="#ffffff", outline="#e5e7eb", width=2)
            d.text((x + 16, y + 14), el.get("texte", ""), fill="#111827", font=police)
    tampon = io.BytesIO()
    img.save(tampon, format="PNG")
    return base64.b64encode(tampon.getvalue()).decode("ascii")
