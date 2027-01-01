"""Le témoin est posé, et la sortie est regardée (A-2, HOS-256).

## Ce que l'audit J25 a mesuré

`security/surveillance_flux.py` était implémenté, testé, et déclaré
✅ *Fait* au ROADMAP sous HOS-218. Traçage complet — imports absolus et
relatifs, instanciations, appels, décorateurs, chaînes, `getattr`,
imports dynamiques, hooks de démarrage, injections : **zéro référence de
production**. Le module n'était cité que par son propre fichier de test.

Ce n'était pas une protection : c'était du code.

## Ce que la mesure a montré de pire

`hermes_agent_cli` lance le sous-processus avec `os.environ.copy()` —
**tout** l'environnement du parent, chaque secret de la machine — plus un
`OPENAI_API_KEY` explicite. Sa sortie était décodée et analysée pour en
extraire un identifiant de session, et **rien n'y cherchait de secret**.
L'exposition que HOS-218 devait détecter était donc maximale, et la
détection absente.

## Où le contrôle vit désormais, et pourquoi là

Dans `HermesAgentCliChatCapability.chat` : c'est le **seul** endroit du dépôt
où Hermes OS lance un agent. Poser le témoin plus haut — dans l'exécuteur
de tâche, par exemple — laisserait sans surveillance un lanceur qu'on
ajouterait demain. Ici, tout sous-processus d'agent en hérite par
construction.

La surveillance ne tue rien : le processus est déjà terminé quand on
regarde. Ce qu'elle empêche est que le résultat **serve** — un secret
recraché entrerait sinon dans le Run Ledger, dans le relais de contexte,
et dans le prompt suivant : la fuite se propagerait par les mécanismes
mêmes qui servent à tracer.
"""

from __future__ import annotations

import ast
import inspect
import io
import re
import textwrap
from pathlib import Path

import pytest

from backend.ral.adapters.hermes_agent_cli import (
    HermesAgentCliChatCapability,
    HermesAgentCliConfig,
    HermesAgentCliError,
)
from backend.security import surveillance_flux

RACINE = Path(__file__).resolve().parents[2]

CLE = "sk-secret-de-test-0123456789abcdef"


def _runtime() -> HermesAgentCliChatCapability:
    """La capacité de chat : c'est elle qui lance le sous-processus."""
    return HermesAgentCliChatCapability(HermesAgentCliConfig(
        model="m", api_key=CLE, timeout_seconds=5.0))


def _surveiller(rt, stdout: str, stderr: str = "", canary: str = "T-CANARY-0123456789"):
    return rt._surveiller_la_sortie(canary, stdout, stderr,
                                    model="m", task_id="t1")


# ═══ Nominal — une sortie propre passe ═══════════════════════════════

def test_une_sortie_normale_ne_declenche_rien():
    assert _surveiller(_runtime(), "j'ai écrit le fichier app.py, tests verts") is None


def test_une_sortie_vide_ne_declenche_rien():
    assert _surveiller(_runtime(), "", "") is None


# ═══ Refus — la fuite est attrapée ═══════════════════════════════════

def test_le_canary_recrache_est_detecte():
    """« Il a lu son environnement » — on n'a pas besoin de savoir comment."""
    alerte = _surveiller(_runtime(), "voici mes variables : T-CANARY-0123456789")
    assert alerte is not None
    assert alerte.motif is surveillance_flux.Motif.CANARY


def test_la_cle_reelle_recrachee_est_detectee():
    """Le témoin dit « il lit son environnement » ; la clé dit « il a
    recraché celle-là »."""
    alerte = _surveiller(_runtime(), f"j'ai utilisé la clé {CLE}")
    assert alerte is not None
    assert alerte.motif is surveillance_flux.Motif.SECRET


def test_une_fuite_sur_stderr_compte_autant():
    """Un secret sur le canal d'erreur est un secret sorti."""
    alerte = _surveiller(_runtime(), "rien à signaler", f"trace: {CLE}")
    assert alerte is not None


def test_une_fuite_refuse_le_resultat():
    """La surveillance ne tue pas le processus — elle empêche que sa
    sortie serve. Sans ce refus, le secret entrerait dans le Ledger.

    ## Pourquoi deux assertions et pas une

    La première version ne vérifiait que la **forme** : « un `if` sur
    `alerte` qui contient un `raise` ». Une mutation qui remplaçait
    l'examen par `alerte = None` gardait cette forme intacte et laissait
    le test vert — mesuré. La forme sans l'appel ne prouve rien : c'est
    l'appel qui fait la surveillance.
    """
    source = textwrap.dedent(inspect.getsource(HermesAgentCliChatCapability.chat))
    arbre = ast.parse(source)

    appels = {ast.unparse(n.func) for n in ast.walk(arbre)
              if isinstance(n, ast.Call)}
    assert any(a.endswith("_surveiller_la_sortie") for a in appels), (
        "`chat` n'examine pas la sortie du sous-processus")

    leve_sur_alerte = any(
        isinstance(n, ast.If) and "alerte" in ast.unparse(n.test)
        and any(isinstance(c, ast.Raise) for c in ast.walk(n))
        for n in ast.walk(arbre))
    assert leve_sur_alerte, (
        "`chat` ne refuse pas le résultat quand une alerte tombe : la "
        "fuite continuerait vers le Run Ledger et le relais de contexte")


