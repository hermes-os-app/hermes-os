"""Banc d'impact d'une Skill (§9.3 Lot D, item 23).

Les Skills s'installaient, se découvraient et s'importaient sans qu'une
mesure dise si elles servaient. Ces tests tiennent ce qui rendrait le banc
menteur : un bras « sans » qui voit encore la Skill, un foyer réel modifié,
des fichiers de vérification visibles par l'agent, un « sans effet » lu sur
un banc trop petit pour rien voir.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import yaml

from backend.skills import banc_impact as banc


# ── Statistique ─────────────────────────────────────────────────────────

def test_fisher_rend_les_valeurs_de_reference():
    assert banc.fisher_bilateral(3, 3, 0, 3) == pytest.approx(0.1)
    assert banc.fisher_bilateral(4, 4, 0, 4) == pytest.approx(0.028571, abs=1e-6)
    assert banc.fisher_bilateral(2, 4, 2, 4) == pytest.approx(1.0)
    # Symétrique : l'ordre des bras ne change pas p.
    assert banc.fisher_bilateral(1, 5, 4, 5) == pytest.approx(banc.fisher_bilateral(4, 5, 1, 5))


def _essai(n, bras, statut, **trace):
    return {"n": n, "bras": bras, "statut": statut,
            "trace": {"indexee": bras == "avec", "ouverte": bras == "avec"} | trace}


def test_trois_essais_par_bras_ne_peuvent_rien_conclure_et_le_banc_le_dit():
    """3/3 contre 0/3 : p = 0,10. Lire « sans effet » là serait faux — le
    banc ne pouvait rien voir."""
    essais = [_essai(i, b, "reussi" if b == "avec" else "echoue")
              for i, b in enumerate(banc.ordre_des_essais(3), 1)]
    b = banc.bilan(essais, 3)
    assert b["verdict"] == "non_concluant"
    assert b["p_minimal"] == pytest.approx(0.1)


def test_quatre_sur_quatre_contre_zero_est_une_aide():
    essais = [_essai(i, b, "reussi" if b == "avec" else "echoue")
              for i, b in enumerate(banc.ordre_des_essais(4), 1)]
    assert banc.bilan(essais, 4)["verdict"] == "aide"


def test_un_bras_sans_qui_voyait_la_skill_rend_le_banc_invalide():
    essais = [_essai(1, "avec", "reussi"), _essai(2, "sans", "reussi", indexee=True)]
    b = banc.bilan(essais, 1)
    assert b["verdict"] == "invalide"
    assert "2" in b["lecture"]


def test_un_essai_en_erreur_n_est_pas_un_echec_de_l_agent():
    essais = [_essai(1, "avec", "erreur"), _essai(2, "sans", "echoue")]
    b = banc.bilan(essais, 1)
    assert b["verdict"] == "incomplet"
    assert b["essais_en_erreur"] == [1]
    assert b["sans"] == {"reussis": 0, "comptes": 1}


def test_un_essai_avec_qui_n_a_pas_ouvert_la_skill_est_signale():
    essais = [_essai(1, "avec", "reussi", ouverte=False), _essai(2, "sans", "echoue")]
    assert banc.bilan(essais, 1)["avec_sans_ouverture"] == [1]


def test_les_bras_alternent():
    assert banc.ordre_des_essais(2) == ["avec", "sans", "avec", "sans"]


# ── Épreuve ─────────────────────────────────────────────────────────────

_CONNUES = {"jq-helper", "hermes-agent"}


def _brut(**kw):
    return {"competence": "jq-helper", "consigne": "fais", "verification": "true",
            "modele": "m"} | kw


@pytest.mark.parametrize("brut, motif", [
    (_brut(competence="inconnue"), "inconnue"),
    (_brut(competence="hermes-agent"), "ne peut pas être désactivée"),
    (_brut(fichiers={"../evasion.txt": "x"}), "chemin"),
    (_brut(fichiers={"/etc/passwd": "x"}), "chemin"),
    (_brut(fichiers_verification={"a/../../b": "x"}), "chemin"),
    (_brut(essais=11), "essais"),
    (_brut(verification=""), "verification"),
    (_brut(fichiers={"gros": "x" * (banc.OCTETS_MAX + 1)}), "trop lourds"),
])
def test_une_epreuve_mal_formee_est_refusee(brut, motif):
    with pytest.raises(banc.BancRefuse, match=motif):
        banc.valider(brut, competences=_CONNUES)


# ── Foyers ──────────────────────────────────────────────────────────────

def _foyer_reel(tmp_path: Path) -> Path:
    reel = tmp_path / "reel"
    (reel / "skills" / "data" / "jq-helper").mkdir(parents=True)
    (reel / "skills" / "data" / "jq-helper" / "SKILL.md").write_text("---\nname: jq-helper\n---\nx")
    (reel / "memories").mkdir()
    (reel / "memories" / "MEMORY.md").write_text("souvenir personnel")
    (reel / "auth.json").write_text("{}")
    (reel / "SOUL.md").write_text("âme")
    (reel / "config.yaml").write_text(yaml.safe_dump(
        {"memory": {"memory_enabled": True}, "skills": {"disabled": ["autre"]}}))
    return reel


def test_le_bras_sans_desactive_la_skill_sans_toucher_au_foyer_reel(tmp_path):
    reel = _foyer_reel(tmp_path)
    avant = (reel / "config.yaml").read_text()
    base = banc.preparer_foyer_de_base(tmp_path / "base", reel)
    sans = banc.preparer_foyer_d_essai(base, tmp_path / "sans", "jq-helper", avec=False)
    avec = banc.preparer_foyer_d_essai(base, tmp_path / "avec", "jq-helper", avec=True)

    assert yaml.safe_load((sans / "config.yaml").read_text())["skills"]["disabled"] == ["autre", "jq-helper"]
    assert yaml.safe_load((avec / "config.yaml").read_text())["skills"]["disabled"] == ["autre"]
    assert (reel / "config.yaml").read_text() == avant
    # Retirée du foyer : le conteneur de l'agent monte `skills/`, où elle
    # serait restée lisible au terminal (essai réel du 2026-10-01).
    assert not (sans / "skills" / "data" / "jq-helper").exists()
    assert (avec / "skills" / "data" / "jq-helper" / "SKILL.md").exists()
    assert (reel / "skills" / "data" / "jq-helper" / "SKILL.md").exists()


def test_le_foyer_d_essai_n_emporte_ni_memoire_ni_identifiants(tmp_path):
    base = banc.preparer_foyer_de_base(tmp_path / "base", _foyer_reel(tmp_path))
    assert not (base / "memories").exists()
    assert not (base / "auth.json").exists()
    assert (base / "SOUL.md").read_text() == "âme"
    assert yaml.safe_load((base / "config.yaml").read_text())["memory"]["memory_enabled"] is False


# ── Trace ───────────────────────────────────────────────────────────────

def _state_db(foyer: Path, prompt: str, vues: list[str]) -> None:
    foyer.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(foyer / "state.db")
    con.execute("CREATE TABLE system_prompts(hash TEXT, prompt TEXT)")
    con.execute("CREATE TABLE messages(tool_calls TEXT, tool_call_id TEXT, content TEXT)")
    con.execute("CREATE TABLE sessions(tool_call_count INT, output_tokens INT, api_call_count INT)")
    con.execute("INSERT INTO system_prompts VALUES ('h', ?)", (prompt,))
    for i, nom in enumerate(vues):
        con.execute("INSERT INTO messages (tool_calls) VALUES (?)", (json.dumps([{
            "id": f"c{i}", "type": "function", "function": {
                "name": "skill_view", "arguments": json.dumps({"name": nom})}}]),))
        con.execute("INSERT INTO messages (tool_call_id, content) VALUES (?, ?)",
                    (f"c{i}", json.dumps({"success": True, "name": nom})))
    con.execute("INSERT INTO sessions VALUES (7, 300, 4)")
    con.commit()
    con.close()


def test_la_trace_dit_si_la_skill_etait_indexee_et_ouverte(tmp_path):
    index = "<available_skills>\n  data: x\n    - jq-helper: Query JSON.\n    - jq: autre\n</available_skills>"
    _state_db(tmp_path / "a", index, ["jq-helper"])
    t = banc.trace(tmp_path / "a", "jq-helper")
    assert (t["indexee"], t["ouverte"], t["appels_outils"]) == (True, True, 7)

    # Une Skill voisine au nom préfixe ne compte pas pour elle.
    _state_db(tmp_path / "b", index.replace("- jq-helper:", "- jq-helper-v2:"), ["jq"])
    t = banc.trace(tmp_path / "b", "jq-helper")
    assert (t["indexee"], t["ouverte"]) == (False, False)


def test_une_lecture_par_chemin_est_relevee_sans_invalider_le_bras_sans(tmp_path):
    """Le dossier de la Skill est retiré du foyer « sans » : un chemin qui
    la nomme ne la lit pas. Banc du 2026-10-01 : compter l'essai 4 comme
    fuite (un `skill_view` refusé) aurait invalidé huit essais justes."""
    foyer = tmp_path / "f"
    _state_db(foyer, "", [])
    con = sqlite3.connect(foyer / "state.db")
    con.execute("INSERT INTO messages (tool_calls) VALUES (?)", (json.dumps([{"function": {
        "name": "terminal", "arguments": json.dumps(
            {"command": "cat /root/.hermes/skills/data/jq-helper/SKILL.md"})}}]),))
    con.commit()
    con.close()
    t = banc.trace(foyer, "jq-helper")
    assert t["lue"] is True and t["ouverte"] is False
    b = banc.bilan([_essai(1, "avec", "reussi"), {"n": 2, "bras": "sans", "statut": "echoue", "trace": t}], 1)
    assert b["verdict"] == "non_concluant"


def test_la_consigne_dit_ou_le_terminal_voit_le_dossier(tmp_path):
    """Premier essai réel : l'agent passait au terminal le chemin hôte, qui
    n'existe pas dans le conteneur."""
    texte = banc.consigne_d_essai("fais", tmp_path, terminal_isole=True)
    assert texte.startswith("fais") and str(tmp_path) in texte and "/workspace" in texte
    # 2026-10-07 : les outils de fichiers aussi passent par le conteneur.
    assert "outils de fichiers" in texte
    assert "/workspace" not in banc.consigne_d_essai("fais", tmp_path, terminal_isole=False)


