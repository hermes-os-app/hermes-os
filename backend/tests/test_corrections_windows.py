"""Les corrections d'une installation Windows réelle (RTX 3060 Ti 8 Go, 2026-12-28).

Deux familles : ce qu'elles réparent aussi sous Linux, et ce qui doit n'y rien changer.
"""
from __future__ import annotations

import asyncio
import http.server
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core.verrou_partage import VerrouPartage
from backend.ral.adapters.hermes_agent_acp import Tour
from backend.ral.adapters.sessions_de_mission import TTL_PREPAREE_S, SessionsDeMission
from backend.tests.test_sessions_de_mission import _ClientFactice, _registre

NT = SimpleNamespace(name="nt")


# ── Un verrou partagé entre deux boucles ────────────────────────────────────

def _dans_une_boucle(coro_fabrique) -> threading.Thread:
    t = threading.Thread(target=lambda: asyncio.run(coro_fabrique()), daemon=True)
    t.start()
    return t


def test_un_verrou_rendu_dans_une_boucle_reveille_celle_d_a_cote():
    """Le Dialogue ouvert pendant qu'un travail de l'Atelier démarrait endormait le travail pour toujours : avec `asyncio.Lock`, l'attente
    ne finissait qu'au prochain réveil fortuit de sa boucle."""
    verrou, pris, obtenu = VerrouPartage(), threading.Event(), []

    async def tenir():
        async with verrou:
            pris.set()
            await asyncio.sleep(0.2)

    async def attendre():
        async with verrou:
            obtenu.append(time.monotonic())

    a = _dans_une_boucle(tenir)
    assert pris.wait(2)
    depart = time.monotonic()
    b = _dans_une_boucle(attendre)
    a.join(3), b.join(3)
    assert obtenu and obtenu[0] - depart < 1.5
    assert not verrou.locked()


def test_une_attente_annulee_laisse_sa_place():
    async def scenario():
        verrou, ordre = VerrouPartage(), []

        async def passer(nom):
            async with verrou:
                ordre.append(nom)

        async with verrou:
            abandonne, suivant = asyncio.create_task(passer("abandonne")), asyncio.create_task(passer("suivant"))
            await asyncio.sleep(0)
            abandonne.cancel()
            await asyncio.sleep(0)
        await asyncio.wait_for(suivant, 2)
        return ordre, verrou.locked()

    assert asyncio.run(scenario()) == (["suivant"], False)


# ── Une conversation ouverte d'avance ne devient pas muette ─────────────────

def test_une_session_preparee_puis_purgee_rouvre_a_neuf():
    """L'agent n'enregistre pas une session vide : la reprendre par son identifiant rendait « refusal » à chaque question."""
    heure = [0.0]
    registre, clients = _registre(horloge=lambda: heure[0])

    async def scenario():
        await registre.preparer("conversation:c1", "/ws")
        heure[0] = TTL_PREPAREE_S + 1
        assert await registre.balayer() == 1
        return await registre.tour("conversation:c1", "/ws", "bonjour")

    asyncio.run(scenario())
    assert [c.reprises for c in clients] == [[""], [""]]


def test_une_session_qui_a_servi_se_reprend_toujours():
    heure = [0.0]
    registre, clients = _registre(horloge=lambda: heure[0])

    async def scenario():
        await registre.tour("conversation:c1", "/ws", "bonjour")
        heure[0] = 10 * 3600.0
        await registre.balayer()
        await registre.tour("conversation:c1", "/ws", "encore")

    asyncio.run(scenario())
    assert clients[1].reprises == ["s-1"]


