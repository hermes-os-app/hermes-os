"""doc_qa — port fidèle d'OpenJarvis (Apache-2.0, commit 52659ca).

30 questions sur 3 à 6 extraits de documentation, 10 par difficulté. Le
modèle répond en citant ses sources ([Doc N]). Notation d'origine :
`faits × 0,5 + citations × 0,3 + check-list × 0,2`, réussite quand
faits ≥ 0,8, citations ≥ 0,5 et total ≥ 0,7.

80 % du score est déterministe. Les 20 % de check-list viennent d'un juge
LLM — ici LFM2.5-2.6B en CPU (`second_llm.py`), pas le juge d'OpenJarvis.
Pour que ce petit juge ne puisse pas cacher son influence, chaque tâche
garde aussi `score_sans_juge` (faits et citations seuls, ramenés sur 1)
et la réponse brute du juge.

Deux traits de la référence gardés tels quels, parce qu'on reproduit un
barème et pas un idéal : un fait est « trouvé » quand 60 % de ses mots
apparaissent **comme sous-chaînes** de la réponse normalisée (« at »
se trouve dans « data ») ; et la réponse ne contenant pas de citation
vaut 0 aux citations, quel que soit son contenu.
"""
from __future__ import annotations

import json
import re
import string
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

DONNEES = Path(__file__).parent / "donnees" / "doc_qa.json"

PROMPT = """Answer the following question using ONLY the provided documents. Cite which document(s) support each claim (e.g., [Doc 1], [Doc 3]).

## Question
{question}

## Documents

{documents}

Provide a clear, well-structured answer with citations."""

_CITATION = re.compile(r"\[?\s*(?:Doc(?:ument)?|Source)\s*(\d+)\s*\]?", re.IGNORECASE)

CHECKLIST = [
    "Answer uses only facts from the provided documents",
    "Answer directly addresses the question asked",
    "No hallucinated parameters, commands, or facts",
    "Citations are present and properly formatted",
    "Answer is well-organized and clear",
]

PROMPT_JUGE = """You are evaluating an AI response against a checklist of binary criteria.

For each numbered item below, answer YES or NO, followed by a brief reason.

Context (the original task):
{context}

AI response to evaluate:
{response}

Checklist:
{checklist_text}

Respond with exactly one line per item in this format:
<number>. <yes or no> — <brief reason>
"""
SYSTEME_JUGE = "You are a precise evaluator. Answer YES or NO for each item."

Juge = Callable[[str, str], Awaitable[str]]


def taches() -> list[dict[str, Any]]:
    return json.loads(DONNEES.read_text(encoding="utf-8"))["taches"]


def normaliser(texte: str) -> str:
    texte = texte.lower().translate(str.maketrans("", "", string.punctuation))
    return " ".join(texte.split())


def prompt_de(tache: dict[str, Any]) -> str:
    docs = "\n\n".join(f"### Document {i + 1}: {d['title']}\n{d['content']}"
                       for i, d in enumerate(tache["documents"]))
    return PROMPT.format(question=tache["question"], documents=docs)


def score_faits(reponse: str, faits: list[dict[str, Any]]) -> tuple[float, list[dict[str, Any]]]:
    norm = normaliser(reponse)
    details = []
    for f in faits:
        mots = normaliser(f["fact"]).split()
        trouve = (sum(1 for m in mots if m in norm) / len(mots) >= 0.6) if mots else False
        details.append({"fait": f["fact"], "source": f.get("source_doc_index"), "trouve": trouve})
    return (sum(d["trouve"] for d in details) / len(faits) if faits else 1.0), details


def score_citations(reponse: str, faits: list[dict[str, Any]]) -> float:
    citees = {int(c) - 1 for c in _CITATION.findall(reponse)}
    if not citees:
        return 0.0
    attendues = {f.get("source_doc_index") for f in faits if f.get("source_doc_index") is not None}
    return len(attendues & citees) / len(attendues) if attendues else 0.0


