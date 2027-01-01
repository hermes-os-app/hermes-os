"""Ce qu'un message commençant par « / » devient avant de partir à l'agent.

Hermes OS pose l'heure, le projet et les souvenirs devant chaque question depuis le 2026-11-05. L'agent, lui, ne
reconnaît une commande que si son message **commence** par « / » (`acp_adapter/server.py`) : `/compact` partait donc
au modèle comme une phrase, sans rien compacter ni le dire (constaté le 2026-12-23). Quatre cas ici :

- une commande de l'agent part seule, telle quelle ;
- une compétence tapée au clavier devient une demande explicite de la charger ;
- `/web` demande une recherche dont chaque affirmation se vérifie ;
- `/recherche` demande une recherche longue : un plan validé d'abord, un rapport à la fin.

Aucune boucle d'outils : l'agent cherche, lit et cite lui-même (`test_hermes_agent_is_the_brain`)."""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

#: Celles d'`acp_adapter/commands.py`. Répétées ici parce que la session, qui les annonce, peut ne pas être encore ouverte.
NATIVES = frozenset({"help", "model", "tools", "context", "reset", "compress", "version", "steer", "queue"})

_COMMANDE = re.compile(r"\A/([a-z0-9][a-z0-9-]*)(?:\s+(.*))?\Z", re.S | re.I)

CONSIGNE_WEB = """\
Recherche sur le web avec plusieurs sources, en suivant ta compétence `grounded-citations`.

Question : {question}

Méthode :
1. Lance au moins trois recherches formulées différemment, dont une qui cherche l'avis contraire.
2. Ouvre et lis au moins quatre pages de sites différents. Un extrait de résultat de recherche n'est pas une lecture.
3. Préfère la source d'origine (documentation, publication, annonce officielle) à l'article qui la reprend.

Réponse, en français :
- la réponse en deux phrases d'abord ;
- les faits utiles, chacun avec son renvoi [n] ;
- une partie « Désaccords » si deux sources se contredisent : qui dit quoi, et laquelle est la plus fiable et pourquoi. \
S'il n'y en a pas, écris « Aucun désaccord entre les sources lues » ;
- ce que tu n'as pas pu vérifier, dit comme tel ;
- « Sources » : numéro, titre, date de la page, lien, et la phrase citée mot à mot.

N'écris aucun lien que tu n'as pas ouvert pendant ce tour."""


CONSIGNE_RECHERCHE = """\
Recherche approfondie, avec un plan que l'opérateur valide avant que tu ne cherches.

Sujet : {question}

1. Le plan, sans rien chercher encore. Quatre à sept questions précises qui, réunies, répondent au sujet ; pour chacune, \
le genre de source visé. Écris-le dans ta réponse, puis pose une seule question avec ton outil `clarify` : « Je lance ce \
plan ? », choix « Lancer », « Plus court », « Plus poussé ». Une réponse libre corrige le plan : applique-la, sans redemander.

2. La recherche, une question après l'autre. Pour chacune : au moins deux recherches formulées différemment, dont une qui \
cherche l'avis contraire, et au moins deux pages ouvertes et lues, la source d'origine plutôt que l'article qui la reprend. \
Un extrait de résultat n'est pas une lecture. Après chaque question, note ce que tu retiens et son lien avec \
`chat.document_ecrire` : ta fenêtre peut être résumée en route, ce document non.

3. Le rapport. Relis tes notes avec `chat.document_lire`, puis remplace-les par le rapport complet : la réponse en cinq \
lignes, une partie par question avec des renvois [n], « Désaccords entre les sources », « Ce que je n'ai pas pu vérifier », \
« Sources » (numéro, titre, date, lien, phrase citée mot à mot). Aucun lien que tu n'as pas ouvert.

4. Ta réponse dans le chat : les cinq lignes, le nombre de pages lues, et la proposition d'en faire un fichier Word ou PDF \
(`applications.document`)."""


@dataclass(frozen=True)
class Demande:
    texte: str
    #: Vrai : rien ne doit être posé devant (heure, projet, souvenirs), sinon l'agent ne la reconnaît plus.
    nue: bool = False


def _slug(nom: str) -> str:
    return re.sub(r"(^-|-$)", "", re.sub(r"[^a-z0-9]+", "-", nom.strip().lower()))


def preparer(message: str, *, natives: Iterable[str] = (),
             competences: Callable[[], Iterable[str]] = tuple) -> Demande:
    """`competences` n'est appelé que pour une commande inconnue : la liste se lit sur le disque."""
    trouvee = _COMMANDE.match(message.strip())
    if not trouvee:
        return Demande(message)
    nom, reste = trouvee[1].lower(), (trouvee[2] or "").strip()
    if nom in NATIVES or nom in set(natives):
        return Demande(message.strip(), nue=True)
    if nom == "web":
        return Demande(CONSIGNE_WEB.format(question=reste)) if reste else Demande(
            "L'opérateur a tapé `/web` sans question : demande-lui ce qu'il veut chercher.")
    if nom == "recherche":
        return Demande(CONSIGNE_RECHERCHE.format(question=reste)) if reste else Demande(
            "L'opérateur a tapé `/recherche` sans sujet : demande-lui sur quoi porte la recherche approfondie.")
    vraie = next((c for c in competences() if _slug(c) == nom), None)
    if vraie is None:
        return Demande(message)
    suite = f"Puis traite cette demande : {reste}" if reste else "Puis demande à l'opérateur sur quoi l'appliquer."
    return Demande(f"Charge ta compétence `{vraie}` (`skill_view`) et suis-la. {suite}")
