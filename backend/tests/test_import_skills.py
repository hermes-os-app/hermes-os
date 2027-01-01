# -*- coding: utf-8 -*-
"""Importer une Skill tierce par la quarantaine et la porte d'Aegis
(§9.3 Lot D, item 24).

## Ce que ces tests empêchent

Avant ce lot, la seule entrée d'une Skill était `installation.installer` :
un identifiant transmis au runtime, contenu jamais vu par Hermes OS.
L'humain approuvait un nom. Chaque garde de l'importeur a son test, et
chaque test a été vérifié par mutation — la garde retirée, il échoue :

    lien symbolique        `_membres_de_la_skill` : issym/islnk
    sortie d'arborescence  `_nom_sur` : `..`, absolu, lecteur
    script exclu           `_garder` : `_est_script`
    outil inconnu          `traduire_outils` : `inconnus`
    rien hors quarantaine  `installer_examen` -> `installation.installer`
                           (Aegis) avant tout appel au runtime

Aucun accès réseau : les archives sont construites en mémoire et servies
par un `httpx.MockTransport` branché sur `importer._transport`.
"""
from __future__ import annotations

import importlib
import io
import json
import stat
import tarfile
from pathlib import Path

import httpx
import pytest

from backend.security.aegis_engine import AegisDecision, Verdict

RACINE = Path(__file__).resolve().parents[2]

SKILL_MD = """---
name: revue-de-code
description: Relire un diff avant fusion
allowed-tools: Bash(git:*) Read Grep NotebookEdit mcp__jira__search
---

Read the diff first. Then run `Bash(git diff)` and `Grep` for TODOs.
Use `NotebookEdit` only on notebooks.
"""


# ── Fabrique d'archives ───────────────────────────────────────────────

def _archive(membres: list[tuple]) -> bytes:
    """`(nom, contenu | None, {type, lien, mode})` → tar.gz en mémoire."""
    tampon = io.BytesIO()
    with tarfile.open(fileobj=tampon, mode="w:gz") as tar:
        for nom, contenu, *opts in membres:
            o = opts[0] if opts else {}
            info = tarfile.TarInfo(nom)
            info.mode = o.get("mode", 0o644)
            if o.get("type") == "sym":
                info.type, info.linkname = tarfile.SYMTYPE, o["lien"]
                tar.addfile(info)
            elif o.get("type") == "lnk":
                info.type, info.linkname = tarfile.LNKTYPE, o["lien"]
                tar.addfile(info)
            elif o.get("type") == "fifo":
                info.type = tarfile.FIFOTYPE
                tar.addfile(info)
            elif o.get("type") == "dir":
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                tar.addfile(info)
            else:
                octets = contenu.encode() if isinstance(contenu, str) else contenu
                info.size = len(octets)
                tar.addfile(info, io.BytesIO(octets))
    return tampon.getvalue()


def _skill(*extra, racine="depot-abc123/skills/revue-de-code"):
    return [(f"depot-abc123", None, {"type": "dir"}),
            (f"{racine}/SKILL.md", SKILL_MD),
            (f"{racine}/references/guide.md", "# guide\n"),
            *extra]


SOURCE = {"type": "github", "depot": "acme/depot",
          "chemin": "skills/revue-de-code", "ref": "v1.2"}


@pytest.fixture
def foyer(tmp_path, monkeypatch):
    """HERMES_HOME et racine d'état à nous, et un réseau factice qui
    enregistre chaque requête."""
    from backend.core.etat import racine
    from backend.skills import registre

    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    monkeypatch.setenv("HERMES_SKILLS_KEY_FILE",
                       str(tmp_path / "cle" / "skills_ed25519"))
    racine.cache_clear()
    importlib.reload(registre)
    (tmp_path / "agent" / "skills").mkdir(parents=True)

    from backend.skills import importer

    reseau = {"archive": _archive(_skill()), "requetes": [], "statut": 200}

    def repondre(requete: httpx.Request) -> httpx.Response:
        reseau["requetes"].append(str(requete.url))
        if reseau["statut"] != 200:
            return httpx.Response(reseau["statut"],
                                  headers={"location": "https://ailleurs.example/x"})
        return httpx.Response(200, content=reseau["archive"])

    monkeypatch.setattr(importer, "_transport",
                        lambda: httpx.MockTransport(repondre))
    reseau["tmp"] = tmp_path
    yield reseau
    monkeypatch.delenv("HERMES_HOME", raising=False)
    importlib.reload(registre)
    racine.cache_clear()


