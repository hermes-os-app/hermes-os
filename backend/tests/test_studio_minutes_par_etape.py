"""Incident du 2026-12-05 : la file accordait 90 min par plan, mais chaque étape (encodage, échantillonnage,
décodage) gardait la borne de 45 min de `soumettre_en_etapes` ; un échantillonnage de 45 min 05 a été coupé."""
import backend.studio.comfyui as comfyui_mod
import backend.studio.etapes as etapes_mod
import backend.studio.file_de_nuit as fdn
import backend.studio.workflows as workflows_mod


def test_minutes_par_plan_bornent_chaque_etape(monkeypatch):
    vus = {}
    monkeypatch.setattr(workflows_mod, "manquants", lambda g: [])
    monkeypatch.setattr(etapes_mod, "soumettre_en_etapes",
                        lambda comfy, graphe, **kw: vus.update(kw) or "id")
    monkeypatch.setattr(comfyui_mod, "ComfyUI", lambda base: object())
    monkeypatch.setattr(comfyui_mod, "pid_du_serveur", lambda: None)

    def derouler(plans, *, soumettre, **_):
        soumettre({"1": {"class_type": "KSampler", "inputs": {}}})
        return "rapport"

    monkeypatch.setattr(fdn, "derouler", derouler)
    fdn.atelier([], minutes_par_plan=90.0, echeance=0.0)
    assert vus.get("minutes_rendu") == 90.0
