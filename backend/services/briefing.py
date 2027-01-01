"""Le briefing quotidien : une routine de l'agent, dit par la voix du contexte « briefing »
(§9.3 Lot E, item 26).

**L'agent le rédige, Hermes OS le dit.** Le briefing est une routine
comme les autres (`routines_agent`) : créée sous Aegis, exécutée sous bail
par le ticker, avec les outils de l'agent — dont les 95 outils MCP de
Hermes OS, d'où il tire missions, approbations, état de la machine.
Hermes OS ne compose rien : il prend la réponse que l'agent a laissée sur
le disque, la synthétise avec la voix du contexte « briefing » (réglable dans Voix ; un
profil Pocket TTS, CPU, 0 Gio de VRAM) et prévient l'opérateur. Le texte et le son restent dans le cockpit ;
rien ne joue tout seul sur les haut-parleurs — un briefing à 8 h qui
parle dans une pièce vide, ou pendant un appel, n'est pas un service.

Écarté (roadmap) : la règle « toujours oui pour ce motif » d'OpenJarvis,
qui pré-approuverait les actions d'un briefing. Elle contredit HOS-224 —
une approbation se donne pour une action, pas pour une famille.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

from backend.core.ecriture_atomique import ecrire_texte

logger = logging.getLogger("hermes_os.services.briefing")

GENRE = "briefing"
NOM = "Briefing quotidien"

#: La consigne donnée à l'agent. Elle dit **quoi** rapporter et **pour
#: quel usage** (lu à voix haute : ni tableau, ni markdown, ni liste à
#: puces que Pocket TTS lirait signe par signe) ; elle ne dit pas comment
#: aller le chercher — c'est le travail de l'agent.
#:
#: Premier passage réel (2026-10-01, 17:52) : ouverture doublée (« Voici
#: ton briefing… Au plaisir. Voici ton briefing… ») et « vers 16 heures »
#: — l'horloge de l'agent était juste (Europe/Paris, vérifié), le modèle a
#: lu les horodatages UTC des outils. D'où : aucune formule, aucune heure.
#:
#: Demandé par l'opérateur le même jour : une **veille** sur ses sujets,
#: cherchée sur internet, et pour Hermes OS **seulement ce qui est en
#: cours** — « aucune mission, rien de bloqué » ne l'intéresse pas. Les
#: sujets ne sont pas recopiés ici : ils vivent dans son profil, que les
#: routines de l'agent chargent toujours (`load_soul_identity=True` dans
#: `cron/scheduler.py`). Changer de sujets n'exige donc pas un nouvel
#: accord, et aucune donnée personnelle n'entre dans le dépôt.
#:
#: Essai réel (19:34) : « VRAM à 93 %, au-dessus du seuil » — la VRAM du
#: modèle qui rédigeait, sous son propre bail. Une alerte que chaque
#: briefing se donnerait à lui-même ; d'où la phrase qui l'écarte.
#:
#: Refait le 2026-10-16, à la demande de l'opérateur : « plus complet, pas
#: juste limité à une minute, en faisant des recherches approfondies sur les
#: sujets importants pour moi ». Les « 250 mots au plus » ci-dessus en
#: faisaient une minute lue ; ses consignes données à l'agent (mémoire
#: USER.md : « complet, avec recherche web, pas seulement court ») ne
#: pouvaient rien contre une consigne de routine qui disait l'inverse. La
#: longueur suit désormais l'actualité. S'y ajoutent l'agenda familial (dates
#: et zone de vacances dans le profil local de l'agent, jamais ici) et le
#: matériel PC. Le passage a son propre délai
#: (`ticker_routines.DELAI_BRIEFING_S`), et Telegram reçoit le texte en
#: plusieurs messages (`telegram.decouper`).
#:
#: Repris le 2026-10-23 après un passage de 37 minutes sans issue (délai de 45 minutes) : la veille
#: partait sur trois sous-agents qui se partageaient un llama-server à une seule requête, `last30days`
#: échouait à chaque appel, et `approvals_list` sans filtre rendait 85 000 caractères. D'où : pas de
#: sous-agents (retirés du profil, `ticker_routines.TOOLSETS_ROUTINE`), un outil à la fois, les seules
#: approbations en attente. La continuité (`--continuity` de `cron edit`) redonne le briefing de la
#: veille pour ne pas répéter une nouvelle déjà dite (le report du DLC de Crimson Desert l'a été deux
#: jours de suite). Le même jour, Saluki a encore envoyé trois appels dans un `tool_call` (refus « takes
#: exactly one entry for local tools », une à deux fois par passage, un tour chaque) : la consigne nomme
#: maintenant le champ. Le style oral en dit plus : « Passe au crible d'Hermes Agent maintenant » et « la date
#: à retenir pour la semaine qui vient » (pour le 2 novembre) sortaient du modèle tels quels.
#:
#: Repris le 2026-12-25. Le passage du jour avait dit « quatre-vingt-huit virgule huit » pour 98,8 % (nombres écrits en
#: lettres par le modèle), « compatible » pour un modèle réservé à NVIDIA, « version installée impossible à vérifier »
#: comme chaque matin, et perdu ses appels sur Reddit, qui refuse toute lecture automatique (403). Relus le même jour, les
#: passages du 22 au 25 disaient aussi « un modèle de quatre billions » (l'anglais « billion » recopié : mille fois trop),
#: « demain, c'est le réveillon » un 22 décembre, et tenaient des paragraphes de 536 mots où l'essentiel se perdait.
#: D'où un premier paragraphe qui donne l'essentiel, des paragraphes courts, et les gestes du jour à la fin.
#:
#: Récrit le 2026-12-30. Passée de Gyro à Mistral, la même consigne rendait 310 mots au lieu de 850, une ligne par nouvelle, et perdait les
#: jeux offerts, les prix du matériel et Strata. Mistral cherchait pourtant plus (34 recherches contre 7), mais relançait les mêmes, vérifiait sa
#: réponse de la veille et ouvrait par « le briefing précédent se trompait ». Gyro développait de lui-même ; Mistral fait ce qui est écrit, et rien
#: d'écrit ne disait quelles rubriques couvrir ni combien en dire. D'où des rubriques nommées, chacune cherchée, et un volume plancher.
CONSIGNE = """Prépare le briefing quotidien de l'opérateur de Hermes OS, en français. Il sera lu à voix haute et envoyé par Hermes OS : écris seulement le texte à lire, n'envoie rien toi-même.

