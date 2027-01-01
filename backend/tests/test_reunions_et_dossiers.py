"""Comptes rendus de réunion et dossiers surveillés (2026-12-26). Ni Whisper, ni modèle, ni embedding : ils sont imités."""
import json
import os
import time
from datetime import datetime
from pathlib import Path

import pytest

from backend.core import etat
from backend.quotidien import dossiers, papiers, reunions
from backend.quotidien.semaine import SaisieRefusee

CR = {"titre": "Budget", "resume": "On a parlé du budget.", "points": ["Le budget"], "decisions": [],
      "actions": [{"quoi": "Envoyer le devis", "qui": "Ana", "quand": "jeudi"}, {"quoi": "Réfléchir", "qui": "", "quand": "un de ces jours"}, {"qui": "x"}]}


@pytest.fixture(autouse=True)
def _chez_soi(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    etat.racine.cache_clear()
    monkeypatch.setattr(reunions, "_lancer", lambda ident: (reunions._en_cours.add(ident), reunions._travailler(ident)))
    yield
    etat.racine.cache_clear()


def _deposer(monkeypatch, texte="[00:01] Bonjour à tous, parlons du budget de l'an prochain", resume=None):
    monkeypatch.setattr(reunions, "_transcrire", lambda chemin, avance: (texte, 60.0))
    monkeypatch.setattr(reunions, "_resumer", resume or (lambda t: reunions.lire_compte_rendu(json.dumps(CR))))
    ident, chemin = reunions.place("reunion.webm")
    chemin.write_bytes(b"son")
    return reunions.ajouter(ident, chemin), chemin


def test_le_compte_rendu_sort_et_l_audio_s_efface(monkeypatch):
    r, chemin = _deposer(monkeypatch)
    assert r["etat"] == "pret" and r["titre"] == "Budget" and not chemin.exists()
    assert "texte" not in reunions.lister()[0]


def test_un_resume_rate_garde_la_transcription_et_se_relance(monkeypatch):
    def rate(texte):
        raise RuntimeError("carte occupée")

    r, _ = _deposer(monkeypatch, resume=rate)
    assert r["etat"] == "arrete" and "carte occupée" in r["erreur"] and r["texte"]
    monkeypatch.setattr(reunions, "_resumer", lambda t: reunions.lire_compte_rendu(json.dumps(CR)))
    monkeypatch.setattr(reunions, "_transcrire", lambda *a: pytest.fail("déjà transcrit"))
    assert reunions.relancer(r["id"])["etat"] == "pret"


def test_un_silence_ne_devient_pas_un_compte_rendu(monkeypatch):
    r, chemin = _deposer(monkeypatch, texte="[00:01] ...")
    assert r["etat"] == "arrete" and "aucune parole" in r["erreur"] and chemin.exists()


def test_un_travail_coupe_par_un_redemarrage_se_dit(monkeypatch):
    r, _ = _deposer(monkeypatch)
    reunions._poser(r["id"], etat="resume")
    assert reunions.lister()[0]["etat"] == "arrete"


def test_une_action_n_a_d_echeance_que_si_elle_se_lit():
    lu = reunions.lire_compte_rendu("Voici " + json.dumps(CR), datetime(2026, 12, 26, 14))
    assert [bool(a["echeance"]) for a in lu["actions"]] == [True, False]
    assert datetime.fromtimestamp(lu["actions"][0]["echeance"]).date() == datetime(2026, 12, 31).date()
    assert reunions.lire_compte_rendu("rien") is None


def test_une_longue_reunion_se_lit_en_entier(monkeypatch):
    from backend.runtime import question_locale

    monkeypatch.setattr(question_locale, "modele_disponible", lambda: ("m", 65536))
    texte = "\n".join(f"[{i:02d}:00] phrase numéro {i} " + "x" * 900 for i in range(60))
    assert "".join(reunions.morceaux(texte)).strip() == texte
    vus = []

    def demander(modele, ctx, messages, delai):
        vus.append(messages[0]["content"])
        return json.dumps(CR)

    assert reunions._resumer(texte, demander)["titre"] == "Budget"
    assert len(vus) == len(reunions.morceaux(texte)) + 1 and all(f"numéro {i} " in "".join(vus) for i in range(60))


# ── Dossiers ────────────────────────────────────────────────────────


@pytest.fixture
def lieu(tmp_path, monkeypatch):
    d = tmp_path / "Factures"
    d.mkdir()
    indexes = []
    monkeypatch.setattr(dossiers, "_indexer", lambda chemin, texte: indexes.append(Path(chemin).name))

    async def lire(suffixe, contenu):
        return contenu.decode()

    monkeypatch.setattr(papiers, "_texte_de", lire)
    return d, indexes


def _poser(d: Path, nom: str, texte: str, age: float = 60):
    (d / nom).write_text(texte)
    os.utime(d / nom, (time.time() - age,) * 2)


@pytest.mark.asyncio
async def test_seul_ce_qui_arrive_est_lu_une_fois(lieu):
    d, indexes = lieu
    _poser(d, "ancien.pdf", "déjà là")
    dossiers.surveiller(str(d))
    _poser(d, "facture.pdf", "Garage Martin\nNet à payer 90,00 €\nÀ payer avant le 15/01/2030")
    _poser(d, "lettre.pdf", "Il fait 20 € dehors")
    _poser(d, "copie.pdf", "en cours de copie", age=1)
    _poser(d, "programme.sh", "rm")
    (d / "lien.pdf").symlink_to("/etc/hostname")
    assert await dossiers.passer() == 2
    assert sorted(indexes) == ["facture.pdf", "lettre.pdf"]
    assert [p["montant"] for p in papiers.lister()] == [90.0]
    assert await dossiers.passer() == 0
    assert (d / "facture.pdf").exists(), "Hermes lit, il ne déplace rien"


@pytest.mark.asyncio
async def test_un_fichier_illisible_se_dit_et_n_est_pas_relu_en_boucle(lieu, monkeypatch):
    d, _ = lieu
    dossiers.surveiller(str(d))
    _poser(d, "casse.pdf", "x")
    essais = []

    async def rate(suffixe, contenu):
        essais.append(1)
        raise ValueError

    monkeypatch.setattr(papiers, "_texte_de", rate)
    await dossiers.passer()
    await dossiers.passer()
    assert len(essais) == 1 and dossiers.vue()["dossiers"][0]["rates"][0]["nom"] == "casse.pdf"


def test_ni_tout_l_ordinateur_ni_un_dossier_cache(tmp_path):
    cache = tmp_path / ".cles"
    cache.mkdir()
    for chemin in (str(Path.home()), "/", str(cache), "relatif", ""):
        with pytest.raises(SaisieRefusee):
            dossiers.surveiller(chemin)


# ── Mini-applications du chat ───────────────────────────────────────


def test_une_mini_application_se_depose_et_donne_sa_carte():
    from backend.applications import mini
    from backend.applications.service import ApplicationRefusee
    from backend.mcp_server import cockpit

    assert mini.deposer("", "<title>Degrés &amp; vent</title><p>x</p>")["titre"] == "Degrés & vent"
    d = mini.deposer("Calcul", "```html\n<button>ok</button>\n```")
    # 25 fois la même page, 25 identifiants : le garde-boucle de l'agent croyait que Qwen4 avançait (2026-12-26).
    assert mini.deposer("Calcul", "<button>ok</button>") == d != mini.deposer("Calcul", "<button>non</button>")
    assert mini.lire(d["id"])["html"] == "<button>ok</button>"
    assert cockpit._carte(cockpit._PAR_NOM["applications.mini"], {}, d) == {"genre": "mini", "id": d["id"], "titre": "Calcul", "page": ""}
    for html in ("bonjour", "<script src='https://cdn.test/x.js'></script>", "<p>" + "x" * 200_001):
        with pytest.raises(ApplicationRefusee):
            mini.deposer("x", html)
    for ident in ("../../etc", "mini_000000000000"):
        with pytest.raises(ApplicationRefusee):
            mini.lire(ident)