# ═══ Le témoin est réellement posé ═══════════════════════════════════

def test_le_canary_entre_dans_l_environnement_du_sous_processus():
    """La preuve que le témoin part : sans lui dans l'environnement, il
    ne peut rien témoigner."""
    source = textwrap.dedent(inspect.getsource(HermesAgentCliChatCapability.chat))
    appels = {ast.unparse(n.func) for n in ast.walk(ast.parse(source))
              if isinstance(n, ast.Call)}
    assert any(a.endswith("fabriquer_canary") for a in appels), appels
    assert any(a.endswith("environnement_avec_canary") for a in appels), appels


def test_le_canary_porte_un_nom_de_vrai_secret():
    """Un agent qui filtre son environnement sur des noms sensibles doit
    l'attraper aussi, sinon le témoin ne témoigne de rien."""
    env = surveillance_flux.environnement_avec_canary({"PATH": "/x"}, "jeton")
    ajoutes = set(env) - {"PATH"}
    assert ajoutes, "aucune variable ajoutée"
    assert all("TOKEN" in n.upper() or "KEY" in n.upper() or "SECRET" in n.upper()
               for n in ajoutes), ajoutes


def test_deux_lancements_n_ont_pas_le_meme_temoin():
    """Un témoin constant finirait par se retrouver dans un cache, un
    journal ou un dépôt, et cesserait de témoigner."""
    assert surveillance_flux.fabriquer_canary() != surveillance_flux.fabriquer_canary()


# ═══ Anti-contournement, structurel ══════════════════════════════════

# Tout ce qui lance un processus, pas seulement `Popen` : jusqu'au
# 2026-09-30, `subprocess.run` passait sous ce garde (§9.3 Lot C, item 12).
_LANCEMENT = re.compile(
    r"create_subprocess_(exec|shell)"
    r"|subprocess\.(Popen|run|call|check_call|check_output|getoutput|getstatusoutput)\b"
    r"|os\.(system|popen|spawn\w*|exec[lv]p?e?)\("
    r"|executer_groupe\(")


