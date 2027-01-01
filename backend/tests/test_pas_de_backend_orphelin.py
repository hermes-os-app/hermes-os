# -*- coding: utf-8 -*-
"""Un endpoint sans appelant frontend n'est pas une fonctionnalite (HOS-265).

## Le defaut que cette regle rend visible

HOS-235 l'a paye au prix fort : huit routes d'operations, correctes, testees,
posees sur `MissionControlAPI` — une surface que **rien ne montait**. Sur le
processus en marche, `GET /api/v1/operations` rendait `404`, et leurs tests
passaient parce qu'ils montaient le routeur eux-memes.

Le meme motif a produit les trois defauts les plus couteux du depot : le
pipeline de connecteurs, `Statut.PERDU` que rien ne posait, et deux controles
de securite livres, testes, marques faits, sans un seul appelant. Le §0 de la
roadmap maitre le nomme : `PRESENT` ne vaut pas `CALLED`, et `CALLED` ne vaut
pas `ACTUALLY USED`.

Ce test ferme la porte cote produit : **une route neuve doit avoir un
appelant frontend reel**, ou etre inscrite ici avec sa raison.

## Ce qu'il mesure, et ce qu'il ne mesure pas

Il cherche le chemin de chaque route `/api/v1/...` dans les sources de
`frontend/src`, en tolerant les parametres (`/agents/{id}/pause` retrouve
`/agents/${x}/pause`). Il ne prouve pas que l'appel est *execute* — un client
peut exister sans etre monte — mais il attrape ce qui n'a meme pas
d'appelant, et c'etait 39 pour cent des routes le 2026-09-07.

Le premier instrument ecrit pour cette mesure annoncait 144 orphelins : il
remplacait `{id}` par du vide et fabriquait `/agents//pause`, qui ne
correspond a rien. Trente-deux faux orphelins, trouves en relisant un chiffre
invraisemblable — la lecon de `CLAUDE.md`, et elle vaut aussi pour un
instrument qu'on ecrit soi-meme.

## L'inventaire n'est pas une permission

Les entrees ci-dessous sont une **dette constatee**, pas une norme. La liste
doit retrecir, jamais grandir : y ajouter une ligne est un acte visible en
revue, et c'est precisement l'effet recherche.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]
SOURCES_FRONTEND = RACINE / "frontend" / "src"

#: Routes sans appelant frontend au 2026-09-07, relevees et gelees. Une
#: entree retiree parce que le frontend l'appelle enfin est un progres ; une
#: entree ajoutee doit porter sa raison dans le message de commit.
#:
#: 2026-11-13 : la dette est soldée par domaine (décision de l'opérateur).
#: 27 routes sans aucun appelant, ni cockpit, ni mobile, ni script, ni crochet,
#: sont parties : `/planner/plan*` et `/planner/results*` (5),
#: `/code-intelligence/{analyze,review,debug,explain}` (4), neuf routes de
#: `/collaboration` (diffusion, non-lus, conversation, délégations, verdict de
#: revue, consensus), `/explainability/{explain,explanations}`, `/runtime`,
#: `/runtime/events/{runtime_id}`, `/runtimes/types`, `/runtimes/{name}/select`,
#: `/agents/status`, `/models/knowledge`, `/skills/distribute`,
#: `/models/benchmark-suite/{evidence,qualification}`. Les fonctions
#: `handle_*` qui servent encore ailleurs (conversation, tests) restent.
#: Les routes dont l'appelant est hors du cockpit **par construction** sont
#: sorties de la dette vers `APPELANT_HORS_COCKPIT`, plus bas : ce n'est pas
#: une interface qui manque. Ce qui reste ici est une vraie dette, gardée
#: pour une raison écrite à côté.
#:
#: Limite connue du scanner, non résolue : une route peut passer pour appelée
#: par une coïncidence de texte dans un commentaire (`/logs/{session_id}`
#: correspondait à « fichiers sous `data/logs/` » dans un JSDoc de
#: `hermes.ts`). Filtrer les commentaires a été essayé : la regex traversait
#: les bornes de fichier et a fabriqué 37 faux orphelins.
ORPHELINS_CONNUS: frozenset = frozenset({
    # 2026-10-15 : le cockpit lit désormais la qualification, plus l'ancienne
    # Suite S1-S8. Ces routes restent servies (l'historique est conservé
    # comme source, voir `docs/MODELES.md`) mais plus
    # aucun écran ne les appelle.
    "/models/benchmark-suite/compare",
    "/models/benchmark-suite/compare-candidate",
    "/models/benchmark-suite/evidence-list",
    "/models/benchmark-suite/reconnues/runs/{run_id}",
    "/models/benchmark-suite/runs",
    "/models/benchmark-suite/runs/{run_id}/tasks",
    # 2026-12-31 : leur dernier appelant était la console du téléphone, retirée. Même historique, même raison de les garder.
    "/models/benchmark-suite/reconnues",
    "/models/benchmark-suite/runs/{run_id}",
    # 2026-10-16 (Knowledge) : l'import Obsidian du Center est remplacé par
    # le job d'ingestion (`POST /knowledge/jobs`, genre `ingestion`), qui
    # couvre les vaults du registre plutôt qu'OBSIDIAN_VAULT_PATH seul. La
    # route reste servie (compatibilité, tests de l'importeur), sans écran.
    "/system/integrations/obsidian/import",
    # 2026-10-29 (suite de PR #7) : agrégat de diagnostic, estimation de
    # jetons face au compte de llama-server. Aucun échantillon n'existe
    # encore (le journal réel n'en porte aucun) : un écran afficherait un
    # tableau vide. Il sort de la dette quand ~20 échantillons par modèle
    # justifient de montrer — ou de corriger — l'estimateur.
    "/executions/jetons-estimes",
    # 2026-10-29 : `permissions/grant`, `permissions/revoke` et
    # `threats/mitigate` retirées (décision de l'opérateur). `check` reste,
    # en lecture ; `test_assembly.py` en attend un 422 sur payload invalide.
    "/security/check",
    # 2026-11-13 : aucun appelant trouvé (la seule mention, dans
    # `scripts/migrer_etat.py`, désigne le dossier `data/workflows`, pas la
    # route). Hors du lot retiré ce jour-là, faute d'avoir été nommée à
    # l'opérateur : à trancher.
    "/workflows",
    # 2026-12-23 (nettoyage) : les 23 hooks sans écran de `use-api.ts` sont
    # retirés avec leurs méthodes de client. Ces onze routes perdent ainsi leur
    # dernier appelant du cockpit. Elles restent servies parce que des tests de
    # câblage (`test_assembly`, `test_smoke_live_server`, `test_vue_operations`),
    # le balayage `scripts/validation/sweep_endpoints.py` ou l'API publique les
    # exercent encore : les retirer demande de réécrire ces tests, à trancher.
    "/evolution/analyze",
    "/evolution/status",
    "/execution/start",
    "/ohmypi/capabilities",
    "/operations/agents",
    "/operations/runs/{run}/contrat",
    "/operations/runs/{run}/lignee",
    "/security/events",
    "/skills/cache",
    "/skills/select",
    "/system/assembly",
})


#: Routes appelées, mais hors du cockpit **par construction**. Le scanner ne
#: lit que `frontend/src` et `mobile/js` ; ces appelants-là vivent ailleurs et
#: sont nommés à côté de chaque entrée. Une entrée dont l'appelant disparaît
#: redevient de la dette : on la retire, ou on la rend à `ORPHELINS_CONNUS`.
APPELANT_HORS_COCKPIT: frozenset = frozenset({
    # 2026-12-31 : les bancs demandés à la voix (`benchmark.*` de `backend/mobile/commandes.py`). La console du téléphone, qui les
    # appelait aussi, est retirée.
    "/models/benchmark-suite/roles", "/models/benchmark-suite/active", "/models/benchmark-suite/reconnues/runs",
    "/models/benchmark-suite/runs/{run_id}/cancel",
    # 2026-12-28 : ce que le banc conseille, lu par `backend/mobile/attente.py` pour le Foyer et le téléphone. L'Arsenal le reçoit avec
    # `/banc`.
    "/banc/conseils",
    # 2026-12-27 : regarder une vidéo se demande au chat (`applications.regarder` de `cockpit.py`). Le signal vient d'un service du
    # réseau (Coolify, un capteur de la maison) : la règle qui l'écoute, elle, s'écrit dans la Garde.
    "/applications/regarder", "/automatismes/signal",
    # 2026-12-27 : ces gestes sur la boîte et l'agenda se demandent au chat et à Jarvis (`mails.*` et `agenda.*` de `cockpit.py`) ; le tri,
    # la corbeille, les réponses et les règles ont aussi leur place à l'écran depuis le 2026-12-30.
    "/quotidien/mails", "/quotidien/mails/ecrire", "/quotidien/mails/rendez-vous",
    "/quotidien/mails/desabonner", "/quotidien/mails/relances", "/quotidien/mails/relancer", "/quotidien/mails/papiers", "/quotidien/rendez-vous/annuler",
    "/quotidien/rendez-vous/creneaux", "/quotidien/rendez-vous/deplacer", "/quotidien/rendez-vous/retablir",
    # 2026-12-30 : le chat nomme les articles et les repas (`quotidien.*` de `cockpit.py`) ; l'écran les vise par leur identifiant.
    "/quotidien/articles/changer", "/quotidien/articles/retirer", "/quotidien/repas", "/quotidien/repas/retirer", "/quotidien/resume",
    # L'adresse d'une photo arrive toute faite dans le champ `photo` de chaque article (`prix.py`) : l'écran ne la compose pas.
    "/quotidien/photos/{code}",
    # §9.3 Lot E, item 29 (2026-10-01) : la surface compatible OpenAI. Ses
    # appelants sont un éditeur, un script, un client OpenAI à qui l'on donne
    # `base_url` et le jeton ; le cockpit a déjà l'Assistant pour converser.
    # Démontrée en direct par un client réel, pas par ce scanner.
    "/openai/chat/completions",
    "/openai/models",
    # 2026-12-24 : les erreurs qui se répètent. Lues par `backend/mobile/attente.py`, dont la liste nourrit le Foyer et le
    # téléphone (`/mobile/attente`).
    "/logs/pannes",
    # 2026-12-26 : appelées par `cockpit_do` autour de chaque action du chat (`mcp_server/cockpit.py`, `_tracer`).
    "/historique/avant",
    "/historique/fait/{ident}",
    "/security/approvals/{approval_id}/annoncer",
    # 2026-12-26 : « Accorder » et « Refuser » dans la notification du téléphone (`mobile/sw.js`).
    "/mobile/notification/decision",
    # 2026-12-25 : la carte Graphify du coffre et des projets, lue par le chat (`carte.cibles`, `carte.chercher` de `mcp_server/cockpit.py`).
    "/installation/carte",
    "/installation/carte/cibles",
    # 2026-12-24 : un fichier hors du projet, lu ou changé par le chat. Leur appelant est `mcp_server/cockpit.py` (`fichiers.lire`,
    # `fichiers.ecrire`), après la carte d'accord ; l'écran en montre le diff, puis « Annuler » (`/security/modifications`).
    "/security/fichiers/lire",
    "/security/fichiers/ecrire",
    # 2026-12-24 : le travail de l'assistant dans la copie de Hermes OS (`amelioration.chercher`, `.lire`, `.ecrire` du même catalogue).
    # L'écran, lui, montre le résultat entier avant d'installer (`/ameliorations/{ident}`).
    "/ameliorations/copie/chercher",
    "/ameliorations/copie/lire",
    "/ameliorations/copie/ecrire",
    # 2026-10-07 : la porte des outils natifs de Hermes Agent. Son appelant est
    # le crochet `config/hermes_agent_hooks/aegis_gate.py`, lancé par l'agent
    # avant un outil gardé. La décision humaine, elle, passe par le cockpit
    # (`/security/approvals/{id}`, `/executions/{cle}/approbations/{id}`).
    "/security/gate",
    # Plugin de tableau de bord de Hermes Agent
    # (`config/hermes_agent_dashboard/plugin_api.py`) et commande
    # `config/hermes_agent_plugins/hermes-ollama-cmd`. **Non installés** chez
    # l'opérateur au 2026-11-13 (absents de `~/.hermes/plugins`) : si on les
    # abandonne, ces quatre routes redeviennent de la dette.
    "/messages",
    "/tasks",
    "/system/status",
    "/evolution/progression",
    # 2026-12-23 : la capture d'un écran par l'agent. Son appelant est l'outil MCP `hermes_screen_capture`
    # (`backend/mcp_server/server.py`), pour qu'il vérifie de ses yeux ce qu'il vient de modifier.
    "/ecrans/capture",
    # 2026-12-24 : ce que l'agent du chat fait dans le Studio et dans les applications de la machine. Leur appelant est l'outil MCP
    # `cockpit_do` (`backend/mcp_server/cockpit.py`), dont `test_cockpit_depuis_le_chat.py` vérifie chaque route.
    "/studio/fiche/{projet}",
    "/studio/fiche/{projet}/actions",
    "/applications",
    "/applications/ouvrir",
    "/applications/blender",
    "/applications/convertir",
    "/applications/document",
    # 2026-12-26 : « Envoyer à Hermes », posté par `packaging/rapide.py` depuis le bureau ; la page `/rapide` le relit.
    "/envois",
    "/applications/montage",
    "/applications/travaux/{ident}",
    # 2026-12-24 : appelée par `backend/amelioration/installation.py`, le processus qui a redémarré Hermes OS, pour prévenir les écrans.
    "/ameliorations/{ident}/annoncer",
})


def _routes_api() -> list:
    # app.routes doesn't flatten nested routers on this FastAPI version — a
    # router included into another shows up as an opaque _IncludedRouter
    # wrapper with no usable .path, so walking app.routes directly silently
    # sees almost nothing. openapi()'s path list is the stable, documented
    # way to see every path actually served regardless of that internal
    # representation.
    from backend.main import app

    prefixe = "/api/v1"
    return sorted({
        path[len(prefixe):] for path in app.openapi()["paths"]
        if path.startswith(prefixe + "/")
    })


#: Hermes Mobile (§9.3b) : le client du téléphone est un frontend à part
#: entière, servi par la porte mobile et non par Next. Ses appels comptent.
SOURCES_MOBILE = RACINE / "mobile" / "js"


def _sources_frontend() -> str:
    fichiers = (list(SOURCES_FRONTEND.rglob("*.ts")) + list(SOURCES_FRONTEND.rglob("*.tsx"))
                + list(SOURCES_MOBILE.rglob("*.js")))
    return "".join(f.read_text(encoding="utf-8", errors="replace")
                   for f in fichiers)


def _motif(route: str) -> re.Pattern:
    """Le chemin, avec ses parametres rendus a ce qu'un template ecrit.

    `/agents/{agent_id}/pause` doit retrouver `/agents/${id}/pause`. Le
    segment substitue ne peut pas franchir un delimiteur de chaine, sans quoi
    le motif sauterait d'un litteral a l'autre et rendrait n'importe quelle
    route « appelee ».

    La fin est **ancree**, et une mutation a montre pourquoi : sans elle,
    `/bridge/capabilities` se trouvait a l'interieur de
    `/bridge/capabilities/refresh`, si bien que supprimer l'appel a la
    premiere ne faisait rougir personne. Toute route prefixe d'une autre
    heritait ainsi d'un appelant qu'elle n'avait pas. Ce qui suit le chemin
    doit clore le litteral (`` ` ``, `"`, `'`), ouvrir une requete (`?`,
    `&`), ou ouvrir une interpolation (`$`, pour `` `/logs${qs}` ``).

    G-16 (2026-09-12) a trouve 4 faux orphelins par cette omission :
    `/collaboration/history`, `/filesystem/browse`, `/models/benchmarks` et
    `/operations/checkpoints` s'ecrivent tous
    `` `/chemin${condition ? `?x=${v}` : ""}` `` cote frontend — le litteral
    est bien la, mais rien avant `$` ne fermait la chaine. Verifie sur les
    quatre call sites reels avant correction, pas sur le chiffre.
    """
    parts = [re.escape(s) for s in re.split(r"\{[^}]+\}", route)]
    # Début ancré aussi (2026-09-27) : sans lui, `/tasks` trouvait un
    # « appelant » dans `/missions/${id}/tasks` et `/write` dans
    # `/omarchy/config/write` — le symétrique exact du défaut corrigé à la
    # fin. Le chemin doit ouvrir un littéral (`` ` ``, `"`, `'`) ou suivre
    # une interpolation de base (`${API}/tasks`).
    return re.compile("(?<=[`\"'}])" + "[^`\"']*".join(parts) + "(?=[`\"'?&$])")


@pytest.fixture(scope="module")
def orphelins() -> set:
    blob = _sources_frontend()
    return {r for r in _routes_api() if not _motif(r).search(blob)}


def test_aucune_route_neuve_sans_appelant_frontend(orphelins):
    """La regle. Une route qui n'existait pas dans la dette et que personne
    n'appelle est un orphelin neuf — donc un produit qui n'existe pas."""
    neufs = sorted(orphelins - ORPHELINS_CONNUS - APPELANT_HORS_COCKPIT)
    assert neufs == [], (
        "routes backend sans appelant frontend, et absentes de la dette "
        "constatee :\n  " + "\n  ".join(neufs) +
        "\n\nUn endpoint sans appelant frontend n'est pas une fonctionnalite "
        "produit. Cablez-le au cockpit, ou inscrivez-le dans "
        "`ORPHELINS_CONNUS` (dette) ou `APPELANT_HORS_COCKPIT` (appelant "
        "nommé hors du cockpit) avec sa raison dans le message de commit.")


def test_l_inventaire_ne_pourrit_pas():
    """Une entree qui ne designe plus aucune route existante rend la dette
    fausse : elle donnerait l'impression d'un orphelin la ou il n'y a plus de
    route du tout."""
    connues = set(_routes_api())
    fantomes = sorted((ORPHELINS_CONNUS | APPELANT_HORS_COCKPIT) - connues)
    assert fantomes == [], (
        "entrees de `ORPHELINS_CONNUS` qui ne correspondent a aucune route :"
        "\n  " + "\n  ".join(fantomes) + "\n\nRetirez-les.")


def test_l_interpolation_ne_masque_pas_un_appelant_reel(orphelins):
    """G-16 : un consommateur legitime ne doit pas passer pour un orphelin.

    Ces quatre routes ont toutes un appelant reel dans `client.ts`, ecrit
    `` `/chemin${condition ? `?x=${v}` : ""}` `` — le `$` d'interpolation
    suit immediatement le chemin, sans guillemet ni backtick entre les deux.
    Avant le correctif de `_motif` (G-16, 2026-09-12), la sonde les classait
    orphelines : `?` n'apparait qu'a l'interieur de la branche conditionnelle,
    jamais colle au chemin lui-meme. Neutraliser le `$` dans `_motif` fait
    rougir ce test — c'est la mutation qui prouve qu'il teste bien le
    correctif et pas autre chose.
    """
    appelants_reels = {
        "/collaboration/history",
        "/filesystem/browse",
        "/logs",
        "/operations/checkpoints",
    }
    faussement_orphelines = sorted(appelants_reels & orphelins)
    assert faussement_orphelines == [], (
        "routes a appelant reel reclassees orphelines — regression du "
        "correctif d'interpolation de `_motif` :\n  "
        + "\n  ".join(faussement_orphelines))


def test_les_routes_du_pont_ont_un_appelant(orphelins):
    """Le pont doit respecter la regle qu'il introduit.

    Sans ce test, le premier orphelin de la serie serait celui qui a apporte
    l'interdiction — et rien ne l'aurait vu, puisque `ORPHELINS_CONNUS` gele
    l'etat *avant* le pont.
    """
    du_pont = sorted(r for r in _routes_api() if r.startswith("/bridge"))
    assert du_pont, "aucune route de pont montee — le routeur n'est pas servi"
    sans_appelant = sorted(set(du_pont) & orphelins)
    assert sans_appelant == [], (
        "le pont introduit ses propres orphelins :\n  "
        + "\n  ".join(sans_appelant))


def test_un_orphelin_solde_sort_de_l_inventaire(orphelins):
    """2026-09-27 : 19 routes de `ORPHELINS_CONNUS` avaient un appelant
    (git, instantanés, reprise, explicabilité…). Une dette déjà payée qui
    reste inscrite fait croire l'interface plus pauvre qu'elle n'est — et
    le jour où son appelant disparaît, rien ne rougit."""
    soldes = sorted((ORPHELINS_CONNUS | APPELANT_HORS_COCKPIT) - orphelins)
    assert soldes == [], (
        "routes inscrites comme orphelines mais appelées par le frontend :\n  "
        + "\n  ".join(soldes) + "\n\nRetirez-les de `ORPHELINS_CONNUS`.")
