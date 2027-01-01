"""Strata se met à jour depuis le Cockpit comme llama.cpp (2026-12-11, demande de l'opérateur).

Les moteurs étaient compilés et posés à la main, version par version (`moteur/`, `moteur-0.2.13/`) : rien ne disait qu'une
release était sortie, et Qwen4-35B-A3B, publié avec la v0.2.26, a attendu une semaine sans que rien ne le signale.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.maj import composants as c
from backend.maj import strata

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture
def installation(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_OS_STRATA", str(tmp_path))
    (tmp_path / "moteur").mkdir()
    (tmp_path / "moteur" / "VERSION").write_text("Strata v0.2.21, moteurs 0.1.67, HIP gfx1030\n")
    (tmp_path / "packs" / "inkling-2-mini-sq15").mkdir(parents=True)
    return tmp_path


TAGS = "\n".join(f"abc\trefs/tags/{t}" for t in ("v0.2.9", "v0.2.13.1", "v0.2.29", "v0.2.29^{}", "nightly", "v0.3.0-rc1"))


def test_la_derniere_release_est_le_plus_haut_tag_numerique():
    assert strata.derniere_release(lambda: TAGS) == "v0.2.29"
    with pytest.raises(RuntimeError):
        strata.derniere_release(lambda: "abc\trefs/tags/nightly")


def test_une_release_plus_recente_est_proposee(installation):
    e = c.verifier_strata(lire_tags=lambda: TAGS)
    assert (e.installee, e.disponible, e.a_jour) == ("v0.2.21", "v0.2.29", False)


def test_version_illisible_n_est_jamais_dite_a_jour(installation):
    (installation / "moteur" / "VERSION").unlink()
    e = c.verifier_strata(lire_tags=lambda: TAGS)
    assert e.a_jour is None and e.installee == "inconnue"


def test_le_lien_actif_dit_la_version_servie(installation):
    neuf = installation / "moteur-0.2.29"
    neuf.mkdir()
    (neuf / "VERSION").write_text("Strata v0.2.29, HIP gfx1030\n")
    strata.basculer_lien(strata.lien_actif(), neuf)
    assert c.verifier_strata(lire_tags=lambda: TAGS).a_jour is True


def test_strata_passe_avant_hermes_os():
    assert c.ORDRE.index(c.STRATA) < c.ORDRE.index(c.HERMES_OS)
    assert c.STRATA in c.VERIFICATEURS


def test_essai_comparatif_refuse_un_recul_de_debit_ou_un_echec():
    ok, resume = strata.comparer(strata.Essai("a", True, 41.3), strata.Essai("n", True, 30.0))
    assert not ok and "73%" in resume
    assert strata.comparer(strata.Essai("a", True, 41.3), strata.Essai("n", True, 40.0))[0]
    assert not strata.comparer(strata.Essai("a", True, 41.3), strata.Essai("n", False, raison="sortie 1"))[0]


def _sans_compilation(monkeypatch, essai):
    monkeypatch.setattr(strata, "sources", lambda tag, journal: Path("/src"))
    monkeypatch.setattr(strata, "compiler", lambda tag, src, dest, journal: dest.mkdir(exist_ok=True))
    monkeypatch.setattr(strata, "installer_python", lambda dest, journal: None)
    monkeypatch.setattr(strata, "controle_statique", lambda dest: None)
    monkeypatch.setattr(strata, "essai_comparatif", lambda a, n, journal, **k: essai)
    monkeypatch.setattr(strata, "essai_des_familles", lambda n, journal, **k: [])


def test_un_essai_rate_ne_bascule_pas(installation, monkeypatch):
    _sans_compilation(monkeypatch, (False, "Inkling : ancien 41.3 tok/s → nouveau 20.0 tok/s (48%)"))
    with pytest.raises(RuntimeError, match="non basculé"):
        strata.mettre_a_jour("v0.2.29", lambda m: None)
    assert not strata.lien_actif().exists() and strata.moteur_servi() == installation / "moteur"


def test_une_famille_qui_ne_demarre_pas_bloque_la_bascule(installation, monkeypatch):
    """2026-12-19 : la 0.2.35 passait l'essai d'Inkling, et deux tours de chat sur sept ont échoué ensuite sur Qwen4."""
    _sans_compilation(monkeypatch, (True, "Inkling : ancien 41.3 → nouveau 42.0 (102%)"))
    monkeypatch.setattr(strata, "essai_des_familles",
                        lambda n, journal, **k: [strata.Essai("Qwen4 Compact", False, raison="sortie 1")])
    with pytest.raises(RuntimeError, match="Qwen4 Compact ne passe pas.*non basculé"):
        strata.mettre_a_jour("v0.2.35", lambda m: None)
    assert not strata.lien_actif().exists()


def test_seules_les_familles_installees_sont_essayees_et_chaque_bail_est_rendu(installation, monkeypatch):
    (installation / "packs" / "qwen4-35b-a3b").mkdir(parents=True)
    monkeypatch.setattr(strata, "essayer", lambda m, *, famille: strata.Essai(str(m), True, 60.0))

    class Ordonnanceur:
        ouverts, vus = 0, 0

        def accorder(self, **_):
            self.ouverts += 1; self.vus += 1
            return "bail"

        def liberer(self, _):
            self.ouverts -= 1

    ordo = Ordonnanceur()
    essais = strata.essai_des_familles(Path("/n"), lambda m: None, ordonnanceur=ordo)
    assert [e.moteur for e in essais] == ["Qwen4 Compact"] and (ordo.vus, ordo.ouverts) == (1, 0)


def test_l_installation_copie_la_bibliotheque_gguf():
    assert "third_party/strata-gguf-py" in Path(strata.SCRIPT_COMPILATION).read_text()
    for famille in strata.FAMILLES:
        lanceur = strata.LANCEUR_ESSAI.parent / famille.lanceur
        assert famille.variable_moteur in lanceur.read_text(), famille.nom


def test_bascule_puis_retour_sans_recompiler(installation, monkeypatch):
    _sans_compilation(monkeypatch, (True, "Inkling : ancien 41.3 → nouveau 42.0 (102%)"))
    message = strata.mettre_a_jour("v0.2.29", lambda m: None)
    assert "v0.2.29" in message and "bancs" in message
    assert Path(os.readlink(strata.lien_actif())) == installation / "moteur-0.2.29"
    assert Path(os.readlink(strata.lien_precedent())) == installation / "moteur"
    strata.revenir()
    assert Path(os.readlink(strata.lien_actif())) == installation / "moteur"


def test_sans_modele_d_essai_rien_n_est_compile(installation, monkeypatch):
    (installation / "packs" / "inkling-2-mini-sq15").rmdir()
    monkeypatch.setattr(strata, "sources", lambda *a: pytest.fail("rien ne doit être téléchargé"))
    with pytest.raises(strata.MajStrataImpossible, match="modèle d'essai absent"):
        strata.mettre_a_jour("v0.2.29", lambda m: None)


def test_la_compilation_n_a_pas_le_reseau(monkeypatch):
    monkeypatch.setattr(strata.shutil, "which", lambda n: "/usr/bin/bwrap")
    assert "--unshare-net" in strata.sans_reseau(["bash", "x.sh"])


def test_le_lanceur_d_inkling_suit_le_lien_actif(installation):
    """Sans cela, la bascule n'aurait rien changé à ce qui est servi."""
    neuf = installation / "moteur-0.2.29"
    (neuf / "venv" / "bin").mkdir(parents=True)
    (neuf / "venv" / "bin" / "python").write_text("#!/bin/sh\n")
    (neuf / "venv" / "bin" / "python").chmod(0o755)
    strata.basculer_lien(strata.lien_actif(), neuf)
    lanceur = Path(strata.LANCEUR_ESSAI).read_text()
    debut = lanceur.index('if [[ -e "$S/actif" ]]')
    fin = lanceur.index('VENV="${STRATA_INKLING_VENV:-$V_DEFAUT}"') + len('VENV="${STRATA_INKLING_VENV:-$V_DEFAUT}"')
    r = subprocess.run(["bash", "-c", f'S="{installation}"\n{lanceur[debut:fin]}\necho "$E|$VENV"'],
                       capture_output=True, text=True, check=True)
    assert r.stdout.strip() == f"{installation}/actif|{installation}/actif/venv"


