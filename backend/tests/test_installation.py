"""L'installation de bout en bout : un modèle pour chaque carte, une file qui reprend, et « Prêt » seulement sur preuve (2026-12-25)."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from dataclasses import replace
from pathlib import Path

import pytest

from backend.installation import carte, essais, principal, registre, service
from backend.installation.commandes import AttenteRedemarrage, AttenteUtilisateur, InstallationEchouee, executer
from backend.runtime import paliers
from backend.runtime.resources.materiel import AMD, NVIDIA


def _poste(vram: str, constructeur=NVIDIA, ram=32.0, systeme="Windows", modele="carte"):
    p = next(p for p in paliers.PALIERS if p.cle == vram)
    m = paliers.sur_le_papier(p, ram, constructeur)
    return replace(m, systeme=systeme, cartes=tuple(replace(c, modele=modele) for c in m.cartes))


@pytest.mark.parametrize("vram, constructeur, ram, attendu", [
    ("8", NVIDIA, 32.0, principal.QWEN4), ("12", NVIDIA, 32.0, principal.QWEN4), ("16", NVIDIA, 16.0, "bonsai2.5-27b-mtp-196k"),
    ("12", AMD, 32.0, "bonsai2.5-27b-jarvis"), ("8", AMD, 32.0, "bonsai2.5-27b-partage-64k"),
    ("8", NVIDIA, 16.0, "bonsai2.5-27b-partage-64k"), ("cpu", NVIDIA, 32.0, ""),
    ("24", NVIDIA, 32.0, "qwen4-35b-a3b-balanced-24go"), ("32", NVIDIA, 64.0, "qwen4-35b-a3b-ultra-32go"),
    ("48", NVIDIA, 64.0, "nemochonk-95b-a7b-ultra-48go"), ("96", NVIDIA, 128.0, "nemochonk-95b-a7b-ultra-48go"),
    ("24", AMD, 64.0, "bonsai2.5-27b-mtp-196k")])
def test_chaque_carte_a_son_modele_ou_une_raison(vram, constructeur, ram, attendu):
    """Avant, une RTX de 8 Go sortait de l'installation sans aucun modèle pour Dialogue ni pour l'Atelier."""
    tag, raison = principal.choisir(_poste(vram, constructeur, ram))
    assert tag == attendu and bool(raison) is (not attendu)


@pytest.mark.parametrize("systeme", ["Windows", "Linux"])
def test_une_radeon_connue_de_strata_a_le_meme_modele_qu_une_nvidia(systeme):
    for vram in ("8", "24", "48"):
        amd, nvidia = (_poste(vram, c, 64.0, systeme, m) for c, m in ((AMD, "AMD Radeon RX 7900 XTX"), (NVIDIA, "RTX")))
        assert principal.choisir(amd) == principal.choisir(nvidia)


def test_un_modele_deja_recu_et_qui_tient_n_est_pas_remplace_par_un_plus_gros():
    """Sans cela, une mise à jour ferait dire « modèle principal absent » à qui a déjà le sien, et recevoir 38 Go de plus."""
    poste = _poste("24", NVIDIA, 64.0)
    assert principal.choisir(poste, sur_le_disque=frozenset({principal.QWEN4}))[0] == principal.QWEN4
    assert principal.choisir(poste, sur_le_disque=frozenset({"nemochonk-95b-a7b-ultra-48go"}))[0] == "qwen4-35b-a3b-balanced-24go"


def test_le_modele_principal_prend_les_roles_vides_et_eux_seuls(monkeypatch):
    donnes = {}
    monkeypatch.setattr("backend.core.config.load_models_config", lambda: {"roles": {
        "standard": {"model": "absent"}, "code": {"model": "deja-la"}, "ocr": {"model": "absent"},
        "resume_fond": {"model": "absent", "resident_service": True}}})
    monkeypatch.setattr("backend.runtime.llamacpp_catalog.tags_sur_le_disque", lambda: ["deja-la", "nouveau"])
    monkeypatch.setattr("backend.runtime.role_overrides.assigner", lambda r, t: donnes.update({r: t}))
    assert principal.donner_les_roles("nouveau") == ["standard"] and donnes == {"standard": "nouveau"}


@pytest.fixture
def file(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "fichier", lambda: tmp_path / "installation.json")
    monkeypatch.setattr(service, "_fil", None)
    service._courant.clear()
    service._arret.clear()
    faits, la = [], set()

    def element(id_, *, essai=True, installer=None, **k):
        def poser(noter, avancer):
            faits.append(id_)
            avancer(1, 2)
            la.add(id_)

        async def ok(noter):
            faits.append(f"essai {id_}")
            return "preuve"

        return registre.Element(id_, id_.title(), "servir", "outil", present=lambda: id_ in la, installer=installer or poser,
                                essai=ok if essai else None, **k)

    liste: list = []
    monkeypatch.setattr(registre, "elements", lambda: list(liste))
    monkeypatch.setattr(registre, "LOTS", {"essentiel": ("principal", "agent")})
    yield element, liste, faits, la
    if service._fil:
        service._fil.join(5)


def _attendre():
    service._fil.join(10)
    assert not service._fil.is_alive()
    return {l["id"]: l for l in service.vue()["elements"]}


def test_pret_veut_dire_essaye(file):
    element, liste, faits, la = file
    liste += [element("principal"), element("agent")]
    la.update({"principal", "agent"})
    assert service.vue()["pret"] is False, "présent sur le disque n'est pas prêt"
    assert all(l["present"] for l in service.vue()["elements"]), "l'écran ne propose pas d'installer ce qui est déjà là"
    service.demander([], lot="essentiel")
    lignes = _attendre()
    assert [l["etat"] for l in lignes.values()] == ["pret", "pret"] and service.vue()["pret"] is True
    assert faits == ["principal", "essai principal", "essai agent"], "le principal repasse toujours : il distribue les rôles"


def test_un_echec_se_dit_sur_sa_ligne_et_n_arrete_pas_les_suivants(file):
    element, liste, faits, la = file

    def casse(noter, avancer):
        raise InstallationEchouee("plus de place")

    def geste(noter, avancer):
        raise AttenteUtilisateur("redémarre Windows")

    liste += [element("a", installer=casse), element("b", installer=geste), element("menteur", installer=lambda n, a: None), element("c")]
    service.demander(["a", "b", "menteur", "c"])
    lignes = _attendre()
    assert (lignes["a"]["etat"], lignes["a"]["detail"]) == ("echec", "plus de place")
    assert (lignes["b"]["etat"], lignes["b"]["detail"]) == ("attente", "redémarre Windows")
    assert lignes["menteur"]["etat"] == "echec" and "introuvable" in lignes["menteur"]["detail"]
    assert lignes["c"]["etat"] == "pret"


def test_la_file_laissee_par_un_arret_reprend(file):
    element, liste, faits, la = file
    liste.append(element("a"))
    service.fichier().write_text(json.dumps({"file": ["a", "inconnu"]}))
    service.demarrer()
    assert _attendre()["a"]["etat"] == "pret" and service.lire()["file"] == []


def test_le_choix_fait_dans_l_installeur_part_au_premier_demarrage(file, monkeypatch, tmp_path):
    from installer import paquet

    element, liste, faits, la = file
    liste += [element("principal"), element("agent", impossible="pas de carte")]
    (tmp_path / "config").mkdir()
    monkeypatch.setattr(paquet.etapes, "dossier_donnees", lambda: tmp_path)
    monkeypatch.setattr(service, "fichier", lambda: tmp_path / "config" / "installation.json")
    paquet.retenir_le_choix("essentiel")
    service.demarrer()
    lignes = _attendre()
    assert lignes["principal"]["etat"] == "pret" and lignes["agent"]["etat"] == "impossible" and "agent" not in faits
    assert service.lire()["lot"] == "essentiel" and "lot_demande" not in service.lire()


def test_arreter_garde_ce_qui_est_recu(file):
    element, liste, faits, la = file

    def long(noter, avancer):
        for i in range(200):
            avancer(i, 200)
            time.sleep(0.02)

    liste += [element("a", installer=long), element("b")]
    service.demander(["a", "b"])
    time.sleep(0.2)
    v = service.vue()
    assert v["courant"]["id"] == "a" and v["courant"]["total"] == 200
    service.arreter()
    lignes = _attendre()
    assert lignes["a"]["etat"] == "attente" and "reprendra" in lignes["a"]["detail"] and lignes["b"]["etat"] == "absent"


def test_une_licence_a_condition_se_confirme_et_n_entre_dans_aucun_lot(file, monkeypatch):
    element, liste, faits, la = file
    liste.append(element("video", condition="Je confirme"))
    with pytest.raises(ValueError, match="Je confirme"):
        service.demander(["video"])
    assert faits == []
    service.demander(["video"], conditions=("video",))
    assert _attendre()["video"]["etat"] == "pret"
    accord = service.lire()["accords"]["video"]
    assert accord["texte"] == "Je confirme" and accord["le"] > 0, "ce qui a été lu, et quand"
    monkeypatch.undo()
    texte = next(e.condition for e in registre.elements() if e.id == "studio-video")
    assert "vidéos qu'il crée" in texte and "avoir le droit" not in texte, "un Européen ne doit pas devoir affirmer un droit qu'il n'a pas"
    a_condition = {e.id for e in registre.elements() if e.condition}
    assert a_condition == {"studio-video"} and not a_condition & {i for lot in registre.LOTS.values() for i in lot}


def test_les_lots_ne_nomment_que_des_elements_qui_existent():
    ids = {e.id for e in registre.elements()}
    assert {i for lot in registre.LOTS.values() for i in lot} | set(registre.PREUVES) <= ids


def test_un_programme_qui_echoue_rend_ses_dernieres_lignes():
    import sys

    lignes = []
    with pytest.raises(InstallationEchouee, match="raison finale"):
        executer([sys.executable, "-c", "print('début'); print('raison finale'); raise SystemExit(4)"], lignes.append)
    assert lignes == ["début", "raison finale"]


def test_la_carte_ne_touche_pas_au_coffre(tmp_path, monkeypatch):
    coffre, sortie = tmp_path / "coffre", tmp_path / "donnees"
    coffre.mkdir()
    (coffre / "note.md").write_text("x")
    appels = []

    def faux(cmd, *, cwd, env, **k):
        appels.append(cmd[1])
        if cmd[1] == "update":
            (Path(env["GRAPHIFY_OUT"]) / "graph.json").write_text("{}")
        return subprocess.CompletedProcess(cmd, 0, "trouvé", "")

    monkeypatch.setattr(carte, "programme", lambda: Path("graphify"))
    monkeypatch.setattr(carte, "_sortie", lambda nom: sortie / nom)
    monkeypatch.setattr(carte, "cibles", lambda: {"coffre": coffre})
    monkeypatch.setattr(carte.subprocess, "run", faux)
    assert carte.chercher("budget")["reponse"] == "trouvé"
    carte.chercher("budget")
    assert appels == ["update", "query", "query"], "une carte fraîche ne se refait pas"
    assert [p.name for p in coffre.iterdir()] == ["note.md"]
    with pytest.raises(KeyError):
        carte.chercher("x", "../ailleurs")


def test_telegram_se_regle_aussi_sous_windows(tmp_path, monkeypatch):
    """Windows rend 666 pour tout fichier : la règle `chmod 600` y refusait chaque réglage."""
    from backend.services import telegram

    f = tmp_path / "t.json"
    f.write_text('{"token": "1:a", "chat_id": 2}')
    f.chmod(0o666)
    assert telegram.config(f)[0] is None
    monkeypatch.setattr(telegram.os, "name", "nt")
    assert telegram.config(f)[0]["chat_id"] == 2


def test_la_mission_libere_la_carte_quel_que_soit_le_modele_qui_la_tient(monkeypatch):
    """L'essai de la vision venait d'en charger un autre que `tag` : deux modèles ne tiennent pas, la mission échouait (2026-12-25)."""
    from types import SimpleNamespace

    from backend.installation import commandes

    serveur = SimpleNamespace(current_profile=SimpleNamespace(tag="vision"))
    decharges, lances = [], []

    class Client:
        async def unload_model(self, tag):
            decharges.append(tag)
            serveur.current_profile = None

        async def aclose(self):
            pass

    monkeypatch.setattr("backend.connectors.llamacpp_client.LlamaCppClient", Client)
    monkeypatch.setattr("backend.runtime.llamacpp_server.get_llamacpp_server_manager", lambda: serveur)
    monkeypatch.setattr(commandes, "executer", lambda c, noter, **k: lances.append(serveur.current_profile))
    monkeypatch.setattr("backend.model_intelligence.agentic_probe.measured_success_for", lambda tag: True)
    asyncio.run(essais.mission("principal"))
    assert decharges == ["vision"] and lances == [None]


def test_un_essai_attend_que_le_relais_ouvre_le_port(monkeypatch):
    """Le téléchargement finit en 7 s, le relais Windows ouvre le port jusqu'à 20 s plus tard : l'essai échouait (2026-12-25)."""
    import httpx

    appels = []

    async def poster(self, url, json):
        appels.append(url)
        if len(appels) < 3:
            raise httpx.ConnectError("fermé")
        return httpx.Response(200, json={"ok": True}, request=httpx.Request("POST", url))

    async def vite(_s):
        pass

    monkeypatch.setattr(httpx.AsyncClient, "post", poster)
    monkeypatch.setattr(essais.asyncio, "sleep", vite)
    assert asyncio.run(essais._poster(1, "/x", {})) == {"ok": True} and len(appels) == 3
    monkeypatch.setattr(essais, "OUVERTURE_S", -1.0)
    appels.clear()
    with pytest.raises(InstallationEchouee, match="n'écoute pas"):
        asyncio.run(essais._poster(1, "/x", {}))


@pytest.mark.skipif(os.name == "nt", reason="les droits d'une prise de Linux")
@pytest.mark.parametrize("la, prise, gestion, attendu", [
    (False, False, "apt", "sudo apt install docker.io && sudo systemctl enable --now docker"), (False, False, "pacman", "pacman -S --needed docker &&"),
    (False, False, "", "docs.docker.com"), (True, True, "apt", "n'a pas le droit"), (True, False, "apt", "Docker est arrêté")])
def test_docker_absent_interdit_ou_arrete_a_chacun_sa_commande(monkeypatch, tmp_path, la, prise, gestion, attendu):
    """Un Linux neuf sans Docker lisait « lance Docker sur cette machine » (2026-12-31)."""
    import installer.systeme

    monkeypatch.setattr("shutil.which", lambda nom: "/usr/bin/docker" if la else None)
    monkeypatch.setattr(installer.systeme, "gestionnaire", lambda: gestion)
    chemin = tmp_path / "docker.sock"
    if prise:
        chemin.touch()
        monkeypatch.setattr(registre.os, "access", lambda *a: False)
    assert attendu in registre._manque_a_docker_linux(chemin)


def test_le_modele_de_base_deja_la_est_quand_meme_donne_au_chat(file):
    """LFM3 arrivé avec « Résumé » : la base se disait prête, et le chat réclamait encore Bonsai (Linux neuf, 2026-12-31)."""
    element, liste, faits, la = file
    liste += [element("base")]
    la.add("base")
    service.demander(["base"])
    _attendre()
    assert faits == ["base", "essai base"]


def test_apres_un_redemarrage_du_pc_la_suite_reprend_seule(file):
    """Docker posé demande un redémarrage : personne ne revenait cliquer « Réessayer ». Relancer Hermes OS seul ne compte pas."""
    attente = {"resultats": {"docker": {"ok": None, "le": 100.0, "apres_redemarrage": True}, "obsidian": {"ok": None, "le": 100.0},
                             "agent": {"ok": True, "le": 100.0, "apres_redemarrage": True}}}
    assert service._a_reprendre_apres_redemarrage(attente, allume_le=200.0) == ["docker"]
    assert service._a_reprendre_apres_redemarrage(attente, allume_le=50.0) == []


def test_sans_docker_l_agent_attend_au_lieu_d_echouer(monkeypatch):
    monkeypatch.setattr(registre.principal, "present", lambda tag: True)
    monkeypatch.setattr(registre, "_docker", lambda *a, **k: 1)
    monkeypatch.setattr(essais, "mission", lambda *a: pytest.fail("mission lancée sans Docker"))
    with pytest.raises(AttenteUtilisateur, match="demande Docker"):
        asyncio.run(registre._essai_agent("principal", lambda m: None))


@pytest.mark.parametrize("lignes, attendu", [(["redemarrer|wsl", "redemarrer|docker"], "redémarre Windows"), (["ok|wsl", "echec|docker|code 4"], "code 4"), ([], "accord")])
def test_ce_que_rendent_les_outils_de_windows(monkeypatch, tmp_path, lignes, attendu):
    """WSL manquait, Docker s'ouvrait et n'arrivait jamais à « Engine running », sans un mot (2026-12-28)."""
    import re

    from installer import windows

    monkeypatch.setattr(registre, "_docker_desktop", lambda: tmp_path / "absent.exe")
    monkeypatch.setattr(registre.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, b"", b""))
    monkeypatch.setattr(windows, "commande_powershell", lambda script: [script])

    def poser(commande, noter):
        assert "-Verb RunAs" in commande[0]
        if lignes:
            Path(re.search(r'-Sortie "([^"]+)"', commande[0])[1]).write_text("\n".join(lignes), encoding="utf-8-sig")

    monkeypatch.setattr(registre, "executer", poser)
    with pytest.raises((AttenteUtilisateur, InstallationEchouee), match=attendu):
        registre._outils_windows(lambda m: None)


@pytest.mark.parametrize("service, windows_attend, machine_virtuelle, attendu", [
    (1060, False, "1", "redémarre Windows"),  # Windows neuf : le service de la machine virtuelle n'existe pas encore
    (0, True, "1", "redémarre Windows"),  # Hyper-V servait déjà : le service existe d'avance, seul Windows sait qu'il attend
    (0, False, "1", "")])
def test_docker_pose_attend_le_redemarrage_au_lieu_de_demarrer(monkeypatch, tmp_path, service, windows_attend, machine_virtuelle, attendu):
    """WSL se dit prêt dès qu'il est posé : Docker était lancé, attendu cinq minutes, puis abandonné pour de bon (2027-01-01)."""
    bureau = tmp_path / "Docker Desktop.exe"
    bureau.touch()
    monkeypatch.setattr(registre, "_docker_desktop", lambda: bureau)

    def faux(mots, **k):
        code = {"sc.exe": service, "reg.exe": 0 if windows_attend else 1}.get(mots[0], 0)
        return subprocess.CompletedProcess(mots, code, (machine_virtuelle if "VirtualMachinePlatform" in mots[-1] else "True").encode(), b"")

    monkeypatch.setattr(registre.subprocess, "run", faux)
    monkeypatch.setattr(registre, "executer", lambda *a, **k: pytest.fail("WSL et Docker sont déjà posés : rien à redemander à Windows"))
    if not attendu:
        return registre._outils_windows(lambda m: None)
    with pytest.raises(AttenteRedemarrage, match=attendu):
        registre._outils_windows(lambda m: None)