def lire_juge(brut: str) -> list[dict[str, Any]]:
    details = []
    for i, item in enumerate(CHECKLIST):
        m = re.search(rf"(?:^|\n)\s*{i + 1}\.\s*(yes|no)\b\s*(?:—|-)?\s*(.*)", brut, re.IGNORECASE)
        details.append({"item": item, "ok": bool(m) and m.group(1).lower() == "yes",
                        "lu": bool(m)})
    return details


def _prompt_juge(tache: dict[str, Any], reponse: str, numeros: list[int]) -> str:
    return PROMPT_JUGE.format(
        context=prompt_de(tache)[:1000], response=reponse[:3000],
        checklist_text="\n".join(f"{n}. {CHECKLIST[n - 1]}" for n in numeros))


async def _juger(tache: dict[str, Any], reponse: str,
                 juge: Juge) -> tuple[list[dict[str, Any]], str, Optional[str]]:
    """La check-list en un appel, comme la référence — puis chaque item que
    le juge a laissé sans réponse, redemandé seul.

    Mesuré le 2026-09-29 : LFM2.5-2.6B répond au seul item 1 puis s'arrête,
    sur une bonne réponse comme sur une hallucinée. Sans relance, la
    check-list plafonnait à 0,2 pour tout modèle : un faux échec de
    l'instrument, pas du modèle évalué. La relance garde le format et la
    question de la référence ; seul le découpage change."""
    try:
        brut = await juge(_prompt_juge(tache, reponse, list(range(1, len(CHECKLIST) + 1))),
                          SYSTEME_JUGE)
    except Exception as exc:  # noqa: BLE001 — la référence note 0, on garde la raison
        return lire_juge(""), "", f"{type(exc).__name__}: {exc}"
    items = lire_juge(brut)
    bruts = [brut]
    for i, item in enumerate(items):
        if item["lu"]:
            continue
        n = i + 1
        try:
            seul = await juge(_prompt_juge(tache, reponse, [n]), SYSTEME_JUGE)
        except Exception as exc:  # noqa: BLE001
            return items, "\n---\n".join(bruts), f"{type(exc).__name__}: {exc}"
        bruts.append(seul)
        # Un seul item posé : sa réponse peut porter un autre numéro, ou aucun.
        m = re.search(r"(?:^|\n)\s*(?:\d+\.)?\s*\**\s*(yes|no)\b", seul, re.IGNORECASE)
        if m:
            items[i] = {"item": item["item"], "ok": m.group(1).lower() == "yes",
                        "lu": True, "relance": True}
    return items, "\n---\n".join(bruts), None


async def noter_tache(tache: dict[str, Any], reponse: str, juge: Juge) -> dict[str, Any]:
    if not reponse.strip():
        return {"correct": False, "raison": "empty_response", "score": 0.0,
                "score_sans_juge": 0.0}
    faits = tache["required_facts"]
    s_faits, details = score_faits(reponse, faits)
    s_cit = score_citations(reponse, faits)
    items, brut_juge, erreur_juge = await _juger(tache, reponse, juge)
    s_check = sum(i["ok"] for i in items) / len(items)
    total = s_faits * 0.5 + s_cit * 0.3 + s_check * 0.2
    return {
        "correct": s_faits >= 0.8 and s_cit >= 0.5 and total >= 0.7,
        "score": round(total, 3),
        "score_sans_juge": round((s_faits * 0.5 + s_cit * 0.3) / 0.8, 3),
        "faits": round(s_faits, 3), "citations": round(s_cit, 3),
        "checklist": round(s_check, 3),
        "faits_trouves": sum(d["trouve"] for d in details), "faits_total": len(faits),
        "detail_faits": details, "juge": items, "juge_brut": brut_juge,
        "juge_illisible": sum(not i["lu"] for i in items), "erreur_juge": erreur_juge,
    }