def test_le_script_de_compilation_se_lit():
    """2026-12-12 : une apostrophe dans un message `${X:?…}` cassait le script entier ; la première mise à jour par le
    centre a échoué en une seconde, « unexpected EOF »."""
    subprocess.run(["bash", "-n", strata.SCRIPT_COMPILATION], check=True)


def test_un_moteur_fige_est_un_echec_pas_une_exception(tmp_path, monkeypatch):
    """Le 2026-12-23, Qwen4 Compact a répondu 503 après 60 s de carte figée : l'exception traversait la mise à jour,
    qui s'arrêtait sans dire quel modèle et sans rendre l'ancien moteur."""
    import urllib.error

    lanceur = tmp_path / "strata-inkling.sh"
    lanceur.write_text("#!/bin/sh\nsleep 30\n")
    lanceur.chmod(0o755)
    monkeypatch.setattr(strata, "LANCEUR_ESSAI", lanceur)

    def http(chemin, corps=None, delai=0):
        if corps:
            raise urllib.error.HTTPError("u", 503, "Service Unavailable", {}, None)
        return {}
    monkeypatch.setattr(strata, "_http", http)
    essai = strata.essayer(tmp_path)
    assert not essai.ok and "503" in essai.raison


def test_chaque_famille_s_essaie_a_sa_plus_grande_fenetre():
    """À 8 192, l'essai passait ; à 524k et un million, le même moteur ne démarrait pas."""
    import yaml

    catalogue = yaml.safe_load((RACINE / "config/models.yaml").read_text())
    servies: dict[str, int] = {}
    for section in catalogue.values():
        for m in (section.values() if isinstance(section, dict) else ()):
            if isinstance(m, dict) and str(m.get("lanceur", "")).startswith(("packaging/omarchy/strata-qwen4", "packaging/omarchy/strata-swift-heretic", "packaging/omarchy/strata-mistral")):
                nom = str(m["lanceur"]).rsplit("/", 1)[-1]
                servies[nom] = max(servies.get(nom, 0), int(m["context"]))
    assert servies and {f.lanceur: f.fenetre for f in strata.FAMILLES} == servies


