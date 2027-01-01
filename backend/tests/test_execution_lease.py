"""§9.1 — l'autorité d'exécution canonique (`ExecutionLease`).

Chaque test nomme l'incident qu'il empêche. Les trois premiers sont ceux
qui ont motivé le chantier, trouvés en lisant le chemin réel le
2026-09-28 : un chat qui basculait llama-server sous une mission, une
mission refusée parce que son modèle était déjà chargé, et des chemins
d'inférence qui ne retenaient rien.
"""
from __future__ import annotations

import ast
import asyncio
import io
import threading
from pathlib import Path

import pytest

from backend.runtime import execution_lease as el
from backend.runtime.execution_lease import (
    BailRefuse,
    CanonicalExecutionScheduler,
    empreintes_par_tag,
    porter,
    sous_bail,
)
from backend.runtime.resources.resource_manager import ResourceManager
from backend.runtime.resources.resource_models import GPUInfo

RACINE = Path(__file__).resolve().parents[2]
_GIO = 1024 ** 3


class _Carte:
    """Une carte de 16 Gio dont l'occupation physique est réglable."""

    def __init__(self, occupee_gio: float = 0.0) -> None:
        self.occupee = int(occupee_gio * _GIO)

    def poll(self) -> GPUInfo:
        total = 16 * _GIO
        return GPUInfo(name="carte-test", vendor="amd", vram_total_bytes=total,
                       vram_used_bytes=self.occupee,
                       vram_free_bytes=total - self.occupee, available=True)


def _ordo(*, resident=None, occupee_gio=0.0, evictions=None, empreinte=14.0):
    carte = _Carte(occupee_gio)
    gestionnaire = ResourceManager(gpu_monitor=carte)

    def _evincer():
        if evictions is not None:
            evictions.append(1)
        carte.occupee = 0
        etat["resident"] = None

    etat = {"resident": resident}
    ordo = CanonicalExecutionScheduler(
        gestionnaire, empreinte_gb=lambda _m: empreinte,
        resident=lambda: etat["resident"], evincer=_evincer,
        attente_s=0.3, sondage_s=0.05)
    return ordo, gestionnaire, carte, etat


# ═══ 1 — un chat ne bascule pas llama-server sous une mission ═════════

def test_un_second_profil_llamacpp_attend_que_le_premier_soit_rendu():
    """Avant §9.1, `LlamaServerManager.ensure` basculait sur demande : un
    tour de chat sur un autre rôle arrêtait le modèle qu'une mission était
    en train d'utiliser. Le bail de la mission interdit désormais la
    bascule, et le refus dit **qui** tient le serveur."""
    ordo, *_ = _ordo()
    mission = ordo.accorder(model="modele-a", source="mission", runtime_id="llamacpp",
                            num_ctx=4096)
    with pytest.raises(BailRefuse) as refus:
        ordo.accorder(model="modele-b", source="agent:hermes_prime",
                      runtime_id="llamacpp", num_ctx=4096, attente_s=0.1)
    assert "mission" in str(refus.value)
    assert "modele-a" in str(refus.value)

    ordo.liberer(mission)
    chat = ordo.accorder(model="modele-b", source="agent:hermes_prime",
                         runtime_id="llamacpp", num_ctx=4096)
    assert chat.model == "modele-b"
    ordo.liberer(chat)
    assert ordo.etat()["refus"], "le refus n'a laissé aucune trace relisible"


def test_l_attente_se_debloque_des_que_le_bail_est_rendu():
    """Le refus n'est pas immédiat : un tour qui arrive pendant la fin
    d'une tâche passe dès qu'elle rend son bail."""
    ordo, *_ = _ordo()
    premier = ordo.accorder(model="a", source="mission", runtime_id="llamacpp")
    threading.Timer(0.1, ordo.liberer, args=(premier,)).start()
    second = ordo.accorder(model="b", source="chat", runtime_id="llamacpp", attente_s=2.0)
    assert second.attente_s >= 0.05
    ordo.liberer(second)


