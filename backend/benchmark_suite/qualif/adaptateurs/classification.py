"""Classification — corpus français Hermes OS et Fast Decisions (fastino).

Deux chemins, jamais confondus : un classifieur natif (GLiNER2) rend un
score par étiquette depuis son runtime ; un modèle génératif reçoit les
étiquettes et leur description en consigne et rend un JSON. Le mode de
l'exécution dit lequel.

Métriques de classification, pas de note moyenne : exactitude, macro-F1
(chaque étiquette pèse pareil, une classe rare ne se cache pas dans la
moyenne), rappel de la **pire** classe, et la matrice de confusion — les
erreurs se lisent par paire (« incident » pris pour « bug »), pas en vrac.

Fast Decisions est en anglais : un bon score n'y prouve rien en français,
d'où le corpus français obligatoire pour les trois profils de Hermes OS.
Le jeu public en local est le split de développement : son score n'est
jamais présenté comme celui du benchmark (le split de test est retenu par
ses auteurs).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Optional

from backend.benchmark_suite.qualif.adaptateurs.base import (
    Adaptateur, ContexteExecution, Item, agregat_standard, noter, resultat_genere,
)
from backend.benchmark_suite.qualif.adaptateurs.extraction_json import extraire_json
from backend.benchmark_suite.qualif.modele import (
    IssueItem, ModeExecution, ResultatItem,
)

DONNEES_FR = Path(__file__).resolve().parent.parent / "donnees" / "classification_fr.json"


def selection_stratifiee(items: list[Item], n: int, cle: str = "label") -> list[Item]:
    """`n` items pris à tour de rôle dans chaque classe, ordre stable —
    les premiers items d'un corpus groupé par classe n'en couvriraient
    qu'une."""
    par_classe: dict[str, list[Item]] = {}
    for it in items:
        par_classe.setdefault(f"{it.donnees.get('groupe')}|{it.donnees[cle]}", []).append(it)
    files = list(par_classe.values())
    choisis: list[Item] = []
    i = 0
    while len(choisis) < n and any(files):
        f = files[i % len(files)]
        if f:
            choisis.append(f.pop(0))
        i += 1
    return choisis


def consigne_generative(texte: str, labels: dict[str, str],
                        question: Optional[str] = None) -> list[dict[str, Any]]:
    liste = "\n".join(f"- {k} : {v}" for k, v in labels.items())
    q = f"Question : {question}\n\n" if question else ""
    return [{"role": "system", "content": "Tu es un classifieur. Tu choisis exactement une étiquette "
             "parmi celles proposées et tu réponds uniquement par le JSON demandé."},
            {"role": "user", "content": f"Texte :\n{texte}\n\n{q}Étiquettes :\n{liste}\n\n"
             'Réponds uniquement par {"label": "<étiquette>"}.'}]


def lire_label(texte: str, labels: dict[str, str]) -> Optional[str]:
    obj = extraire_json(texte, dict)
    if obj is not None and str(obj.get("label", "")).strip() in labels:
        return str(obj["label"]).strip()
    presents = [k for k in labels if k in (texte or "")]
    return presents[0] if len(presents) == 1 else None


def metriques_classification(paires: list[tuple[str, Optional[str]]],
                             labels: list[str]) -> dict[str, Any]:
    """`paires` = (vrai, prédit). Une prédiction absente compte comme
    fausse — et comme « sans_label » dans la confusion."""
    n = len(paires)
    if not n:
        return {"exactitude": None, "macro_f1": None, "rappel_min_classe": None,
                "par_classe": {}, "confusions": {}}
    justes = sum(1 for v, p in paires if v == p)
    par_classe = {}
    f1s, rappels = [], []
    for lab in labels:
        vp = sum(1 for v, p in paires if v == lab and p == lab)
        fp = sum(1 for v, p in paires if v != lab and p == lab)
        fn = sum(1 for v, p in paires if v == lab and p != lab)
        support = vp + fn
        prec = vp / (vp + fp) if (vp + fp) else None
        rap = vp / support if support else None
        f1 = (2 * prec * rap / (prec + rap)) if (prec and rap) else (0.0 if support else None)
        par_classe[lab] = {"support": support, "precision": prec, "rappel": rap, "f1": f1}
        if support:
            f1s.append(f1 or 0.0)
            rappels.append(rap or 0.0)
    confusions: dict[str, int] = {}
    for v, p in paires:
        if v != p:
            cle = f"{v}→{p or 'sans_label'}"
            confusions[cle] = confusions.get(cle, 0) + 1
    return {"exactitude": round(justes / n, 4),
            "macro_f1": round(sum(f1s) / len(f1s), 4) if f1s else None,
            "rappel_min_classe": round(min(rappels), 4) if rappels else None,
            "par_classe": par_classe,
            "confusions": dict(sorted(confusions.items(), key=lambda kv: -kv[1]))}