class _Bail:
    def accorder(self, **_): return "bail"
    def liberer(self, _): pass


def test_un_modele_qui_perd_un_tiers_de_son_debit_bloque_la_bascule(installation, monkeypatch):
    """La 0.2.41 laissait son débit à Inkling, seul jugé, et faisait tomber Qwen4 de 75 à 50 tok/s (2026-12-24)."""
    (installation / "packs" / "qwen4-35b-a3b").mkdir(parents=True)
    debits = {"ancien": 75.0, "nouveau": 50.0}
    monkeypatch.setattr(strata, "essayer", lambda m, *, famille: strata.Essai(str(m), True, debits[Path(m).name]))
    juger = lambda: strata.essai_des_familles(Path("/nouveau"), lambda m: None, ancien=Path("/ancien"), ordonnanceur=_Bail())
    assert [(e.ok, e.raison) for e in juger()] == [(False, "50 tok/s au lieu de 75")]
    debits["nouveau"] = 69.0
    assert juger()[0].ok


def test_un_creux_de_debit_se_remesure_avant_de_refuser(installation, monkeypatch):
    """2026-12-29 : Mistral a fait 22 tok/s juste après son chargement, contre 41 à l'ancien moteur, et la bascule a été refusée ; il
    en donne 38 en régime établi. Une vraie baisse, elle, se répète (test précédent)."""
    (installation / "packs" / "mistral-5-nano").mkdir(parents=True)
    debits = {"nouveau": [22.0, 38.0], "ancien": [41.0]}
    monkeypatch.setattr(strata, "essayer", lambda m, *, famille: strata.Essai(str(m), True, debits[Path(m).name].pop(0)))
    essai, = strata.essai_des_familles(Path("/nouveau"), lambda m: None, ancien=Path("/ancien"), ordonnanceur=_Bail())
    assert essai.ok and essai.debit == 38.0