def test_une_session_inconnue_de_l_agent_repart_une_seule_fois():
    clients: list[_ClientFactice] = []

    class Refuse(_ClientFactice):
        async def tour(self, texte, **kw):
            self.recus.append(texte)
            return Tour(texte="", stop="refusal")

    def fabrique(muets: int):
        def f():
            clients.append((Refuse if len(clients) < muets else _ClientFactice)())
            return clients[-1]
        return f

    r = asyncio.run(SessionsDeMission(fabrique=fabrique(1)).tour("conversation:c", "/ws", "bonjour"))
    assert (r[0] if isinstance(r, tuple) else r).texte == "fait" and len(clients) == 2 and clients[0].fermetures == 1
    clients.clear()
    asyncio.run(SessionsDeMission(fabrique=fabrique(9)).tour("conversation:c", "/ws", "bonjour"))
    assert len(clients) == 2, "un vrai refus ne se rejoue pas en boucle"


# ── Rappels, dates, essai d'une API, bail ───────────────────────────────────

@pytest.mark.parametrize("dit, minutes", [("rappelle-moi dans dix minutes", 10), ("dans deux heures", 120)])
def test_un_rappel_dans_dix_minutes_est_compris(dit, minutes):
    from datetime import datetime

    from backend.quotidien.rendez_vous import moment

    ecart = (datetime.fromisoformat(moment(dit)) - datetime.now()).total_seconds() / 60
    assert minutes - 1.5 <= ecart <= minutes + 1.5


def test_un_jour_seul_reste_refuse():
    from backend.quotidien.rendez_vous import moment

    with pytest.raises(Exception, match="heure"):
        moment("jeudi")


def test_une_conversation_de_minuit_et_demi_est_du_bon_jour(monkeypatch):
    from backend.knowledge.collecteurs import jour_local

    monkeypatch.setenv("TZ", "Europe/Paris")
    time.tzset()
    try:
        assert jour_local("2026-12-28T23:30:00Z") == "2026-12-29"
        assert jour_local("2026-12-28T12:00:00") == "2026-12-28"
        assert jour_local(None) == "" == jour_local("illisible")
    finally:
        monkeypatch.undo()
        time.tzset()


