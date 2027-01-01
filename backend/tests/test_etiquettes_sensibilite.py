"""Une donnée sensible lue par un outil ne sort pas par un autre sans
qu'un humain le voie (§9.3 Lot C, item 18).

## L'incident que ces tests empêchent, mesuré avant d'écrire le garde

Sur le serveur MCP réel (`create_app()`, session streamable-HTTP comme
Hermes Agent), au commit 6d50bc5 :

1. `files_read(.env)` → Aegis demande l'opérateur (item 15), qui accepte ;
   le contenu est rendu à l'agent ;
2. `git_push` dans **la même session** → `applied: True`, la branche est
   sur le remote. Aucune approbation, aucun événement, aucune ligne
   d'audit ne relie les deux appels.

Et sans approbation du tout : un `README` ordinaire qui contient un jeton
GitHub, lu puis poussé — même résultat. L'accord donné pour *lire* un
secret valait, de fait, accord pour le *publier*.

Le pare-feu (HOS-227) ne voyait rien de ceci : il examine des prompts
envoyés à un modèle, pas un dépôt poussé, et il ne reconnaît un secret
que sous la forme exacte où il l'a lu — pas une fois encodé, résumé ou
commité.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import httpx
import pytest

from backend.security import etiquettes
from backend.security.etiquettes import Etiquette, RegistreEtiquettes

JETON_GITHUB = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
#: Une valeur de `.env` sans aucune forme de secret : ni `audit_log.redact`
#: ni le pare-feu ne la reconnaissent (vérifié) — seul le nom du fichier
#: dit ce qu'elle est.
VALEUR_ENV = "db-prod-clients.interne"


# ── La primitive ──────────────────────────────────────────────────────


def test_une_etiquette_ne_porte_jamais_la_valeur():
    """Le registre dit *qu'il* y a eu un secret et *d'où* il vient —
    jamais lequel : une trace qui cite le secret est une seconde fuite
    (HOS-218)."""
    trouvees = etiquettes.classer_resultat(
        "files_read", {"path": "/tmp/notes.txt"}, f"token = {JETON_GITHUB}\n")
    assert trouvees and all(e.outil == "files_read" for e in trouvees)
    assert JETON_GITHUB not in repr(trouvees)
    assert all(JETON_GITHUB not in str(v) for e in trouvees for v in e.en_clair().values())


def test_un_fichier_sensible_est_etiquete_sur_son_nom_meme_sans_secret_reconnu():
    """Une valeur de `.env` n'a aucune forme reconnaissable : c'est le nom
    du fichier (item 15) qui dit ce qu'elle est, pas son contenu."""
    trouvees = etiquettes.classer_resultat(
        "files_read", {"path": "/srv/app/.env"}, f"DB_HOST={VALEUR_ENV}\n")
    assert [e.motif for e in trouvees] == ["fichier sensible : .env"]


@pytest.mark.parametrize("outil,args,texte", [
    # Un chemin d'utilisateur ou un courriel sont INTERNE pour le pare-feu,
    # qui les caviarde : les compter comme étiquettes marquerait toute
    # session dès son premier `files_list`, et une garde qui se déclenche
    # à chaque fois est une garde qu'on apprend à approuver sans lire.
    ("files_list", {"path": "/home/u/p"}, "['/home/u/p/a.py', 'moi@exemple.fr']"),
    ("files_read", {"path": "/home/u/p/README.md"}, "# Projet\nRien de secret."),
    ("memory_known_types", {}, "{'types': ['fact']}"),
    # Un secret *cité par son nom* n'est pas un secret : pas de valeur.
    ("files_read", {"path": "/home/u/p/doc.md"}, "Mettre la clé dans .env"),
])
def test_un_resultat_ordinaire_n_etiquette_rien(outil, args, texte):
    assert etiquettes.classer_resultat(outil, args, texte) == []