def test_l_essai_passe_par_le_harnais_sur_son_foyer_sans_nourrir_la_decouverte(tmp_path, monkeypatch):
    """Le chemin des missions (le `--query` CLI ne monte aucun dossier sous
    isolation), le foyer de l'essai, et aucune suite d'outils consignée :
    huit essais de la même épreuve feraient une candidate (item 22)."""
    from backend.ral.adapters import hermes_agent_acp

    vus = {}

    class _Client:
        def __init__(self):
            self.foyer, self.point_d_acces, self.consigner_sequences = "", "", True

        async def ouvrir(self, cwd):
            vus.update(cwd=cwd, foyer=self.foyer, url=self.point_d_acces,
                       consigne=self.consigner_sequences)

        async def choisir_modele(self, modele):
            vus["modele"] = modele
            return True

        async def tour(self, texte, delai):
            vus["delai"] = delai
            return hermes_agent_acp.Tour(texte="fait", stop="end_turn", jetons_sortie=12)

        async def fermer(self):
            vus["ferme"] = True

    monkeypatch.setattr(hermes_agent_acp, "HermesAgentACP", _Client)
    r = asyncio.run(banc.executer_agent(tmp_path / "foyer", tmp_path / "ws", "fais", "m",
                                        "http://relais/v1", 60.0))
    assert vus == {"cwd": str(tmp_path / "ws"), "foyer": str(tmp_path / "foyer"),
                   "url": "http://relais/v1", "consigne": False, "modele": "m",
                   "delai": 60.0, "ferme": True}
    assert r["fin"] == "end_turn" and "erreur" not in r