@pytest.mark.parametrize("lu, voit", [("4827", True), ("Je ne vois aucune image.", False)])
def test_l_essai_montre_une_image_a_heretic(tmp_path, monkeypatch, lu, voit):
    """Le lecteur d'images était compilé à la main : chaque mise à jour l'effaçait, et Heretic répondait sans voir."""
    famille = next(f for f in strata.FAMILLES if f.vision)
    lanceur = tmp_path / famille.lanceur
    lanceur.write_text("#!/bin/sh\nsleep 30\n")
    lanceur.chmod(0o755)
    monkeypatch.setattr(strata, "LANCEUR_ESSAI", tmp_path / "strata-inkling.sh")

    def http(chemin, corps=None, delai=0):
        if not corps:
            return {}
        demande = corps["messages"][0]["content"]
        dit = lu if isinstance(demande, list) else "4827" if "coffre" in demande else "bonjour"
        return {"choices": [{"message": {"content": dit}}], "timings": {"predicted_per_second": 130.0}}
    monkeypatch.setattr(strata, "_http", http)
    essai = strata.essayer(tmp_path, famille=famille)
    assert essai.ok and essai.voit is voit


@pytest.mark.parametrize("panne, raison", [(True, "503"), (False, "mal relu")])
def test_l_essai_lit_un_texte_long_comme_celui_de_l_agent(tmp_path, monkeypatch, panne, raison):
    """2026-12-29 : la 0.2.45 répondait à une question courte avec Mistral et tombait au premier texte de 31 000 jetons."""
    import urllib.error

    famille = next(f for f in strata.FAMILLES if "mistral" in f.lanceur)
    lanceur = tmp_path / famille.lanceur
    lanceur.write_text("#!/bin/sh\nsleep 30\n")
    lanceur.chmod(0o755)
    monkeypatch.setattr(strata, "LANCEUR_ESSAI", tmp_path / "strata-inkling.sh")

    def http(chemin, corps=None, delai=0):
        if corps and len(corps["messages"][0]["content"]) > 40_000 and panne:
            raise urllib.error.HTTPError("u", 503, "Service Unavailable", {}, None)
        return {"choices": [{"message": {"content": "bonjour"}}], "timings": {"predicted_per_second": 34.0}} if corps else {}
    monkeypatch.setattr(strata, "_http", http)
    essai = strata.essayer(tmp_path, famille=famille)
    assert not essai.ok and raison in essai.raison


@pytest.fixture
def heretic(installation, monkeypatch):
    """Heretic installé, un ancien moteur où il voit, et un essai qui dit s'il voit selon le lecteur posé dans le moteur."""
    (installation / "packs" / "swift-heretic-35b-q4kxl").mkdir(parents=True)
    vieux, neuf = installation / "moteur-0.2.41", installation / "moteur-0.2.42"
    for m in (vieux, neuf):
        (m / "bin").mkdir(parents=True)
    (vieux / "bin" / strata.LECTEUR).write_text("bon")
    os.symlink(vieux, installation / "actif")
    bons = {"bon"}

    def essayer(m, *, famille=None, jetons=0):
        f = Path(m) / "bin" / strata.LECTEUR
        return strata.Essai(str(m), True, 130.0, voit=f.is_file() and f.read_text() in bons)
    for nom, f in {"essayer": essayer, "sources": lambda tag, journal: Path("/src"), "compiler": lambda *a, **k: None,
                   "installer_python": lambda *a: None, "controle_statique": lambda d: None, "pack_essai": lambda: installation,
                   "essai_comparatif": lambda *a, **k: (True, "Inkling : 36 tok/s")}.items():
        monkeypatch.setattr(strata, nom, f)
    monkeypatch.setattr("backend.runtime.execution_lease.get_execution_scheduler", _Bail)
    return SimpleNamespace(racine=installation, neuf=neuf, vieux=vieux, bons=bons, lien=installation / "actif-swift-heretic")


def test_un_lecteur_qui_marche_devient_celui_de_secours(heretic):
    (heretic.neuf / "bin" / strata.LECTEUR).write_text("bon")
    message = strata.mettre_a_jour("v0.2.42", lambda m: None)
    assert "130 tok/s" in message and not heretic.lien.exists()
    assert (heretic.racine / "vision" / strata.LECTEUR).read_text() == "bon"