def noter(resultats: list[dict[str, Any]]) -> dict[str, Any]:
    notes = [r for r in resultats if not r.get("erreur_transport")]
    if not resultats:
        return {"score": 0, "exactitude_pct": 0, "par_difficulte": {}}
    par: dict[str, list[dict[str, Any]]] = {}
    for r in resultats:
        par.setdefault(r["difficulte"], []).append(r)
    moyenne = lambda rs, k: round(100 * sum(r.get(k, 0) for r in rs) / len(rs), 1)  # noqa: E731
    score = moyenne(resultats, "correct")
    return {
        # Unité de la référence : pourcentage de tâches `is_correct`.
        "score": score, "suffixe": " %",
        "indicateurs": [
            {"libelle": "score moyen", "valeur": f"{moyenne(resultats, 'score')} %"},
            {"libelle": "sans juge", "valeur": f"{moyenne(resultats, 'score_sans_juge')} %"},
            *({"libelle": d, "valeur": f"{moyenne(rs, 'correct')} %"}
              for d, rs in sorted(par.items())),
        ],
        "score_moyen_pct": moyenne(resultats, "score"),
        "score_sans_juge_pct": moyenne(resultats, "score_sans_juge"),
        "par_difficulte": {d: moyenne(rs, "correct") for d, rs in sorted(par.items())},
        "echecs_transport": len(resultats) - len(notes),
        "juge_illisible": sum(r.get("juge_illisible", 0) for r in resultats),
        # Un juge en panne note 0 comme la référence — mais ça se compte :
        # 20 % du score qui s'effondre ensemble, c'est l'instrument.
        "erreurs_juge": sum(1 for r in resultats if r.get("erreur_juge")),
    }


async def jouer(client: Any, model: str, tache: dict[str, Any], index: int, juge: Juge, *,
                num_ctx: int, max_tokens: Optional[int], think: Optional[bool]) -> dict[str, Any]:
    from backend.benchmark_suite.telemetry import measured_call

    base = {"scenario": f"doc-qa-{index:03d}", "difficulte": tache["difficulte"]}
    try:
        reponse, _, t = await measured_call(
            client, model, [{"role": "user", "content": prompt_de(tache)}],
            num_ctx=num_ctx, think=think, temperature=0.0, max_tokens=max_tokens)
    except Exception as exc:  # noqa: BLE001 — noté fail, raison gardée
        return {**base, "statut": "fail", "correct": False, "score": 0.0,
                "score_sans_juge": 0.0, "erreur_transport": True,
                "resume": f"{type(exc).__name__}: {exc}"}
    note = await noter_tache(tache, reponse or "", juge)
    resume = (f"faits {note['faits_trouves']}/{note['faits_total']} · citations "
              f"{note['citations']:.2f} · check-list {note['checklist']:.2f}"
              if "faits_total" in note else note.get("raison", ""))
    return {**base, **note, "statut": "pass" if note["correct"] else "fail", "resume": resume,
            "duree_s": round(t.duration_s, 2), "fenetre_fermee": t.finish_reason == "length",
            "reponse_finale": reponse}


async def executer(client: Any, model: str, *, num_ctx: int,
                   max_tokens: Optional[int] = None, think: Optional[bool] = None,
                   annule: Optional[Callable[[], bool]] = None,
                   progression: Optional[Callable[[int, dict[str, Any]], None]] = None,
                   juge: Optional[Juge] = None) -> dict[str, Any]:
    from contextlib import AsyncExitStack

    from backend.benchmark_suite.reconnues import second_llm

    nom_juge = "injecté"
    async with AsyncExitStack() as pile:
        if juge is None:
            nom_juge = second_llm.MODELE
            base = await pile.enter_async_context(second_llm.second_llm())

            async def juge(prompt: str, systeme: str) -> str:
                return await second_llm.generer(base, prompt, system=systeme)

        resultats = []
        for i, tache in enumerate(taches()):
            if annule and annule():
                break
            r = await jouer(client, model, tache, i, juge, num_ctx=num_ctx,
                            max_tokens=max_tokens, think=think)
            resultats.append(r)
            if progression:
                progression(i + 1, r)
    return {"suite": "doc_qa", "juge": nom_juge,
            "resultats": resultats, "complet": len(resultats) == 30, **noter(resultats)}