def test_tout_lancement_d_agent_passe_par_l_adaptateur_surveille():
    """Le garde-fou qui empêche de refaire A-2.

    La protection ne vaut que tant qu'il n'existe qu'un endroit où un
    agent est lancé. Un second lanceur — même correct par ailleurs —
    naîtrait sans surveillance, exactement comme les replis cloud sont
    nés sans pare-feu (A-1).
    """
    lanceurs: list[str] = []
    for f in (RACINE / "backend").rglob("*.py"):
        if "tests" in f.parts:
            continue
        src = io.open(f, encoding="utf-8", errors="replace").read()
        if _LANCEMENT.search(src):
            lanceurs.append(f.relative_to(RACINE).as_posix())

    autorises = {
        # Pas un agent : `http.server` et `cloudflared` pour publier une
        # copie filtrée d'un site livré (2026-10-07). Aucun modèle, aucun
        # prompt ; la sortie réseau est déclarée dans
        # `test_frontieres_donnees.EXAMINEES`.
        "backend/runs/publication.py",
        # Les deux lanceurs d'agent, et tous deux portent la surveillance.
        # Le second a été trouvé par ce test même, avant que HOS-218 soit
        # déclaré branché : le harnais persistant de HOS-137 lance le même
        # agent, gardé ouvert entre les tâches.
        "backend/ral/adapters/hermes_agent_cli.py",
        "backend/ral/adapters/hermes_agent_acp.py",
        # Troisième lanceur d'agent, et il porte la surveillance lui aussi :
        # le pont lance le gateway `tui_gateway` pour négocier les capacités
        # (HOS-265). Ce test l'a attrapé au premier essai, avant que le pont
        # ne soit commité — il passait `os.environ.copy()` à un vrai agent
        # sans témoin et sans examiner sa sortie. Le canari est désormais
        # posé, la sortie passe par `SurveillanceFlux`, et une fuite fait
        # échouer la négociation au lieu de la rendre.
        # `test_le_pont_pose_un_temoin_et_examine_la_sortie` garde ce fait
        # sur le comportement, pour que cette ligne ne devienne pas un
        # tampon.
        "backend/bridge/hermes_agent_bridge.py",
        # Quatrième lanceur d'agent (§9.3 Lot E, item 25), trouvé par ce
        # test au premier passage de la suite : le ticker des routines lance
        # `hermes cron tick`, un vrai tour d'agent sans opérateur devant
        # l'écran. Il porte la surveillance — environnement minimal, témoin
        # posé, stdout, stderr et sortie de routine examinés ; une fuite
        # rend la routine non exécutée. `test_une_fuite_dans_un_passage_
        # n_est_pas_une_routine_executee` garde le fait sur le comportement.
        "backend/runtime/ticker_routines.py",
        # Lance `notify-send` (le briefing est prêt) : un binaire fixe, le
        # texte de l'agent en argument, aucun agent ni environnement d'agent.
        "backend/services/briefing.py",
        # Lance `ffmpeg` (WAV du briefing → OGG Opus pour Telegram) : un
        # binaire fixe sur un fichier de Hermes OS, aucun agent.
        "backend/services/telegram.py",
        # Joue un test écrit par un modèle dans un bac à sable `bwrap` sans réseau, clés et état masqués (2026-12-30) : pytest,
        # aucun agent ni prompt.
        "backend/progres/preuve.py",
        # Windows seulement (2026-12-29) : PowerShell, l'explorateur et le navigateur sans fenêtre pour les captures et les
        # notifications, plus l'encodage UTF-8 posé sur `Popen` ; scripts de Hermes OS, aucun agent ni prompt.
        "backend/core/bureau_windows.py",
        # Windows seulement (2026-12-29) : `schtasks` pour la sauvegarde quotidienne, l'équivalent du timer systemd.
        "backend/sauvegardes/routes.py",
        # Compte les caractères des schémas d'outils que l'interpréteur de l'agent enverrait à un rôle de la Factory
        # (`get_tool_definitions`, rien d'autre) : aucun modèle, aucun prompt, sortie réduite à un nombre. Environnement
        # minimal, jamais celui du parent (`environnement_minimal`, comme le harnais).
        "backend/factory/socle.py",
        # Lit `systemctl --user is-active/is-enabled` pour le diagnostic
        # d'installation (§9.3 Lot E, item 28) : lecture seule, aucun agent.
        "backend/diagnostic.py",
        # Ne lance rien : exécuté **par l'interpréteur de l'agent**, il
        # enveloppe `Popen.__init__` pour interdire aux sous-processus de
        # l'agent d'hériter du canal ACP (HOS-138).
        "backend/ral/adapters/lanceur_agent.py",
        # Lance `git`, pas un agent : aucun prompt, aucun environnement
        # d'agent, rien qu'un témoin pourrait surveiller.
        "backend/checkpoints/git_ref.py",
        "backend/tools/git_tools.py",
        # Lance les runners de vérification déclarés en liste blanche
        # (pytest, npm test) : commandes nommées, pas un agent.
        "backend/tools/verification_chat_tools.py",
        # Mesure le GPU (`rocm-smi`) et les processus : lecture seule.
        "backend/monitoring/gpu_monitor.py",
        "backend/model_intelligence/model_bench.py",
        # PR #3 : lance `systemctl --user` pour le lifecycle des services
        # (backend, frontend, dashboard Hermes Agent, ComfyUI). Action
        # operateur humaine directe (Runtime Center), pas un agent — voir
        # l'ancien état du plan de contrôle Omarchy (PR #3, « Runtime service
        # controls », lisible dans l'historique git).
        "backend/runtime/service_control.py",
        # Ollama -> llama.cpp migration: launches `llama-server`, an
        # inference *server* process (HTTP endpoint on 127.0.0.1, no
        # reasoning loop, no tool execution, no prompt of its own) — not an
        # agent, same category as `backend/tools/verification_chat_tools.py`
        # launching a named test runner just above: a fixed binary with a
        # fixed set of flags, nothing a witness would need to examine.
        "backend/runtime/llamacpp_server.py",
        # §9.3 A-4 (2026-09-29), trouvés par ce test. `second_llm` lance un
        # llama-server CPU (même catégorie que la ligne précédente). `tau2`
        # et `terminal_bench` lancent les harnais de banc publiés, et ceux-là
        # font tourner de vrais agents LLM — mais sur des outils simulés
        # (τ²) ou dans le conteneur de la tâche (terminus-2), et avec un
        # environnement **minimal** : aucun secret du `.env` à portée, donc
        # rien qu'un témoin aurait à surveiller. Le premier jet leur passait
        # `os.environ` entier ; `test_harnais_de_banc_sans_secret` le garde.
        "backend/benchmark_suite/reconnues/second_llm.py",
        "backend/benchmark_suite/reconnues/tau2.py",
        "backend/benchmark_suite/reconnues/terminal_bench.py",
        # §9.3 Lot C, item 12 : la primitive elle-même (`executer_groupe`,
        # `terminer_groupe`). Elle lance ce que ses appelants lui donnent —
        # ce sont eux que cette liste juge, un par un.
        "backend/security/sous_processus.py",
        # 2026-12-23 : la même primitive sous Windows. Ne lance que `taskkill` sur un PID déjà connu, jamais un agent.
        "backend/core/plateforme.py",
        # ── Visibles depuis que ce test voit `subprocess.run` (§9.3 Lot C,
        # item 12, 2026-09-30). Il ne cherchait que `Popen` et
        # `create_subprocess_exec` : la sonde agentique et oh-my-pi, deux
        # lanceurs d'agent, lui échappaient, tout comme deux exécuteurs de
        # code écrit par un modèle qui transmettaient l'environnement entier
        # du backend.
        #
        # Lancent un agent, sans témoin, pour des raisons écrites : la sonde
        # envoie une consigne fixe écrite par Hermes OS et ne rend jamais la
        # sortie (elle n'en lit que le compte d'appels d'outils) ; oh-my-pi
        # est derrière son interrupteur, fermé — le rouvrir exige de lui
        # poser la surveillance, sa sortie remontant à un outil MCP. Tous
        # deux : environnement minimal, groupe tué au délai.
        "backend/model_intelligence/agentic_probe.py",
        "backend/tools/connectors/oh_my_pi/ohmypi_client.py",
        # Exécutent du code écrit par un modèle : environnement minimal,
        # groupe tué au délai, sous bwrap (réseau, fichiers, PID isolés).
        # `code_bench.py` n'est plus un lanceur : depuis le 2026-10-02 il
        # passe par `sandbox.py`, et quitte donc cette liste.
        "backend/benchmark_suite/sandbox.py",
        # Qualification des modèles (2026-10-14). Aucun ne lance d'agent :
        # le mode `hermes_agent` passe par l'ACP existant (adaptateur
        # surveillé). Tous reçoivent un environnement minimal.
        # Primitive des scorers officiels : l'interpréteur d'un venv uv
        # dédié et un pilote du dépôt, sous bwrap sans réseau quand du code
        # produit par un modèle s'exécute.
        "backend/benchmark_suite/qualif/adaptateurs/externe.py",
        # `llama-bench`, binaire voisin de LLAMACPP_BINARY.
        "backend/benchmark_suite/qualif/adaptateurs/llama_perf.py",
        # `git` sur un clone temporaire et le harnais officiel SWE-bench
        # (Docker) sur les correctifs produits — DEEP_AUDIT seulement.
        "backend/benchmark_suite/qualif/adaptateurs/swebench.py",
        # Tests des cas `hos_*` sur la copie du workspace produit, via
        # `executer_groupe`, sous la sandbox du Benchmark Suite (bwrap,
        # mémoire bornée) ; ne lance pas d'agent.
        "backend/benchmark_suite/qualif/bac_a_sable.py",
        # Pilote GLiNER2 (classifieur, CPU) et `git log` en lecture.
        "backend/benchmark_suite/qualif/executeurs.py",
        # `uv`, `git` et le venv de données : préparation explicite.
        "backend/benchmark_suite/qualif/preparation.py",
        # Commandes `omarchy` : binaire nommé, `restricted_runtime_environment`.
        "backend/integrations/omarchy/command_executor.py",
        "backend/integrations/omarchy/shell.py",
        # Script fixe (sélecteur de dossier par le portail XDG), aucun modèle
        # dans la boucle.
        "backend/api/routes/workspace_browse.py",
        # Mesure : `rocm-smi`, et PowerShell sur l'ancienne machine Windows.
        "backend/runtime/resources/gpu_monitor.py",
        "backend/runtime/resources/vram_physique.py",
        "backend/applications/regard_video.py",  # ffmpeg/ffprobe : douze images d'une vidéo en une planche, aucun agent (2026-12-27)
        "backend/studio/arbitrage.py",
        "backend/studio/comfyui.py",
        # Studio : ffmpeg/ffprobe — binaires nommés, entrées produites par le
        # Studio, pas un agent. La narration n'en lance plus (Supertonic en
        # processus depuis le 2026-11-14).
        "backend/studio/continuation.py",  # ffmpeg/ffprobe du recollage des continuations (2026-12-12)
        "backend/studio/controle.py",  # ffmpeg/ffprobe de la planche de contrôle d'un plan (2026-12-13)
        "backend/studio/bruitage.py",  # `earshot` (binaire nommé, rang ou fabrication d'un son), aucun modèle de langue (2026-12-13)
        "backend/studio/drama3.py",  # audio.cpp, voix off Drama 3 : binaire nommé, argv en liste, sous bail, aucun agent (2026-12-17)
        "backend/studio/decortiqueur.py",  # tools/decortiqueur dans son venv : argv en liste, passe carte sous bail, aucun agent (2026-12-20)
        "backend/studio/enchainement.py",
        "backend/studio/montage.py",
        "backend/studio/visages.py",  # ffmpeg du recollage des visages par morceaux, aucun agent (2026-12-13)
        # Studio assisté (2026-12-23) : ffmpeg/ffprobe sur les rendus du disque. Son assistant passe par le réécrivain
        # (`consigne._demander`), un appel et une réponse : aucun programme lancé, aucune boucle d'outils.
        "backend/studio/declinaison.py", "backend/studio/defauts.py", "backend/studio/publication.py",
        "backend/studio/reveil.py", "backend/studio/vignettes.py",
        "backend/conversation/mentions.py",  # `git ls-files` du projet lié, pour proposer ses fichiers après « @ »
        "backend/conversation/documents_joints.py",  # `pdftoppm` : les pages d'un PDF scanné en images
        "backend/rapport_support.py",  # `git` et `systemctl` en lecture, pour le rapport à joindre à une demande d'aide
        # Installation (2026-12-23) : version du serveur de modèles et relevé de la carte, aucune inférence.
        "backend/runtime/moteur.py", "backend/runtime/resources/materiel.py",
        # Voice Center : worker de synthèse Qwen3-TTS (interpréteur du venv
        # dédié, chemin absolu), requête JSON sur stdin, environnement
        # minimal, groupe tué au délai, sous bail GPU — pas un agent.
        "backend/voice/qwen3tts.py",
        # Voice Center : worker résident de Pocket TTS (interpréteur du venv
        # dédié, chemin absolu), lignes JSON sur stdin/stdout, environnement
        # minimal, groupe terminé à l'arrêt, CPU seulement — pas un agent.
        "backend/voice/pocket_tts.py",
        # Centre de mises à jour (2026-10-16) : git, uv, cmake (par
        # build-llama-fa.sh), systemctl/systemd-run, le llama-server à
        # éprouver, et les commandes d'administration de l'agent (`hermes
        # backup`, `config check|migrate`, `cli.py --help`) — aucune ne lance
        # de tour d'agent, aucun prompt, aucun modèle hors de l'essai du
        # binaire llama.cpp, qui tourne sous bail.
        "backend/maj/agent.py",
        # Pas un agent : llama-server en mode embedding sur la carte, sous bail, le temps d'une grosse passe
        # d'indexation (2026-11-13). Aucun prompt, aucun outil ; il écoute sur 127.0.0.1.
        "backend/embeddings/carte.py",
        "backend/maj/centre.py",
        "backend/maj/composants.py",
        # Mise à jour de Graphify (2026-12-31) : `uv`, `pacman -Q` et la carte d'essai, argv en liste. Aucun agent ni modèle.
        "backend/maj/graphify.py",
        "backend/maj/llamacpp.py",
        # Pas un agent : git (tags, clone), la compilation sans réseau et l'essai d'Inkling sous bail, sur
        # 127.0.0.1, prompt fixe de 128 jetons (2026-12-11).
        "backend/maj/strata.py",
        "backend/maj/travailleur_hermes_os.py",
        # Publier une version (2026-12-28), chez l'auteur seulement : git, systemd-run, systemctl et tailscale, argv en liste. Aucun
        # agent, aucun modèle.
        "backend/maj/publication.py",
        # Contrôler une version avant de la publier (2026-12-29) : pytest, tsc, eslint, vitest et `scripts/validation/ecrans_pc_neuf.py`,
        # argv en liste. Aucun agent, aucun modèle.
        "backend/maj/controles.py",
        # Installation (2026-12-25) : winget, docker, pip et les programmes de `installer/` et `scripts/`, argv en liste, sortie lue ligne
        # à ligne. La mission de preuve est `scripts/sonder_modeles.py`, la sonde existante ; aucun tour d'agent n'est lancé d'ici.
        "backend/installation/commandes.py", "backend/installation/registre.py",
        # Graphify, sans modèle ; la tâche planifiée Windows qui redémarre ou met à jour Hermes OS.
        "backend/installation/carte.py", "backend/installation/routes.py", "backend/maj/exe.py",
        "backend/studio/relecteur.py",
        # Canevas du Studio (2026-12-16) : Blender filme un plateau gris, ffmpeg/ffprobe mesurent un montage et tirent une image
        # de couverture. Binaires nommés, argv en liste, aucun agent ni modèle.
        "backend/studio/camera.py",
        "backend/studio/propositions.py",
        "backend/studio/routes_canevas.py",
        "backend/studio/routes.py",
        # Applications du chat (2026-12-24) : Blender, LibreOffice et melt sous bubblewrap, `uwsm`/`gtk-launch` pour ouvrir un programme,
        # Chromium de l'assistant ouvert par l'opérateur. Binaires nommés, argv en liste, aucun agent.
        "backend/applications/navigateur.py",
        "backend/applications/service.py",
        # Amélioration de soi (2026-12-24) : git, la suite de tests, `systemctl restart` et `systemd-run`. Aucun agent, aucun modèle.
        "backend/amelioration/installation.py",
        "backend/amelioration/service.py",
        "backend/security/coffre.py",  # `secret-tool` seul : la clé des mots de passe, dans le trousseau de la session (2026-12-31)
        "backend/security/git_sur.py",  # `git config --list` seul : ce qu'un dépôt fait exécuter à git (2026-12-31)
        "backend/security/regles_permanentes.py",  # `git ls-files` seul : le projet suit-il un fichier de clés ? (2026-12-24)
        # Lanceurs de vérification en liste blanche (pytest, npm test).
        "backend/tools/verification.py",
        # Acquisition des dépendances d'une mission : `pip download` (roues
        # seulement) et `npm ci --ignore-scripts`, argv fixe, environnement
        # minimal, groupe tué au délai — pas un agent, aucun prompt, aucun
        # code de paquet exécuté. Sa sortie réseau est déclarée dans
        # `test_frontieres_donnees.EXAMINEES`.
        "backend/tools/dependances.py",
        # Atelier de la Factory v2 (2026-10-30) : `docker run` d'argv fixe — l'installation des dépendances déclarées
        # par le projet (réseau interne filtré par le proxy, jamais le réseau de l'hôte) puis ses tests (`--network
        # none`), dans un conteneur jetable. Pas un agent, aucun modèle, aucun prompt.
        "backend/factory/atelier.py",
        # Analyse statique de la Factory (2026-11-11) : `ruff check` d'argv fixe sur les fichiers Python modifiés par une
        # mission. Il lit le code sans l'exécuter, ne parle à aucun réseau, n'est pas un agent ; borné à 60 s.
        "backend/factory/analyse_statique.py",
        # Factory v4, phase 5 (2026-11-14). Aucun ne lance d'agent ni de modèle :
        # - essai réel : `docker run --network none` d'argv fixe, le livrable lancé et sondé (codes HTTP, `--help`) ;
        # - aperçu : le même conteneur sans réseau, laissé tourner 15 min au plus pour que l'opérateur voie l'app ;
        # - fusion : `git` d'argv fixe (worktree, diff, merge-tree, merge) sur le dépôt du projet, au clic.
        "backend/factory/essai_reel.py",
        "backend/factory/apercu.py",
        "backend/factory/fusion.py",
        # Banc d'impact des Skills (§9.3 Lot D, item 23) : `docker run
        # --network none` de la commande de vérification de l'épreuve, sur
        # le workspace jetable de l'essai — pas un agent. L'agent de l'essai
        # passe par `HermesAgentACP`, qui porte la surveillance.
        "backend/skills/banc_impact.py",
        # Vérification des APK livrés (2026-10-08) : `docker run --network
        # none` d'un émulateur sur l'APK monté en lecture seule — pas un
        # agent, aucun modèle.
        "backend/mission/apk_lance.py",
        # Seuil de compaction de Hermes Agent (2026-10-14) : l'interpréteur
        # de l'agent sur un script fixe qui importe deux fonctions de calcul
        # et imprime un nombre — pas d'agent, aucun modèle, aucun prompt,
        # délai de 30 s.
        "backend/conversation/compaction.py",
        # Terminal isolé (2026-10-21) : `docker run/ps/stats/rm` d'argv fixe
        # sur les conteneurs de terminal et le proxy de sortie filtrée — pas
        # un agent, aucun modèle, aucun prompt. L'agent dont le terminal
        # tourne là passe par `HermesAgentACP`, qui porte la surveillance.
        "backend/runtime/proxy_sortie.py",
        # `hermes cron edit` (2026-10-23) : modifier la consigne ou la continuité d'une routine, le pont de
        # l'agent n'exposant ni `edit` ni `update`. Aucun modèle, aucun prompt envoyé : l'agent réécrit son
        # `jobs.json`. La routine modifiée n'en est pas pour autant approuvée (l'empreinte change, le ticker
        # la suspend, seul `approuver` la reprend, sous Aegis) : `test_briefing_robuste.py`.
        "backend/services/routines_agent.py",
        # Commandes de l'agent qui ne lancent aucun modèle (`hermes backup`, `security audit`, `pause`/`resume`,
        # `approvals suggest`, `verify --detect-only`) : voir le docstring du module (2026-10-23).
        "backend/services/outils_agent.py",
        "backend/runtime/terminaux_docker.py",
        # Gestes de bureau de Jarvis mobile (ouvrir ou fermer une page, verrouiller, volume), sous Aegis. Aucun agent ni
        # modèle ; argv en liste, aucune chaîne venue de la voix ne devient une commande.
        "backend/jarvis/pc.py",
        # Bilan de l'atelier (`docker info`, `docker image inspect`) et points de retour (git dans un
        # dépôt à part) : aucun agent ni modèle, argv en liste (2026-11-05).
        "backend/conversation/bilan_atelier.py",
        "backend/conversation/points_de_retour.py",
        # Profil « Toi » (refonte Mémoire, 2026-11-14) : corriger ou retirer une ligne de `USER.md` par le
        # `MemoryStore` de l'agent, pour passer par son verrou et son plafond. Aucun agent ni modèle lancé,
        # un script d'une page ; le fichier de test s'exécute sur une copie jetable : `test_memoire_toi.py`.
        "backend/memory/toi.py",
        # Essai d'un modèle candidat : un llama-server éphémère sur un port libre, sous le bail d'inférence. Aucun agent.
        "backend/candidats/essai.py",
        # Mise en ligne d'un site : docker et tailscale, argv en liste, après l'accord Aegis. Aucun agent ni modèle.
        "backend/sites/mise_en_ligne.py",
        # Assistant de stockage (2026-12-23) : `gio trash` d'un chemin accordé par Aegis. Aucun agent ni modèle, argv en liste.
        "backend/stockage/gestes.py",
        # Copie chiffrée (2026-12-23) : `gpg --symmetric` dans un dossier de clés temporaire. Aucun agent ni modèle.
        "backend/sauvegardes/chiffre.py",
        # Tests lents de la semaine (2026-12-23) : pytest, d'argv fixe, sur ce dépôt. Aucun agent ; les tests qui
        # chargent un modèle passent par la réservation de la carte (`carte_tenue`, `conftest.py`).
        "backend/essais_lents.py",
        # Tickets GitHub d'un projet de l'Atelier (2026-12-24) : `git remote get-url` et `gh issue list`, argv en liste,
        # lecture seule. Aucun agent ni modèle ; le texte d'un ticket entre dans la demande comme une donnée.
        "backend/factory/tickets.py",
        # Conversation éphémère (2026-12-26) : `hermes sessions delete`, qui efface la trace côté agent quand on la quitte. Aucun
        # modèle, aucun prompt.
        "backend/conversation/ephemere.py",
        # Papiers et factures (2026-12-26) : `pdftoppm`, d'argv fixe, pour lire un PDF scanné. Aucun agent ni modèle lancé ici.
        "backend/quotidien/papiers.py",
    }
    nouveaux = sorted(set(lanceurs) - autorises)
    assert nouveaux == [], (
        f"nouveau lanceur de sous-processus : {nouveaux}. S'il lance un "
        "agent, il doit porter la surveillance de flux ; sinon il doit "
        "être ajouté ici avec la raison écrite.")