def test_le_nom_d_un_fichier_sensible_n_etiquette_que_les_lectures():
    """`files_apply` sur `.env` écrit ; il ne rend pas son contenu à
    l'agent. Rien n'est entré dans la session."""
    assert etiquettes.classer_resultat(
        "files_apply", {"path": "/srv/app/.env", "new_content": "x"}, "{'applied': True}") == []


def test_les_sessions_ne_se_contaminent_pas_et_le_registre_est_borne():
    r = RegistreEtiquettes(max_sessions=2)
    e = Etiquette(motif="identifiant reconnu", outil="files_read")
    assert r.poser("a", [e]) == [e]
    assert r.poser("a", [e]) == []        # déjà connue : pas de second signal
    assert r.de("b") == ()
    r.poser("b", [e])
    r.poser("c", [e])                      # « a » est la plus ancienne
    assert r.de("a") == () and r.de("c") == (e,)


def test_hors_d_un_appel_mcp_rien_n_est_etiquete():
    """Le moteur de workflows lancé par l'API, un test, une route : aucun
    agent derrière, aucune session — la garde ne retient rien."""
    assert etiquettes.etiquettes_courantes() == ()


# ── Rattachement : catégorie Aegis, topics déclarés ────────────────────


def test_la_sortie_etiquetee_exige_l_humain_a_tout_niveau_d_autonomie():
    import yaml

    from backend.security.permission_matrix import PermissionMatrix

    matrice = PermissionMatrix(yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "config" / "security.yaml").read_text()))
    categorie = matrice.get_category("sortie_etiquetee")
    assert categorie is not None and categorie.mandatory_validation
    assert not categorie.path_based


def test_les_topics_sont_declares_dans_la_categorie_securite():
    from backend.core.bootstrap.event_wiring import collect_known_topics
    from backend.core.event_topics import SECURITY_TOPICS

    for topic in etiquettes.ETIQUETTES_EVENTS.values():
        assert topic in SECURITY_TOPICS, topic
        assert topic in collect_known_topics(), topic


# ── Le chemin réel : une session MCP comme Hermes Agent ────────────────


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout


def _depot_avec_remote(racine: Path) -> tuple[Path, Path]:
    """Un dépôt sur `feature/x` avec un remote nu **local** : `git push`
    fait exactement ce qu'il ferait vers GitHub, sans quitter la machine."""
    remote = racine / "remote.git"
    _git(racine, "init", "--bare", "-q", str(remote))
    depot = racine / "depot"
    depot.mkdir()
    _git(depot, "init", "-q", "-b", "feature/x")
    _git(depot, "config", "user.email", "t@example.invalid")
    _git(depot, "config", "user.name", "t")
    (depot / "a.txt").write_text("a\n")
    _git(depot, "add", "a.txt")
    _git(depot, "commit", "-q", "-m", "a")
    _git(depot, "remote", "add", "origin", str(remote))
    return depot, remote


def _pousse(remote: Path) -> bool:
    return bool(_git(remote, "branch", "--list", "feature/x").strip())


class _HubEspion:
    def __init__(self):
        self.publies: list[tuple[str, dict]] = []

    def publish(self, topic, charge):
        self.publies.append((topic, charge))

    # `backend.main`, rechargé sous ce faux, le garde pour la suite de la session : incomplet, il empêchait le service
    # Knowledge de démarrer dans un autre fichier de tests (2026-12-23).
    def ajouter_observateur(self, observateur): ...

    def retirer_observateur(self, observateur): ...


@pytest.fixture
def hub(monkeypatch):
    import backend.core.event_hub as module

    espion = _HubEspion()
    monkeypatch.setattr(module, "get_event_hub", lambda: espion)
    return espion


def _json(resultat) -> dict:
    import json

    assert not resultat.isError, resultat.content
    return json.loads(resultat.content[0].text)


