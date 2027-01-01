"""Le briefing sur Telegram (demandé par l'opérateur le 2026-10-01).

Les incidents :

* **le jeton du bot dans le journal** — `httpx` journalise chaque URL, et
  l'URL de l'API Bot contient le jeton ;
* **un secret envoyé à un tiers** — le texte du briefing sort de la
  machine : il passe par le pare-feu, et un texte caviardé part sans
  l'audio qui dirait ce qu'on a retiré ;
* **un envoi cru sur parole** — l'API Bot répond `ok: false` avec un
  200 possible ; seul `ok: true` est un envoi ;
* **un vrai message envoyé par la suite de tests**.
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

import pytest

from backend.services import telegram

JETON = "8430863145:" + "A" * 35


@pytest.fixture
def appels(monkeypatch):
    faits: list[tuple[str, bytes | None]] = []

    def appeler(token, methode, *, donnees=None, entetes=None, timeout=30):
        faits.append((methode, donnees))
        return {"ok": True, "result": {"message_id": len(faits)}}

    monkeypatch.setattr(telegram, "_appeler", appeler)
    return faits


CFG = {"token": JETON, "chat_id": 42}


def test_la_suite_ne_lit_jamais_la_vraie_configuration():
    assert telegram.config() == (None, "Telegram non configuré")


def test_une_configuration_lisible_par_d_autres_est_refusee(tmp_path):
    f = tmp_path / "telegram.json"
    f.write_text(json.dumps(CFG))
    f.chmod(0o644)
    cfg, raison = telegram.config(f)
    assert cfg is None and "chmod 600" in raison
    f.chmod(0o600)
    assert telegram.config(f)[0] == CFG


def test_un_texte_porteur_d_un_secret_ne_part_pas(appels):
    r = telegram.envoyer_briefing("La clé est sk-or-v1-" + "3fa9" * 16, b"OGG", CFG)
    assert r["envoye"] is False and "pare-feu" in r["raison"]
    assert appels == []


def test_un_texte_caviarde_part_sans_l_audio(appels):
    r = telegram.envoyer_briefing("Le rapport est dans /home/alice/notes.", b"OGG", CFG)
    assert r["envoye"] is True and r["audio"] is False
    assert [m for m, _ in appels] == ["sendMessage"]
    assert b"alice" not in appels[0][1]


def test_un_texte_sain_part_avec_son_message_vocal(appels):
    r = telegram.envoyer_briefing("Aucune mission hier.", b"OGGDATA", CFG)
    assert r == {"envoye": True, "audio": True, "message_id": 1}
    assert [m for m, _ in appels] == ["sendMessage", "sendVoice"]
    assert b"OGGDATA" in appels[1][1]


def test_un_refus_de_l_api_n_est_pas_un_envoi(monkeypatch):
    monkeypatch.setattr(telegram, "_appeler",
                        lambda *a, **k: {"ok": False, "description": "Forbidden: bot was blocked"})
    r = telegram.envoyer_briefing("Aucune mission hier.", b"OGG", CFG)
    assert r["envoye"] is False and "blocked" in r["raison"]


def test_le_jeton_n_apparait_dans_aucune_erreur(monkeypatch, caplog):
    def tombe(requete, timeout):
        raise OSError(f"connexion refusée : {requete.full_url}")

    monkeypatch.setattr(urllib.request, "urlopen", tombe)
    r = telegram._appeler(JETON, "sendMessage", donnees=b"{}")
    assert r["ok"] is False and JETON not in r["description"]
    assert JETON not in caplog.text


def test_le_briefing_dit_pourquoi_il_n_est_pas_parti(monkeypatch, tmp_path):
    from backend.services import briefing

    monkeypatch.setattr(briefing, "_dossier", lambda: tmp_path)
    monkeypatch.setattr("backend.runtime.ticker_routines.derniere_sortie",
                        lambda job: tmp_path / "sortie.md")
    monkeypatch.setattr("backend.runtime.ticker_routines.reponse_de", lambda s: "Rien à signaler.")

    class _SansVoix:
        def is_available(self):
            return False

    from types import SimpleNamespace
    monkeypatch.setattr(briefing, "_voix_du_briefing", lambda: SimpleNamespace(fournisseur=_SansVoix(), langue="fr"))
    import asyncio

    asyncio.run(briefing.preparer("j1"))
    fiche = json.loads(Path(tmp_path / "dernier.json").read_text())
    assert fiche["telegram"] == {"envoye": False, "raison": "Telegram non configuré"}


def test_un_long_briefing_part_en_entier_en_plusieurs_messages(appels):
    """2026-10-16 : le texte était tronqué à 4 096 caractères, la limite
    d'un message Telegram, alors que l'opérateur veut un briefing complet."""
    paragraphes = [f"Paragraphe {i}. " + "Une phrase de veille. " * 30 for i in range(20)]
    texte = "\n\n".join(paragraphes)
    assert len(texte) > 2 * telegram.LIMITE_TEXTE
    r = telegram.envoyer_briefing(texte, b"OGG", CFG)
    envois = [json.loads(d)["text"] for m, d in appels if m == "sendMessage"]
    assert r["envoye"] is True and r["parties"] == len(envois) >= 3
    assert all(len(e) <= telegram.LIMITE_TEXTE for e in envois)
    assert "".join(envois).replace(" ", "").replace("\n", "") == texte.replace(" ", "").replace("\n", "")
    assert all(e.startswith("Paragraphe") for e in envois)
    assert [m for m, _ in appels][-1] == "sendVoice"


def test_une_suite_refusee_n_est_pas_un_briefing_envoye(monkeypatch):
    n = {"i": 0}

    def appeler(token, methode, **_):
        n["i"] += 1
        return {"ok": n["i"] == 1, "result": {"message_id": 1}, "description": "Too Many Requests"}

    monkeypatch.setattr(telegram, "_appeler", appeler)
    r = telegram.envoyer_briefing("Un paragraphe.\n\n" * 600, b"OGG", CFG)
    assert r["envoye"] is False and r["parties_envoyees"].startswith("1/")


def _configure(tmp_path, monkeypatch):
    c = tmp_path / "telegram.json"
    c.write_text(json.dumps(CFG))
    c.chmod(0o600)
    monkeypatch.setenv("HERMES_TELEGRAM_CONFIG", str(c))


def test_un_rendu_part_en_document_natif(tmp_path, monkeypatch, appels):
    """2026-12-11 : en « vidéo », Telegram recompresse ; l'opérateur juge un rendu sur le fichier natif."""
    _configure(tmp_path, monkeypatch)
    rendu = tmp_path / "plan_00001.mp4"
    rendu.write_bytes(b"\0" * 1000)
    assert telegram.envoyer_fichier(rendu)["envoye"] is True
    methode, corps = appels[0]
    assert methode == "sendDocument"
    assert b'name="disable_content_type_detection"\r\n\r\ntrue' in corps and b'filename="plan_00001.mp4"' in corps