def test_sans_modele_l_agent_n_est_jamais_dit_pret():
    with pytest.raises(AttenteUtilisateur, match="modèle principal"):
        asyncio.run(registre._agent_sans_modele(lambda m: None))


def test_l_agent_pose_avant_le_modele_attend_au_lieu_d_echouer(monkeypatch):
    """Dans un Linux neuf, un agent qui marchait était dit « en échec » faute de modèle (2026-12-31)."""
    monkeypatch.setattr(registre.principal, "present", lambda tag: False)
    monkeypatch.setattr(essais, "mission", lambda *a: pytest.fail("mission lancée sans modèle"))
    with pytest.raises(AttenteUtilisateur, match="installe-le, puis réessaie"):
        asyncio.run(registre._essai_agent("principal", lambda m: None))


def test_une_mission_qui_n_est_pas_partie_dit_la_raison_de_l_agent(monkeypatch):
    """Trois essais empêchés par les droits de `~/.hermes` devenaient « l'agent n'a pas réussi à écrire le fichier » (2026-12-31)."""
    from types import SimpleNamespace

    from backend.installation import commandes
    from backend.model_intelligence import agentic_probe

    sortie = ("Query: x\nHermes couldn't start the model connection: Gateway inaccessible: \nunsafe_control_permissions (mode 0777).\n"
              "Your message was not sent. Run `hermes doctor`")
    raison = agentic_probe._pourquoi_pas_demarre(sortie)
    assert raison == "Gateway inaccessible: unsafe_control_permissions (mode 0777)" and not agentic_probe._pourquoi_pas_demarre("fait")
    monkeypatch.setattr("backend.runtime.llamacpp_server.get_llamacpp_server_manager", lambda: SimpleNamespace(current_profile=None))
    monkeypatch.setattr(agentic_probe, "measured_success_for", lambda tag: None)
    monkeypatch.setattr(commandes, "executer", lambda c, noter, **k: [noter(
        f"essai {n}/3 : sonde impossible (RuntimeError: l'agent n'a pas démarré ({raison}) : rien n'est mesuré)") for n in (1, 2, 3)])
    with pytest.raises(InstallationEchouee, match="n'a pas pu partir : l'agent n'a pas démarré .*0777"):
        asyncio.run(essais.mission("principal"))