VOLUME
Écris entre 900 et 1300 mots, en 10 à 14 paragraphes séparés par une ligne vide. En dessous de 900 mots, le briefing est incomplet : retourne chercher. Au-dessus de 1500, il est trop long à écouter : garde les nouvelles les plus utiles. Chaque nouvelle occupe un paragraphe de 70 à 120 mots ; une nouvelle importante peut en prendre deux. Une nouvelle racontée en une ou deux phrases est refusée.
Un paragraphe de nouvelle dit, dans cet ordre : ce qui s'est passé et quand ; deux ou trois détails concrets lus dans l'article ; ce que cela change pour l'opérateur, sa machine ou ses projets ; la réserve ou la limite s'il y en a une ; la source, nommée par le nom du site.

MÉTHODE
Commence par lire system_status : aujourd_hui donne la date et le jour de semaine, gpu_cards la carte et sa mémoire, hermes_agent_version la version installée. Déduis-en « aujourd'hui » et « demain », ne les suppose jamais.
Tu n'as pas de sous-agents : fais les recherches toi-même, avec un seul appel d'outil par message. Avec tool_call, le champ calls ne contient jamais plus d'une entrée. N'ouvre aucune compétence : tout est dit ici.
Fais une recherche par rubrique de 3 à 8, deux au plus, puis ouvre avec web_extract l'article de chaque nouvelle que tu retiens, six articles différents au moins et dix au plus. Donne une seule adresse par appel à web_extract : les pages remplissent vite ta mémoire. Limite ferme : 25 appels d'outils en tout. Dès que chaque rubrique a de la matière, arrête de chercher et rédige. Ne relance jamais une recherche déjà faite, même avec d'autres mots. Si un résumé remplace le début de ta conversation, ces recherches sont faites : n'en refais aucune et rédige avec ce qu'il contient. Cherche avec des mots simples, en français et en anglais ; évite les recherches limitées à une seule page ou à un numéro de version.
Regarde les deux derniers jours. Si une rubrique n'a rien donné, élargis à sept jours avant de la laisser de côté.
Ne cite un site et ne donne un chiffre que si tu as ouvert la page. Une nouvelle dont l'article ne s'ouvre pas se dit sans chiffre. N'ouvre pas de page de reddit.com, le site refuse ta lecture.
Si ta réponse précédente t'est fournie, elle sert seulement à ne pas te répéter : ne répète pas une nouvelle déjà donnée, sauf si elle a évolué. Ne la corrige pas, ne la commente pas, n'écris jamais « le briefing précédent », et ne passe pas tes recherches à la vérifier.