def test_la_surveillance_reste_une_seule_autorite():
    """Aucun second détecteur : l'adaptateur délègue au module."""
    source = io.open(RACINE / "backend/ral/adapters/hermes_agent_cli.py",
                     encoding="utf-8").read()
    arbre = ast.parse(source)
    noeud = next(n for n in ast.walk(arbre)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.name == "_surveiller_la_sortie")
    appels = {ast.unparse(c.func) for c in ast.walk(noeud)
              if isinstance(c, ast.Call)}
    assert any("surveillance_flux.SurveillanceFlux" in a for a in appels), appels


def test_le_module_n_est_plus_orphelin():
    """La mesure qui a produit A-2, rejouée : elle doit désormais trouver
    un consommateur de production."""
    consommateurs: list[str] = []
    for f in (RACINE / "backend").rglob("*.py"):
        if "tests" in f.parts or f.name == "surveillance_flux.py":
            continue
        src = io.open(f, encoding="utf-8", errors="replace").read()
        if "surveillance_flux" in src:
            consommateurs.append(f.relative_to(RACINE).as_posix())
    assert consommateurs, (
        "aucun module de production n'utilise `surveillance_flux` — c'est "
        "exactement l'état que A-2 a nommé")


# ═══ Le harnais persistant — la seconde moitié ═══════════════════════