def test_la_voix_s_essaie_quand_les_deux_sont_la(file, monkeypatch):
    """Dans l'offre complète, l'écoute s'installe d'abord : son essai cherchait la voix pas encore téléchargée (2026-12-25)."""
    from installer import petits_modeles as pm

    monkeypatch.setattr(pm, "present", lambda p: False)
    with pytest.raises(AttenteUtilisateur, match="Pocket TTS"):
        asyncio.run(registre._essai_voix("parole"))
    element, liste, _, _ = file
    liste += [element("ecoute"), element("parole")]
    service.demander(["parole"])
    lignes = _attendre()
    assert lignes["parole"]["etat"] == "pret" and service.lire()["resultats"]["ecoute"]["ok"] is True


@pytest.mark.skipif(os.name == "nt", reason="sous Windows, le Studio est celui que Hermes OS installe")
def test_un_comfyui_deja_relie_n_est_pas_impossible(monkeypatch, tmp_path):
    """2026-12-31 : sur une carte AMD, la Garde disait le Studio « impossible » pendant qu'il fabriquait des images."""
    monkeypatch.setenv("HERMES_COMFYUI_ROOT", str(tmp_path))
    (tmp_path / "models/diffusion_models").mkdir(parents=True)
    (tmp_path / "main.py").touch()
    (tmp_path / "models/diffusion_models/put_diffusion_model_files_here").touch()
    assert not registre._studio_present(False)
    (tmp_path / "models/diffusion_models/image.safetensors").touch()
    assert registre._studio_present(False) and not registre._studio_present(True)
    (tmp_path / "models/vae").mkdir()
    (tmp_path / "models/vae/minimax_h3_video_vae_fp16.safetensors").touch()
    assert registre._studio_present(True)