def test_ollama_charge_plusieurs_modeles_sans_garde_de_bascule():
    """La garde est propre à llama-server, processus unique. Ollama sert
    plusieurs modèles côte à côte ; seule la réservation le limite."""
    ordo, *_ = _ordo(empreinte=4.0)
    a = ordo.accorder(model="a", source="x", runtime_id="ollama")
    b = ordo.accorder(model="b", source="y", runtime_id="ollama", attente_s=0.0)
    ordo.liberer(a)
    ordo.liberer(b)


# ═══ 2 — un modèle déjà résident ne se réserve pas deux fois ═════════

def test_un_profil_resident_ne_redemande_pas_son_empreinte():
    """Mesuré dans le code : une mission dont le modèle était déjà chargé
    demandait ses 14 Gio à un compteur physique qui les portait déjà —
    14 + 14 sur 16, refus certain, attente, échec, alors que rien n'avait à
    charger. Le compteur porte le modèle ; le bail le constate."""
    ordo, gestionnaire, carte, _ = _ordo(resident=("m", 4096), occupee_gio=14.2)
    appels = []
    bail = ordo.accorder(model="m", source="mission", runtime_id="llamacpp",
                         num_ctx=4096, reserver=lambda ml: appels.append(ml))
    assert bail.reservation == "résident"
    assert appels == [], "la réservation de l'appelant a été rejouée"
    assert gestionnaire.get_current_allocations() == []
    ordo.liberer(bail)


def test_un_profil_deja_tenu_se_partage():
    ordo, gestionnaire, *_ = _ordo()
    a = ordo.accorder(model="m", source="mission", runtime_id="llamacpp", num_ctx=4096)
    b = ordo.accorder(model="m", source="chat", runtime_id="llamacpp", num_ctx=4096)
    assert a.reservation == "réservée"
    assert b.reservation == "partagée"
    assert len(gestionnaire.get_current_allocations()) == 1
    ordo.liberer(a)
    ordo.liberer(b)
    assert gestionnaire.get_current_allocations() == []


def test_le_resident_sans_bail_est_arrete_avant_la_reservation():
    """llama-server portait un autre profil, que personne ne tient : il
    serait arrêté de toute façon pour servir celui-ci. L'arrêter avant de
    réserver évite de réserver par-dessus un modèle qui va partir — la
    réservation aurait été refusée (14 + 14 sur 16)."""
    evictions: list[int] = []
    ordo, gestionnaire, carte, _ = _ordo(resident=("autre", 8192), occupee_gio=14.0,
                                         evictions=evictions)
    bail = ordo.accorder(model="m", source="chat", runtime_id="llamacpp", num_ctx=4096)
    assert evictions == [1]
    assert bail.reservation == "réservée"
    assert ordo.etat()["evictions"] == 1
    ordo.liberer(bail)


def test_une_carte_pleine_sans_resident_evincable_refuse_en_le_disant():
    ordo, *_ = _ordo(occupee_gio=15.0)
    with pytest.raises(BailRefuse) as refus:
        ordo.accorder(model="m", source="chat", runtime_id="llamacpp")
    assert "réservation refusée" in str(refus.value)


def test_la_liberation_rend_la_capacite():
    ordo, gestionnaire, *_ = _ordo()
    bail = ordo.accorder(model="m", source="mission", runtime_id="ollama")
    assert bail.admitted
    ordo.liberer(bail)
    assert gestionnaire.get_current_allocations() == []
    assert ordo.etat()["actifs"] == []


def test_un_bail_distant_ne_touche_pas_la_carte():
    ordo, gestionnaire, *_ = _ordo(occupee_gio=15.9)
    bail = ordo.accorder(model="cloud/x", source="mission", runtime_id="openrouter")
    assert bail.reservation == "hors_carte"
    ordo.liberer(bail)


# ═══ 3 — plus aucun chemin ne démarre sans bail ══════════════════════

