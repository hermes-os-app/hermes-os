"""Le chat de l'Assistant rattrape les correctifs des missions (2026-10-08).

Six défauts que les missions avaient payés et corrigés, et que le chat
portait encore :

* le rôle `standard` (Ornith 9B, servi par l'agent) partait **sans budget
  de réflexion** — la configuration qui a pensé 73 941 jetons dans une
  seule réponse au run Pong du 2026-10-07 ;
* le journal d'audit notait des **morceaux de flux** comme des jetons :
  « 3 jetons à 6,9 tok/s », « 202 jetons en 911 s » ;
* l'indicateur de contexte n'avait qu'une **estimation** de l'historique,
  quand llama-server compte ce que la fenêtre de l'agent porte vraiment ;
* une écriture annoncée par un outil était **crue sur parole** ;
* une **image** jointe était refusée, alors que les missions la déposent et
  la font décrire par Hermes Eyes ;
* une **boucle d'outils** repérée n'atteignait pas le tour de chat.
"""
from __future__ import annotations

import base64
import io
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.conversation import chemin_du_tour, routes, trace_du_tour
from backend.runtime import relais_agent


# ── Budget de réflexion ────────────────────────────────────────────────


def _decision(**kw):
    base = {"thinking": None, "reasoning_effort": None, "reasoning_budget_tokens": None}
    return SimpleNamespace(**{**base, **kw})


def test_le_role_standard_du_chat_recoit_un_budget_de_reflexion():
    """L'incident du run Pong, côté chat : `reglage_de` rendait `None`
    partout, et le relais remplaçait le réglage de l'agent par *aucune*
    borne."""
    from backend.core.config import load_models_config

    agentique = load_models_config()["roles"]["code_agentic"]
    reglage = chemin_du_tour._reglage_du_chat(_decision(), "ornith-1.5-9b-mtp-192k")
    assert reglage["reasoning_budget_tokens"] == agentique["reasoning_budget_tokens"]
    assert reglage["reasoning_effort"] is None   # le niveau d'un autre modèle : son gabarit peut le refuser (2026-12-28)


def test_un_reglage_explicite_n_est_jamais_remplace():
    reglage = chemin_du_tour._reglage_du_chat(
        _decision(reasoning_effort="high", reasoning_budget_tokens=4000), "ornith-1.5-9b-mtp-192k")
    assert reglage["reasoning_budget_tokens"] == 4000
    assert reglage["reasoning_effort"] == "high"


def test_une_reflexion_coupee_n_a_pas_besoin_de_budget():
    reglage = chemin_du_tour._reglage_du_chat(_decision(thinking=False), "ornith-1.5-9b-mtp-192k")
    assert reglage["think"] is False
    assert reglage.get("reasoning_budget_tokens") is None


# ── Jetons et contexte comptés par llama-server ──────────────────────────


@pytest.fixture
def relais_propre():
    relais_agent.reset_pour_tests()
    yield
    relais_agent.reset_pour_tests()


def _reponse(prompt: int, sortie: int) -> bytes:
    return (b'data: {"choices":[]}\n\ndata: {"usage":{"prompt_tokens":%d,"completion_tokens":%d}}\n\n'
            % (prompt, sortie))


def test_le_debit_du_tour_vient_des_jetons_mesures(relais_propre):
    """« 3 jetons à 6,9 tok/s » : c'étaient des morceaux de flux."""
    cle = "conversation:c1"
    avant = relais_agent.consommation(cle)
    relais_agent._compter(cle, _reponse(12_000, 300))
    relais_agent._compter(cle, _reponse(12_800, 500))
    mesure = trace_du_tour._mesure_du_relais(avant, relais_agent.consommation(cle),
                                      SimpleNamespace(duration_ms=20_000))
    assert mesure["completion_tokens"] == 800
    assert mesure["prompt_tokens"] == 24_800
    assert mesure["appels_modele"] == 2
    assert mesure["debit_tok_s"] == 40.0


def test_sans_appel_vu_aucune_mesure_n_est_inventee(relais_propre):
    cle = "conversation:c2"
    avant = relais_agent.consommation(cle)
    assert trace_du_tour._mesure_du_relais(avant, relais_agent.consommation(cle),
                                    SimpleNamespace(duration_ms=5_000)) == {}