def test_un_modele_jamais_essaye_le_dit_avant_ses_dizaines_de_go():
    assert "encore essayé" in principal.memoire("qwen4-35b-a3b-balanced-24go") and "20 Go" in principal.memoire("qwen4-35b-a3b-balanced-24go")
    assert principal.memoire(principal.QWEN4) == "la carte graphique, et 18 Go de mémoire"
    assert "Mistral" in principal.licence("nemochonk-95b-a7b-ultra-48go")


def _systemd(monkeypatch, *, ouvert: bool):
    """Un systemd de papier : ce que l'installation lui demande, sans toucher au vrai."""
    from backend.runtime import veille

    demandes, etat = [], {"ouvert": ouvert}
    monkeypatch.setattr(registre.sys, "platform", "linux")
    monkeypatch.setattr(veille, "a_la_demande", lambda port: etat["ouvert"])

    def executer(commande, noter, **_):
        demandes.append(" ".join(commande[2:]))
        etat["ouvert"] = "enable" in commande

    monkeypatch.setattr(registre, "executer", executer)
    return demandes


def test_un_petit_modele_essaye_a_son_port_ouvert(monkeypatch):
    """Ubuntu neuf, 2027-01-01 : Granite était sur le disque, sa socket éteinte, et l'écran disait « en échec ». Rien ne l'allumait, sauf un
    préréglage choisi à la main sur la machine de l'opérateur."""
    demandes = _systemd(monkeypatch, ouvert=False)

    async def essai():
        assert demandes == ["enable --now hermes-os-embedding.socket"], "le port s'ouvre avant l'essai"
        return "ok"

    assert asyncio.run(registre._reveille("embedding", lambda m: None, essai)) == "ok"
    assert asyncio.run(registre._reveille("embedding", lambda m: None, essai)) == "ok"  # déjà ouvert : rien de plus


