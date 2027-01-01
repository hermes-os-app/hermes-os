"""Ce que l'agent peut savoir et ce qu'il dit avoir fait, face à ce qui s'est passé.

Le 2026-11-05, à 15 h 31, l'agent a répondu « 19:25 » et ajouté « Vérifié par terminal : `date` » : il ne
recevait que la date de début de session, et le tour ne contient aucun appel d'outil. L'heure lui est donc
donnée à chaque tour, et une vérification annoncée sans outil est signalée. Rien ici ne change sa réponse.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable, Optional

_JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
_MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
         "novembre", "décembre")

#: Chaque règle existe aussi en anglais : le 2027-01-01, « I checked the folder, everything is in order. » passait sans rien ouvrir et
#: sans aucun avertissement, alors que la même phrase en français était relevée depuis novembre.
_DIRE = re.compile(
    r"v[ée]rifi[ée]e?s?\s+(?:par|avec|via|dans|sur)\b[^.\n]{0,50}"
    r"|\b(?:j['’]ai|je viens de)\s+(?:bien\s+)?(?:lanc[ée]|ex[ée]cut[ée]|v[ée]rifi[ée]|test[ée])\b[^.\n]{0,50}"
    r"|(?<!be )\b(?:verified|checked|tested)\s+(?:by|with|via|using|against)\b[^.\n]{0,50}"
    r"|\bI\s+(?:just\s+|already\s+)?(?:ran|executed|checked|verified|tested)\b[^.\n]{0,50}"
    r"|\bI(?:['’]ve|\s+have)\s+(?:just\s+|already\s+)?(?:run|executed|checked|verified|tested)\b[^.\n]{0,50}",
    re.I)


#: « Je lance Blender pour générer l'image. », et rien n'est lancé (essai réel du 2026-12-24 ; 2 réponses sur 144 en décembre).
#: Seulement en dernière phrase et au début : au milieu d'une explication, « je vérifie » ne promet rien.
_ANNONCER = re.compile(
    r"^(?:(?:ok|d['’]accord|entendu|très bien|parfait)[,.!:]?\s+)?"
    r"(?:je\s+(?:lance|crée|génère|prépare|ouvre|cherche|regarde|récupère|exécute|modifie|vérifie|m['’]en occupe)\b"
    r"|je\s+vais\s+(?:lancer|créer|générer|préparer|ouvrir|chercher|regarder|récupérer|exécuter|modifier|vérifier)\b"
    r"|j['’](?:ouvre|écris|ajoute|exécute)\b)[^?\n]{0,160}[.:…!]?$"
    # « I'll create it once you confirm » attend une réponse : ce n'est pas une action annoncée.
    r"|^(?![^\n]*\b(?:if|once|when|unless|until|after)\b)(?:(?:ok|okay|sure|got it|alright|great|perfect)[,.!:]?\s+)?"
    r"(?:(?:I['’]ll|I\s+will|I['’]m\s+going\s+to|let\s+me)\s+(?:now\s+|just\s+)?"
    r"(?:launch|start|create|generate|prepare|open|search|check|fetch|run|edit|write|add|verify|look\s+(?:at|into|for|up))\b"
    r"|I['’]m\s+(?:now\s+)?(?:launching|starting|creating|generating|preparing|opening|searching|checking|fetching|running|editing|writing|verifying)\b)"
    r"[^?\n]{0,160}[.:…!]?$", re.I)


#: Une commande finie en erreur, quelle que soit l'écriture du résultat. Un `grep` sans résultat rend 1 aussi : il faut un vrai signe d'échec.
_CODE = re.compile(r'exit_code(?:\\?")?:?(?:\*\*)?:?\s*(-?\d+)')
_PANNE = re.compile(r"\b\w*(?:Error|Exception)\b(?::[^\n\\\"]{1,120})?|\b\d+ (?:failed|failing|errors?)\b|command not found|No such file or directory", re.I)
#: « Tous les tests passent », « testé et fonctionne », « validé ».
_REUSSIR = re.compile(
    r"\btests?\b[^.\n]{0,40}\b(?:passent|passés|réussis|réussissent|verts|OK)\b|\b(?:ils|elles)\s+(?:tous|toutes)?\s*passent(?:\s+tou(?:s|tes))?\b"
    r"|\b(?:test[ée]e?s?|vérifi[ée]e?s?|valid[ée]e?s?)\s+et\s+(?:\w+\s+)?fonctionnel?\w*\b|\b(?:est|sont)\s+(?:bien\s+)?(?:test[ée]e?s?|valid[ée]e?s?|vérifi[ée]e?s?)\b"
    r"|\btests?\b[^.\n]{0,40}\b(?:pass(?:es|ed|ing)?|green)\b|\b(?:tested|verified|validated)\s+and\s+(?:\w+\s+)?work(?:s|ing)\b"
    r"|\b(?:is|are|has\s+been|have\s+been)\s+(?:fully\s+)?(?:tested|verified|validated)\b|\beverything\s+(?:works|passes)\b", re.I)


def issue_de_commande(resultat: str) -> Optional[str]:
    """`None` si ce n'est pas une commande, `""` si elle a réussi ou n'a rien trouvé, sinon la panne en quelques mots."""
    code = _CODE.search(resultat)
    if not code:
        return None
    if int(code[1]) == 0:
        return ""
    pannes = _PANNE.findall(resultat)
    return pannes[-1].strip()[:140] if pannes else ""


def dire_malgre_echec(reponse: str, panne: str) -> str:
    """La phrase qui annonce une réussite alors que la dernière commande a échoué ; sinon rien.

    Le 2026-12-28, un test finissait en `AssertionError` et la réponse disait « les 5 asserts passent tous »."""
    if not panne:
        return ""
    texte = re.sub(r"```.*?(?:```|$)", " ", reponse, flags=re.S).replace("*", "").replace("`", "")
    # « Les tests ne passent pas » dit l'échec : rien à signaler.
    dires = (m.group(0).strip() for r in (_REUSSIR, _DIRE) for m in r.finditer(texte))
    return next((d[:140] for d in dires if not re.search(r"\b(?:ne|pas|plus|not|never|cannot|fail\w*)\b|\bn['’]|n['’]t\b", d, re.I)), "")


_REFERENCE = re.compile(r"(?<![\w/.:-])((?:[\w@+./-]*\.[A-Za-z]\w{0,11}|(?:[\w./-]*/)?(?:Dockerfile|Makefile))):(\d{1,6})")


def references(reponse: str, racine: str) -> Optional[dict[str, Any]]:
    """Chaque `fichier:ligne` cité, relu sur le disque : le fichier existe, il a cette ligne, et l'extrait donné dans le même
    paragraphe s'y trouve. Un modèle qui cite une faille imaginaire la cite avec le même aplomb qu'une vraie."""
    from backend.tools.workspace_chat_tools import resolve_in_project

    justes, fausses = 0, []
    for bloc in re.split(r"\n\s*\n|\n(?=[-*•\d])", reponse):
        cites = _REFERENCE.findall(bloc)
        # Tous les codes d'abord, les courts ensuite écartés : cherchés déjà longs, la phrase entre deux codes courts passait pour un extrait.
        extraits = [e for paire in re.findall(r"```\w*\n(.*?)```|`([^`\n]+)`", bloc, re.S) for e in paire
                    if len(e) >= 12 and not _REFERENCE.fullmatch(e)]
        for chemin, ligne in dict.fromkeys(cites):
            chemin = chemin.removeprefix("/workspace/")
            fichier = resolve_in_project(racine, chemin)
            try:
                texte = Path(fichier).read_text(encoding="utf-8", errors="replace") if fichier else ""
            except OSError:
                texte = ""
            serrees = [_serrer(x) for x in texte.splitlines()] if extraits else []
            if not texte or int(ligne) > texte.count("\n") + 1:
                fausses.append(f"{chemin}:{ligne}")
            elif extraits and not any(_present(e, serrees) for e in extraits):
                fausses.append(f"{chemin}:{ligne} (extrait introuvable)")
            else:
                justes += 1
    return {"justes": justes, "fausses": list(dict.fromkeys(fausses))[:20]} if justes or fausses else None


#: Part d'un extrait qui doit se suivre dans une même ligne du fichier. Le modèle oublie un guillemet ou un argument (`check=True`) :
#: à l'identique, deux vraies failles sur trois passaient pour inventées (2026-12-28).
RESSEMBLANCE = 0.7


def _present(extrait: str, lignes: list[str]) -> bool:
    """L'extrait se lit-il dans le fichier, à peu de chose près ? Un extrait de plusieurs lignes compte par sa plus longue."""
    voulu = max((_serrer(m) for ligne in extrait.splitlines() for m in re.split(r"\.{3}|…", ligne)), key=len, default="")
    if len(voulu) < 8:
        return False
    for ligne in lignes:
        communs = SequenceMatcher(None, voulu, ligne, autojunk=False).get_matching_blocks()
        if sum(b.size for b in communs if b.size >= 5) >= RESSEMBLANCE * len(voulu):
            return True
    return False