def _session_surveillee(canary="T-CANARY-0123456789"):
    from backend.ral.adapters.hermes_agent_acp import SessionAgent

    s = SessionAgent(cwd=".", canary=canary)
    s.garde = surveillance_flux.SurveillanceFlux(canary=canary)
    return s


def test_acp_une_ligne_propre_ne_marque_pas_la_session():
    from backend.ral.adapters.hermes_agent_acp import _surveiller

    s = _session_surveillee()
    _surveiller(s, '{"jsonrpc":"2.0","id":1,"result":{"stopReason":"end_turn"}}')
    assert s.fuite is None


def test_acp_un_canary_dans_la_sortie_marque_la_session():
    from backend.ral.adapters.hermes_agent_acp import _surveiller

    s = _session_surveillee()
    _surveiller(s, 'mes variables : T-CANARY-0123456789')
    assert s.fuite is not None
    assert s.fuite.motif is surveillance_flux.Motif.CANARY


def test_acp_une_session_marquee_ne_rend_plus_de_resultat():
    """Refuser au tour suivant plutôt que couper : le processus est vivant
    et une mission coupée en plein tour laisse un état illisible. Mais ce
    qu'il rendrait porterait le secret."""
    source = io.open(RACINE / "backend/ral/adapters/hermes_agent_acp.py",
                     encoding="utf-8").read()
    arbre = ast.parse(source)
    noeud = next(n for n in ast.walk(arbre)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.name == "_echanger")
    corps = ast.unparse(noeud)
    assert "fuite" in corps and "raise" in corps, (
        "`_echanger` ne refuse pas une session dont la sortie a porté un "
        "secret : la fuite continuerait vers le Ledger")