def test_chaque_modele_a_la_demande_ouvre_son_port():
    from backend.runtime.veille import SOCKETS

    assert set(registre.PORTS.values()) == set(SOCKETS)


def test_retirer_un_petit_modele_ferme_son_port_d_abord(monkeypatch):
    from types import SimpleNamespace

    from installer import petits_modeles as pm

    demandes = _systemd(monkeypatch, ouvert=True)
    monkeypatch.setattr(pm, "retirer", lambda petit: demandes.append(f"efface {petit.id}"))
    registre._retirer(SimpleNamespace(id="decide"))
    assert demandes == ["disable --now hermes-os-decide.socket", "stop hermes-os-decide.service", "efface decide"]
    demandes.clear()
    registre._retirer(SimpleNamespace(id="ocr"))
    assert demandes == ["efface ocr"]


def test_sans_modele_principal_l_agent_et_l_atelier_ne_se_telechargent_pas(monkeypatch):
    """Ubuntu sans carte, 2027-01-01 : « Essentiel » recevait 6 Go, puis l'agent refusait chaque mission (16 000 jetons servis, 64 000 exigés)."""
    monkeypatch.setattr(registre.principal, "choisir", lambda *a, **k: ("", "aucune carte graphique utilisable"))
    par = {e.id: e for e in registre.elements()}
    assert par["agent"].impossible == par["docker"].impossible == par["principal"].impossible == "aucune carte graphique utilisable"
    assert not par["embedding"].impossible