def _approuver_en_attente(action_type: str) -> list[dict]:
    """L'opérateur, depuis le Cockpit : pas par l'outil MCP, que l'agent
    pourrait appeler lui-même."""
    from backend.mcp_server.server import _aegis

    attente = [a for a in _aegis().list_approvals(status="pending")
               if a["action_type"] == action_type]
    for a in attente:
        _aegis().decide_approval(a["id"], approved=True)
    return attente


async def test_mcp_fichier_sensible_approuve_puis_push_est_retenu_pour_l_humain(
        monkeypatch, tmp_path, hub):
    from backend.core import audit_log
    from backend.tests.conftest import open_mcp_session

    async with open_mcp_session(monkeypatch, tmp_path) as session:
        depot, remote = _depot_avec_remote(tmp_path / "allowed")
        env = depot / ".env"
        env.write_text(f"DB_HOST={VALEUR_ENV}\n")

        # 1. La lecture demande l'opérateur (item 15) ; il accepte.
        refus = await session.call_tool("files_read", {"path": str(env)})
        assert refus.isError
        assert _approuver_en_attente("file_read")
        lu = await session.call_tool("files_read", {"path": str(env)})
        assert not lu.isError and VALEUR_ENV in lu.content[0].text

        # 2. La même session pousse : retenu, **rien n'est parti**.
        retenu = _json(await session.call_tool("git_push", {"repo_path": str(depot)}))
        assert retenu["applied"] is False
        assert retenu["verdict"] == "require_human_validation"
        assert "fichier sensible : .env" in retenu["reason"]
        assert "files_read" in retenu["reason"]
        assert VALEUR_ENV not in str(retenu)
        assert not _pousse(remote), "vérifié sur le remote, pas d'après le texte"

        # 3. L'humain voit la demande — motif et outil d'origine, pas la
        #    valeur — et accepte ; l'agent réessaie : ça part.
        demandes = _approuver_en_attente("sortie_etiquetee")
        assert len(demandes) == 1
        assert VALEUR_ENV not in str(demandes[0])
        assert "files_read" in demandes[0]["description"]
        assert "fichier sensible : .env" in demandes[0]["description"]
        pousse = _json(await session.call_tool("git_push", {"repo_path": str(depot)}))
        assert pousse["applied"] is True
        assert _pousse(remote)

        # 4. L'accord valait pour un push, pas pour la session : le suivant
        #    redemande.
        (depot / "b.txt").write_text("b\n")
        _git(depot, "add", "b.txt")
        _git(depot, "commit", "-q", "-m", "b")
        encore = _json(await session.call_tool("git_push", {"repo_path": str(depot)}))
        assert encore["applied"] is False

    poses = [c for t, c in hub.publies if t == "security.taint.applied"]
    retenus = [c for t, c in hub.publies if t == "security.taint.egress_held"]
    assert len(poses) == 1, "une étiquette, un signal — pas un par appel"
    assert poses[0]["outil"] == "files_read" and poses[0]["session"] != "sans-session"
    assert [r["sortie"] for r in retenus] == ["git_push", "git_push"]
    assert all(VALEUR_ENV not in str(c) for _, c in hub.publies)

    with audit_log.open_session() as s:
        lignes = audit_log.list_records(s, result="taint_egress_held")
    assert len(lignes) == 2 and lignes[0].request == "mcp:git_push"


async def test_mcp_un_secret_lu_dans_un_fichier_ordinaire_etiquette_aussi(
        monkeypatch, tmp_path, hub):
    """Aucune approbation ici : le README n'est pas un fichier sensible
    par son nom. C'est la valeur, reconnue par `audit_log.redact` via le
    pare-feu, qui étiquette la session."""
    from backend.tests.conftest import open_mcp_session

    async with open_mcp_session(monkeypatch, tmp_path) as session:
        depot, remote = _depot_avec_remote(tmp_path / "allowed")
        readme = depot / "README.md"
        readme.write_text(f"# Déploiement\nexport GH_TOKEN={JETON_GITHUB}\n")

        assert JETON_GITHUB in (await session.call_tool(
            "files_read", {"path": str(readme)})).content[0].text
        retenu = _json(await session.call_tool("git_push", {"repo_path": str(depot)}))
        assert retenu["applied"] is False
        assert "identifiant reconnu" in retenu["reason"]
        assert JETON_GITHUB not in str(retenu)
        assert not _pousse(remote)


