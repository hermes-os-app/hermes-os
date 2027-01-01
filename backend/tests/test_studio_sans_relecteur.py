"""Incident du 2026-12-06 : après chaque rendu de la file, le relecteur chargeait le rôle vision (Bonsai 27B, ~13 Gio)
pour juger le plan contre une consigne d'une ligne ; il rejetait des plans conformes et tenait encore la carte quand la
passe suivante, lancée hors file, a démarré (OOM). L'opérateur valide lui-même : la relecture est coupée par défaut."""
import backend.studio.comfyui as comfyui_mod
import backend.studio.file_de_nuit as fdn


def _relire_recu(monkeypatch):
    vus = {}
    monkeypatch.setattr(comfyui_mod, "ComfyUI", lambda base: object())
    monkeypatch.setattr(comfyui_mod, "pid_du_serveur", lambda: None)

    def derouler(plans, *, relire, **_):
        vus["relire"] = relire
        return "rapport"

    monkeypatch.setattr(fdn, "derouler", derouler)
    fdn.atelier([], echeance=0.0)
    return vus["relire"]


def test_la_file_ne_relit_pas_par_defaut(monkeypatch):
    monkeypatch.delenv("HERMES_STUDIO_RELECTURE", raising=False)
    assert _relire_recu(monkeypatch) is None


def test_la_relecture_se_retablit_explicitement(monkeypatch):
    monkeypatch.setenv("HERMES_STUDIO_RELECTURE", "1")
    assert callable(_relire_recu(monkeypatch))


def test_un_plan_non_relu_n_est_pas_compte_reussi():
    plan = fdn.Plan(identifiant="p", consigne="une rue", graphe={})
    plan.fichiers = ["/tmp/p.png"]
    fdn._relire_le_plan(plan, None)
    assert plan.etat is fdn.Etat.INDETERMINE