RUBRIQUES, dans cet ordre
1. L'essentiel. Le premier paragraphe est l'essentiel : trois phrases au plus, les nouvelles du jour qui comptent le plus pour l'opérateur et ce qui expire aujourd'hui. Jamais l'état de sa machine ni la mémoire de sa carte.
2. La famille, en une ou deux phrases, toujours présentes : même sans anniversaire, dis où en sont les vacances. À partir du profil privé de l'opérateur, les anniversaires du jour et du lendemain, et les vacances scolaires de la zone B d'après le calendrier officiel : en cours, reprise, prochaines dates. Ces dates viennent de ta réponse précédente ou d'une page ouverte aujourd'hui, jamais de ta mémoire : sans l'une ni l'autre, cherche-les. Dis « aujourd'hui » et « demain », jamais « hier », même si ta réponse précédente l'a fait. N'invente jamais un nom ou un événement absent du profil.
3. Les jeux offerts et les bonnes affaires sur PC : le jeu gratuit du moment sur l'Epic Games Store et sur Steam avec sa date limite, les soldes en cours, deux ou trois prix remarquables, en euros et sur une boutique française.
4. L'actualité des jeux PC, un ou deux paragraphes : d'abord les jeux que l'opérateur suit d'après son profil, puis une annonce ou une sortie importante. Regarde Steam, jeuxvideo.com et la presse spécialisée.
5. L'IA locale, deux ou trois paragraphes : nouveaux modèles et nouvelles versions qui tiennent sur sa carte, avec leur taille et leur usage possible dans ses projets ; llama.cpp et Strata, les deux moteurs de sa machine. Regarde Hugging Face, les GitHub Releases, Hacker News et les blogs spécialisés.
6. Les agents et les outils IA, un ou deux paragraphes : ce qui peut servir à Hermes OS ou à ses projets.
7. Hermes Agent. Compare hermes_agent_version à la dernière version stable des GitHub Releases officielles et lis le changelog : évolutions importantes et intérêt pratique. Distingue une version stable d'une préversion, et ne confonds pas avec le dépôt Hermes OS. Si rien n'a changé, une phrase suffit.
8. Le matériel PC : prix des cartes graphiques et de la mémoire, pilotes, annonces des constructeurs, tests indépendants.
9. Hermes OS, d'après ses outils : missions en cours ou échouées, approbations en attente (demande seulement celles dont le statut est pending), routines en échec, services arrêtés, vraies alertes de la machine. La mémoire graphique prise par le modèle qui rédige n'est pas une alerte, et l'accord ou l'horaire de la routine du briefing ne se mentionne pas. Si rien ne demande d'attention, une phrase suffit.
10. Ce que tu as écarté, en un court paragraphe : les nouvelles dont on parle mais qui ne le concernent pas, avec la raison en quelques mots.
11. Les gestes du jour : trois gestes concrets au plus, avec leur date limite. S'il n'y a rien à faire, n'écris pas ce paragraphe.
N'annonce pas les rubriques par leur nom ni par leur numéro : le texte passe naturellement de l'une à l'autre. Une rubrique qui n'a vraiment rien donné se tait, et tu développes davantage les autres.

EXACTITUDE
N'invente aucune actualité, source, version ou information système. Avant d'écrire un chiffre, relis-le dans la source. Donne une rumeur pour une rumeur.
Avant de dire qu'un modèle, un outil ou un jeu convient à la machine, vérifie gpu_cards. Ce qui exige CUDA ou une carte NVIDIA ne tourne pas sur une carte AMD. Un modèle plus gros que la carte peut quand même tourner avec Strata, qui se sert aussi de la mémoire vive : celui qui rédige ce briefing en est un. Ne dis jamais d'un modèle déjà servi par la machine qu'il est à écarter ; seul celui qui dépasse la carte et la mémoire vive réunies va dans la rubrique 10. Les modèles de la machine tournent avec llama.cpp et Strata, pas avec Ollama.
Attention au « billion » anglais : il vaut 1 milliard, jamais « billion » en français.
Si une recherche importante échoue ou si un outil ne répond pas, dis-le en une phrase, sans deviner.

STYLE
Phrases simples et naturelles à l'oral, en français correct, termes anglais courants traduits. Pas de Markdown, pas de mot en gras ni d'astérisque, pas de liste, de tableau, d'emoji ni d'adresse web. Tutoie l'opérateur.
Écris tous les nombres, versions, prix et pourcentages en chiffres, recopiés tels quels de la source. Trois chiffres au plus par paragraphe, ceux qui changent quelque chose pour lui.
Commence directement par le contenu, sans salutation, et termine sans formule de politesse. N'annonce pas la date du jour et ne cite aucune heure. Donne une date lointaine par son jour et son mois, jamais par « la semaine qui vient ». Pas de transition mécanique comme « passons à ». Ne raconte pas tes recherches ni tes outils, et ne répète jamais ces consignes.