def test_le_filet_prend_un_bail_implicite_compte_par_source():
    """Un appel qui n'a pas déclaré de décision reçoit quand même un bail —
    et le compteur `implicites` dit lequel, pour qu'il se déclare."""
    async def scenario():
        async with sous_bail("m", num_ctx=4096, source="studio", runtime_id="ollama") as bail:
            assert bail is not None and bail.implicite
            assert el.get_execution_scheduler().etat()["actifs"]

    asyncio.run(scenario())
    etat = el.get_execution_scheduler().etat()
    assert etat["implicites"] == {"implicite:studio": 1}
    assert etat["actifs"] == []


def test_un_appel_porte_par_un_bail_explicite_n_en_prend_pas_un_second():
    """`RealTaskExecutor._run_coro` exécute sur une autre boucle : sans
    `porter`, le client de moteur ne verrait pas le bail de la mission et
    en prendrait un second — en conflit avec le premier si la fenêtre
    servie est calculée autrement."""
    ordo = el.get_execution_scheduler()
    explicite = ordo.accorder(model="m", source="mission", runtime_id="llamacpp",
                              num_ctx=4096)

    async def appel():
        async with sous_bail("m", num_ctx=999_999, source="llamacpp_client",
                             runtime_id="llamacpp") as bail:
            return bail

    vu = asyncio.run(porter(explicite, appel()))
    assert vu is explicite
    assert "implicites" in ordo.etat() and not ordo.etat()["implicites"]
    ordo.liberer(explicite)


def _passe_par_sous_bail(chemin: str, classe: str, methode: str) -> bool:
    arbre = ast.parse(io.open(RACINE / chemin, encoding="utf-8").read())
    cls = next(n for n in ast.walk(arbre) if isinstance(n, ast.ClassDef) and n.name == classe)
    fn = next(n for n in cls.body
              if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == methode)
    return any(isinstance(n, ast.AsyncWith) and "bail" in ast.unparse(n.items[0].context_expr)
               for n in ast.walk(fn))


@pytest.mark.parametrize("chemin,classe,methode", [
    ("backend/connectors/llamacpp_client.py", "LlamaCppClient", "chat_events"),
    ("backend/connectors/llamacpp_client.py", "LlamaCppClient", "rerank"),
    ("backend/connectors/ollama_client.py", "OllamaClient", "chat_events"),
])
def test_chaque_porte_de_moteur_passe_par_le_bail(chemin, classe, methode):
    """La propriété, pas un appel : si une porte d'inférence perdait son
    `async with …bail…`, un chemin pourrait de nouveau démarrer sans bail
    — et basculer llama-server sous une mission."""
    assert _passe_par_sous_bail(chemin, classe, methode), (
        f"{classe}.{methode} n'ouvre plus de bail")


def test_llamacpp_client_ouvre_un_bail_sur_le_serveur_partage(monkeypatch):
    from backend.connectors import llamacpp_client as lc
    from backend.connectors.ollama_client import StreamChunk

    vus = []

    async def faux(self, model, messages, **kw):
        vus.append(list(el.get_execution_scheduler().etat()["actifs"]))
        yield StreamChunk("content", "ok")

    monkeypatch.setattr(lc.LlamaCppClient, "_chat_events", faux)
    client = lc.LlamaCppClient()

    async def scenario():
        return [c async for c in client.chat_events("m", [], num_ctx=4096)]

    asyncio.run(scenario())
    assert vus and vus[0], "l'inférence a démarré sans bail actif"
    assert vus[0][0]["source"] == "implicite:llamacpp_client"


def test_le_dechargement_actif_epargne_un_modele_tenu(monkeypatch):
    """HOS-072 décharge « le plus gros autre modèle » pour faire de la
    place — sans regarder si une exécution l'utilise. Sous bail, non."""
    from backend.connectors import llamacpp_client as lc

    class _Profil:
        tag = "m"

    class _Manager:
        current_profile = _Profil()
        arrets = 0

        async def stop(self):
            self.arrets += 1

    manager = _Manager()
    monkeypatch.setattr(lc, "get_llamacpp_server_manager", lambda: manager)
    ordo = el.get_execution_scheduler()
    bail = ordo.accorder(model="m", source="mission", runtime_id="llamacpp")
    asyncio.run(lc.LlamaCppClient(manager=manager).unload_model("m"))
    assert manager.arrets == 0
    ordo.liberer(bail)
    asyncio.run(lc.LlamaCppClient(manager=manager).unload_model("m"))
    assert manager.arrets == 1