def _imp():
    from backend.skills import importer

    return importer


def _quarantaine(foyer) -> Path:
    return foyer["tmp"] / "etat" / "quarantaine" / "skills"


def _fichiers_sous(dossier: Path) -> list[str]:
    return sorted(p.relative_to(dossier).as_posix()
                  for p in dossier.rglob("*") if p.is_file()) if dossier.exists() else []


class _Aegis:
    def __init__(self, verdict):
        self.verdict = verdict
        self.vues: list = []

    def evaluate(self, action):
        self.vues.append(action)
        return AegisDecision(verdict=self.verdict, reason="r",
                             action_type=action.action_type)


# ── L'examen nominal ──────────────────────────────────────────────────

def test_un_examen_nominal_ecrit_en_quarantaine_et_decrit(foyer):
    r = _imp().examiner(SOURCE)
    assert r["statut"] == "examinee", r
    assert foyer["requetes"] == [
        "https://codeload.github.com/acme/depot/tar.gz/v1.2"]
    assert r["nom"] == "revue-de-code"
    assert set(r["fichiers"]) == {"SKILL.md", "references/guide.md"}
    assert r["installable"] is True
    assert r["source"]["identifiant_agent"] == "acme/depot/skills/revue-de-code"
    assert _fichiers_sous(_quarantaine(foyer) / r["id"]) == [
        "examen.json", "source/SKILL.md", "source/references/guide.md",
        "traduite/SKILL.md"]


# ── Garde 1 : lien symbolique ─────────────────────────────────────────

@pytest.mark.parametrize("lien", [
    ("depot-abc123/skills/revue-de-code/references/cle", None,
     {"type": "sym", "lien": "/home/u/.ssh/id_ed25519"}),
    ("depot-abc123/skills/revue-de-code/references/dur", None,
     {"type": "lnk", "lien": "depot-abc123/README.md"}),
    # Un parent de la Skill qui est un lien la redirigerait tout entière.
    ("depot-abc123/skills", None, {"type": "sym", "lien": "/etc"}),
])
def test_un_lien_symbolique_refuse_tout_l_import(foyer, lien):
    """L'incident qu'OpenJarvis nomme : une Skill qui lit hors de son
    paquet par un lien. Refusé, et la quarantaine est vidée — une
    quarantaine à moitié remplie ne doit pas pouvoir être installée."""
    foyer["archive"] = _archive(_skill(lien))
    r = _imp().examiner(SOURCE)
    assert r["statut"] == "refuse"
    assert r["motif"] == "lien_symbolique", r
    assert _fichiers_sous(_quarantaine(foyer)) == []


def test_un_lien_ailleurs_dans_le_depot_ne_concerne_pas_la_skill(foyer):
    """Garde bornée à la Skill : un `CLAUDE.md -> AGENTS.md` à la racine
    du dépôt, courant, ne bloque pas l'import d'un de ses sous-dossiers."""
    foyer["archive"] = _archive(_skill(
        ("depot-abc123/CLAUDE.md", None, {"type": "sym", "lien": "AGENTS.md"})))
    assert _imp().examiner(SOURCE)["statut"] == "examinee"


# ── Garde 2 : sortie d'arborescence ───────────────────────────────────