@pytest.mark.parametrize("compile", [None, "casse"])
def test_le_dernier_lecteur_qui_marchait_est_repris_tout_seul(heretic, compile):
    """« Je ne veux pas que les mises à jour de Strata soient bloquées » (l'opérateur, 2026-12-24)."""
    (heretic.racine / "vision").mkdir()
    (heretic.racine / "vision" / strata.LECTEUR).write_text("bon")
    if compile:
        (heretic.neuf / "bin" / strata.LECTEUR).write_text(compile)
    strata.mettre_a_jour("v0.2.42", lambda m: None)
    assert strata.lien_actif().resolve() == heretic.neuf and not heretic.lien.exists()
    assert (heretic.neuf / "bin" / strata.LECTEUR).read_text() == "bon"


def test_sans_lecteur_compatible_heretic_reste_seul_sur_l_ancien_moteur_puis_revient(heretic):
    heretic.bons.clear()
    message = strata.mettre_a_jour("v0.2.42", lambda m: None)
    assert strata.lien_actif().resolve() == heretic.neuf, "la mise à jour passe quand même"
    assert heretic.lien.resolve() == heretic.vieux and "reste sur moteur-0.2.41" in message
    suivant = heretic.racine / "moteur-0.2.43"
    (suivant / "bin").mkdir(parents=True)
    (suivant / "bin" / strata.LECTEUR).write_text("neuf qui voit")
    heretic.bons.add("neuf qui voit")
    strata.mettre_a_jour("v0.2.43", lambda m: None)
    assert strata.lien_actif().resolve() == suivant and not heretic.lien.is_symlink(), "il repart avec les autres"


def test_la_vision_ne_retient_jamais_une_mise_a_jour():
    assert strata.LECTEUR not in strata.PROGRAMMES
    script = Path(strata.SCRIPT_COMPILATION).read_text()
    assert "--target strata-vision; }; then" in script, "un échec de compilation du lecteur n'arrête pas le script"
    commun, swift = ((strata.LANCEUR_ESSAI.parent / n).read_text() for n in ("strata-qwen4-heretic.sh", "strata-swift-heretic.sh"))
    assert "actif-swift-heretic" in swift and "$S/vision/strata-vision" in commun


def test_sans_inkling_les_modeles_installes_jugent_le_moteur(installation, monkeypatch):
    """Inkling quitte le disque le 2026-12-29 : sans ce chemin, Strata ne se serait plus jamais mis à jour."""
    from types import SimpleNamespace

    from backend.runtime import execution_lease

    (installation / "packs" / "inkling-2-mini-sq15").rmdir()
    (installation / "packs" / "mistral-5-nano").mkdir()
    _sans_compilation(monkeypatch, None)
    monkeypatch.setattr(strata, "essai_comparatif", lambda *a, **k: pytest.fail("Inkling n'est plus là"))
    tenu = SimpleNamespace(llama_server_tenu=lambda: "un bail")
    monkeypatch.setattr(execution_lease, "get_execution_scheduler", lambda: tenu)
    with pytest.raises(strata.MajStrataImpossible, match="tenu par un bail"):
        strata.mettre_a_jour("v0.2.29", lambda m: None, arreter_llama=lambda: pytest.fail("serveur arrêté sous bail"))
    tenu.llama_server_tenu = lambda: None
    essai = strata.Essai("/m", False, 0.0, "muet")
    essai.moteur = "Mistral 5 Nano"
    monkeypatch.setattr(strata, "essai_des_familles", lambda n, journal, **k: [essai])
    with pytest.raises(RuntimeError, match="non basculé"):
        strata.mettre_a_jour("v0.2.29", lambda m: None)
    assert not strata.lien_actif().exists()


def test_le_moteur_garde_pour_la_vue_est_epingle(installation, monkeypatch):
    """Réécrit le 2026-12-30 : Heretic et Agent-Venus partageaient un lien ; ils sont partis, chaque lien n'a plus qu'un modèle."""
    _sans_compilation(monkeypatch, (True, "ok"))
    garde = installation / "moteur"
    a = strata.Essai("/m", True, 100.0, "reste", garder=garde)
    a.moteur = "Swift-Heretic"
    monkeypatch.setattr(strata, "essai_des_familles", lambda n, journal, **k: [a])
    strata.mettre_a_jour("v0.2.29", lambda m: None)
    assert (installation / "actif-swift-heretic").resolve() == garde.resolve()
    epingles = [f.epingle for f in strata.FAMILLES if f.epingle]
    assert len(epingles) == len(set(epingles))