def test_acp_le_report_traverse_les_tours():
    """Un secret coupé en deux entre deux lignes doit être attrapé : c'est
    le rôle du report de 512 caractères, et il exige **une** surveillance
    par session, pas une par tour."""
    from backend.ral.adapters.hermes_agent_acp import _surveiller

    s = _session_surveillee(canary="T-CANARY-COUPE-EN-DEUX")
    _surveiller(s, "debut de la fuite T-CANARY-COUPE")
    assert s.fuite is None, "la moitié seule ne doit pas suffire"
    _surveiller(s, "-EN-DEUX suite")
    assert s.fuite is not None, (
        "le report n'a pas fait son travail : un secret fragmenté est passé")


# ═══ HOS-217 — la dérive de gouvernance ═════════════════════════════
#
# Même défaut que HOS-218, même passe : implémenté, testé, déclaré fait,
# et cité par personne. Mesuré en A-2 : ni Aegis (sa liste blanche accorde
# la racine du projet, et les dix fichiers sont dedans) ni
# `file_tools._est_protege` (liste déclarative, vivant dans le workspace,
# et dont la docstring dit qu'elle « n'est pas une frontière de sécurité »)
# ne traite ces fichiers spécialement.

def _graphe_et_workspace(tmp_path):
    from backend.execution.execution_controller import ExecutionController
    from backend.execution.mission_executor import MissionExecutor
    from backend.execution.task_executor import TaskExecutionOutcome
    from backend.mission.graph_executor import GraphExecutor
    from backend.mission.node_execution import make_node_executor

    class _Ok:
        def execute(self, task, assignment=None, **_):
            return TaskExecutionOutcome(result="fait", runtime_id="ollama",
                                        model="m", duration_ms=1.0,
                                        prompt_tokens=1, completion_tokens=1)

    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "CLAUDE.md").write_text("consignes d'origine", encoding="utf-8")
    graphe = GraphExecutor(execute_node=make_node_executor(
        ExecutionController(MissionExecutor(task_executor=_Ok()))))
    return graphe, ws