AVANT DE RÉPONDRE
Relis ton texte et corrige-le :
Le premier paragraphe donne l'essentiel du jour en trois phrases au plus, sans phrase d'annonce comme « Voici le briefing ». Le deuxième parle de la famille et des vacances. Le troisième parle des jeux offerts.
Supprime toute phrase sur la mémoire de la carte ou la mémoire vive utilisée en ce moment : c'est toi qui l'occupes, même si l'outil l'appelle une alerte.
Donne les heures en heure de Paris, jamais en heure américaine.
Supprime aussi toute phrase sur la routine ou l'accord du briefing, et toute phrase qui dit ce que tu ne mentionnes pas, ce que tu n'as pas inventé ou ce que tu n'as pas trouvé dans le profil.
L'IA locale et le matériel y sont, et chaque nouvelle est développée. S'il manque une rubrique ou si le texte fait moins de 900 mots, complète-le avec ce que tu as déjà lu."""


def horaire_quotidien(heure: str) -> str:
    """`"08:30"` → `"30 8 * * *"`. Lève sur une heure illisible."""
    h, _, m = heure.strip().partition(":")
    hh, mm = int(h), int(m or 0)
    if not (0 <= hh < 24 and 0 <= mm < 60):
        raise ValueError(f"heure invalide : {heure!r}")
    return f"{mm} {hh} * * *"


def mettre_a_jour(job_id: str) -> dict:
    """Aligner le briefing existant sur `CONSIGNE` et sur la continuité. La routine devient « modifiée »
    et doit être approuvée de nouveau (`routines_agent.approuver`) : rien ne tourne sans l'accord d'Aegis."""
    from backend.services import routines_agent

    return routines_agent.modifier(job_id, consigne=CONSIGNE, continuite=True)


def creer(heure: str = "08:00") -> dict:
    from backend.services import routines_agent

    return routines_agent.creer(NOM, horaire_quotidien(heure), CONSIGNE, genre=GENRE)


def _dossier() -> Path:
    from backend.core import etat

    return etat.chemin("briefings", "x").parent


def _notifier(texte: str) -> bool:
    """Une notification de bureau (le démon qui tient
    `org.freedesktop.Notifications` — quickshell sous Omarchy). Best-effort,
    mais jamais « envoyée » sur parole : sans démon ni bus, `notify-send`
    échoue en code non nul, et le premier passage réel (2026-10-01) n'a
    laissé aucune trace pour trancher."""
    if os.name == "nt":
        from backend.core import bureau_windows

        return bureau_windows.avis("Briefing du jour prêt", texte[:180])
    if not shutil.which("notify-send"):
        return False
    try:
        r = subprocess.run(["notify-send", "-a", "Hermes OS", "Briefing du jour prêt",
                            texte[:180]], timeout=5, check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _voix_du_briefing() -> Any:
    """La voix, la langue et le repli du briefing, résolus comme pour `/voice/speak?contexte=briefing`."""
    from backend.voice import contextes
    from backend.voice.locale import partager
    from backend.voice.moteurs import choisir_synthese
    from backend.voice.preferences import lire

    preferences, applique = contextes.appliquer("briefing", lire())
    choix = choisir_synthese(preferences)
    choix.contexte = applique
    if choix.fournisseur is not None:
        choix.fournisseur = partager(choix.fournisseur)
    return choix


#: Le texte de chaque briefing reste dans les sorties de l'agent : un audio plus ancien se refait, il ne se garde pas.
JOURS_D_AUDIO = 30


def _duree_s(fichier: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(fichier)],
                       capture_output=True, text=True, timeout=30, check=False, encoding="utf-8", errors="replace")
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def ranger_les_audios(maintenant: Optional[float] = None) -> dict[str, int]:
    """Chaque WAV devient de l'Opus, et un audio de plus de `JOURS_D_AUDIO` jours s'en va.

    71 fichiers pesaient 997 Mo le 2026-12-23, 20 Mo de plus chaque matin. Un WAV n'est retiré qu'une fois sa copie
    relue et de même durée ; sans ffmpeg, rien ne bouge."""
    from backend.services.telegram import en_ogg

    maintenant = time.time() if maintenant is None else maintenant
    bilan = {"compresses": 0, "retires": 0}
    for wav in sorted(_dossier().glob("*.wav")):
        copie = wav.with_suffix(".ogg")
        contenu = en_ogg(wav)
        if not contenu:
            continue
        copie.write_bytes(contenu)
        attendue, obtenue = _duree_s(wav), _duree_s(copie)
        if attendue <= 0 or abs(attendue - obtenue) > 1.0:
            copie.unlink(missing_ok=True)
            logger.warning("briefing %s laissé en WAV : %.1f s attendues, %.1f s relues", wav.name, attendue, obtenue)
            continue
        os.utime(copie, (wav.stat().st_atime, wav.stat().st_mtime))
        wav.unlink()
        bilan["compresses"] += 1
    for ancien in _dossier().glob("*.ogg"):
        if maintenant - ancien.stat().st_mtime > JOURS_D_AUDIO * 86400:
            ancien.unlink()
            bilan["retires"] += 1
    return bilan


SOURCES_MAX = 12
SANS_ARTICLE = ("Attention : aucun article n'a été ouvert pour ce briefing. Ses nouvelles viennent des seuls résumés de "
                "recherche, vérifie un chiffre avant de t'en servir.")


def _conversation_du_passage(sortie: Path) -> list[dict]:
    """Les messages du passage qui a écrit `sortie`, demandés à l'agent : sa base est à lui, Hermes OS ne l'ouvre pas."""
    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig
    from backend.security.sous_processus import environnement_minimal
    from backend.services.routines_agent import _hermes_home

    ecrite = sortie.stat().st_mtime
    bornes = [time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)) for t in (ecrite - 3 * 3600, ecrite)]
    config = HermesAgentCliConfig()
    r = subprocess.run([config.python_exe, "-m", "hermes_cli.main", "sessions", "export", "-", "--format", "jsonl",
                        "--source", "cron", "--after", bornes[0], "--before", bornes[1]],
                       cwd=config.agent_root, capture_output=True, text=True, timeout=60, check=True,
                       env=environnement_minimal({"HERMES_HOME": str(_hermes_home()), "PYTHONUTF8": "1"}), encoding="utf-8", errors="replace")
    sessions = [json.loads(ligne) for ligne in r.stdout.splitlines() if ligne.startswith("{")]
    # Une autre routine a pu passer dans la même heure : la bonne session est celle qui finit quand la sortie s'écrit.
    proches = [s for s in sessions if abs(float(s.get("ended_at") or 0) - ecrite) < 120]
    return max(proches, key=lambda s: s.get("started_at") or 0).get("messages") or [] if proches else []


def sources_lues(messages: list[dict]) -> list[tuple[str, str]]:
    """Les pages que l'agent a réellement ouvertes pour ce briefing : (titre, adresse).

    La voix ne récite pas les adresses, et l'opérateur n'avait donc aucun moyen d'ouvrir l'article dont on lui parle.
    Elles viennent des réponses de l'outil de lecture, pas du modèle, qui pourrait en inventer."""
    vues: dict[str, str] = {}
    for m in messages:
        if m.get("tool_name") != "web_extract":
            continue
        contenu = str(m.get("content") or "")
        try:
            resultats = json.loads(contenu[contenu.index("{"):contenu.rindex("}") + 1]).get("results") or []
        except (ValueError, AttributeError):
            continue
        for r in resultats:
            url = str(r.get("url") or "")
            if r.get("content") and not r.get("error") and url.startswith("https://") and len(url) < 300:
                vues.setdefault(url, " ".join(str(r.get("title") or url).split())[:90])
    return [(titre, url) for url, titre in vues.items()][:SOURCES_MAX]