def test_le_foyer_atteint_le_processus_de_l_agent(tmp_path, monkeypatch):
    """Sans `HERMES_HOME` dans l'environnement de l'agent, les deux bras
    tourneraient sur le foyer réel — et le bras « sans » verrait la Skill."""
    from backend.ral.adapters.hermes_agent_acp import HermesAgentACP

    envs = []

    async def _capturer(*args, **kwargs):
        envs.append(kwargs.get("env") or {})
        raise RuntimeError("pas de vrai agent dans un test")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _capturer)
    monkeypatch.setattr(HermesAgentACP, "disponible", lambda self: (True, ""))
    for foyer in ("", str(tmp_path / "foyer")):
        client = HermesAgentACP()
        client.foyer = foyer
        with pytest.raises(RuntimeError):
            asyncio.run(client.ouvrir(str(tmp_path)))
    assert envs[0].get("HERMES_HOME") != str(tmp_path / "foyer")
    assert envs[1]["HERMES_HOME"] == str(tmp_path / "foyer")


def test_un_skill_view_refuse_est_une_tentative_pas_une_ouverture(tmp_path):
    """Banc du 2026-10-01, essai 4 « sans » : l'agent a demandé la Skill
    retirée, a reçu un refus, et la ligne affichait « Skill ouverte »."""
    foyer = tmp_path / "f"
    _state_db(foyer, "", [])
    con = sqlite3.connect(foyer / "state.db")
    con.execute("INSERT INTO messages (tool_calls) VALUES (?)", (json.dumps([{
        "id": "x", "function": {"name": "skill_view", "arguments": json.dumps({"name": "jq-helper"})}}]),))
    con.execute("INSERT INTO messages (tool_call_id, content) VALUES ('x', ?)",
                (json.dumps({"success": False, "error": "Skill 'jq-helper' not found."}),))
    con.commit()
    con.close()
    t = banc.trace(foyer, "jq-helper")
    assert (t["tentee"], t["ouverte"]) == (True, False)
    b = banc.bilan([_essai(1, "avec", "reussi"), {"n": 2, "bras": "sans", "statut": "echoue", "trace": t}], 1)
    assert b["verdict"] != "invalide"


