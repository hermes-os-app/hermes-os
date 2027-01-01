"""Les rôles de la Factory se réassignent comme ceux de models.yaml : un
override persisté, appliqué à la mission du rôle, jamais un fichier réécrit."""
import pytest

from backend.factory import modeles
from backend.factory.roles import registre
from backend.runtime.role_overrides import RoleIncompatibleError, RoleOverrideStore


@pytest.fixture(autouse=True)
def magasin(tmp_path, modeles_sur_le_disque):
    modeles.utiliser_pour_tests(RoleOverrideStore(tmp_path / "factory.json"))
    yield
    modeles.utiliser_pour_tests(None)


def _autre_que_defaut(role_id):
    defaut = modeles.modele_par_defaut(registre().role(role_id))
    return next(t for t in modeles.candidats() if t != defaut)


def test_assigner_pose_puis_modele_impose_le_rend():
    tag = _autre_que_defaut("CODE_REVIEW")
    assert modeles.assigner("CODE_REVIEW", tag) == "pose"
    assert modeles.modele_impose("CODE_REVIEW") == tag
    assert modeles.modele_impose("SPEC_WRITER") is None


def test_revenir_au_modele_du_routeur_retire_l_override():
    tag = _autre_que_defaut("CODE_REVIEW")
    modeles.assigner("CODE_REVIEW", tag)
    defaut = modeles.modele_par_defaut(registre().role("CODE_REVIEW"))
    assert modeles.assigner("CODE_REVIEW", defaut) == "retire"
    assert modeles.modele_impose("CODE_REVIEW") is None


def test_role_ou_modele_inconnu_leve():
    with pytest.raises(modeles.RoleFactoryInconnu):
        modeles.assigner("PAS_UN_ROLE", modeles.candidats()[0])
    with pytest.raises(modeles.RoleFactoryInconnu):
        modeles.assigner("CODE_REVIEW", "modele-qui-n-existe-pas")


def test_un_reranker_ne_tient_pas_un_role_generatif():
    from backend.core.config import load_models_config

    catalogue = load_models_config().get("llamacpp") or {}
    rerankers = [t for t, e in catalogue.items() if modeles.refus(t, e or {}) and "reranker" in
                 str(modeles.refus(t, e or {}))]
    if not rerankers:
        pytest.skip("aucun reranker catalogué")
    with pytest.raises(RoleIncompatibleError):
        modeles.assigner("CODE_REVIEW", rerankers[0])


def test_un_override_devenu_invalide_est_ignore_pas_applique():
    modeles.store().set("CODE_REVIEW", "modele-retire-du-catalogue")
    assert modeles.modele_impose("CODE_REVIEW") is None
    ligne = next(r for r in modeles.vue() if r["role"] == "CODE_REVIEW")
    assert ligne["override_ignore"] is True and ligne["override"] is False


def test_vue_couvre_les_treize_roles():
    # Les rôles de Jarvis se règlent dans `config/jarvis.yaml`, avec les slots de leur modèle.
    assert {r["role"] for r in modeles.vue()} == {r.id for r in registre().roles.values() if r.declenchement != "jarvis"}


def test_la_mission_du_role_porte_le_modele_impose(monkeypatch):
    """L'override doit arriver à la mission (metadata.routage), sinon l'interface
    changerait l'affichage et laisserait l'usage réel sur l'ancien modèle."""
    import asyncio

    from backend.factory import execution
    from backend.factory.orchestrateur import DemandeRole

    tag = _autre_que_defaut("CODE_REVIEW")
    modeles.assigner("CODE_REVIEW", tag)
    vu = {}

    async def create_mission(payload):
        vu.update(payload)
        return {"error": "arrêt du test"}

    from backend.mission import routes as mission_routes
    monkeypatch.setattr(mission_routes, "create_mission", create_mission)
    d = DemandeRole(travail_id="t", cycle=1, role=registre().role("CODE_REVIEW"), titre="x", prompt="p",
                    workspace="/tmp", projet_id="p", portee_session="t:CODE_REVIEW")
    asyncio.run(execution.ExecuteurParMission().executer(d))
    assert vu["metadata"]["routage"] == {"modele": tag}