def _serrer(code: str) -> str:
    return re.sub(r"\s+", "", code)


def horloge(maintenant: Optional[datetime] = None) -> str:
    """L'heure du système, pour un tour : la session d'agent ne porte que sa date de naissance."""
    t = (maintenant or datetime.now()).astimezone()
    decalage = t.strftime("%z")
    # Écrits d'avance : pour « samedi », le modèle répondait « samedi 27 », un dimanche (2026-12-27).
    suivants = ", ".join(f"{_JOURS[j.weekday()]} {j.day}" for j in (t + timedelta(days=n) for n in range(1, 8)))
    return (f"[Horloge du système : {_JOURS[t.weekday()]} {t.day} {_MOIS[t.month - 1]} {t.year}, "
            f"{t.hour:02d}:{t.minute:02d}, UTC{decalage[:3]}:{decalage[3:]}. Les jours qui viennent : {suivants}]")


def dire_sans_outil(reponse: str, outils: Iterable[str]) -> str:
    """La phrase qui annonce une vérification, ou une action à venir, dans un tour sans aucun outil ; sinon rien."""
    if any(True for _ in outils):
        return ""
    texte = reponse.replace("*", "").replace("`", "")
    trouve = _DIRE.search(texte)
    if trouve:
        return trouve.group(0).strip()
    derniere = re.split(r"(?<=[.!?…])\s+|\n+", texte.strip())[-1].strip()
    return derniere if _ANNONCER.match(derniere) else ""