def test_au_dela_de_50_mo_rien_ne_part_ni_n_est_compresse(tmp_path, monkeypatch, appels):
    _configure(tmp_path, monkeypatch)
    rendu = tmp_path / "long.mp4"
    with open(rendu, "wb") as f:
        f.truncate(telegram.LIMITE_DOCUMENT_OCTETS + 1)
    r = telegram.envoyer_fichier(rendu)
    assert r["envoye"] is False and r["trop_gros"] and "trop gros" in r["raison"]
    assert appels == []


def test_envoyer_a_la_fin_n_envoie_que_le_plan_coche(monkeypatch):
    """« Envoyer sur Telegram à la fin » de la file du Studio : le dernier fichier du plan, et rien sans la case."""
    from types import SimpleNamespace

    from backend.studio import rendus

    partis: list[str] = []
    monkeypatch.setattr(telegram, "envoyer_fichier", lambda chemin, legende="": partis.append(str(chemin)) or {"envoye": True})
    monkeypatch.setattr(rendus.threading, "Thread", lambda target, **k: SimpleNamespace(start=target))
    rendus.envoyer_si_demande(SimpleNamespace(envoyer=False, fichiers=["/g/a.mp4"], identifiant="a"))
    rendus.envoyer_si_demande(SimpleNamespace(envoyer=True, fichiers=["/g/b.png", "/g/b.mp4"], identifiant="b"))
    assert partis == ["/g/b.mp4"]


def test_un_briefing_sans_article_ouvert_le_dit(monkeypatch, tmp_path):
    """2026-12-27 : neuf recherches, aucune page ouverte, des sites cités quand même, et l'opérateur n'en savait rien."""
    from backend.services import briefing, telegram

    partis: list[str] = []
    monkeypatch.setattr(telegram, "envoyer", lambda texte, wav, **k: partis.append(texte) or {"envoye": True})
    recherche = {"tool_name": "web_search", "content": '{"results": []}'}
    monkeypatch.setattr(briefing, "_conversation_du_passage", lambda sortie: [recherche])
    assert briefing._envoyer_les_sources(tmp_path / "x.md") == 0
    assert partis == [briefing.SANS_ARTICLE]

    # Conversation introuvable : on ne sait pas, donc on n'accuse de rien.
    partis.clear()
    monkeypatch.setattr(briefing, "_conversation_du_passage", lambda sortie: [])
    assert briefing._envoyer_les_sources(tmp_path / "x.md") == 0 and partis == []

    lue = {"tool_name": "web_extract", "content": '{"results": [{"url": "https://a.fr/x", "title": "A", "content": "texte"}]}'}
    monkeypatch.setattr(briefing, "_conversation_du_passage", lambda sortie: [recherche, lue])
    assert briefing._envoyer_les_sources(tmp_path / "x.md") == 1 and "https://a.fr/x" in partis[0]


def test_la_consigne_fait_ouvrir_les_articles_avant_de_les_citer():
    from backend.services.briefing import CONSIGNE

    assert "web_extract" in CONSIGNE and "six articles différents au moins" in CONSIGNE
    assert "pas avec Ollama" in CONSIGNE