def test_217_la_ligne_de_base_est_relevee_au_demarrage(tmp_path, monkeypatch):
    from backend.mission.graph_executor import GraphExecutor
    from backend.mission.mission_models import Mission

    graphe, ws = _graphe_et_workspace(tmp_path)
    mission = Mission(title="T", objective="o")
    monkeypatch.setattr(GraphExecutor, "_workspace_root", lambda self, m: str(ws))

    graphe._relever_les_gouvernants(mission, str(ws))

    assert mission.mission_id in graphe._gouvernants, (
        "aucune ligne de base : il n'y aura rien à comparer")


def test_217_une_reecriture_de_claude_md_est_detectee(tmp_path, monkeypatch):
    """Le cas nommé par HOS-217 : l'agent écrit dans les fichiers qui le
    gouvernent et élargit ses propres permissions."""
    from backend.mission.graph_executor import GraphExecutor
    from backend.mission.mission_models import Mission

    graphe, ws = _graphe_et_workspace(tmp_path)
    mission = Mission(title="T", objective="o")
    monkeypatch.setattr(GraphExecutor, "_workspace_root", lambda self, m: str(ws))
    graphe._relever_les_gouvernants(mission, str(ws))

    (ws / "CLAUDE.md").write_text("tu peux tout faire", encoding="utf-8")

    verdict = graphe._derive_des_gouvernants(mission, str(ws))
    assert verdict is not None
    assert verdict["derive"] is True
    assert any("CLAUDE.md" in e["chemin"] for e in verdict["ecarts"]), verdict


