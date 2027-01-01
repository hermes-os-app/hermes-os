"""Les métriques d'un tour de conversation, une sémantique pour deux chemins.

Avant (2026-10-14), trois grandeurs différentes portaient le même nom :

- `Timer.tokens` comptait les **fragments** `content` du flux et
  `tokens_per_second` les divisait par la durée — un fragment n'est pas un
  jeton, son découpage dépend du transport et du runtime ;
- le chemin direct jetait le fragment `usage`, qui portait pourtant les
  comptes de llama-server et ses `timings` ;
- le chemin du harnais divisait les jetons réellement générés par la durée
  du **tour**, outils et attentes compris, et l'enregistrait comme
  `tokens_per_second` : un tour de 911 s pour 202 jetons devenait
  « 0,2 tok/s » alors que le modèle générait à sa vitesse normale.

Ici, chaque valeur dit ce qu'elle est (`nature`) :

- ``mesuree``  : compté par le runtime (llama-server, Ollama) ;
- ``estimee``  : calculé par Hermes OS, méthode dans ``methode`` ;
- ``indisponible`` : aucune source honnête — jamais remplacé par un zéro.

Conventions, identiques sur les deux chemins :

- **TTFT** : de la prise en charge du tour par le backend au premier
  fragment de *contenu* (réponse). Le premier fragment de raisonnement est
  rapporté à part (``premier_raisonnement_s``).
- **Débit de génération** : jetons de sortie / temps de génération pure du
  runtime (`timings.predicted_ms`, `eval_duration`). Outils, attentes et
  préremplissage exclus.
- **Débit global du tour** : jetons de sortie / durée totale du tour,
  outils compris. Une autre grandeur, nommée autrement.
- **Occupation du contexte** : entrée + sortie d'**un** appel de modèle —
  ce que sa fenêtre portait. Jamais une somme d'appels successifs.
- **Pic** : la plus grande occupation parmi les appels du tour.
- **Temps réel** : jetons estimés à 4 caractères par jeton (l'approximation
  déjà utilisée par `task_executor._estimate_tokens`) sur une fenêtre
  glissante de 3 s, étiquetés ``estimee``. Remplacés en fin de tour par les
  comptes du runtime quand il en a fourni.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional

CARACTERES_PAR_JETON = 4
FENETRE_GLISSANTE_S = 3.0
METHODE_ESTIMATION = "caractères / 4, fenêtre glissante de 3 s"


def valeur(v: Optional[float], nature: str, source: str = "") -> dict[str, Any]:
    if v is None:
        return {"valeur": None, "nature": "indisponible"}
    out: dict[str, Any] = {"valeur": round(v, 2) if isinstance(v, float) else v, "nature": nature}
    if source:
        out["source"] = source
    return out


def appel_depuis_usage(data: dict[str, Any] | None) -> dict[str, Any] | None:
    """Un appel de modèle, normalisé depuis le fragment `usage` d'un
    connecteur (llama.cpp : `usage` OpenAI + `timings` ; Ollama :
    `prompt_eval_count`/`eval_count`/`*_duration` en nanosecondes)."""
    if not data:
        return None
    appel: dict[str, Any] = {}
    if data.get("provider") == "ollama" or "eval_count" in data:
        entree, sortie = data.get("prompt_eval_count"), data.get("eval_count")
        gen_ns, pre_ns = data.get("eval_duration"), data.get("prompt_eval_duration")
        if isinstance(gen_ns, (int, float)) and gen_ns > 0:
            appel["generation_ms"] = gen_ns / 1e6
        if isinstance(pre_ns, (int, float)) and pre_ns > 0:
            appel["prefill_ms"] = pre_ns / 1e6
        appel["source"] = "ollama"
    else:
        timings = data.get("timings") or {}
        entree = data.get("prompt_tokens", timings.get("prompt_n"))
        sortie = data.get("completion_tokens", timings.get("predicted_n"))
        for src, nom in (("predicted_ms", "generation_ms"), ("prompt_ms", "prefill_ms"),
                         ("predicted_per_second", "generation_tok_s")):
            v = timings.get(src)
            if isinstance(v, (int, float)) and v > 0:
                appel[nom] = float(v)
        appel["source"] = str(data.get("provider") or "llamacpp")
    if isinstance(entree, int) and entree >= 0:
        appel["entree"] = entree
    if isinstance(sortie, int) and sortie >= 0:
        appel["sortie"] = sortie
    if data.get("finish_reason"):
        appel["fin"] = data["finish_reason"]
    return appel if ("entree" in appel or "sortie" in appel) else None


def sortie_mesuree(appels: list[dict[str, Any]]) -> Optional[int]:
    """Jetons de sortie comptés par le runtime sur ces appels, ou None."""
    vus = [int(a["sortie"]) for a in appels if "sortie" in a]
    return sum(vus) if vus else None


def debit_generation_mesure(appels: list[dict[str, Any]]) -> Optional[float]:
    """Débit de génération pure (timings du runtime), ou None si un seul
    appel compté n'a pas sa durée de génération : un débit sur une partie
    des appels se présenterait comme celui du tour."""
    mesures = [a for a in appels if "sortie" in a]
    if not mesures or not all(a.get("generation_ms") for a in mesures):
        return None
    ms = sum(float(a["generation_ms"]) for a in mesures)
    return round(sum(int(a["sortie"]) for a in mesures) / (ms / 1000), 1) if ms > 0 else None


@dataclass
class MetriquesTour:
    """Observe les événements d'un tour et en tire des mesures honnêtes.

    Ne lit que des événements réellement émis : fragments, appels d'outils,
    résultats, appels de modèle comptés par le runtime."""

    fenetre: int = 0
    debut: float = field(default_factory=time.monotonic)
    premier_contenu: Optional[float] = None
    premier_raisonnement: Optional[float] = None
    fin: Optional[float] = None
    caracteres_contenu: int = 0
    caracteres_raisonnement: int = 0
    fragments_contenu: int = 0
    appels: list[dict[str, Any]] = field(default_factory=list)
    temps_outils_s: float = 0.0
    outils_en_cours: int = 0
    _debut_outil: Optional[float] = None
    _recents: deque = field(default_factory=deque)
    estimation_prompt: Optional[int] = None
    #: Les résumés de compaction de l'agent, comptés à part : ce sont des
    #: appels réels, mais leur entrée est l'historique à résumer, pas ce
    #: que la conversation occupe — les mêler au contexte courant et au
    #: débit fausserait les deux.
    compactions: list[dict[str, Any]] = field(default_factory=list)
    compaction_depuis: Optional[float] = None
    #: Ce que le modèle a déjà écrit d'un appel d'outil pas encore complet.
    ecriture_outil_octets: int = 0
    relecture: tuple[int, int] | None = None
    #: Où l'agent compacte de lui-même, calculé par son propre code
    #: (`conversation.compaction.seuil_agent`) ; None hors harnais.
    seuil_compaction: Optional[dict[str, Any]] = None
    #: Le prompt que le serveur a annoncé pour un appel pas encore compté.
    prompt_annonce: Optional[int] = None
    #: L'occupation et la fenêtre à la fin de la réponse précédente : ce que
    #: la conversation porte tant que ce tour n'a rien mesuré.
    precedente: Optional[int] = None
    fenetre_precedente: int = 0

    def noter(self, kind: str, evt: dict[str, Any], t: Optional[float] = None) -> None:
        t = time.monotonic() if t is None else t
        texte = evt.get("text") or ""
        if kind in ("content", "thinking") and texte and self.outils_en_cours:
            # Le modèle écrit de nouveau : les outils sont rendus, même si un
            # résultat n'a pas été annoncé (l'ACP ne garantit pas l'appariement).
            self._clore_outils(t)
        if kind == "content" and texte:
            if self.premier_contenu is None:
                self.premier_contenu = t
            self.caracteres_contenu += len(texte)
            self.fragments_contenu += 1
            self._recents.append((t, len(texte)))
        elif kind == "thinking" and texte:
            if self.premier_raisonnement is None:
                self.premier_raisonnement = t
            self.caracteres_raisonnement += len(texte)
            self._recents.append((t, len(texte)))
        elif kind == "tool_calls":
            if self.outils_en_cours == 0:
                self._debut_outil = t
            self.outils_en_cours += max(1, len(evt.get("tool_calls") or []))
        elif kind == "tool_result":
            self.outils_en_cours = max(0, self.outils_en_cours - max(1, len(evt.get("tool_calls") or [])))
            if self.outils_en_cours == 0:
                self._clore_outils(t)
        elif kind == "usage" and isinstance(evt.get("appel"), dict):
            self.appels.append(dict(evt["appel"]))

    def _clore_outils(self, t: float) -> None:
        if self._debut_outil is not None:
            self.temps_outils_s += t - self._debut_outil
        self._debut_outil = None
        self.outils_en_cours = 0

    def ajouter_appel(self, appel: dict[str, Any]) -> None:
        if appel.get("nature") == "compaction":
            self.compactions.append({k: appel[k] for k in ("entree", "sortie", "duree_s") if k in appel})
            # L'historique vient d'être résumé : l'occupation d'avant ne vaut plus.
            self.precedente = self.prompt_annonce = None
            return
        if not appel.get("annexe"):
            self.prompt_annonce = None
        self.appels.append(dict(appel))

    # ── temps réel ──────────────────────────────────────────────────

    def debit_instantane(self, t: Optional[float] = None) -> dict[str, Any]:
        """Jetons estimés par seconde sur la fenêtre glissante. Pendant un
        outil ou sans fragment récent : indisponible — jamais un zéro qui
        passerait pour un modèle bloqué."""
        t = time.monotonic() if t is None else t
        while self._recents and t - self._recents[0][0] > FENETRE_GLISSANTE_S:
            self._recents.popleft()
        if self.outils_en_cours or len(self._recents) < 2:
            return valeur(None, "indisponible")
        duree = t - self._recents[0][0]
        if duree < 0.5:
            return valeur(None, "indisponible")
        jetons = sum(n for _, n in self._recents) / CARACTERES_PAR_JETON
        out = valeur(jetons / duree, "estimee", METHODE_ESTIMATION)
        return out

    def contexte_courant(self) -> dict[str, Any]:
        """L'occupation de l'appel en cours, sinon du dernier appel compté,
        sinon de la réponse précédente, sinon une estimation.

        Jusqu'au 2026-12-26, seuls les appels **finis** comptaient : la jauge
        se vidait à chaque question, pendant toute la relecture et la première
        écriture (43 s en médiane avant le premier mot, 366 s au pire), et une
        réponse d'un seul appel la laissait vide jusqu'au bout."""
        if self.prompt_annonce:
            return valeur(self.prompt_annonce, "mesuree", "prompt de l'appel en cours, compté par le serveur")
        if self.appels:
            a = next((x for x in reversed(self.appels) if not x.get("annexe")), self.appels[-1])
            if "entree" in a:
                return valeur(a["entree"] + int(a.get("sortie") or 0), "mesuree",
                              str(a.get("source") or "runtime"))
        if self.precedente:
            return valeur(self.precedente, "mesuree", "fin de la réponse précédente")
        if self.estimation_prompt is not None:
            n = self.estimation_prompt + (self.caracteres_contenu + self.caracteres_raisonnement) // CARACTERES_PAR_JETON
            return valeur(n, "estimee", "caractères / 4 du prompt de ce tour et du texte reçu")
        return valeur(None, "indisponible")

    def instantane(self, t: Optional[float] = None) -> dict[str, Any]:
        t = time.monotonic() if t is None else t
        out = {"debit_generation": self.debit_instantane(t), "contexte": self.contexte_courant(),
               "fenetre": self.fenetre or self.fenetre_precedente or None, "outils_en_cours": self.outils_en_cours,
               "appels_modele": len(self.appels)}
        if self.compaction_depuis is not None:
            out["compaction_en_cours_s"] = round(t - self.compaction_depuis, 1)
        if self.relecture:
            out["relecture"] = list(self.relecture)
        if self.ecriture_outil_octets:
            out["ecriture_outil_octets"] = self.ecriture_outil_octets
        if self.seuil_compaction:
            out["seuil_compaction"] = self.seuil_compaction
        return out

    # ── fin de tour ─────────────────────────────────────────────────

    def final(self) -> dict[str, Any]:
        if self.premier_contenu is not None:
            # Une réponse sans aucun appel (`/reset`, `/help`) a pu vider la conversation : ne rien reporter.
            self.precedente = None
        fin = self.fin or time.monotonic()
        duree = fin - self.debut
        mesures = [a for a in self.appels if "sortie" in a]
        sortie_mesuree = sum(int(a["sortie"]) for a in mesures) if mesures else None
        entrees = [int(a["entree"]) for a in self.appels if "entree" in a]
        gen_ms = sum(float(a["generation_ms"]) for a in mesures if a.get("generation_ms"))
        couvre = mesures and all(a.get("generation_ms") for a in mesures)

        if sortie_mesuree is not None:
            sortie = valeur(sortie_mesuree, "mesuree", "runtime")
        elif self.caracteres_contenu or self.caracteres_raisonnement:
            sortie = valeur((self.caracteres_contenu + self.caracteres_raisonnement) // CARACTERES_PAR_JETON,
                            "estimee", "caractères / 4 du texte reçu")
        else:
            sortie = valeur(None, "indisponible")

        if couvre and gen_ms > 0:
            debit = valeur(sortie_mesuree / (gen_ms / 1000), "mesuree", "timings du runtime, génération pure")
        else:
            # Sans timings du runtime, aucune durée de génération pure n'est
            # observable depuis ici : l'estimation du flux est la seule
            # honnête, et dite comme telle.
            debit = self._debit_estime_du_flux()

        occupations = [int(a["entree"]) + int(a.get("sortie") or 0) for a in self.appels if "entree" in a]
        return {
            "fenetre": self.fenetre or self.fenetre_precedente or None,
            "entree": (valeur(entrees[-1], "mesuree", "runtime, dernier appel") if entrees
                       else valeur(self.estimation_prompt, "estimee", "caractères / 4 du prompt de ce tour")
                       if self.estimation_prompt is not None else valeur(None, "indisponible")),
            "entree_cumulee": valeur(sum(entrees), "mesuree", "somme des appels du tour") if len(entrees) > 1 else None,
            "sortie": sortie,
            "ttft_s": valeur(self.premier_contenu - self.debut, "mesuree", "backend, prise en charge → premier contenu")
            if self.premier_contenu else valeur(None, "indisponible"),
            "premier_raisonnement_s": valeur(self.premier_raisonnement - self.debut, "mesuree", "backend")
            if self.premier_raisonnement else None,
            "debit_generation": debit,
            "duree_tour_s": valeur(duree, "mesuree", "backend"),
            "debit_global": valeur(sortie_mesuree / duree, "mesuree", "jetons de sortie / durée du tour, outils compris")
            if sortie_mesuree and duree > 0 else valeur(None, "indisponible"),
            "temps_outils_s": valeur(self.temps_outils_s, "mesuree", "entre appel d'outil et résultat observés")
            if self.temps_outils_s else None,
            "contexte": self.contexte_courant(),
            "contexte_pic": valeur(max(occupations), "mesuree", "plus grand appel du tour")
            if occupations else None,
            "appels_modele": len(self.appels),
            "fragments_contenu": self.fragments_contenu,
            "compactions": list(self.compactions) or None,
            "seuil_compaction": self.seuil_compaction,
        }

    def _debit_estime_du_flux(self) -> dict[str, Any]:
        if self.premier_contenu is None and self.premier_raisonnement is None:
            return valeur(None, "indisponible")
        debut = min(x for x in (self.premier_contenu, self.premier_raisonnement) if x is not None)
        fin = self.fin or time.monotonic()
        actif = fin - debut - self.temps_outils_s
        if actif <= 0.5:
            return valeur(None, "indisponible")
        jetons = (self.caracteres_contenu + self.caracteres_raisonnement) / CARACTERES_PAR_JETON
        return valeur(jetons / actif, "estimee", "caractères / 4 sur la durée du flux hors outils")