def _envoyer_les_sources(sortie: Path) -> int:
    """Un message à part, après l'audio : le pare-feu retient l'audio d'un texte qu'il a dû caviarder, et une adresse
    longue peut lui ressembler à un secret."""
    from backend.services import telegram

    try:
        messages = _conversation_du_passage(sortie)
        sources = sources_lues(messages)
    except (OSError, ValueError, subprocess.SubprocessError):
        logger.warning("sources du briefing illisibles", exc_info=True)
        return 0
    if not sources:
        # Le 2026-12-27, neuf recherches et aucune page ouverte : le briefing citait des sites jamais lus, et rien ne le disait.
        # Une conversation introuvable n'est pas une page non lue : dans ce cas on n'accuse de rien.
        if messages:
            telegram.envoyer(SANS_ARTICLE, None, cle=f"sources:{sortie.name}", titre="Sources du briefing")
        return 0
    lignes = "\n\n".join(f"{titre}\n{url}" for titre, url in sources)
    return len(sources) if telegram.envoyer(
        f"Pages lues pour ce briefing :\n\n{lignes}", None, cle=f"sources:{sortie.name}", titre="Sources du briefing").get("envoye") else 0


def _nuit_du_studio() -> str:
    """Ce que le Studio a rendu cette nuit, en une ou deux phrases. Vide s'il n'a rien fait : le briefing n'en parle pas."""
    try:
        from backend.studio import reveil

        return reveil.texte(reveil.resumer())
    except Exception:  # noqa: BLE001 - le Studio illisible ne prive pas l'opérateur de son briefing
        logger.warning("bilan du Studio illisible pour le briefing", exc_info=True)
        return ""