def test_le_contexte_reel_est_l_entree_du_dernier_appel(relais_propre):
    """La somme des entrées d'un tour relit le contexte à chaque appel ; ce
    que la fenêtre porte, c'est l'entrée du **dernier**."""
    cle = "conversation:c3"
    relais_agent._compter(cle, _reponse(12_000, 300))
    relais_agent._compter(cle, _reponse(12_800, 500))
    assert relais_agent.derniere_entree(cle) == 12_800
    assert relais_agent.derniere_entree("conversation:inconnue") == 0


# ── Écritures relues sur le disque ───────────────────────────────────────


def _fin(nom: str, chemin: str) -> list[dict]:
    return [{"name": nom, "arguments": {"path": chemin}, "result": "ok"}]


def test_une_ecriture_annoncee_est_relue_sur_le_disque(tmp_path: Path):
    (tmp_path / "ecrit.txt").write_text("bonjour")
    trace = trace_du_tour._TraceDuTour()
    trace.noter("tool_result", _fin("write_file: /workspace/ecrit.txt", "/workspace/ecrit.txt"))
    trace.noter("tool_result", _fin("patch: absent.py", "absent.py"))
    trace.noter("tool_result", _fin("read_file: lu.txt", "lu.txt"))  # une lecture n'écrit rien
    fichiers = {f["chemin"]: f for f in trace.verifier_sur_disque(str(tmp_path))}
    assert fichiers["/workspace/ecrit.txt"]["existe"] is True
    assert fichiers["/workspace/ecrit.txt"]["octets"] == 7
    # L'outil a dit « fait » ; le disque dit non — c'est le disque qui gagne.
    assert fichiers["absent.py"]["existe"] is False
    assert "lu.txt" not in fichiers
    assert trace.metadata()["fichiers"] == trace.fichiers


def test_une_ecriture_hors_workspace_est_relue_sur_la_machine(tmp_path: Path):
    """L'agent écrit depuis un conteneur qui ne monte que `/workspace` : un
    chemin de la machine y atterrit dans le vide. L'outil dit « fait » ; la
    machine dit « inchangé » — c'est elle qui gagne."""
    trace = trace_du_tour._TraceDuTour()
    trace.noter("tool_result", _fin("write_file", "/etc/hostname"))
    [fichier] = trace.verifier_sur_disque(str(tmp_path))
    assert fichier["hote"] is True
    assert fichier["existe"] is True
    assert fichier["modifie"] is False


def test_une_ecriture_omarchy_est_relue_a_sa_vraie_place(tmp_path: Path, monkeypatch):
    """`omarchy_config_write` nomme un chemin relatif au dossier personnel :
    le relire contre le workspace aurait conclu « absent »."""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    (tmp_path / ".config" / "hypr").mkdir(parents=True)
    (tmp_path / ".config" / "hypr" / "bindings.lua").write_text("-- neuf")
    trace = trace_du_tour._TraceDuTour()
    trace.noter("tool_result", [{"name": "mcp_hermes-ollama_omarchy_config_write",
                                 "arguments": {"relative_path": ".config/hypr/bindings.lua",
                                               "content": "-- neuf"}, "result": "{}"}])
    [fichier] = trace.verifier_sur_disque(str(tmp_path / "projet"))
    assert fichier["chemin"] == str(tmp_path / ".config" / "hypr" / "bindings.lua")
    assert fichier["hote"] is True and fichier["modifie"] is True


# ── Images jointes ───────────────────────────────────────────────────────


def _png() -> str:
    from PIL import Image

    tampon = io.BytesIO()
    Image.new("RGB", (4, 3), (255, 0, 0)).save(tampon, format="PNG")
    return base64.b64encode(tampon.getvalue()).decode()