def test_un_bras_sans_qui_a_reellement_ouvert_la_skill_invalide_le_banc():
    essais = [_essai(1, "avec", "reussi"), _essai(2, "sans", "reussi", ouverte=True)]
    assert banc.bilan(essais, 1)["verdict"] == "invalide"


def test_sans_state_db_la_trace_ne_pretend_rien(tmp_path):
    assert banc.trace(tmp_path, "jq-helper")["indexee"] is None


# ── Banc entier, agent et Docker remplacés ──────────────────────────────

def test_un_banc_entier_alterne_cache_la_verification_et_nettoie(tmp_path, monkeypatch):
    reel = _foyer_reel(tmp_path)
    monkeypatch.setattr(banc, "_foyer_reel", lambda: reel)
    monkeypatch.setattr(banc, "_dossier", lambda: tmp_path / "bancs")
    (tmp_path / "bancs").mkdir()
    vus: list[dict] = []
    racines: list[Path] = []

    @asynccontextmanager
    async def _bail(modele, cle):
        yield "http://relais/v1"

    async def _agent(foyer, workspace, consigne, modele, base_url, delai_s):
        racines.append(foyer.parent.parent)
        desactivees = yaml.safe_load((foyer / "config.yaml").read_text())["skills"]["disabled"]
        vus.append({"desactivee": "jq-helper" in desactivees,
                    "verif_visible": (workspace / ".banc" / "v.py").exists(),
                    "fichier_pose": (workspace / "donnees.json").read_text()})
        avec = "jq-helper" not in desactivees
        index = "    - jq-helper: x\n" if avec else ""
        _state_db(foyer, index, ["jq-helper"] if avec else [])
        if avec:
            (workspace / "sortie.txt").write_text("ok")
        return {"code": 0, "duree_s": 1.0}

    def _verifier(workspace, commande, caches, delai_s=0):
        banc.poser_fichiers(workspace, caches)
        assert (workspace / ".banc" / "v.py").exists()
        reussi = (workspace / "sortie.txt").exists()
        return {"reussi": reussi, "code": 0 if reussi else 1, "sortie": ""}

    monkeypatch.setattr(banc, "_sous_bail", _bail)
    monkeypatch.setattr(banc, "executer_agent", _agent)
    monkeypatch.setattr(banc, "verifier", _verifier)

    epreuve = banc.Epreuve(competence="jq-helper", consigne="c", verification="python3 .banc/v.py",
                           fichiers={"donnees.json": "{}"},
                           fichiers_verification={".banc/v.py": "x"}, essais=4, modele="m")
    depart = {"id": "20261001-120000-abcdef", "statut": "en_cours", "epreuve": banc.asdict(epreuve),
              "essais": [], "bilan": None}
    fini = asyncio.run(banc._executer(depart))

    assert [v["desactivee"] for v in vus] == [False, True] * 4
    assert not any(v["verif_visible"] for v in vus)
    assert all(v["fichier_pose"] == "{}" for v in vus)
    assert fini["statut"] == "termine"
    assert fini["bilan"]["verdict"] == "aide"
    assert not racines[0].exists()
    relu = json.loads((tmp_path / "bancs" / "20261001-120000-abcdef.json").read_text())
    assert relu["bilan"]["avec"] == {"reussis": 4, "comptes": 4}


def test_un_banc_laisse_en_cours_par_un_redemarrage_se_lit_interrompu(tmp_path, monkeypatch):
    monkeypatch.setattr(banc, "_dossier", lambda: tmp_path)
    (tmp_path / "20261001-120000-abcdef.json").write_text(json.dumps(
        {"id": "20261001-120000-abcdef", "statut": "en_cours", "epreuve": {"essais": 2}, "essais": []}))
    assert banc.lire("20261001-120000-abcdef")["statut"] == "interrompu"


def test_l_identifiant_ne_sort_pas_du_dossier_des_bancs():
    with pytest.raises(banc.BancRefuse):
        banc.lire("../../etc/passwd")


# ── Routes ──────────────────────────────────────────────────────────────

def test_la_route_refuse_une_skill_inconnue(client, monkeypatch):
    from backend.skills import registre

    monkeypatch.setattr(registre, "lire", lambda *a, **k: [])
    r = client.post("/api/v1/skills/banc", json=_brut())
    assert r.status_code == 422
    assert "inconnue" in r.json()["detail"]


def test_un_seul_banc_a_la_fois(client, monkeypatch):
    monkeypatch.setattr(banc, "valider", lambda brut: banc.Epreuve(
        competence="jq-helper", consigne="c", verification="true", modele="m"))
    monkeypatch.setattr(banc, "_en_cours", {"20261001-120000-abcdef": object()})
    r = client.post("/api/v1/skills/banc", json=_brut())
    assert r.status_code == 409


def test_la_route_lit_un_banc_absent_en_404(client):
    assert client.get("/api/v1/skills/banc/20990101-000000-000000").status_code == 404