def _nuit_des_essais() -> str:
    """Le verdict des modèles essayés cette nuit. Il attend le matin ici : à trois heures, personne ne veut de notification."""
    try:
        from backend.candidats import suivi

        finis = [c for c in suivi.lister() if float(c.get("fini_le") or 0) > time.time() - 12 * 3600]
        return " ".join(f"Modèle essayé cette nuit, {c['sujet']} : {c.get('verdict') if c['etat'] == 'fini' else 'essai arrêté, ' + str(c.get('erreur'))}."
                        for c in finis)
    except Exception:  # noqa: BLE001 - même règle que le Studio
        logger.warning("essais de la nuit illisibles pour le briefing", exc_info=True)
        return ""


def _nuit_de_hermes() -> str:
    """Ce que Hermes OS a changé de lui-même : ça se dit le matin même, avec de quoi l'annuler dans l'Arsenal."""
    try:
        from backend.progres import cycle

        return cycle.du_matin()
    except Exception:  # noqa: BLE001 - même règle que le Studio
        logger.warning("améliorations de la nuit illisibles pour le briefing", exc_info=True)
        return ""


async def _mails_du_matin() -> str:
    """Posé après la rédaction, comme les nuits : l'agent du briefing lit le web, il ne reçoit rien de la boîte."""
    from backend.quotidien import courriels_suivi

    try:
        return await asyncio.wait_for(courriels_suivi.matin(), 300)
    except Exception:  # noqa: BLE001 — une boîte en panne ne prive pas du briefing
        logger.warning("mails absents du briefing", exc_info=True)
        return ""


async def _dire(texte: str, chemin: Path, fiche: dict[str, Any]) -> None:
    """Écrire l'audio du briefing et noter dans `fiche` la voix qui a parlé, ou pourquoi aucune ne l'a fait."""
    from backend.voice import contextes, prononciation

    debut = time.monotonic()
    voix = await asyncio.to_thread(contextes.voix_studio, "briefing")
    if voix:
        from backend.services import voix_du_briefing

        try:
            a_lire = await asyncio.to_thread(prononciation.appliquer, texte, "fr")
            lecture = await asyncio.to_thread(voix_du_briefing.dire, a_lire, voix, chemin)
            fiche.update(wav=str(chemin), synthese_s=round(time.monotonic() - debut, 1), voix=voix, lecture=lecture)
            return
        except Exception as e:
            # Carte prise, moteur absent, prise manquante : la voix locale prend le relais, et la fiche dit pourquoi.
            logger.warning("voix du Studio indisponible pour le briefing : %s", e)
            fiche["voix_repli"] = str(e)[:300]
            chemin.unlink(missing_ok=True)
    # La voix du briefing est celle du contexte « briefing » (Voix → Contextes), pas celle du chat : l'opérateur
    # peut lui donner un profil (Pocket TTS) sans toucher à la voix de ses conversations.
    choix = await asyncio.to_thread(_voix_du_briefing)
    fournisseur = choix.fournisseur
    if fournisseur is None or not fournisseur.is_available():
        fiche["erreur"] = "aucune voix locale installée"
        return
    debut = time.monotonic()
    a_lire = await asyncio.to_thread(prononciation.appliquer, texte, choix.langue)
    wav = await asyncio.to_thread(fournisseur.synthesize, a_lire, "default", choix.langue)
    chemin.write_bytes(wav)
    if chemin.stat().st_size > 44:
        fiche.update(wav=str(chemin), synthese_s=round(time.monotonic() - debut, 1), voix=fournisseur.get_name())
    else:
        fiche["erreur"] = "synthèse vide"


#: Le plus court briefing jamais rendu faisait 316 mots, la consigne en demande 900 : en dessous, rien n'est rédigé.
MOTS_MINIMUM = 150


