"""Les modèles proposés selon la carte, le pays et l'usage ; et le petit modèle qui fait répondre Dialogue en attendant (2026-12-26)."""
import asyncio
from types import SimpleNamespace

import pytest

from backend.installation import pays, principal, proposition, registre, service


def _e(id_, *, impossible="", octets=1, present=False, groupe="modele", condition=""):
    return SimpleNamespace(id=id_, condition=condition, groupe=groupe, impossible=impossible, octets=octets, present=lambda: present)


H3 = {"nom": "MiniMax H3", "commercial": "non", "territoires_exclus": ["UE", "GB"]}


def _verdict(element, licence, code="CH", usage="personnel"):
    return proposition.juger(element, licence, code, usage)[0]


def test_une_licence_qui_exclut_le_pays_ne_se_propose_pas():
    video = _e("studio-video", groupe="outil")
    assert _verdict(video, H3, "FR") == _verdict(video, H3, "GB") == "ecarte"
    assert _verdict(video, H3, "CH") == "possible"
    # Avec un avertissement à confirmer, le choix lui revient (2026-12-27) ; il ne se coche jamais d'avance.
    averti = _e("studio-video", groupe="outil", condition="interdit ici")
    assert _verdict(averti, H3, "FR") == _verdict(averti, H3, "FR", "professionnel") == "a_confirmer" and _verdict(averti, H3, "CH") == "possible"
    assert "indique" in proposition.juger(video, H3, "", "personnel")[1], "un pays inconnu n'est pas un pays permis"


def test_l_usage_professionnel_lit_la_licence():
    assert _verdict(_e("resume"), {"commercial": "conditions"}, usage="professionnel") == "possible"
    assert _verdict(_e("resume"), {"commercial": "conditions"}) == "conseille"
    assert _verdict(_e("studio-video"), H3, "CH", "professionnel") == "ecarte"


def test_la_carte_passe_avant_et_le_disque_se_compte_en_cumul():
    d = proposition.proposer([_e("principal", octets=28 * 10**9), _e("ocr", octets=5 * 10**9), _e("vision", impossible="il demande 11 Go"), _e("base")],
                             {"pays": "CH"}, releves=[], tags={}, libre=40 * 10**9)
    par = {l["id"]: l for l in d["lignes"]}
    assert "base" not in par, "elle est déjà posée d'office"
    assert par["principal"]["verdict"] == "conseille" and par["vision"]["raison"] == "il demande 11 Go"
    assert par["ocr"]["verdict"] == "ecarte" and "disque" in par["ocr"]["raison"]


def test_l_agent_se_propose_apres_commencer_leger():
    """Ubuntu neuf, 2027-01-01 : « Commencer léger » ne pose pas Hermes Agent sous Linux, et l'accueil ne le proposait nulle part. Le grand modèle
    choisi ensuite restait sans personne pour mener une mission."""
    def verdicts(usage="personnel"):
        d = proposition.proposer(iter([_e("principal"), _e("docker", groupe="outil"), _e("agent", groupe="outil")]),
                                 {"pays": "FR", "usage": usage}, releves=[], tags={}, libre=10**12)
        return {l["id"]: (l["verdict"], l["raison"]) for l in d["lignes"]}

    assert verdicts()["agent"][0] == verdicts()["docker"][0] == verdicts(usage="professionnel")["agent"][0] == "conseille"


def test_les_vraies_licences_couvrent_tout_ce_qui_est_propose():
    releves, tags = proposition._releves(), {**proposition._tags(), "principal": principal.QWEN4}
    sans = [i for i in [*tags, "studio", "studio-video"] if not proposition._licence(_e(i), tags.get(i, ""), releves)]
    assert sans == []
    h3 = proposition._licence(_e("studio-video"), "", releves)
    assert all(pays.exclu(c, h3["territoires_exclus"]) for c in ("FR", "DE", "GB", "KR", "US")) and not pays.exclu("CH", h3["territoires_exclus"])


def test_le_pays_vient_du_fuseau_puis_de_la_langue(tmp_path):
    (tmp_path / "zoneinfo/Europe").mkdir(parents=True)
    (tmp_path / "zoneinfo/Europe/Paris").touch()
    (tmp_path / "zoneinfo/zone.tab").write_text("# code\nFR\t+4852+00220\tEurope/Paris\n", encoding="utf-8")
    (tmp_path / "localtime").symlink_to(tmp_path / "zoneinfo/Europe/Paris")
    assert pays._du_fuseau(tmp_path / "localtime", tmp_path / "zoneinfo") == "FR"
    assert pays._de_la_langue({"LANG": "fr_CA.UTF-8"}) == "CA" and pays._de_la_langue({"LANG": "C.UTF-8"}) == ""


