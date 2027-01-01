"""Parcourir Hugging Face, GitHub et le disque, essayer, puis employer un modèle sans toucher au dépôt (demandé le 2026-12-31)."""
from __future__ import annotations

import struct
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.candidats import catalogue, emploi, essai, fiche, suivi

GIO = fiche.GIO
MODELE = {"id": "a/M-GGUF", "downloads": 1200, "likes": 30, "lastModified": "2026-12-30T00:00:00Z", "gated": False, "pipeline_tag": "image-text-to-text",
          "tags": ["gguf", "license:mit"], "gguf": {"total": 8_000_000_000, "architecture": "qwen3", "context_length": 131072,
                                                    "chat_template": "{% if tools %}{{ enable_thinking }}"}}


def _gguf(chemin: Path, **champs) -> Path:
    def texte(t: str) -> bytes:
        return struct.pack("<Q", len(t.encode())) + t.encode()
    corps = b"".join(texte(k.replace("__", ".")) + (struct.pack("<I", 8) + texte(v) if isinstance(v, str) else struct.pack("<II", 4, v)) for k, v in champs.items())
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, len(champs)) + corps)
    return chemin


@pytest.fixture(autouse=True)
def _etat(tmp_path, monkeypatch):
    monkeypatch.setattr(suivi, "_fichier", lambda: tmp_path / "suivi.json")
    monkeypatch.setattr(suivi, "dossier_des_modeles", lambda: tmp_path / "modeles")
    monkeypatch.setattr(emploi, "_fichier", lambda: tmp_path / "employes.json")
    monkeypatch.setattr(suivi, "_vram", lambda: 16 * GIO)
    monkeypatch.setattr(suivi, "_ram", lambda: 32 * GIO)


def test_une_ligne_du_catalogue_dit_la_place_et_ce_que_le_modele_sait_faire():
    vus = {}

    def lire(chemin, params):
        vus.update(params)
        return [MODELE, {**MODELE, "id": "a/Gros", "gguf": {"total": 60_000_000_000}}, {**MODELE, "id": "a/Geant", "gguf": {"total": 400_000_000_000}}]
    un, gros, geant = catalogue.parcourir("qwen", "telecharges", "images", vram=16 * GIO, ram=32 * GIO, lire=lire)
    assert vus["search"] == "qwen" and vus["sort"] == "downloads" and "image-text-to-text" in vus["filter"]
    assert un["place"] == "carte" and un["outils"] and un["reflexion"] and un["images"] and un["gio"] == 4.3
    assert (gros["place"], geant["place"]) == ("partage", "trop")


@pytest.mark.parametrize("adresse, attendu", [
    ("https://huggingface.co/a/M-GGUF/tree/main", ("hub", "a/M-GGUF")), ("a/M-GGUF", ("hub", "a/M-GGUF")),
    ("https://github.com/o/r.git", ("github", "o/r")), ("https://github.com/o/r/releases/download/v1/m.gguf", ("lien", "https://github.com/o/r/releases/download/v1/m.gguf")),
    ("https://exemple.org/m.gguf?download=true", ("lien", "https://exemple.org/m.gguf?download=true")), ("http://192.168.1.1/m.gguf", None), ("bonjour", None)])
def test_l_adresse_collee_dit_ou_chercher(adresse, attendu):
    assert fiche.depuis_une_adresse(adresse) == attendu


def test_un_lien_vers_la_maison_est_refuse():
    with pytest.raises(fiche.FicheImpossible, match="pas sur Internet"):
        fiche._taille("https://127.0.0.1/m.gguf")


def test_un_lien_public_qui_renvoie_vers_la_maison_est_refuse(monkeypatch):
    """2026-12-31 : seule la première adresse était contrôlée, la redirection partait vers la box."""
    import httpx

    demandes = []

    def repondre(self, requete):
        demandes.append(str(requete.url))
        return httpx.Response(302, headers={"location": "https://192.168.1.1/m.gguf"})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", repondre)
    with pytest.raises(fiche.FicheImpossible, match="pas sur Internet"):
        fiche._taille("https://1.1.1.1/m.gguf")
    assert demandes == ["https://1.1.1.1/m.gguf"]


