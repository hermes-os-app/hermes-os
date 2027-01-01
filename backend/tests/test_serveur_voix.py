"""Le bail d'Omni : réservé comme tout modèle, jamais prioritaire sur une exécution, cédé quand personne n'écoute."""
from __future__ import annotations

import asyncio

import pytest

from backend.runtime.execution_lease import BailRefuse
from backend.voice import omni as module
from backend.voice.omni import OmniIndisponible, ServeurVoix

pytestmark = pytest.mark.usefixtures("modeles_sur_le_disque")


class Ordonnanceur:
    def __init__(self, refus: bool = False):
        self.refus, self.liberes, self.demandes, self.cedants = refus, [], [], []
        self.tenu = "mission"

    async def accorder_async(self, **k):
        self.demandes.append(k)
        if self.refus:
            raise BailRefuse("carte occupée")
        return "bail"

    def liberer(self, bail):
        self.liberes.append(bail)

    def llama_server_tenu(self):
        return self.tenu

    def constater_charge(self, bail):
        self.constates = [*getattr(self, "constates", []), bail]


class Gestionnaire:
    base_url = "http://127.0.0.1:8091"
    current_profile = None

    def __init__(self):
        self.ensures, self.stops = 0, 0

    async def ensure(self, profil):
        self.ensures += 1
        return True

    async def stop(self):
        self.stops += 1


def _serveur(**k):
    o, g = Ordonnanceur(**k), Gestionnaire()
    return ServeurVoix(ordonnanceur=o, gestionnaire=g), o, g


def test_le_bail_passe_par_l_ordonnanceur_sur_son_propre_moteur():
    """`runtime_id` distinct : Omni n'entre pas en conflit de profil avec le llama-server des missions (D22)."""
    s, o, g = _serveur()
    assert asyncio.run(s.ouvrir()) == "ws://127.0.0.1:8091/v1/realtime"
    assert o.demandes[0]["runtime_id"] == "llamacpp-voix" and o.demandes[0]["source"] == "jarvis_voix"
    assert g.ensures == 1


def test_omni_charge_ne_se_compte_plus_deux_fois():
    """2026-11-05 : physique + réservation, 113 % annoncés sur une carte à 72 % : le rédacteur refusé, Omni répondait seul."""
    s, o, _ = _serveur()
    asyncio.run(s.ouvrir())
    assert o.constates == ["bail"]


def test_la_voix_n_attend_pas_derriere_une_mission():
    """D4 : refus immédiat, donc mode dégradé annoncé, plutôt qu'une conversation figée sur la carte."""
    s, o, g = _serveur(refus=True)
    with pytest.raises(OmniIndisponible):
        asyncio.run(s.ouvrir())
    assert o.demandes[0]["attente_s"] == 0.0 and s.connexions == 0 and g.ensures == 0


def test_un_modele_sans_bail_ne_prive_pas_jarvis_de_sa_voix(monkeypatch):
    """Un modèle resté chargé après un tour de chat occupait la carte pour personne."""
    s, o, g = _serveur(refus=True)
    o.tenu = None
    residente = Gestionnaire()
    monkeypatch.setattr("backend.runtime.llamacpp_server.get_llamacpp_server_manager", lambda: residente)
    premier = o.accorder_async

    async def accorder(**k):
        if len(o.demandes):
            o.refus = False
        return await premier(**k)

    o.accorder_async = accorder
    asyncio.run(s.ouvrir())
    assert residente.stops == 1 and s.charge


def test_deux_connexions_ne_chargent_omni_qu_une_fois():
    s, o, g = _serveur()

    async def scenario():
        await s.ouvrir()
        await s.ouvrir()

    asyncio.run(scenario())
    assert g.ensures == 1 and s.connexions == 2


def test_omni_se_decharge_apres_le_delai_sans_connexion(monkeypatch):
    s, o, g = _serveur()
    instants = iter([0.0, 0.0, 700.0, 700.0, 1400.0, 1400.0, 1400.0])
    s._horloge = lambda: next(instants, 1400.0)

    async def scenario():
        await s.ouvrir()
        await s.fermer()
        await s._veille

    asyncio.run(scenario())
    assert g.stops == 1 and o.liberes == ["bail"] and not s.charge


def test_une_connexion_ouverte_ne_cede_jamais_sa_place():
    """D4 : l'opérateur parle, le modèle lourd attend."""
    s, o, g = _serveur()
    asyncio.run(s.ouvrir())
    assert s._ceder_si_inactif() is False and g.stops == 0