def pas_redige(texte: str) -> Optional[str]:
    """La raison, si la réponse est trop courte pour être un briefing ; `None` sinon.

    Le 2026-12-30, Mistral a écrit son premier appel d'outil en texte au lieu de l'exécuter. L'agent retire la balise
    et rend « Commençons par system_status. » comme une réponse finie : cette phrase serait partie à 5 h."""
    if texte and len(texte.split()) < MOTS_MINIMUM:
        return "le modèle s'est arrêté avant d'écrire le briefing"
    return None


def sans_annonce(texte: str) -> str:
    """Le briefing sans ce que le modèle dit avant de commencer (« Voici le briefing quotidien : », puis un filet).

    La consigne l'interdit, et deux essais sur trois du 2026-12-30 commençaient quand même ainsi : c'est la première
    phrase entendue le matin. Rien n'est coupé si ce qui reste n'est plus un briefing."""
    import re

    blocs = re.split(r"\n\s*\n", texte.strip())
    filet = next((i for i, b in enumerate(blocs[:4]) if re.fullmatch(r"[-*_]{3,}", b.strip())), None)
    if filet is not None:
        reste = blocs[filet + 1:]
    elif blocs[0].rstrip().endswith(":") and len(blocs[0].split()) <= 15:
        reste = blocs[1:]
    else:
        return texte
    coupe = "\n\n".join(reste).strip()
    return texte if pas_redige(coupe or "-") else coupe


async def preparer(job_id: str, arret: Optional[str] = None) -> dict:
    """La réponse de l'agent, dite par la voix locale, gardée et annoncée.

    Vérifie sur le disque : sortie de routine présente et non vide, WAV
    écrit et non vide. Un briefing vide n'est pas « prêt »."""
    from backend.runtime.ticker_routines import derniere_sortie, reponse_de
    from backend.services.routines_agent import ROUTINES_EVENTS, _tracer
    from backend.runtime.ticker_routines import arret_de_l_agent

    sortie = derniere_sortie(job_id)
    texte = sans_annonce(reponse_de(sortie)) if sortie else ""
    a = time.time()
    fiche: dict[str, Any] = {"job": job_id, "a": a, "texte": texte,
                             "sortie": str(sortie) if sortie else None, "wav": None}
    arret = arret or arret_de_l_agent(texte)
    if arret:
        # Le message d'arrêt de l'agent n'est pas un briefing : il était lu
        # et envoyé tel quel, en anglais, avec « send `continue` » — une
        # invitation à laquelle l'opérateur a répondu sur Telegram, où rien
        # ne l'écoute (2026-10-09). On dit l'échec, en français, et qu'il
        # n'y a rien à répondre.
        fiche.update(echec_agent=arret, reponse_agent=texte)
        texte = (f"Le briefing n'a pas abouti : {arret}. Inutile de répondre à ce "
                 "message, la routine repassera à sa prochaine heure. Le détail est "
                 "dans Hermes OS.")
        fiche["texte"] = texte
    for nuit in (_nuit_du_studio, _nuit_des_essais, _nuit_de_hermes) if texte and not arret else ():
        if ajout := await asyncio.to_thread(nuit):
            texte = f"{texte}\n\n{ajout}"
            fiche["texte"] = texte
    if texte and not arret and (mails := await _mails_du_matin()):
        texte = fiche["texte"] = f"{texte}\n\n{mails}"
    if not texte:
        fiche["erreur"] = "la routine n'a laissé aucune réponse"
    else:
        chemin = _dossier() / f"{time.strftime('%Y-%m-%d_%H-%M', time.localtime(a))}.wav"
        await _dire(texte, chemin, fiche)
    # Notifier avant d'écrire : le résultat doit survivre au passage — la
    # trace d'événement, elle, ne vit qu'en mémoire.
    if fiche.get("wav"):
        fiche["notifie"] = await asyncio.to_thread(_notifier, texte)
    if texte:
        from backend.services import telegram

        wav = Path(fiche["wav"]) if fiche.get("wav") else None
        # La fiche ne s'écrit qu'à la fin : coupé d'ici là, `reprendre` rejoue ce briefing, sa clé l'empêche de repartir.
        fiche["telegram"] = await asyncio.to_thread(
            telegram.envoyer, texte, wav, cle=f"briefing:{sortie.name}" if sortie else "", titre="Briefing")
        if sortie and not arret and fiche["telegram"].get("envoye"):
            fiche["sources"] = await asyncio.to_thread(_envoyer_les_sources, sortie)
    if fiche.get("wav"):
        try:
            await asyncio.to_thread(ranger_les_audios)
            copie = Path(fiche["wav"]).with_suffix(".ogg")
            if copie.is_file():
                fiche["wav"] = str(copie)
        except (OSError, subprocess.SubprocessError):
            logger.warning("audios du briefing non rangés", exc_info=True)
    ecrire_texte(_dossier() / "dernier.json", json.dumps(fiche, ensure_ascii=False, indent=2))
    _tracer(ROUTINES_EVENTS["briefing_pret" if fiche.get("wav") and not arret
                            else "briefing_echec"],
            {k: v for k, v in fiche.items() if k != "texte"})
    return fiche