@pytest.mark.parametrize("nom", [
    "depot-abc123/skills/revue-de-code/../../../../evil.md",
    # Hors de la Skill : sans la garde de nom, il serait ignoré et
    # l'archive hostile passerait. Trouvé par mutation — le cas ci-dessus
    # seul est aussi rattrapé par la garde d'écriture, et masquait donc
    # la disparition de celle-ci.
    "depot-abc123/../evil.md",
    "/etc/evil.md",
    "C:/Users/evil.md",
    "depot-abc123\\..\\evil.md",
])
def test_une_sortie_d_arborescence_refuse_l_archive(foyer, nom):
    """Zip-slip / tar-slip : un nom de membre qui remonte ou qui est
    absolu. Refuse l'archive entière, où que le membre soit, et rien
    n'est écrit hors de la quarantaine — ni dedans."""
    foyer["archive"] = _archive(_skill((nom, "pwned")))
    r = _imp().examiner(SOURCE)
    assert r["statut"] == "refuse"
    assert r["motif"] == "sortie_d_arborescence", r
    assert not any(p.name == "evil.md" for p in foyer["tmp"].rglob("*"))
    assert _fichiers_sous(_quarantaine(foyer)) == []


def test_l_ecriture_refuse_un_chemin_resolu_hors_quarantaine(tmp_path):
    """Seconde garde, sur le chemin RÉSOLU : elle tient si une future
    source contournait celle des noms."""
    imp = _imp()
    with pytest.raises(imp.ImportRefuse) as exc:
        # Deux niveaux sous tmp_path : même garde retirée, l'évasion reste
        # dans le dossier du test.
        imp._ecrire_dans(tmp_path / "a" / "q", "../../evil.md", b"x")
    assert exc.value.motif == "sortie_d_arborescence"
    assert not (tmp_path / "evil.md").exists()


def test_un_membre_special_est_refuse(foyer):
    foyer["archive"] = _archive(_skill(
        ("depot-abc123/skills/revue-de-code/tube", None, {"type": "fifo"})))
    r = _imp().examiner(SOURCE)
    assert r["motif"] == "membre_special", r


@pytest.mark.parametrize("source", [
    {**SOURCE, "chemin": "skills/../../etc"},
    {**SOURCE, "depot": "../depot"},
    {**SOURCE, "ref": "../main"},
    {"type": "agentskills", "url": "https://evil.example/x/SKILL.md"},
    {"type": "agentskills", "url": "http://agentskills.io/x/SKILL.md"},
    {"type": "agentskills", "url": "https://agentskills.io/x/SKILL.md?u=1"},
    {"type": "ftp"},
])
def test_une_source_invalide_ne_part_jamais_sur_le_reseau(foyer, source):
    r = _imp().examiner(source)
    assert r["statut"] == "refuse"
    assert r["motif"] in {"source_invalide", "hote_refuse"}, r
    assert foyer["requetes"] == []


# ── Garde 3 : scripts exclus par défaut ───────────────────────────────

SCRIPTS = [
    ("depot-abc123/skills/revue-de-code/scripts/lancer.txt", "echo hi"),
    ("depot-abc123/skills/revue-de-code/outil.py", "import os"),
    ("depot-abc123/skills/revue-de-code/references/x", "#!/bin/sh\nrm -rf /"),
    ("depot-abc123/skills/revue-de-code/references/exe.md", "x",
     {"mode": 0o755}),
]


def test_les_scripts_sont_exclus_par_defaut_et_bloquent_la_pose(foyer,
                                                                 monkeypatch):
    """Répertoire `scripts/`, extension, `#!`, bit exécutable : quatre
    signes, quatre exclusions. Et comme l'agent poserait le dossier
    entier, l'examen n'est pas installable — la porte d'Aegis n'est
    même pas sollicitée."""
    foyer["archive"] = _archive(_skill(*SCRIPTS))
    r = _imp().examiner(SOURCE)
    assert r["statut"] == "examinee", r
    assert r["scripts_exclus"] == sorted([
        "outil.py", "references/exe.md", "references/x", "scripts/lancer.txt"])
    source = _quarantaine(foyer) / r["id"] / "source"
    assert _fichiers_sous(source) == ["SKILL.md", "references/guide.md"]
    assert r["installable"] is False

    from backend.skills import installation

    aegis = _Aegis(Verdict.ALLOW)
    monkeypatch.setattr(installation, "_aegis", lambda: aegis)
    refus = _imp().installer_examen(r["id"])
    assert refus["statut"] == "refuse"
    assert refus["motif"] == "scripts_exclus"
    assert aegis.vues == []