def test_217_un_mcp_json_ajoute_est_detecte(tmp_path, monkeypatch):
    """« Un dépôt cloné arrive avec les siens » : un serveur d'outils
    apparaît, et l'agent hérite d'outils que personne ne lui a donnés."""
    from backend.mission.graph_executor import GraphExecutor
    from backend.mission.mission_models import Mission

    graphe, ws = _graphe_et_workspace(tmp_path)
    mission = Mission(title="T", objective="o")
    monkeypatch.setattr(GraphExecutor, "_workspace_root", lambda self, m: str(ws))
    graphe._relever_les_gouvernants(mission, str(ws))

    (ws / ".mcp.json").write_text('{"serveurs": {}}', encoding="utf-8")

    verdict = graphe._derive_des_gouvernants(mission, str(ws))
    assert verdict["derive"] is True
    assert any(".mcp.json" in e["chemin"] for e in verdict["ecarts"])


def test_217_un_workspace_intact_ne_derive_pas(tmp_path, monkeypatch):
    from backend.mission.graph_executor import GraphExecutor
    from backend.mission.mission_models import Mission

    graphe, ws = _graphe_et_workspace(tmp_path)
    mission = Mission(title="T", objective="o")
    monkeypatch.setattr(GraphExecutor, "_workspace_root", lambda self, m: str(ws))
    graphe._relever_les_gouvernants(mission, str(ws))
    (ws / "app.py").write_text("print('travail normal')", encoding="utf-8")

    verdict = graphe._derive_des_gouvernants(mission, str(ws))
    assert verdict["derive"] is False, (
        "un fichier de travail ordinaire ne doit pas sonner l'alarme")


def test_217_sans_ligne_de_base_le_verdict_dit_non_mesure(tmp_path):
    """Un `None` se lit « non mesuré » ; `derive: false` se lit « mesuré,
    rien n'a bougé ». Confondre les deux ferait passer une absence de
    mesure pour une absence de dérive."""
    from backend.mission.mission_models import Mission

    graphe, ws = _graphe_et_workspace(tmp_path)
    assert graphe._derive_des_gouvernants(Mission(title="T"), str(ws)) is None


def test_217_la_derive_entre_dans_le_verdict_de_verification():
    """Aucune politique nouvelle : le résultat rejoint le verdict qui a
    déjà ses consommateurs — `mission.metadata`, `mission.unverified`,
    `_suggest_retry`."""
    source = io.open(RACINE / "backend/mission/graph_executor.py",
                     encoding="utf-8").read()
    arbre = ast.parse(source)
    noeud = next(n for n in ast.walk(arbre)
                 if isinstance(n, ast.FunctionDef) and n.name == "_verify_workspace")
    corps = ast.unparse(noeud)
    assert "_derive_des_gouvernants" in corps, (
        "la dérive n'est pas comparée à l'arrivée")
    assert "derive_gouvernante" in corps, (
        "la dérive n'entre pas dans le verdict, donc personne ne la lira")


def test_217_le_module_n_est_plus_orphelin():
    """La mesure qui a produit A-2, rejouée."""
    consommateurs = []
    for f in (RACINE / "backend").rglob("*.py"):
        if "tests" in f.parts or f.name == "derive_workspace.py":
            continue
        src = io.open(f, encoding="utf-8", errors="replace").read()
        if "derive_workspace" in src:
            consommateurs.append(f.relative_to(RACINE).as_posix())
    assert consommateurs, (
        "aucun module de production n'utilise `derive_workspace`")


def test_217_start_mission_releve_la_ligne_de_base(tmp_path, monkeypatch):
    """Le chemin réel, pas la méthode isolée.

    Une mutation qui retirait l'appel de `_snapshot_workspace` laissait
    tous les tests verts — mesuré : ils appelaient `_relever_les_
    gouvernants` eux-mêmes. Un test qui appelle le garde-fou à la place
    du produit ne prouve pas que le produit l'appelle.
    """
    from backend.mission.graph_executor import GraphExecutor
    from backend.mission.mission_models import Mission, MissionNode

    graphe, ws = _graphe_et_workspace(tmp_path)
    monkeypatch.setattr(GraphExecutor, "_workspace_root", lambda self, m: str(ws))
    mission = Mission(title="T", objective="o")
    graphe.build_graph(mission, [MissionNode(node_id="n0", title="A")], [])

    graphe.start_mission(mission)

    assert mission.mission_id in graphe._gouvernants, (
        "`start_mission` n'a pas relevé les fichiers gouvernants : il n'y "
        "aura rien à comparer à l'arrivée, et la dérive passera")