def test_une_image_jointe_au_chat_est_deposee_et_decrite(tmp_path: Path, monkeypatch):
    """Le chat refusait toute image ; il passe par le module des missions."""
    from backend.runs import pieces_jointes

    session = SimpleNamespace(context=SimpleNamespace(active_project_id=""))
    monkeypatch.setattr(routes, "_get_manager", lambda: SimpleNamespace(get_session=lambda _i: session))
    monkeypatch.setattr("backend.conversation.harnais.espace_sans_projet", lambda: str(tmp_path))
    vus: list[str] = []

    async def _decrire(images, demande, prompt=pieces_jointes.PROMPT_DESCRIPTION):
        vus.append(prompt)
        for image in images:
            image.description, image.modele = "Un carré rouge.", "qwen3.5-9b-vl-128k"

    monkeypatch.setattr(pieces_jointes, "decrire", _decrire)
    import asyncio

    r = asyncio.run(routes.joindre_images("s1", {"images": [{"nom": "Capture écran.png",
                                                             "donnees_b64": _png()}],
                                                 "message": "que montre-t-elle ?"}))
    assert r["success"] is True
    [image] = r["images"]
    assert (tmp_path / image["chemin"]).is_file()
    assert "Un carré rouge." in r["annexe"]
    assert vus == [pieces_jointes.PROMPT_DESCRIPTION_CHAT]


def test_une_description_manquee_est_dite_jamais_inventee(tmp_path: Path, monkeypatch):
    from backend.runs import pieces_jointes

    session = SimpleNamespace(context=SimpleNamespace(active_project_id=""))
    monkeypatch.setattr(routes, "_get_manager", lambda: SimpleNamespace(get_session=lambda _i: session))
    monkeypatch.setattr("backend.conversation.harnais.espace_sans_projet", lambda: str(tmp_path))

    async def _decrire(images, demande, prompt=None):
        for image in images:
            image.raison = "Hermes Eyes indisponible (BailRefuse)"

    monkeypatch.setattr(pieces_jointes, "decrire", _decrire)
    import asyncio

    r = asyncio.run(routes.joindre_images("s1", {"images": [{"nom": "a.png", "donnees_b64": _png()}]}))
    assert "pas de description : Hermes Eyes indisponible" in r["annexe"]


def test_un_fichier_qui_n_est_pas_une_image_est_refuse(tmp_path: Path, monkeypatch):
    session = SimpleNamespace(context=SimpleNamespace(active_project_id=""))
    monkeypatch.setattr(routes, "_get_manager", lambda: SimpleNamespace(get_session=lambda _i: session))
    monkeypatch.setattr("backend.conversation.harnais.espace_sans_projet", lambda: str(tmp_path))
    import asyncio

    r = asyncio.run(routes.joindre_images("s1", {"images": [
        {"nom": "x.png", "donnees_b64": base64.b64encode(b"pas une image").decode()}]}))
    assert r["success"] is False
    assert not any(tmp_path.rglob("*.png"))


# ── Boucle d'outils dite au tour de chat ─────────────────────────────────


def test_une_boucle_d_outils_atteint_le_tour_de_chat():
    """Ce matin, la mission Pong a tourné en rond (`echecs_identiques`) et
    le bus l'a dit ; un tour de chat dans la même situation ne recevait
    rien — le pont jetait le genre `boucle`."""
    import asyncio

    from backend.conversation.harnais import _Pont

    async def _scenario():
        pont = _Pont()
        alerte = {"motif": "echecs_identiques", "outils": ["terminal"], "nombre": 3, "apercu": ""}
        pont.emettre("boucle", "", [alerte])
        return await pont.file.get()

    morceau = asyncio.run(_scenario())
    assert morceau.kind == "tool_loop"
    assert trace_du_tour._charge_du_morceau(morceau.kind, morceau.tool_calls) == (
        "boucle", {"motif": "echecs_identiques", "outils": ["terminal"], "nombre": 3, "apercu": ""})


def test_une_conversation_rouverte_garde_ses_cartes():
    """2026-12-26 : la mini-application et le travail lancé s'effaçaient au rechargement, faute d'être enregistrés avec la réponse."""
    import json

    carte = {"genre": "mini", "id": "a1", "titre": "Partager une addition", "page": ""}
    trace = trace_du_tour._TraceDuTour()
    for brut in (json.dumps({"carte": carte}), json.dumps({"result": json.dumps({"carte": carte})}), "coupé"):
        trace.noter("tool_result", [{"name": "mcp__hermes_os__cockpit_do", "arguments": {}, "result": brut}])
    trace.noter("tool_result", [{"name": "read_file", "arguments": {}, "result": json.dumps({"carte": carte})}])
    assert trace.metadata()["cartes"] == [carte]
    from backend.conversation.conversation_manager import _provenance

    assert _provenance(trace.metadata())["cartes"] == [carte]