@pytest.mark.parametrize("entendus, reussi", [
    (["Bonjour le célèbre ce matin.", "Bonjour, le ciel est bleu ce matin."], True), (["", "", ""], False)])
def test_la_voix_mal_entendue_une_fois_n_est_pas_en_echec(monkeypatch, entendus, reussi):
    """Ubuntu neuf, 2027-01-01 : Whisper a mal entendu une phrase, et la voix, qui marchait, s'affichait « en échec »."""
    import io
    import wave
    from types import SimpleNamespace

    from backend.voice import locale, oreille, pocket_tts

    tampon = io.BytesIO()
    with wave.open(tampon, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000), w.writeframes(b"\0\0" * 2400)
    reste = list(entendus)
    monkeypatch.setattr(pocket_tts, "langue_par_defaut", lambda: "fr")
    monkeypatch.setattr(locale, "synthese_choisie", lambda: SimpleNamespace(synthesize=lambda *a: tampon.getvalue()))
    monkeypatch.setattr(oreille, "transcrire", lambda *a, **k: SimpleNamespace(texte=reste.pop(0)))
    if reussi:
        assert "réécrite correctement" in asyncio.run(essais.voix())
    else:
        with pytest.raises(InstallationEchouee, match="il a entendu"):
            asyncio.run(essais.voix())
    assert reste == []