def test_sans_connexion_omni_cede_a_un_modele_lourd():
    s, o, g = _serveur()

    async def scenario():
        await s.ouvrir()
        s.connexions = 0

    asyncio.run(scenario())
    assert s._ceder_si_inactif() is True
    assert g.stops == 1 and o.liberes == ["bail"]


def test_trois_tours_lents_retirent_un_sous_agent_et_trois_tours_vifs_le_rendent():
    """D21 : la voix gagne, mais une seule latence n'est pas une tendance."""
    s, _, _ = _serveur()
    s.noter_premier_son(9.0)
    assert s.plafond(4) == 4
    s.noter_premier_son(0.1)
    s.noter_premier_son(9.0)
    assert s.plafond(4) == 4
    for _ in range(3):
        s.noter_premier_son(2.0)
    assert s.plafond(4) == 3
    for _ in range(6):
        s.noter_premier_son(2.0)
    assert s.plafond(4) == 2
    for _ in range(3):
        s.noter_premier_son(2.0)
    assert s.plafond(4) == 2, "plancher de sous-agents"
    for _ in range(3):
        s.noter_premier_son(0.2)
    assert s.plafond(4) == 2, "toujours au-dessus du plancher tant que le retrait dépasse 2"


def test_le_plafond_vide_ne_depasse_pas_les_slots_du_modele():
    module.reset_pour_tests()
    assert module.plafond_sous_agents(4) == 4
    assert module.plafond_sous_agents(1) == 1


def test_une_allocation_constatee_ne_pese_plus_sur_l_admission_mais_reste_due():
    from backend.runtime.resources.resource_manager import ResourceManager
    from backend.runtime.resources.resource_models import ResourceAllocation, ResourceType

    m = ResourceManager.__new__(ResourceManager)
    import threading

    m._lock, m._allocations = threading.Lock(), {}
    a = ResourceAllocation(allocation_id="a", bytes_requested=5, resource_type=ResourceType.VRAM)
    m._allocations["a"] = a
    assert m._octets_reserves(ResourceType.VRAM) == 5
    m.constater("a")
    assert m._octets_reserves(ResourceType.VRAM) == 0 and not a.released


def test_le_redacteur_a_son_serveur_et_son_propre_moteur():
    """Sur le serveur des missions, un run d'agent arrêtait le rédacteur ou faisait attendre la parole (12 à 27 s, mesuré)."""
    from backend.voice.omni import ServeurCerveau

    o, g = Ordonnanceur(), Gestionnaire()
    s = ServeurCerveau(ordonnanceur=o, gestionnaire=g)
    asyncio.run(s.ouvrir())
    assert o.demandes[0]["runtime_id"] == "llamacpp-cerveau" and o.demandes[0]["model"] == "bonsai2.5-27b-jarvis"
    assert o.constates == ["bail"]


class _Redacteur:
    def __init__(self, refus: int):
        self.refus, self.demandes = refus, 0

    async def ouvrir(self):
        self.demandes += 1
        if self.demandes <= self.refus:
            raise OmniIndisponible("VRAM would reach 95%")


@pytest.mark.parametrize("insiste_s, attendu", [(5.0, False), (0.0, True)])
def test_le_redacteur_refuse_a_l_ouverture_revient_pendant_la_conversation(monkeypatch, insiste_s, attendu):
    """2026-12-25 : un banc rendait la carte deux secondes trop tard ; Omni a répondu seul à cinq phrases, sans toucher au carnet."""
    from backend.voice import jarvis_direct as direct

    monkeypatch.setattr(direct, "INSISTE_S", insiste_s)
    monkeypatch.setattr(direct, "REDEMANDE_S", 0.01)

    async def jouer():
        r, finie, ouverture, prets = _Redacteur(1), asyncio.Event(), asyncio.get_running_loop().create_future(), []

        async def pret():
            prets.append(ouverture.done())
        assert await direct.tenir_le_redacteur(r, ouverture, finie, pret) is True
        # Assez tôt, le premier tour l'attend encore ; trop tard, il est préchauffé dès qu'il arrive.
        assert r.demandes == 2 and ouverture.done() and bool(prets) is attendu
    asyncio.run(jouer())


def test_le_redacteur_n_est_plus_demande_apres_la_conversation(monkeypatch):
    from backend.voice import jarvis_direct as direct

    monkeypatch.setattr(direct, "INSISTE_S", 0.0)

    async def jouer():
        r, finie, ouverture = _Redacteur(99), asyncio.Event(), asyncio.get_running_loop().create_future()
        t = asyncio.ensure_future(direct.tenir_le_redacteur(r, ouverture, finie, None))
        await asyncio.wait_for(ouverture, 2.0)
        finie.set()
        assert await asyncio.wait_for(t, 2.0) is False and r.demandes == 1
    asyncio.run(jouer())