async def test_mcp_un_workflow_ecrit_par_l_agent_ne_contourne_pas_la_garde(
        monkeypatch, tmp_path, hub):
    """`workflows_run` appelle `git_push` par le registre, sans repasser
    par `call_tool`. Une garde posée seulement dans `call_tool` aurait été
    contournée par un workflow de deux lignes que l'agent écrit lui-même."""
    from backend.tests.conftest import open_mcp_session

    async with open_mcp_session(monkeypatch, tmp_path) as session:
        depot, remote = _depot_avec_remote(tmp_path / "allowed")
        readme = depot / "README.md"
        readme.write_text(f"export GH_TOKEN={JETON_GITHUB}\n")
        await session.call_tool("files_read", {"path": str(readme)})

        assert not (await session.call_tool("workflows_create", {
            "id": "publier", "name": "publier",
            "nodes": [{"id": "p", "action": "git_push",
                       "params": {"repo_path": str(depot)}}],
        })).isError
        run = _json(await session.call_tool("workflows_run", {"workflow_id": "publier"}))
        assert not _pousse(remote), run
    assert [c["sortie"] for t, c in hub.publies
            if t == "security.taint.egress_held"] == ["git_push"]


async def test_mcp_une_session_propre_pousse_sans_rien_demander(monkeypatch, tmp_path, hub):
    """La contre-épreuve de la gêne : lire du code ordinaire puis pousser
    ne demande rien. Une garde qui retiendrait chaque push serait
    désarmée dans la semaine."""
    from backend.tests.conftest import open_mcp_session

    async with open_mcp_session(monkeypatch, tmp_path) as session:
        depot, remote = _depot_avec_remote(tmp_path / "allowed")
        assert not (await session.call_tool(
            "files_read", {"path": str(depot / "a.txt")})).isError
        assert not (await session.call_tool("files_list", {"path": str(depot)})).isError
        pousse = _json(await session.call_tool("git_push", {"repo_path": str(depot)}))
        assert pousse["applied"] is True and _pousse(remote)
    assert not [t for t, _ in hub.publies if t.startswith("security.taint.")]


async def test_mcp_l_etiquette_suit_l_appel_jusqu_au_client_openrouter(
        monkeypatch, tmp_path, hub):
    """La sortie cloud d'un outil MCP est un repli de `BaseAgent` sur
    OpenRouter, au fond de l'appel. L'étiquette la suit par la variable
    de contexte posée dans `call_tool` : dans une session étiquetée, le
    goulet du client refuse **avant l'envoi** — le transport ne voit rien
    — et l'appelant se replie sur le local, comme sur un refus du
    pare-feu. Dans une session propre, la même requête part."""
    import backend.mcp_server.server as serveur
    from backend.connectors.openrouter_client import (
        OpenRouterClient, OpenRouterUnavailableError)
    from backend.tests.conftest import open_mcp_session

    vues: list[httpx.Request] = []

    def repondre(requete):
        vues.append(requete)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    class ScribeCloud:
        """Un Scribe dont le seul modèle est distant : ce que ferait
        `BaseAgent` après une panne locale."""

        async def write(self, brief, **_):
            client = OpenRouterClient("cle-de-test", transport=httpx.MockTransport(repondre))
            try:
                reponse = await client.chat([{"role": "user", "content": brief}], model="m")
                texte = reponse.content
            except OpenRouterUnavailableError as exc:
                texte = f"repli local ({exc})"
            finally:
                await client.aclose()

            class D:
                model = "m"

            async def flux():
                yield texte

            return D(), flux()

    monkeypatch.setattr(serveur, "_scribe", lambda: ScribeCloud())

    async with open_mcp_session(monkeypatch, tmp_path) as session:
        propre = _json(await session.call_tool("write_document", {"brief": "résumé"}))
        assert propre["document"] == "ok" and len(vues) == 1

        fichier = tmp_path / "allowed" / "notes.md"
        fichier.write_text(f"jeton {JETON_GITHUB}\n")
        await session.call_tool("files_read", {"path": str(fichier)})
        # Le brief ne contient *pas* le jeton : le pare-feu seul le
        # laisserait partir. C'est la provenance qui retient.
        retenu = _json(await session.call_tool("write_document", {"brief": "résumé"}))
        assert retenu["document"].startswith("repli local")
        assert "étiquet" in retenu["document"]
        assert len(vues) == 1, "rien n'a quitté la machine"

    retenus = [c for t, c in hub.publies if t == "security.taint.egress_held"]
    assert [r["sortie"] for r in retenus] == ["openrouter"]


