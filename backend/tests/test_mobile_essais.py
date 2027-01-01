"""La séance d'essais du téléphone (audit F9) : un envoi réussi ne prouvait pas une notification reçue."""
from __future__ import annotations

from types import SimpleNamespace

from backend.mobile import essais, notifications


def test_un_telephone_n_ecrit_que_ses_essais_connus(tmp_path, monkeypatch):
    monkeypatch.setattr(essais, "_fichier", lambda: tmp_path / "e.json")
    essais.enregistrer("a", {"micro": {"ok": True, "detail": "x" * 500}, "autre": {"ok": True}, "son": "nimporte"})
    essais.enregistrer("b", None)
    assert essais.de("a")["resultats"] == {"micro": {"ok": True, "detail": "x" * 160}}
    assert essais.de("b")["resultats"] == {} and essais.de("c") is None


def test_la_notification_d_essai_ne_part_qu_au_telephone_qui_l_a_demandee(monkeypatch):
    envois = []
    monkeypatch.setattr(notifications, "webpush", lambda subscription_info, **k: envois.append(subscription_info))
    monkeypatch.setattr(notifications, "_instance", lambda: None)
    app = lambda i, *p: SimpleNamespace(id=i, portees=list(p))  # noqa: E731
    registre = SimpleNamespace(abonnes_push=lambda: [(app("a"), "A"), (app("b", "missions"), "B")])
    n = notifications.NotificateurPush(registre)
    n._diffuser("", "t", "c", "essais", "a")
    n._diffuser("missions", "t", "c", "accueil")
    n.arreter()
    assert envois == ["A", "B"]
