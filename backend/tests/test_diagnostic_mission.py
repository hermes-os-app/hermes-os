"""Diagnostic d'environnement avant mission (lot 10, 2026-10-14).

Incident empêché : une mission lancée sur un projet non validé ou un
harnais absent échouait ensuite — ou « réussissait » sans rien écrire. Et
une sonde qui ne sait pas ne dit jamais « ok ».
"""
from backend.mission import diagnostic


def test_une_sonde_cassee_dit_inconnu_jamais_ok(monkeypatch):
    def casse():
        raise OSError("sysfs illisible")
    monkeypatch.setattr(diagnostic, "_vram", casse)
    monkeypatch.setattr(diagnostic, "_harnais", lambda: ("ok", "prêt"))
    monkeypatch.setattr(diagnostic, "_terminal", lambda: ("ok", "isolé"))
    monkeypatch.setattr(diagnostic, "_disque", lambda: ("ok", "100 Gio"))
    d = diagnostic.diagnostiquer("")
    vram = next(s for s in d["sondes"] if s["nom"] == "VRAM")
    assert vram["niveau"] == "inconnu" and "OSError" in vram["detail"]
    assert d["niveau"] == "attention"


def test_un_projet_introuvable_ou_non_valide_bloque(monkeypatch):
    class P:
        root_path = "/tmp/x"
        validation_status = "unvalidated"
        validated_writable = None

    class Store:
        def get(self, pid):
            return P() if pid == "p" else None
    monkeypatch.setattr("backend.projects.store.get_project_store", lambda: Store())
    assert diagnostic._projet("absent")()[0] == "bloquant"
    niveau, detail = diagnostic._projet("p")()
    assert niveau == "bloquant" and "non validé" in detail
    assert diagnostic._projet("")()[0] == "attention"


def test_le_diagnostic_ne_modifie_rien(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    avant = sorted(p.name for p in tmp_path.iterdir())
    diagnostic.diagnostiquer("")
    assert sorted(p.name for p in tmp_path.iterdir()) == avant