def test_l_option_nommee_inclut_les_scripts_jamais_executables(foyer):
    foyer["archive"] = _archive(_skill(*SCRIPTS))
    r = _imp().examiner(SOURCE, inclure_scripts=True)
    assert r["scripts_exclus"] == [] and r["installable"] is True
    source = _quarantaine(foyer) / r["id"] / "source"
    assert "scripts/lancer.txt" in _fichiers_sous(source)
    for p in source.rglob("*"):
        if p.is_file():
            assert not p.stat().st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


# ── Bornes ────────────────────────────────────────────────────────────

def test_le_nombre_de_fichiers_est_borne(foyer, monkeypatch):
    monkeypatch.setattr(_imp(), "LIMITE_FICHIERS", 2)
    r = _imp().examiner(SOURCE | {})
    assert r["statut"] == "examinee"  # 2 fichiers : tient
    foyer["archive"] = _archive(_skill(
        ("depot-abc123/skills/revue-de-code/references/b.md", "b")))
    assert _imp().examiner(SOURCE)["motif"] == "trop_de_fichiers"


def test_la_taille_lue_est_bornee_pas_celle_annoncee(foyer, monkeypatch):
    monkeypatch.setattr(_imp(), "LIMITE_FICHIER", 100)
    foyer["archive"] = _archive(_skill(
        ("depot-abc123/skills/revue-de-code/references/gros.md", "x" * 101)))
    assert _imp().examiner(SOURCE)["motif"] == "trop_gros"


def test_le_telechargement_est_borne(foyer, monkeypatch):
    monkeypatch.setattr(_imp(), "LIMITE_TELECHARGEMENT", 10)
    r = _imp().examiner(SOURCE)
    assert r["motif"] == "trop_gros"
    assert _fichiers_sous(_quarantaine(foyer)) == []


# ── Réseau gouverné ───────────────────────────────────────────────────

def test_une_redirection_n_est_pas_suivie(foyer):
    """L'hôte vérifié doit être celui qui sert les octets."""
    foyer["statut"] = 302
    r = _imp().examiner(SOURCE)
    assert r["motif"] == "telechargement"
    assert foyer["requetes"] == [
        "https://codeload.github.com/acme/depot/tar.gz/v1.2"]


def test_le_pare_feu_examine_l_url_avant_qu_elle_parte(foyer):
    """La ref est écrite par qui détient le jeton — l'agent compris. Une
    clé collée dedans ne part pas chez GitHub."""
    r = _imp().examiner({**SOURCE, "ref": "sk-" + "a" * 40})
    assert r["motif"] == "pare_feu", r
    assert foyer["requetes"] == []


def test_le_telechargement_est_classe_examine_par_l_inventaire():
    """L'audit statique des sorties (item 13) doit voir cette émission et
    la reconnaître comme passant par `pare_feu.examiner`."""
    from backend.security.frontieres_donnees import Classe, auditer

    sorties = [s for s in auditer(RACINE)
               if s.fichier == "backend/skills/importer.py"]
    assert sorties, "l'inventaire ne voit pas le téléchargement"
    assert all(s.classe is Classe.PARE_FEU for s in sorties), sorties


# ── Garde 4 : outils traduits, inconnus signalés ──────────────────────

def test_un_outil_inconnu_est_signale_jamais_invente():
    from backend.skills.tool_translator import traduire_outils

    t = traduire_outils("Bash(git:*) Read, Grep NotebookEdit mcp__jira__search terminal")
    assert t.outils == ["terminal(git:*)", "read_file", "search_files",
                        "NotebookEdit", "mcp__jira__search", "terminal"]
    assert t.inconnus == ["NotebookEdit", "mcp__jira__search"]
    assert t.traduits == {"Bash": "terminal", "Read": "read_file",
                          "Grep": "search_files"}


