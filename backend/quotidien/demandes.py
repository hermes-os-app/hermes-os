"""Ce qu'on écrit dans la barre du Quotidien : « ajoute du beurre », « jeudi soir on mange dehors ». Les tournures nettes se lisent
ici, sans attendre ; le reste passe par le modèle, avec la consigne de Jarvis. Les deux aboutissent au même exécuteur que lui."""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

from backend.jarvis import comprendre
from backend.quotidien.saisie import SaisieRefusee

logger = logging.getLogger("hermes_os.quotidien")

_JOUR = r"(?:apr[eè]s[- ]demain|demain|ce|cet|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)"
_QUAND = rf"{_JOUR}(?:\s+(?:matin|midi|soir|apr[eè]s-midi|au go[uû]ter))?"
_LISTE = r"(?:\s+(?:à|a|sur|dans|de)\s+(?:la|ma|mes|aux|les)\s+(?:liste|courses)(?:\s+de courses)?|\s+aux courses)?"
_REGLES: tuple[tuple[re.Pattern[str], Any], ...] = tuple((re.compile(rf"^(?:{m})[\s.!]*$", re.I), f) for m, f in (
    (rf"({_QUAND})[\s,:]*(?:on |je )?(?:mange|dîne|dine|sera|suis|est|sommes|seront)?\s*(?:au |a |à )?(dehors|restaurant|resto|pas (?:là|la|à la maison))",
     lambda m: [("ajouter", "repas", "dehors", m[1])]),
    (rf"(?:on )?(?:mange|dîne|dine)\s*(?:au )?(dehors|restaurant|resto)\s+({_QUAND})", lambda m: [("ajouter", "repas", "dehors", m[2])]),
    (rf"(?:mets|prévois|prevois|fais|cuisine)\s+(?!.*\bliste\b)(.+?)\s+({_QUAND})", lambda m: [("ajouter", "repas", m[1], m[2])]),
    (rf"({_QUAND})\s*[,:]\s*(?:on mange |on fait |je veux )?(.+)", lambda m: [("ajouter", "repas", m[2], m[1])]),
    (rf"(?:enlève|enleve|retire|supprime|annule)\s+(?:le |la )?(?:repas|dîner|diner|déjeuner|dejeuner|plat)\s*(?:de |du |d')?\s*({_QUAND})", lambda m: [("retirer", "repas", "", m[1])]),
    (r"(?:il me reste|il reste|j'ai déjà|j'ai deja|on a déjà|on a deja)\s+(.+?)(?:\s+au (?:frigo|placard))?", lambda m: [("ajouter", "placard", x, "") for x in _choses(m[1])]),
    (r"(?:j'ai|on a) fini\s+(.+)", lambda m: [("retirer", "placard", x, "") for x in _choses(m[1])]),
    (r"(?:on n'a|j'ai|je n'ai|il n'y a|y a) plus (?:de |d')(.+)", lambda m: [("ajouter", "article", x, "") for x in _choses(m[1])]),
    (r"remplace\s+(.+?)\s+par\s+(.+)", lambda m: [("modifier", "article", m[1], m[2])]),
    (rf"(?:ajoute|rajoute|achète|achete|rachète|rachete|mets|prends|il manque|il faut)\s+(.+?){_LISTE}", lambda m: [("ajouter", "article", x, "") for x in _choses(m[1])]),
    (rf"(?:enlève|enleve|retire|supprime|raye)\s+(.+?){_LISTE}", lambda m: [("retirer", "article", x, "") for x in _choses(m[1])]),
))


#: La forme attendue, écrite dans la consigne : le modèle du chat est servi par Strata, qui n'a pas de grammaire. Sans elle, il répondait
#: juste, mais en tableau, et tout était jeté (essai du 2026-12-30).
_FORME = ('\n\nRéponds seulement par ce JSON, sans rien autour : {"demandes": [{"operation": "ajouter, modifier, retirer ou lire", '
          '"genre": "article, repas, placard…", "objet": "", "quand": ""}]}. '
          "Pour modifier un article, quand n'est jamais vide : la nouvelle quantité, ou le produit qui le remplace, en entier "
          "(« mets plutôt du lait demi-écrémé » donne lait et « lait demi-écrémé »). Racheter ou ne plus avoir, c'est ajouter un article, même "
          "déjà sur la liste. Ne retire que ce dont il ne veut plus.")
_POLITESSE = r"(?:s'il (?:te|vous) pla[iî]t|stp|svp|merci)"


def _choses(t: str) -> list[str]:
    return [x.strip() for x in re.split(r"\s*,\s*|\s+et\s+(?!demie?\b)", t) if x.strip()]


def lire(phrase: str) -> list[dict[str, str]]:
    """Les demandes d'une phrase nette. Vide si elle ne l'est pas : une phrase à moitié comprise ferait une bêtise."""
    t = re.sub(rf"^(?:jarvis|herm[eè]s|{_POLITESSE})[\s,]*|[\s,]*{_POLITESSE}[\s.!]*$", "", phrase.strip().replace("’", "'"), flags=re.I)
    for motif, faire in _REGLES:
        if m := motif.match(t):
            vues = faire(m)
            if any(len(o.split()) > 7 for _, _, o, _ in vues):
                return []
            return [dict(zip(("operation", "genre", "objet", "quand"), v)) for v in vues]
    return []


def _par_le_modele(phrase: str) -> list[dict[str, str]]:
    from backend.jarvis.carnet import carnet
    from backend.jarvis.reglages import reglages
    from backend.runtime.question_locale import demander, modele_disponible, premier_objet

    modele, num_ctx = modele_disponible()
    # « Finalement, quatre mangues » ne change un article que si le modèle sait qu'il y est déjà.
    liste = ", ".join(a["texte"] for a in carnet().articles() if not a.get("fait"))[:600]
    brut = demander(modele, num_ctx, [{"role": "system", "content": str(reglages()["cerveau"]["carnet"]).strip() + _FORME},
                                      {"role": "user", "content": f"Déjà sur la liste de courses : {liste or 'rien'}\nPhrase : {phrase}"}], 120.0, comprendre.SCHEMA)
    return comprendre.propres(premier_objet(brut) or {})[0]


def dire(phrase: str, *, modele: Optional[Any] = None) -> dict[str, Any]:
    phrase = phrase.strip()[:300]
    if not phrase:
        raise SaisieRefusee("dis-moi quoi changer")
    demandes = lire(phrase)
    if not demandes:
        try:
            demandes = (modele or _par_le_modele)(phrase)
        except Exception as exc:  # noqa: BLE001 - carte occupée, modèle absent : dit avec sa raison
            logger.info("demande du Quotidien non comprise : %s", exc)
            raise SaisieRefusee("je n'ai pas compris, et le modèle n'est pas libre. Essaie : « ajoute du beurre », « jeudi soir on mange dehors »") from exc
    if not demandes:
        raise SaisieRefusee("je n'ai rien trouvé à changer dans cette phrase")
    r = comprendre.executer(demandes)
    return {"dit": comprendre.dite(r), "genres": list(dict.fromkeys(d["genre"] for d in demandes)), "lignes": r.lignes}