@pytest.mark.parametrize("mots", ["/home/quelqu-un/Documents/impots.pdf", "sk-proj-abcdefghijklmnopqrstuvwxyz0123456789ABCD"])
def test_un_secret_colle_dans_la_recherche_ne_part_pas(monkeypatch, mots):
    """2026-12-31 : le catalogue a un champ de recherche, donc un endroit où coller une clé par erreur."""
    import httpx

    from backend.studio import magasin

    monkeypatch.setattr(httpx, "get", lambda *a, **k: pytest.fail("la recherche est partie"))
    with pytest.raises(fiche.FicheImpossible, match="ne part pas"):
        fiche._lire_hub("/api/models", {"search": mots})
    for cle in ("search", "query"):
        with pytest.raises(magasin.MagasinRefuse, match="ne part pas"):
            magasin._json("https://civitai.com/api/v1/models", {cle: mots})


def test_les_versions_d_un_depot_github_donnent_une_fiche():
    def lire(url):
        if url.endswith("/r"):
            return {"license": {"spdx_id": "Apache-2.0"}}
        return [{"assets": [{"name": "m-Q4_K_M.gguf", "size": 5 * GIO, "browser_download_url": "https://github.com/o/r/m.gguf"}, {"name": "notes.txt", "size": 3, "browser_download_url": "x"}]}]
    f = fiche.fiche_d_ailleurs("github", "o/r", 16 * GIO, 32 * GIO, lire_json=lire)
    assert f["conseille"] == "m-Q4_K_M.gguf" and f["fichiers"][0]["adresses"] == {"m-Q4_K_M.gguf": "https://github.com/o/r/m.gguf"} and f["licence"]["libre"]
    with pytest.raises(fiche.FicheImpossible, match="aucun fichier GGUF"):
        fiche.fiche_d_ailleurs("github", "o/r", None, lire_json=lambda url: {} if url.endswith("/r") else [])


def test_un_modele_trop_gros_pour_la_carte_se_partage_avec_la_memoire(tmp_path):
    """Avant, tout ce qui dépassait la carte était refusé : sur 8 Go, presque rien ne restait."""
    depot = {"siblings": [{"rfilename": "M-Q8_0.gguf", "size": 60 * GIO}, {"rfilename": "M-Q4_K_M.gguf", "size": 30 * GIO}, {"rfilename": "mmproj-F16.gguf", "size": GIO}]}
    f = fiche.fiche("a/m", 16 * GIO, lambda *_: depot, ram_octets=32 * GIO)
    assert [x["place"] for x in f["fichiers"]] == ["trop", "partage"] and f["conseille"] == "M-Q4_K_M.gguf" and f["images"]["nom"] == "mmproj-F16.gguf"
    c = suivi.garder("M")
    suivi._changer(c["id"], fiche=f)
    assert suivi.programmer(c["id"], "M-Q4_K_M.gguf", True)["images"]["octets"] == GIO
    with pytest.raises(suivi.SuiviRefuse, match="ni sur ta carte"):
        suivi.programmer(c["id"], "M-Q8_0.gguf")


def _pret(tmp_path, monkeypatch):
    f = _gguf(tmp_path / "lm" / "Petit Modele-Q4_K_M.gguf", general__architecture="qwen3", qwen3__context_length=131072, tokenizer__chat_template="{{ enable_thinking }} tools")
    monkeypatch.setattr(catalogue, "sur_le_disque", lambda: [{"chemin": str(f), "nom": f.name, "gio": 5.0, "morceaux": [str(f)]}])
    return suivi.ouvrir(chemin=str(f)), f