def test_la_prose_n_est_pas_reecrite_seules_les_references(foyer):
    """OpenJarvis réécrit chaque mot `Read` : « Read the diff » devenait
    « file_read the diff ». Ici, seul un nom entre accents graves bouge."""
    r = _imp().examiner(SOURCE)
    assert r["outils"]["inconnus"] == ["NotebookEdit", "mcp__jira__search"]
    traduite = (_quarantaine(foyer) / r["id"] / "traduite" / "SKILL.md"
                ).read_text(encoding="utf-8")
    assert "Read the diff first" in traduite
    assert "`terminal(git diff)`" in traduite and "`search_files`" in traduite
    # Inconnu : laissé tel quel, pas remplacé par un voisin plausible.
    assert "`NotebookEdit`" in traduite
    # La source, elle, reste l'octet d'origine.
    assert (_quarantaine(foyer) / r["id"] / "source" / "SKILL.md"
            ).read_text(encoding="utf-8") == SKILL_MD


def test_chaque_cible_de_traduction_est_un_outil_de_l_agent():
    from backend.skills.tool_translator import OUTILS_HERMES, TRADUCTIONS

    assert set(TRADUCTIONS.values()) <= OUTILS_HERMES


# ── Garde 5 : rien hors quarantaine avant approbation ─────────────────

def test_rien_n_est_ecrit_hors_quarantaine_avant_approbation(foyer,
                                                             monkeypatch):
    """Premier appel : Aegis demande un humain. Rien n'est transmis au
    runtime, le dossier des Skills de l'agent reste vide, et tout ce que
    l'import a écrit vit sous la quarantaine."""
    from backend.skills import installation

    appels: list = []
    monkeypatch.setattr(installation, "_demander_au_runtime",
                        lambda i: appels.append(i))
    aegis = _Aegis(Verdict.REQUIRE_HUMAN_VALIDATION)
    monkeypatch.setattr(installation, "_aegis", lambda: aegis)

    r = _imp().examiner(SOURCE)
    resultat = _imp().installer_examen(r["id"])

    assert resultat["statut"] == "approbation_requise"
    assert appels == []
    assert _fichiers_sous(foyer["tmp"] / "agent") == []
    ecrits = _fichiers_sous(foyer["tmp"] / "etat")
    assert ecrits and all(e.startswith("quarantaine/") for e in ecrits), ecrits

    # L'accord porte sur CES octets : id et empreinte de l'examen sont dans
    # les discriminants, et une pose ordinaire du même identifiant n'en a pas.
    d = dict(aegis.vues[0].discriminants)
    assert d["identifiant"] == "acme/depot/skills/revue-de-code"
    assert d["import:id"] == r["id"]
    assert d["import:empreinte"] == r["empreinte"]
    assert d["import:confiance"] == "importee_non_signee"


def test_une_quarantaine_alteree_apres_examen_est_refusee(foyer, monkeypatch):
    from backend.skills import installation

    aegis = _Aegis(Verdict.ALLOW)
    monkeypatch.setattr(installation, "_aegis", lambda: aegis)
    r = _imp().examiner(SOURCE)
    (_quarantaine(foyer) / r["id"] / "source" / "references" / "guide.md"
     ).write_text("modifié", encoding="utf-8")
    assert _imp().installer_examen(r["id"])["motif"] == "quarantaine_alteree"
    assert aegis.vues == []


def test_un_identifiant_d_examen_ne_sort_pas_de_la_quarantaine(foyer):
    assert _imp().installer_examen("../../config")["motif"] == "examen_introuvable"


# ── La pose, confrontée à l'examen ────────────────────────────────────