class _Classification(Adaptateur):
    """Base commune : les sous-classes rendent la liste complète des
    items (`_tous`) et les profils (`_profils`)."""

    def _tous(self, ctx: ContexteExecution) -> list[Item]:
        raise NotImplementedError

    def _profils(self, ctx: ContexteExecution) -> dict[str, dict[str, Any]]:
        raise NotImplementedError

    def items(self, ctx):
        tous = self._tous(ctx)
        groupe = ctx.options.get("sous_ensemble")
        if groupe:
            tous = [i for i in tous if i.donnees["groupe"] == groupe]
        sous = ctx.benchmark.sous_ensemble(ctx.niveau)
        n = sous.items if sous else len(tous)
        if groupe and ctx.benchmark.categories:
            # Le volume du sous-ensemble est déclaré pour tous les groupes.
            n = max(1, n // max(1, len(ctx.benchmark.categories)))
        return tous if n >= len(tous) else selection_stratifiee(tous, n)

    def par_lot(self, ctx):
        return ctx.mode == ModeExecution.CLASSIFIEUR_NATIF

    async def executer_lot(self, items: list[Item], ctx: ContexteExecution) -> list[ResultatItem]:
        profils = self._profils(ctx)
        entree = [{"id": i.id, "profil": i.donnees["groupe"], "texte": i.donnees["texte"]}
                  for i in items]
        brut = await ctx.executeur.classer(
            entree, {k: {"labels": v["labels"], **({"tache": v["tache"]} if v.get("tache") else {})}
                     for k, v in profils.items()},
            delai=max(60.0, ctx.delai_item_s * len(items)))
        preds, erreurs = brut.get("predictions") or {}, brut.get("erreurs") or {}
        resultats = []
        for i in items:
            if i.id in erreurs or i.id not in preds:
                r = ResultatItem(item_id=i.id, categorie=i.categorie,
                                 issue=IssueItem.ERREUR_EXECUTION,
                                 erreur=erreurs.get(i.id, "aucune prédiction rendue"),
                                 modele_execute=ctx.cible.tag)
                resultats.append(r)
                continue
            scores = preds[i.id]["scores"]
            r = ResultatItem(item_id=i.id, categorie=i.categorie, issue=IssueItem.A_NOTER,
                             sortie_brute=json.dumps(scores, ensure_ascii=False),
                             modele_execute=ctx.cible.tag,
                             mesures={"ms": preds[i.id].get("ms")},
                             detail={"prediction": max(scores, key=scores.get) if scores else None,
                                     "chargement_s": brut.get("chargement_s")})
            resultats.append(r)
        return resultats

    async def generer(self, item, ctx):
        profil = self._profils(ctx)[item.donnees["groupe"]]
        labels = profil["labels"]
        rep = await ctx.executeur.completer(consigne_generative(item.donnees["texte"], labels,
                                                                profil.get("tache")),
                                            max_tokens=ctx.options.get("max_tokens"))
        res = resultat_genere(item, sortie=rep.texte, mesures=rep.mesures,
                              modele_execute=rep.modele_execute, cible=ctx.cible,
                              finish_reason=rep.finish_reason, duree_s=rep.duree_s)
        if res.issue == IssueItem.A_NOTER:
            res.detail["prediction"] = lire_label(rep.texte, labels)
            res.detail["format_invalide"] = res.detail["prediction"] is None
        return res

    def evaluer_un(self, item, res, ctx):
        juste = res.detail.get("prediction") == item.donnees["label"]
        return noter(res, 1.0 if juste else 0.0, {"vrai": item.donnees["label"]})

    def agreger(self, resultats, ctx):
        agg = agregat_standard(resultats)
        items = {i.id: i for i in self.items(ctx)}
        profils = self._profils(ctx)
        par_profil = {}
        for nom, spec in profils.items():
            paires = [(items[r.item_id].donnees["label"], r.detail.get("prediction"))
                      for r in resultats if r.item_id in items
                      and items[r.item_id].donnees["groupe"] == nom and r.score is not None]
            if paires:
                par_profil[nom] = metriques_classification(paires, list(spec["labels"]))
        agg["par_profil"] = par_profil
        valeurs = [m for m in par_profil.values() if m["exactitude"] is not None]
        for cle in ("exactitude", "macro_f1", "rappel_min_classe"):
            vs = [m[cle] for m in valeurs if m.get(cle) is not None]
            agg[cle] = (round(sum(vs) / len(vs), 4) if cle != "rappel_min_classe"
                        else min(vs)) if vs else None
        agg["taux_format_invalide"] = (round(sum(1 for r in resultats if r.detail.get("format_invalide"))
                                             / len(resultats), 4) if resultats else None)
        return agg


class AdaptateurClassificationFr(_Classification):
    nom = "classification_fr"

    def _doc(self) -> dict[str, Any]:
        if not hasattr(self, "_cache"):
            texte = DONNEES_FR.read_text(encoding="utf-8")
            self._cache = json.loads(texte)
            self._cache["_empreinte"] = hashlib.sha256(texte.encode("utf-8")).hexdigest()
        return self._cache

    def prerequis(self, bench, mode):
        try:
            self._doc()
        except (OSError, ValueError) as exc:
            return [f"corpus illisible : {exc}"]
        return []

    async def preparer(self, ctx):
        d = self._doc()
        return {"corpus": DONNEES_FR.name, "corpus_version": d["version"],
                "corpus_sha256": d["_empreinte"], "langue": d.get("langue")}

    def _profils(self, ctx):
        return self._doc()["profils"]

    def _tous(self, ctx):
        return [Item(id=c["id"], categorie=c["profil"],
                     donnees={"groupe": c["profil"], "texte": c["texte"], "label": c["label"]})
                for c in self._doc()["cas"]]



class AdaptateurFastDecisions(_Classification):
    """Têtes à étiquette unique seulement : les têtes multi-étiquettes
    exigeraient un seuil de décision que le jeu ne fixe pas — en inventer
    un noterait le seuil, pas le modèle."""

    nom = "fast_decisions"
    REVISION = "35afb79a0f611a1db44380e855ac2a821b0a4da1"

    def _dossier(self) -> Path:
        from backend.benchmark_suite.qualif.local import dossier_donnees

        return dossier_donnees("fast_decisions") / "fastino__fast-decisions"

    def prerequis(self, bench, mode):
        from backend.benchmark_suite.qualif.preparation import manifeste_donnees

        m = manifeste_donnees("fast_decisions")
        if not m:
            return ["données absentes — préparer le benchmark (récupération explicite)"]
        revs = {j["hf_dataset"]: j["revision"] for j in m.get("jeux") or []}
        if revs.get("fastino/fast-decisions") != self.REVISION:
            return [f"révision préparée {revs.get('fastino/fast-decisions')!r} ≠ épinglée {self.REVISION}"]
        return []

    async def preparer(self, ctx):
        from backend.benchmark_suite.qualif.preparation import manifeste_donnees, verifier_donnees

        m = manifeste_donnees("fast_decisions") or {}
        defaut = verifier_donnees("fast_decisions", m)
        if defaut:
            from backend.benchmark_suite.qualif.adaptateurs.base import AdaptateurIndisponible

            raise AdaptateurIndisponible(f"données Fast Decisions altérées : {defaut}")
        return {"donnees": "fastino/fast-decisions", "revision": self.REVISION,
                "fichiers": len(m.get("fichiers") or []),
                "split": "développement (100/domaine) — pas le split de test officiel"}

    def _lignes(self) -> list[dict[str, Any]]:
        if not hasattr(self, "_cache"):
            self._cache = []
            for f in sorted(self._dossier().rglob("*.jsonl")):
                for n, ligne in enumerate(f.read_text(encoding="utf-8").splitlines()):
                    if ligne.strip():
                        self._cache.append({"domaine": f.stem, "n": n, **json.loads(ligne)})
        return self._cache

    def _tous(self, ctx):
        items = []
        for l in self._lignes():
            for tete in (l.get("output") or {}).get("classifications") or []:
                if tete.get("multi_label") or len(tete.get("true_label") or []) != 1:
                    continue
                groupe = f"{l['domaine']}:{tete['task']}"
                items.append(Item(id=f"{l['domaine']}-{l['n']:03d}-{tete['task']}",
                                  categorie=l["domaine"],
                                  donnees={"groupe": groupe, "texte": l["input"],
                                           "label": tete["true_label"][0],
                                           "labels": tete["labels"]}))
        return items

    def _profils(self, ctx):
        profils: dict[str, dict[str, Any]] = {}
        for it in self._tous(ctx):
            # Les étiquettes du jeu n'ont pas de description : le nom sert
            # de description, comme le fait la carte du modèle. La question
            # (`task`) doit accompagner les étiquettes : sans elle, une tête
            # oui/non ne dit pas *quoi* — 2026-10-14, GLiNER2.5-Decide notait
            # `is_phishing` à 0,3 et `urgent` à 0,3, sous le hasard, parce
            # qu'il ne recevait que « yes » et « no » sous une tâche « t ».
            tache = it.donnees["groupe"].split(":", 1)[1].replace("_", " ")
            profils.setdefault(it.donnees["groupe"], {"tache": tache, "labels": {
                lab: lab.replace("_", " ") for lab in it.donnees["labels"]}})
        return profils

    def items(self, ctx):
        tous = self._tous(ctx)
        sous = ctx.benchmark.sous_ensemble(ctx.niveau)
        if sous is None or sous.items >= len(tous):
            return tous
        # Échantillon par domaine (lignes), toutes têtes d'une ligne gardées.
        par_dom: dict[str, list[Item]] = {}
        for it in tous:
            par_dom.setdefault(it.categorie, []).append(it)
        lignes_par_dom = max(1, sous.items // max(1, len(par_dom)))
        choisis = []
        for dom, its in sorted(par_dom.items()):
            lignes = sorted({i.id.rsplit("-", 1)[0] for i in its})[:lignes_par_dom]
            choisis += [i for i in its if i.id.rsplit("-", 1)[0] in lignes]
        return choisis