def test_un_tour_d_agent_s_execute_sous_un_bail_du_routeur(fake_ollama_client, models_config):
    """L'Assistant (`BaseAgent.respond_events`) démarrait sans rien retenir.
    Son bail porte la décision de `ModelRouter` telle quelle."""
    from backend.agents.hermes_prime import HermesPrimeAgent
    from backend.core.router import ModelRouter

    agent = HermesPrimeAgent(fake_ollama_client, ModelRouter(models_config), models_config)

    async def scenario():
        decision, flux = await agent.respond_events([{"role": "user", "content": "salut"}])
        pendant = []
        async for _ in flux:
            pendant.append(el.get_execution_scheduler().etat()["actifs"])
        return decision, pendant

    decision, pendant = asyncio.run(scenario())
    bail = pendant[0][0]
    assert bail["source"] == "agent:hermes_prime"
    assert bail["decideur"] == "ModelRouter"
    assert bail["model"] == decision.model
    assert el.get_execution_scheduler().etat()["actifs"] == [], "bail non rendu"


def test_le_prechauffage_ne_bascule_pas_sous_un_bail(fake_ollama_client, models_config):
    from backend.agents.hermes_prime import HermesPrimeAgent
    from backend.conversation.prechauffage import prechauffer
    from backend.core.router import ModelRouter

    agent = HermesPrimeAgent(fake_ollama_client, ModelRouter(models_config), models_config)
    ordo = el.get_execution_scheduler()
    bail = ordo.accorder(model="x", source="mission", runtime_id="llamacpp")
    resultat = asyncio.run(prechauffer(
        "écris une fonction python qui trie une liste de dictionnaires par date",
        agent=agent, laya=lambda _t: None))
    ordo.liberer(bail)
    assert resultat.action in ("refuse", "deja_charge")
    if resultat.action == "refuse":
        assert "mission" in resultat.raison or "ressources" in resultat.raison


# ═══ 4 — une seule empreinte, une seule vérité ═══════════════════════

def test_empreintes_par_tag_prend_le_pire_cas_quel_que_soit_l_ordre():
    roles = {
        "lourd": {"model": "t", "vram_gb": 2.0, "vram_gb_max": 4.3},
        "leger": {"model": "t", "vram_gb": 2.0},
    }
    assert empreintes_par_tag(roles) == {"t": 4.3}
    assert empreintes_par_tag(dict(reversed(list(roles.items())))) == {"t": 4.3}


def test_l_ordonnanceur_ne_lit_jamais_la_carte():
    """Composition, pas cinquième décideur (HOS-259) : la capacité reste à
    `ResourceManager`. Un appel direct à la carte ou à `can_allocate` ici
    serait une seconde vérité."""
    source = io.open(RACINE / "backend/runtime/execution_lease.py", encoding="utf-8").read()
    arbre = ast.parse(source)
    appels = {ast.unparse(n.func) for n in ast.walk(arbre) if isinstance(n, ast.Call)}
    interdits = [a for a in appels if any(m in a for m in (
        "get_gpu_info", "can_allocate", "places_disponibles", "reserve_resources",
        "occupation_physique", "select_model", "decision_for_role", "recommend"))]
    assert not interdits, interdits


def test_le_demarrage_branche_l_ordonnanceur_sur_le_gestionnaire_du_conteneur():
    gestionnaire = ResourceManager()
    ordo = el._configurer_ordonnanceur_reel(gestionnaire)
    assert el.get_execution_scheduler() is ordo
    assert ordo.resource_manager is gestionnaire


# ═══ 5 — un refus de marge ne casse pas le chat (mesuré le 2026-09-28) ═