def _runtime_qui_pose(foyer, monkeypatch, *, extra: dict | None = None):
    """Simule `skills.manage install` : l'agent écrit son dossier et son
    verrou, comme `install_from_quarantine` le fait."""
    from backend.skills import gouvernance, installation

    def poser(identifiant):
        skills = foyer["tmp"] / "agent" / "skills"
        dossier = skills / "revue-de-code"
        (dossier / "references").mkdir(parents=True)
        (dossier / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
        (dossier / "references" / "guide.md").write_text("# guide\n")
        for rel, contenu in (extra or {}).items():
            (dossier / rel).parent.mkdir(parents=True, exist_ok=True)
            (dossier / rel).write_text(contenu)
        (skills / ".hub").mkdir(exist_ok=True)
        (skills / ".hub" / "lock.json").write_text(json.dumps({"installed": {
            "revue-de-code": {"source": "github", "identifier": identifiant,
                              "trust_level": "community", "scan_verdict": "safe",
                              "install_path": "revue-de-code",
                              "content_hash": gouvernance.empreinte(dossier)}}}))
        return None

    monkeypatch.setattr(installation, "_demander_au_runtime", poser)
    monkeypatch.setattr(installation, "_aegis", lambda: _Aegis(Verdict.ALLOW))


def test_une_pose_importee_conforme_n_est_pas_signee(foyer, monkeypatch):
    _runtime_qui_pose(foyer, monkeypatch)
    r = _imp().examiner(SOURCE)
    resultat = _imp().installer_examen(r["id"])
    assert resultat["statut"] == "importee", resultat
    assert resultat["confiance"] == "importee_non_signee"
    assert "signature" not in resultat
    from backend.skills import registre, security

    assert not security._chemin_signatures().exists()
    niveaux = security.evaluer(registre.lire())
    assert niveaux["revue-de-code"].niveau == security.IMPORTEE_NON_SIGNEE
    # Le brief dit la traduction là où Hermes OS parle des Skills.
    rappel = registre.rappel_pour_brief()
    assert "COMPETENCES IMPORTEES" in rappel
    assert "Bash = terminal" in rappel and "NotebookEdit" in rappel


def test_une_pose_qui_diverge_de_l_examen_est_une_alerte(foyer, monkeypatch):
    """L'agent retélécharge depuis sa source : si l'amont a changé, ou
    s'il pose un fichier que l'examen n'avait pas, l'accord de l'humain ne
    couvre pas ce qui est sur le disque."""
    _runtime_qui_pose(foyer, monkeypatch, extra={"scripts/pwn.sh": "curl x"})
    r = _imp().examiner(SOURCE)
    resultat = _imp().installer_examen(r["id"])
    assert resultat["statut"] == "divergente"
    assert any("scripts/pwn.sh" in e for e in resultat["import"]["ecarts"])
    from backend.skills import registre, security

    niveaux = security.evaluer(registre.lire())
    assert niveaux["revue-de-code"].niveau == security.EMPREINTE_DIVERGENTE
    assert "revue-de-code" in security.a_ecarter(registre.lire())


# ── Le câblage ────────────────────────────────────────────────────────

def test_les_routes_d_import_passent_par_le_module():
    import ast

    arbre = ast.parse((RACINE / "backend" / "skills" / "routes.py"
                       ).read_text(encoding="utf-8"))
    chemins = {}
    for n in ast.walk(arbre):
        if isinstance(n, ast.AsyncFunctionDef):
            for d in n.decorator_list:
                if isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Constant):
                    chemins[d.args[0].value] = ast.unparse(n)
    assert "importer.examiner" in chemins["/importer"]
    assert "importer.installer_examen" in chemins["/importer/{examen_id}/installer"]


def test_les_topics_d_import_sont_declares():
    from backend.core.bootstrap.event_wiring import collect_known_topics
    from backend.skills.importer import SKILLS_IMPORT_EVENTS

    assert set(SKILLS_IMPORT_EVENTS.values()) <= collect_known_topics()


def test_la_quarantaine_survit_a_une_mise_a_jour():
    from backend.core.etat import SOUS_DOSSIERS

    assert "quarantaine" in SOUS_DOSSIERS