def _essaye(tmp_path, monkeypatch, **mesure):
    c, f = _pret(tmp_path, monkeypatch)
    assert c["fiche"]["fenetre"] == 131072 and c["fiche"]["outils"] is True
    suivi.programmer(c["id"], f.name)
    base = {"charge_s": 3.0, "ecriture_tok_s": 40.0, "carte_gio": 6.1, "fenetre": 65536, "fenetre_native": 131072, "kv": "q8_0", "place_gio": 16.0, "images": None, "epreuves": []}
    monkeypatch.setattr(essai, "mesurer", lambda *a, **k: {**base, **mesure})
    return suivi.essayer(c["id"]), f


def test_un_modele_essaye_s_emploie_partout_puis_se_retire(tmp_path, monkeypatch):
    from backend.core.config import load_models_config
    from backend.runtime.llamacpp_catalog import resolve_profile

    c, f = _essaye(tmp_path, monkeypatch)
    assert c["etat"] == "fini" and Path(c["modele"]) == f
    tag = suivi.employer(c["id"])["employe"]
    assert tag == "petit-modele-q4-k-m-perso"
    fiche_ = load_models_config()["llamacpp"][tag]
    assert fiche_["thinking_control"] == "switch" and fiche_["context_max"] == 65536
    profil = resolve_profile(tag, None)
    assert Path(profil.model_path) == f and profil.gpu_layers == -1 and profil.ctk == "q8_0"
    assert suivi.employer(c["id"])["employe"] == tag  # deux clics n'en font pas deux
    with pytest.raises(suivi.SuiviRefuse, match="cesse de l'employer"):
        suivi.retirer(c["id"])
    suivi.cesser(c["id"])
    assert tag not in load_models_config()["llamacpp"]
    suivi.retirer(c["id"])
    assert f.is_file()  # reçu par un autre logiciel : il ne nous appartient pas


def test_un_modele_qui_sert_un_role_ne_disparait_pas(tmp_path, monkeypatch):
    c, _ = _essaye(tmp_path, monkeypatch)
    tag = suivi.employer(c["id"])["employe"]
    import backend.core.config as cfg

    monkeypatch.setattr(cfg, "load_models_config", lambda: {"roles": {"general": {"model": tag}}, "llamacpp": emploi.fiches()})
    with pytest.raises(suivi.SuiviRefuse, match="general"):
        suivi.cesser(c["id"])


def test_sans_essai_pas_d_emploi():
    c = suivi.garder("Jamais essayé")
    with pytest.raises(suivi.SuiviRefuse, match="essaie-le d'abord"):
        suivi.employer(c["id"])


def test_un_catalogue_personnel_abime_n_empeche_pas_de_demarrer(tmp_path):
    (tmp_path / "employes.json").write_text("{", encoding="utf-8")
    assert emploi.fiches() == {}


def test_l_essai_reprend_en_pleine_precision_quand_le_cache_reduit_est_refuse(tmp_path, monkeypatch):
    vus = []

    def mesurer(modele, journal, *, commande, besoin, reserver):
        ligne = commande(8123)
        vus.append(ligne[ligne.index("-ctk") + 1])
        assert "-ngl" not in ligne and ligne[ligne.index("-c") + 1] == "32768"
        if vus[-1] == "q8_0":
            raise essai.OuvertureRefusee("cache")
        return {"epreuves": []}
    monkeypatch.setattr(essai, "_mesurer", mesurer)
    m = essai.mesurer(_gguf(tmp_path / "m.gguf", qwen3__context_length=32768), tmp_path / "j", reserver=lambda _: nullcontext(SimpleNamespace(obtenu=True)))
    assert vus == ["q8_0", "f16"] and m["kv"] == "f16" and m["fenetre"] == 32768


def test_le_disque_ne_montre_ni_les_modeles_deja_employes_ni_les_annexes(tmp_path, monkeypatch):
    monkeypatch.setattr(catalogue, "_dossiers", lambda: [tmp_path])
    for nom in ("Neuf-Q4.gguf", "mmproj-Neuf.gguf", "Deux-00001-of-00002.gguf", "Deux-00002-of-00002.gguf", "minuscule.gguf"):
        with (tmp_path / nom).open("wb") as f:
            f.truncate(10 if nom.startswith("min") else 60 * 1024**2)
    trouves = catalogue.sur_le_disque()
    assert [t["nom"] for t in trouves] == ["Deux-00001-of-00002.gguf", "Neuf-Q4.gguf"] and len(trouves[0]["morceaux"]) == 2