def test_une_notice_d_api_en_500_est_un_defaut(tmp_path):
    """`/docs` restait cassée sans avis : seule une réponse 200 de `openapi.json` était regardée."""
    from backend.factory import essai_reel

    with http.server.socketserver.TCPServer(("127.0.0.1", 0), None) as s:
        port = s.server_address[1]
    (tmp_path / "app.py").write_text(
        "import http.server\n"
        "class H(http.server.BaseHTTPRequestHandler):\n"
        "    def do_GET(self):\n"
        "        self.send_response(500 if 'openapi' in self.path else 200); self.end_headers()\n"
        f"http.server.HTTPServer(('127.0.0.1', {port}), H).serve_forever()\n")
    sonde = essai_reel._SONDE.replace(f"127.0.0.1:{essai_reel.PORT}", f"127.0.0.1:{port}").replace("/tmp/serveur.log", str(tmp_path / "s.log"))
    p = subprocess.run([sys.executable, "-c", sonde, json.dumps({"genre": "api", "argv": [sys.executable, "app.py"]})],
                       cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert "GET /openapi.json rend 500" in json.loads(p.stdout.split(essai_reel.MARQUE)[1])["defauts"]


def test_un_modele_absent_du_disque_ne_chasse_pas_celui_qui_tourne(monkeypatch):
    from backend.runtime import llamacpp_catalog
    from backend.runtime.execution_lease import BailRefuse
    from backend.tests.test_execution_lease import _ordo

    monkeypatch.setattr(llamacpp_catalog, "list_catalog_tags", lambda: ["absent", "la"])
    monkeypatch.setattr(llamacpp_catalog, "tags_sur_le_disque", lambda: ["la"])
    ordo, _, _, evictions = _ordo(resident=("autre", 4096), occupee_gio=9.0)
    with pytest.raises(BailRefuse, match="absent n'est pas installé"):
        ordo.accorder(model="absent", source="chat", runtime_id="llamacpp", num_ctx=4096)
    assert ordo.etat()["evictions"] == 0


# ── Studio ──────────────────────────────────────────────────────────────────

class _Pocket:
    dits: list[tuple[str, str]] = []

    def __init__(self, voix, *, famille):
        assert famille == "pocket"
        self.voix = voix

    def synthesize(self, texte, language="fr"):
        import io
        import wave

        self.dits.append((texte, language))
        tampon = io.BytesIO()
        with wave.open(tampon, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
            w.writeframes(b"\0\0" * 24000)
        return tampon.getvalue()


@pytest.fixture
def pocket(monkeypatch):
    from backend.voice import pocket_tts

    _Pocket.dits = []
    monkeypatch.setattr(pocket_tts, "PocketTtsLocal", _Pocket)
    monkeypatch.setattr(pocket_tts, "statut", lambda: ("non_verifie", ""))
    monkeypatch.setattr(pocket_tts, "langues", lambda: ["fr", "en"])
    monkeypatch.setattr(pocket_tts, "chemin_voix_toute_faite", lambda nom, langue="fr": Path("/x"))


def test_sans_drama_3_la_voix_du_chat_lit_la_voix_off(monkeypatch, tmp_path, pocket):
    from backend.studio import drama3, narration

    monkeypatch.setattr(drama3, "voix_connues", lambda: [])
    assert narration.voix_par_defaut() == "pocket/estelle"
    n = narration.synthetiser([("a", "[émue] Il est revenu."), ("b", "Seul."), ("c", "[soupir]")], str(tmp_path))
    assert [s.reussi for s in n.segments] == [True, True, False] and n.appareil == "cpu" and n.complete
    assert "[" not in _Pocket.dits[0][0]
    narration.synthetiser([("a", "He came back.")], str(tmp_path), voix="pocket/alba")
    assert _Pocket.dits[-1][1] == "en"


def test_avec_drama_3_rien_ne_change(monkeypatch, pocket):
    from backend.studio import drama3, narration

    monkeypatch.setattr(drama3, "voix_connues", lambda: [{"id": "drama/chaine", "nom": "Chaîne", "langue": "fr"}])
    assert narration.voix_connues() == [{"id": "drama/chaine", "nom": "Chaîne", "langue": "fr"}]
    assert narration.voix_par_defaut() == narration.VOIX_DEFAUT


def test_une_carte_de_16_go_reserve_toujours_autant():
    from backend.studio import arbitrage

    assert arbitrage.besoin_sur_cette_carte(9 * 2**30, 16 * 2**30) == 9 * 2**30
    assert arbitrage.besoin_sur_cette_carte(9 * 2**30, 0) == 9 * 2**30


# ── L'aperçu d'une application ──────────────────────────────────────────────

def test_l_apercu_garde_l_application_sous_son_adresse():
    from backend.factory import apercu

    racine = apercu.racine("fact_1", "app")
    assert apercu.adresse("/notes", racine) == f"{racine}/notes" == apercu.adresse("http://127.0.0.1:8000/notes", racine)
    for intacte in (f"{racine}/notes", "https://exemple.fr/x", "//cdn.exemple.fr/x", "notes"):
        assert apercu.adresse(intacte, racine) == intacte
    page = apercu.prete(b'<head></head><link href="/static/a.css"><a href="https://exemple.fr/">x</a><form action="/n">', "text/html", racine)
    assert f'href="{racine}/static/a.css"'.encode() in page and f'action="{racine}/n"'.encode() in page
    assert b'href="https://exemple.fr/"' in page
    assert apercu.prete(b'{"a": "/b"}', "application/json", racine) == b'{"a": "/b"}'


# ── Linux ne change pas ─────────────────────────────────────────────────────

def test_sous_linux_l_agent_garde_omarchy():
    from backend.conversation import contexte_du_tour, outils_du_tour

    amorce = contexte_du_tour._amorce_du_chat()
    assert "Hyprland, barre" in amorce and "tourne sous Windows" not in amorce
    assert any(o["function"]["name"].startswith("omarchy") for o in outils_du_tour._conversation_tools(None))


def test_sous_windows_l_agent_n_entend_pas_parler_d_omarchy(monkeypatch):
    from backend.conversation import contexte_du_tour, outils_du_tour

    monkeypatch.setattr(contexte_du_tour, "os", NT)
    monkeypatch.setattr(outils_du_tour, "os", NT)
    amorce = contexte_du_tour._amorce_du_chat()
    assert "tourne sous Windows" in amorce and "omarchy_layout" not in amorce
    assert not any(o["function"]["name"].startswith("omarchy") for o in outils_du_tour._conversation_tools(None))


def test_le_bureau_windows_ne_se_branche_que_sous_windows():
    """`lire_en_utf8` remplace le lancement de tous les programmes : sous Linux, il ne doit jamais être appelé."""
    source = Path("backend/main.py").read_text(encoding="utf-8")
    assert 'if os.name == "nt":' in source[:source.index("lire_en_utf8")].splitlines()[-2]
    assert subprocess.Popen.__init__.__module__ == "subprocess"


def test_aucun_exemple_de_chemin_windows_a_l_ecran():
    """Les deux systèmes partagent les écrans : un `C:\\Users` en exemple n'a de sens que sur l'un."""
    fautifs = [str(f) for f in Path("frontend/src").rglob("*.tsx") if ".test." not in f.name and "C:\\" in f.read_text(encoding="utf-8")]
    assert fautifs == []


# ── Ce que la mise en route Windows règle seule ─────────────────────────────

def _foyer(tmp_path: Path) -> Path:
    foyer = tmp_path / ".hermes"
    (foyer / "hermes-agent").mkdir(parents=True)
    (foyer / "hermes-agent" / "cli.py").write_text("")
    return foyer


def test_les_services_windows_trouvent_l_agent(tmp_path):
    from installer.liaison_windows import environnement_de_l_agent

    foyer = _foyer(tmp_path)
    attendu = {"HERMES_HOME": str(foyer), "HERMES_CHAT_HARNAIS": "1"}
    assert environnement_de_l_agent({}, tmp_path) == attendu
    assert environnement_de_l_agent({"HERMES_HOME": str(tmp_path / "disparu")}, tmp_path) == attendu
    # Un réglage qui mène à un agent, et un harnais éteint à la main, restent.
    assert environnement_de_l_agent({"HERMES_HOME": str(foyer), "HERMES_CHAT_HARNAIS": "0"}, tmp_path / "autre") == {}


def test_l_agent_recoit_les_outils_et_le_jeton_une_seule_fois(tmp_path):
    import yaml

    from installer.liaison_windows import relier_l_agent

    foyer = _foyer(tmp_path)
    (foyer / "config.yaml").write_text("model:\n  default: x", encoding="utf-8")
    (foyer / ".env").write_text("AUTRE=1", encoding="utf-8")
    assert len(relier_l_agent(foyer, "jeton-essai")) == 2
    conf = yaml.safe_load((foyer / "config.yaml").read_text(encoding="utf-8"))
    assert conf["model"] == {"default": "x"} and conf["mcp_servers"]["hermes-ollama"]["timeout"] == 500
    assert (foyer / ".env").read_text(encoding="utf-8") == "AUTRE=1\nHERMES_OS_API_TOKEN=jeton-essai\n"
    avant = (foyer / "config.yaml").read_bytes()
    assert relier_l_agent(foyer, "autre") == [] and (foyer / "config.yaml").read_bytes() == avant


@pytest.mark.parametrize("ecrit, garde", [("120", "500"), ("300", "300")])
def test_un_delai_choisi_reste_celui_de_l_exemple_s_allonge(tmp_path, ecrit, garde):
    from installer.liaison_windows import relier_l_agent

    foyer = _foyer(tmp_path)
    (foyer / ".env").write_text("HERMES_OS_API_TOKEN=x\n")
    (foyer / "config.yaml").write_text(f"mcp_servers:\n  hermes-ollama:\n    url: x\n    timeout: {ecrit}\n    connect_timeout: 60\n")
    relier_l_agent(foyer, "x")
    assert f"    timeout: {garde}\n    connect_timeout: 60\n" in (foyer / "config.yaml").read_text()


def test_le_python_du_studio_n_est_complete_que_par_la_meme_version(tmp_path):
    from installer.liaison_windows import completer_le_studio

    notre, sien = tmp_path / "python", tmp_path / "python_embeded"
    for d in (notre / "include", notre / "libs", sien):
        d.mkdir(parents=True)
    (notre / "include" / "Python.h").write_text(""), (notre / "libs" / "python313.lib").write_text("")
    (notre / "python313.dll").write_text(""), (sien / "python.exe").write_text(""), (sien / "python312.dll").write_text("")
    assert completer_le_studio(sien / "python.exe", notre) is False and not (sien / "Include").exists()
    (sien / "python312.dll").rename(sien / "python313.dll")
    assert completer_le_studio(sien / "python.exe", notre) is True and (sien / "Include" / "Python.h").is_file()
    assert completer_le_studio(sien / "python.exe", notre) is False


@pytest.mark.parametrize("systeme, present, attendu", [("Windows", False, True), ("Windows", True, False), ("Linux", False, False)])
def test_ollama_absent_n_est_plus_attendu_sous_windows(tmp_path, monkeypatch, systeme, present, attendu):
    from backend.tests.test_installeur import Faux, _ex
    from installer import etapes

    monkeypatch.setattr(etapes, "ollama_present", lambda: present)
    monkeypatch.setattr(etapes, "environnement_des_lanceurs", lambda: tmp_path / "environment")
    ex = _ex(tmp_path, Faux(), systeme=systeme)
    etapes.configuration(ex, None)
    assert ("OLLAMA_FALLBACK=false" in (ex.racine / ".env").read_text(encoding="utf-8")) is attendu


def test_la_mise_en_route_relie_l_agent_apres_l_avoir_installe():
    source = Path("installer/paquet.py").read_text(encoding="utf-8")
    assert source.index("    installer_agent(ex)\n") < source.index("    liaison_windows.relier(ex)\n")


# ── Le troisième envoi, après la première mise à jour reçue (2026-12-29) ────

async def test_une_demande_annulee_ne_jette_pas_le_chargement_en_route(tmp_path):
    """Reposer sa question par impatience coupait le chargement : il repartait de zéro, une minute de plus."""
    from backend.runtime.llamacpp_server import LlamaServerManager

    m, charges, prets = LlamaServerManager.__new__(LlamaServerManager), [], asyncio.Event()
    m._chargements, m._sans_attente, m._lock, m._process, m._profile = set(), {}, VerrouPartage(), None, None

    async def demarrer(profil):
        charges.append(profil)
        await prets.wait()
        m._profile = profil

    async def arreter(*_a):
        m._profile = None

    m._start_locked, m._stop_locked, m._alive = demarrer, arreter, lambda: m._profile is not None
    premiere = asyncio.create_task(m.ensure("gros"))
    await asyncio.sleep(0.01)
    premiere.cancel()
    with pytest.raises(asyncio.CancelledError):
        await premiere
    seconde = asyncio.create_task(m.ensure("gros"))
    await asyncio.sleep(0.01)
    prets.set()
    assert await seconde is False and charges == ["gros"], "la seconde demande trouve le modèle chargé par la première"

    # Un autre modèle, lui, n'attend pas la fin d'un chargement que plus personne ne veut.
    prets.clear()
    abandonnee = asyncio.create_task(m.ensure("autre"))
    await asyncio.sleep(0.01)
    abandonnee.cancel()
    await asyncio.gather(abandonnee, return_exceptions=True)
    await asyncio.wait_for(m.stop(), 2)
    assert m._profile is None and not m._sans_attente and not m._chargements


async def test_le_mot_de_passe_copie_chez_google_perd_ses_espaces(monkeypatch):
    from backend.quotidien import courriels

    recus = []

    def ouvrir(c):
        recus.append(c["secret"])
        return SimpleNamespace(logout=lambda: None)

    async def rien(**_k):
        return {}

    monkeypatch.setattr(courriels, "_ouvrir", ouvrir)
    monkeypatch.setattr(courriels.connexions, "ecrire", lambda *_a: None)
    monkeypatch.setattr(courriels, "lire", rien)
    await courriels.relier("a@gmail.com", " abcd\u00a0efgh\u00a0ijkl\u00a0mnop ")
    await courriels.relier("a@gmail.com", "mon vrai mot de passe")
    assert recus == ["abcdefghijklmnop", "mon vrai mot de passe"]


def test_un_accent_dans_le_mot_de_passe_est_un_refus_pas_un_plantage(monkeypatch):
    from backend.quotidien import courriels

    class Boite:
        def __init__(self, *_a, **_k): pass
        def login(self, _i, secret): secret.encode("ascii")
        def shutdown(self): pass

    monkeypatch.setattr(courriels.imaplib, "IMAP4_SSL", Boite)
    with pytest.raises(courriels.ConnexionRefusee, match="accès refusé"):
        courriels._ouvrir({"identifiant": "a", "secret": "é", "serveur": "imap.exemple.fr", "port": 993})


def test_sans_base_de_fuseaux_l_heure_d_un_autre_pays_reste_juste(monkeypatch):
    from backend.quotidien import ics

    def absente(_nom):
        raise ics.ZoneInfoNotFoundError

    monkeypatch.setattr(ics, "ZoneInfo", absente)
    moment, _ = ics._moment("20261229T100000", {"TZID": "America/New_York"})
    assert moment.utcoffset().total_seconds() == -5 * 3600


def test_ruff_se_trouve_avec_l_extension_de_windows(monkeypatch):
    from backend.factory import analyse_statique as a

    monkeypatch.setattr(a.shutil, "which", lambda nom, path=None: f"{path}/ruff.exe" if path else None)
    assert a._ruff().endswith("ruff.exe")


def test_la_fiche_des_cartes_de_8_go_borne_la_reflexion():
    import yaml

    fiche = yaml.safe_load((Path(__file__).parents[2] / "config" / "models.yaml").read_text(encoding="utf-8"))["llamacpp"]["qwen4-35b-a3b-compact-8go"]
    assert fiche["reflexion"]["agent"]["budget"] and fiche["reflexion"]["direct"]["budget"], "sans borne, la réflexion va au bout de la fenêtre"


def test_docker_eteint_ne_remplit_pas_le_journal(monkeypatch, caplog):
    from backend.runtime import proxy_sortie as p

    monkeypatch.setattr(p.shutil, "which", lambda _n: "/usr/bin/docker")
    monkeypatch.setattr(p, "_ecrire_liste", lambda: None)
    monkeypatch.setattr(p, "etat", lambda: {"demon": False, "reseau": False, "reseau_interne": False, "proxy": False, "reseaux_du_proxy": [], "pret": False})
    monkeypatch.setattr(p, "_docker", lambda *a: pytest.fail(f"docker {a} alors que le démon est éteint"))
    assert p.assurer()["pret"] is False and not caplog.records


@pytest.mark.parametrize("lignes,attendu", [([["python", "-m", "hermes_cli.main", "C:/x/hermes-agent"]], True), ([["notepad.exe"], None], False)])
def test_sans_proc_les_agents_vivants_se_lisent_autrement(monkeypatch, lignes, attendu):
    import psutil

    from backend.runtime import terminaux_docker as t

    monkeypatch.setattr(Path, "is_dir", lambda self: False)
    monkeypatch.setattr(psutil, "process_iter", lambda _a: [SimpleNamespace(info={"cmdline": x}) for x in lignes])
    assert t.agent_hors_session_vivant() is attendu