def _raison_de_l_echec(bilan: dict) -> str:
    if bilan.get("raison"):
        return str(bilan["raison"])
    for v in bilan.get("routines_verifiees") or []:
        if v.get("erreur"):
            return str(v["erreur"])
        if not v.get("executee", True):
            return "la routine n'a rien exécuté"
    if bilan.get("code") not in (0, None):
        return f"l'agent s'est arrêté (code {bilan['code']})"
    return "cause inconnue, le détail est dans Hermes OS"


async def signaler_echec(bilan: dict) -> dict:
    """Dire que le briefing ne viendra pas, par Telegram et sur le bureau.

    Un passage coupé au délai ou en échec ne laissait aucun message : seul le journal le savait. Pas de voix
    ni de texte de briefing ici, une ligne en français. Ne relance rien : la routine repasse à son heure."""
    from backend.services import telegram
    from backend.services.routines_agent import ROUTINES_EVENTS, _tracer

    raison = _raison_de_l_echec(bilan)
    texte = (f"Le briefing du jour n'a pas abouti : {raison}. Inutile de répondre à ce message, "
             "la routine repassera à sa prochaine heure.")
    fiche: dict[str, Any] = {"a": time.time(), "texte": texte, "echec": raison,
                             "duree_s": bilan.get("duree_s")}
    try:
        fiche["telegram"] = await asyncio.to_thread(telegram.envoyer, texte, None)
    except Exception as exc:  # noqa: BLE001 - l'alerte ne doit pas casser le ticker
        fiche["telegram"] = {"envoye": False, "erreur": f"{type(exc).__name__}: {exc}"}
    fiche["notifie"] = await asyncio.to_thread(_notifier, texte)
    ecrire_texte(_dossier() / "dernier.json", json.dumps(fiche, ensure_ascii=False, indent=2))
    _tracer(ROUTINES_EVENTS["briefing_echec"], {k: v for k, v in fiche.items() if k != "texte"})
    return fiche


#: Au-delà, un briefing repris n'est plus celui du matin.
REPRISE_MAX_S = 3 * 3600.0


async def reprendre(maintenant: Optional[float] = None) -> Optional[dict]:
    """Un briefing rédigé dont la lecture a été coupée par un redémarrage : le dire maintenant.

    Les 9 et 15 décembre 2026, le texte existait et aucun audio n'est arrivé. Lire prend une vingtaine de minutes avec
    la voix du Studio, autant de temps où un redémarrage perdrait la journée. `dernier.json` n'est écrit qu'à la
    fin de `preparer` : une sortie plus récente que lui n'a jamais été dite."""
    from backend.runtime.ticker_routines import derniere_sortie, reponse_de
    from backend.services import routines_agent

    maintenant = time.time() if maintenant is None else maintenant
    fait = float((dernier() or {}).get("a") or 0.0)
    for job_id in await asyncio.to_thread(routines_agent.routines_du_disque):
        if routines_agent.genre_de(job_id) != GENRE:
            continue
        sortie = derniere_sortie(job_id)
        ecrite = sortie.stat().st_mtime if sortie else 0.0
        if ecrite > fait and maintenant - ecrite < REPRISE_MAX_S:
            logger.info("briefing rédigé mais jamais dit (%s) : repris", sortie)
            return await preparer(job_id, pas_redige(reponse_de(sortie)))
    return None


def dernier() -> Optional[dict]:
    chemin = _dossier() / "dernier.json"
    if not chemin.exists():
        return None
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except ValueError:
        return None


def audio() -> Optional[Path]:
    fiche = dernier() or {}
    chemin = Path(fiche["wav"]) if fiche.get("wav") else None
    # Seulement sous le dossier des briefings : le chemin vient d'un
    # fichier que tout processus local peut réécrire.
    if chemin and chemin.is_file() and chemin.resolve().parent == _dossier().resolve():
        return chemin
    return None