def _roles(monkeypatch, roles, presents):
    donnes = {}
    monkeypatch.setattr("backend.core.config.load_models_config", lambda: {"roles": roles})
    monkeypatch.setattr("backend.runtime.llamacpp_catalog.tags_sur_le_disque", lambda: presents)
    monkeypatch.setattr("backend.runtime.role_overrides.assigner", lambda r, t: donnes.update({r: t}))
    return donnes


def test_la_base_ne_sert_que_le_chat_et_cede_au_principal(monkeypatch):
    donnes = _roles(monkeypatch, {"standard": {"model": "absent"}, "swift": {"model": "la"}, "code": {"model": "absent"}}, ["la", principal.BASE])
    assert principal.donner_la_base() == ["standard"] and donnes == {"standard": principal.BASE}
    donnes = _roles(monkeypatch, {"standard": {"model": principal.BASE}, "swift": {"model": "la"}}, ["la", principal.BASE, "grand"])
    assert principal.donner_les_roles("grand") == ["standard"], "la base occupait le rôle : le vrai modèle n'arrivait jamais"


def test_la_base_reste_sous_la_fenetre_de_l_agent_et_hors_de_la_carte():
    from backend.core.config import load_models_config
    from backend.model_intelligence.model_intelligence_models import ModelProfile

    fiche = load_models_config()["llamacpp"][principal.BASE]
    assert fiche["device"] == "none" and fiche["context_max"] < ModelProfile.AGENTIC_MIN_CONTEXT


def test_l_essai_court_prend_la_fenetre_plus_petite_seulement_si_elle_aide(monkeypatch):
    change = []
    monkeypatch.setattr(principal, "remplacer", lambda a, b: change.append((a, b)))
    grand = "bonsai2.5-27b-mtp-196k"

    def regler(vitesses, tag=grand):
        async def essayer(t):
            v = vitesses[t]
            if isinstance(v, Exception):
                raise v
            return v
        return asyncio.run(principal.regler(tag, lambda m: None, essayer))

    petit = principal.PLUS_LEGER[grand]
    assert "30 jetons" in regler({grand: 30.0}) and not change
    assert "4 jetons" in regler({grand: 4.0, petit: 3.0}) and not change
    assert "plus petite" in regler({grand: 4.0, petit: 20.0}) and change == [(grand, petit)]
    assert "plus petite" in regler({grand: RuntimeError("mémoire"), petit: 20.0})
    with pytest.raises(RuntimeError):
        regler({"sans-repli": RuntimeError("non")}, "sans-repli")


def test_le_client_se_retient_et_se_verifie(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "fichier", lambda: tmp_path / "i.json")
    monkeypatch.setattr(registre, "elements", lambda: [])
    monkeypatch.setattr(registre, "LOTS", {})
    assert service.retenir_le_client("CH", "professionnel")["proposition"]["pays"] == "CH"
    assert service.lire()["client"] == {"pays": "CH", "usage": "professionnel"}
    for mauvais in (("France", "personnel"), ("FR", "vente")):
        with pytest.raises(ValueError):
            service.retenir_le_client(*mauvais)


def test_un_modele_du_catalogue_absent_du_disque_n_est_pas_present(tmp_path, monkeypatch):
    """Windows, 2026-12-27 : la présence se lisait sur l'étiquette du catalogue. Rien n'était téléchargé, et chaque rôle gardait un
    modèle qui n'existait pas."""
    from types import SimpleNamespace

    from backend.runtime import llamacpp_catalog

    grand = "bonsai2.5-27b-mtp-196k"
    monkeypatch.setenv("HOME", str(tmp_path / "personne"))  # certains modèles vivent sous le dossier personnel
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "personne"))
    monkeypatch.setattr(llamacpp_catalog, "get_settings", lambda: SimpleNamespace(llamacpp_gguf_dir=str(tmp_path)))
    assert {principal.BASE, grand} <= set(llamacpp_catalog.list_catalog_tags())
    assert not principal.present(principal.BASE) and not principal.present(grand)

    donnes = {}
    monkeypatch.setattr("backend.runtime.role_overrides.assigner", lambda r, t: donnes.update({r: t}))
    assert set(principal.donner_la_base()) == set(principal.ROLES_DE_BASE), "le chat restait branché sur un modèle absent"

    fiche = llamacpp_catalog._catalog()[principal.BASE]
    (tmp_path / fiche["gguf"]).write_bytes(b"x")
    assert principal.present(principal.BASE) and not principal.present(grand)