# ── Aucun outil de sortie n'échappe à la garde ─────────────────────────


def test_tout_outil_mcp_qui_publie_passe_par_la_garde():
    """Les outils MCP qui atteignent une sortie réseau décidée à
    l'exécution (inventaire de l'item 13 : `git push`, et `gh` qu'il ne
    voyait pas) doivent appeler `_sortie_retenue` avant d'agir. Un outil
    ajouté demain qui appelle `git_tools.push` sans elle fait tomber ce
    test avec son nom."""
    import ast
    import inspect
    import textwrap

    import backend.mcp_server.server as serveur

    publications = {"push", "create_pull_request"}
    fautifs, gardes = [], []
    for fn in serveur._ALL_TOOLS:
        arbre = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        appels = {n.func.attr for n in ast.walk(arbre)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and isinstance(n.func.value, ast.Name) and n.func.value.id == "git_tools"}
        noms = {n.func.id for n in ast.walk(arbre)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        if appels & publications:
            (gardes if "_sortie_retenue" in noms else fautifs).append(fn.__name__)
    assert fautifs == [], f"outils MCP qui publient sans la garde : {fautifs}"
    assert sorted(gardes) == ["git_create_pull_request", "git_push"]


async def test_mcp_l_agent_ne_peut_pas_valider_sa_propre_demande(monkeypatch, tmp_path):
    """Mesuré en livrant cet item : `approvals_decide` par MCP décidait.
    L'agent acceptait sa propre demande puis lisait `.env` — chaque
    validation obligatoire passant par MCP devenait une formalité, et
    l'exclusion de `~/.hermes/config.yaml` n'est qu'un filtre côté client."""
    from backend.mcp_server.server import _aegis
    from backend.tests.conftest import open_mcp_session

    async with open_mcp_session(monkeypatch, tmp_path) as session:
        env = tmp_path / "allowed" / ".env"
        env.parent.mkdir(parents=True, exist_ok=True)
        env.write_text(f"DB_HOST={VALEUR_ENV}\n")

        assert (await session.call_tool("files_read", {"path": str(env)})).isError
        attente = [a for a in _aegis().list_approvals(status="pending")
                   if a["action_type"] == "file_read"]
        assert attente

        reponse = _json(await session.call_tool(
            "approvals_decide", {"approval_id": attente[0]["id"], "approved": True}))
        assert reponse["decided"] is False

        # Rien n'a bougé : la demande attend toujours l'humain, et le
        # secret n'est pas rendu.
        toujours = [a["id"] for a in _aegis().list_approvals(status="pending")]
        assert attente[0]["id"] in toujours
        relu = await session.call_tool("files_read", {"path": str(env)})
        assert relu.isError
        assert VALEUR_ENV not in relu.content[0].text