def test_une_tete_de_brouillon_ou_une_lora_n_est_pas_une_version_du_modele():
    """2026-12-31, page réelle : « Q4_0, 1,5 Go » (une tête dflash) et « LoRA.gguf, 0 Go » s'offraient à côté du modèle de 27,9 Md."""
    noms = ("X-30B-Q4_K_M.gguf", "X-30B-Uncensored-LoRA.gguf", "dflash-X-30B-Q4_0.gguf", "X-30B-draft-Q8_0.gguf", "Flora-7B-Q4_K_M.gguf")
    f = fiche.fiche("a/m", 16 * GIO, lambda *_: {"siblings": [{"rfilename": n, "size": 5 * GIO} for n in noms]})
    assert {x["nom"] for x in f["fichiers"]} == {"X-30B-Q4_K_M.gguf", "Flora-7B-Q4_K_M.gguf"}


def test_la_liste_dit_a_partir_de_quand_le_depot_a_des_versions_plus_serrees():
    lit = lambda taille: catalogue._ligne({"id": "a/m", "gguf": {"total": 28e9, "totalFileSize": taille}}, None, None)["au_moins"]  # noqa: E731
    assert lit(7 * GIO) and not lit(40 * GIO)


def test_essayer_maintenant_se_voit_tout_de_suite_a_l_ecran(tmp_path, monkeypatch):
    """2026-12-31 : l'écran affichait « prévu cette nuit » pendant l'essai et ne revenait plus voir ; le résultat n'arrivait jamais."""
    import threading

    c, f = _pret(tmp_path, monkeypatch)
    fin = threading.Event()
    monkeypatch.setattr(essai, "mesurer", lambda *a, **k: fin.wait(10) and {"epreuves": [], "ecriture_tok_s": 1.0})
    monkeypatch.setattr(essai, "verdict", lambda m: "vu")
    suivi.lancer(c["id"], f.name)
    assert next(x for x in suivi.lister() if x["id"] == c["id"])["etat"] in ("telechargement", "essai")
    with pytest.raises(suivi.SuiviRefuse, match="un autre essai est en cours"):
        suivi.lancer(c["id"], f.name)
    fin.set()
    assert suivi._un_a_la_fois.acquire(timeout=10)  # rendu à la fin, sinon plus aucun essai ne partirait
    suivi._un_a_la_fois.release()
    assert next(x for x in suivi.lister() if x["id"] == c["id"])["etat"] == "fini"


def test_un_essai_refuse_ne_garde_pas_la_place(tmp_path, monkeypatch):
    c, _ = _pret(tmp_path, monkeypatch)
    with pytest.raises(suivi.SuiviRefuse, match="choisis d'abord"):
        suivi.lancer(c["id"], "absent.gguf")
    assert not suivi._un_a_la_fois.locked()


def test_l_essai_d_un_modele_ne_se_fait_pas_passer_pour_un_rendu(monkeypatch):
    """2026-12-31 : la barre d'état disait « Studio en cours · ComfyUI » pendant l'essai de LFM3."""
    from backend.studio import arbitrage

    vus = []

    class Ordonnanceur:
        def accorder(self, **k):
            vus.append((k["source"], k["model"]))
            return object()

        def llama_server_tenu(self):
            return None

    arbitrage._prendre_bail(GIO, 0, Ordonnanceur())
    monkeypatch.setattr(arbitrage, "carte_reservee", lambda octets, **k: arbitrage._prendre_bail(octets, 0, Ordonnanceur(), pour=k["pour"]))
    essai._reserver(GIO, "LFM3-1.7B")
    assert vus == [("studio", "comfyui"), ("candidat", "LFM3-1.7B")]