def test_un_refus_de_reservation_est_servi_et_affiche_quand_on_le_demande():
    """Premier tour de chat réel sous bail : refusé, `14,21 Gio + 0,30 au
    repos → 91 % > 90 %`, alors que le modèle tient physiquement. Le chat
    tournait sans admission : il est servi, le refus reste visible, et la
    garde de bascule s'applique toujours. Depuis le 2026-12-27 seul un
    débordement est refusé : 14,0 + 2,5 Gio, au-delà de la carte."""
    ordo, gestionnaire, *_ = _ordo(occupee_gio=2.5)
    import time as _t
    debut = _t.monotonic()
    bail = ordo.accorder(model="m", source="agent:hermes_prime", runtime_id="llamacpp",
                         si_refus="servir")
    assert _t.monotonic() - debut < 0.2, "un chat servi de toute façon n'attend pas la carte"
    assert bail.reservation == "refusée_servie"
    assert gestionnaire.get_current_allocations() == []
    refus = ordo.etat()["refus"]
    assert refus and refus[0]["servi_quand_meme"] is True
    with pytest.raises(BailRefuse):
        ordo.accorder(model="autre", source="mission", runtime_id="llamacpp", attente_s=0.1)
    ordo.liberer(bail)


def test_une_mission_reste_fermee_sur_refus():
    ordo, *_ = _ordo(occupee_gio=2.5)
    with pytest.raises(BailRefuse):
        ordo.accorder(model="m", source="mission", runtime_id="llamacpp")
    assert ordo.etat()["actifs"] == []


def test_le_chat_n_est_pas_servi_sans_reservation_a_cote_de_la_voix():
    """`si_refus="servir"` suppose que le modèle tient : à côté d'Omni, un lourd déborderait sans erreur (D4)."""
    from types import SimpleNamespace

    from backend.runtime.execution_lease import BailRefuse, CanonicalExecutionScheduler
    from backend.runtime.model_runtime_broker import ModelAdmissionError

    class Refus:
        def lease_for_task(self, **k):
            d = SimpleNamespace(model=k["model"], num_ctx=k["num_ctx"], role="", reason="", task_type="")
            return SimpleNamespace(decision=d, runtime_id="llamacpp", served_context=None, reasoning_effort=None,
                                   reasoning_budget_tokens=None, ctk=None, ctv=None, device=None, flash_attn=None,
                                   gpu_layers=None, slots=None)

        def acquire(self, lease, resource_bytes=None):
            raise ModelAdmissionError("carte pleine")

    o = CanonicalExecutionScheduler(resource_manager=object(), empreinte_gb=lambda m: 14.0,
                                    resident=lambda: None, evincer=lambda: None)
    o._broker = Refus()
    o._actifs["voix"] = SimpleNamespace(source="jarvis_voix", runtime_id="llamacpp-voix", cle=("llamacpp-voix", "o", 1))
    import pytest

    with pytest.raises(BailRefuse):
        o.accorder(source="chat", model="lourd", num_ctx=8192, si_refus="servir", attente_s=0.0)


def test_la_carte_a_le_temps_de_se_vider_apres_un_changement_de_modele(monkeypatch):
    """2026-12-28, 18 h 33 : Qwen4 arrêté, 27B demandé deux secondes après, « 3,85 libres » : le compteur n'avait pas encore baissé.
    Une demande servie de toute façon n'essayait qu'une fois et partait sans réservation."""
    monkeypatch.setattr(CanonicalExecutionScheduler, "CARTE_QUI_SE_VIDE_S", 2.0)
    carte = _Carte(14.0)
    etat = {"resident": ("autre", 8192)}

    def _evincer():
        etat["resident"] = None
        threading.Timer(0.3, lambda: setattr(carte, "occupee", 0)).start()

    ordo = CanonicalExecutionScheduler(ResourceManager(gpu_monitor=carte), empreinte_gb=lambda _m: 14.0,
                                       resident=lambda: etat["resident"], evincer=_evincer, attente_s=0.3, sondage_s=0.05)
    bail = ordo.accorder(model="m", source="chat", runtime_id="llamacpp", num_ctx=4096, si_refus="servir")
    assert bail.reservation == "réservée"
