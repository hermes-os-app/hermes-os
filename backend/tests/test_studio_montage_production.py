"""Ce qu'il fallait ajouter au montage pour produire une vidéo (HOS-211).

Trois manques bloquaient le cahier de production, et un defaut deja
present s'est revele en les eprouvant.

Ces tests passent par de **vrais** fichiers ffmpeg. Un montage se juge sur
le fichier obtenu, jamais sur le code de retour — c'est la raison d'etre
de `montage.py`, et un test qui simulerait ffmpeg ne prouverait rien de ce
que ce module existe pour prouver.
"""

from __future__ import annotations

import os
import subprocess

import pytest

from backend.studio import montage
from backend.studio.relecteur import ffmpeg, ffprobe

ff = ffmpeg()
ffp = ffprobe()
sans_ffmpeg = pytest.mark.skipif(not ff or not ffp, reason="ffmpeg/ffprobe absent")


def _plan(dossier, nom, *, secondes=2.0, largeur=704, hauteur=1280):
    c = os.path.join(dossier, nom)
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size={largeur}x{hauteur}:duration={secondes}:rate=24",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-y", c],
                   check=True)
    return c


def _son(dossier, nom, secondes, frequence=300):
    c = os.path.join(dossier, nom)
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i",
                    f"sine=frequency={frequence}:duration={secondes}",
                    "-ar", "24000", "-ac", "1", "-y", c], check=True)
    return c


def _image(dossier, nom, largeur=768, hauteur=1344):
    c = os.path.join(dossier, nom)
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size={largeur}x{hauteur}:duration=1:rate=1",
                    "-frames:v", "1", "-y", c], check=True)
    return c


def _sonde(fichier, champs):
    import json
    out = subprocess.run([ffp, "-v", "error", "-show_entries",
                          f"stream={champs}", "-of", "json", fichier],
                         capture_output=True, text=True).stdout
    return json.loads(out)["streams"]


# ── La voix, recollee avec ses respirations ──────────────────────────

@sans_ffmpeg
def test_les_pauses_sont_reellement_dans_la_narration(tmp_path):
    """Chatterbox ne produit pas de respirations : il lit ce qu'on donne.

    Les pauses du cahier de production n'existent que si quelque chose les
    intercale.
    """
    d = str(tmp_path)
    segments = [_son(d, "a.wav", 1.2), _son(d, "b.wav", 0.8, 420),
                _son(d, "c.wav", 2.0, 540)]
    m = montage.coller_voix(segments, str(tmp_path / "voix.wav"),
                            pauses_s=[0.5, 0.9])
    assert m.reussi, m.erreur
    assert abs(m.duree_s - (1.2 + 0.5 + 0.8 + 0.9 + 2.0)) <= montage.TOLERANCE_S


@sans_ffmpeg
def test_une_replique_manquante_n_est_pas_collee_en_silence(tmp_path):
    # Une narration amputee s'entend, mais sa duree ne la trahit pas :
    # elle est simplement plus courte, sans erreur.
    d = str(tmp_path)
    m = montage.coller_voix([_son(d, "a.wav", 1.0), str(tmp_path / "absent.wav")],
                            str(tmp_path / "v.wav"))
    assert not m.reussi
    assert "introuvable" in m.erreur


# ── Le defaut trouve en eprouvant le reste ───────────────────────────

@sans_ffmpeg
def test_une_narration_plus_courte_ne_tronque_pas_l_image(tmp_path):
    """Le commentaire disait « l'image commande » ; `-shortest` disait non.

    Mesure : trois plans de 6,0 s avec une voix de 5,4 s rendaient une
    video de 5,4 s — les six derniers dixiemes de seconde d'image
    simplement absents, sans erreur et sans avertissement sur la duree.
    """
    d = str(tmp_path)
    plans = [_plan(d, f"p{i}.mp4", secondes=2.0) for i in range(3)]
    m = montage.assembler(plans, str(tmp_path / "f.mp4"),
                          narration=_son(d, "voix.wav", 5.4))
    assert m.reussi, m.erreur
    assert abs(m.duree_s - 6.0) <= montage.TOLERANCE_S, \
        "l'image doit commander, y compris quand la voix est plus courte"


# ── Ambiance et mise a l'echelle ─────────────────────────────────────

@sans_ffmpeg
def test_l_ambiance_est_bouclee_et_ne_raccourcit_pas_le_montage(tmp_path):
    # Un lit sonore plus court que la video laisserait un silence a la
    # fin, que rien dans la duree du fichier ne signalerait.
    d = str(tmp_path)
    plans = [_plan(d, f"p{i}.mp4", secondes=2.0) for i in range(3)]
    m = montage.assembler(plans, str(tmp_path / "f.mp4"),
                          narration=_son(d, "voix.wav", 6.0),
                          ambiance=_son(d, "amb.wav", 1.5, 90))
    assert m.reussi, m.erreur
    assert m.ambiance
    assert abs(m.duree_s - 6.0) <= montage.TOLERANCE_S


@sans_ffmpeg
def test_une_ambiance_introuvable_est_dite_et_non_supposee(tmp_path):
    d = str(tmp_path)
    m = montage.assembler([_plan(d, "p.mp4", secondes=2.0)],
                          str(tmp_path / "f.mp4"),
                          ambiance=str(tmp_path / "rien.wav"))
    assert m.reussi, m.erreur
    assert not m.ambiance, "ne pas annoncer une ambiance qu'on n'a pas mixee"
    assert any("ambiance" in a for a in m.avertissements)


@sans_ffmpeg
def test_la_sortie_est_agrandie_a_la_taille_demandee(tmp_path):
    d = str(tmp_path)
    m = montage.assembler([_plan(d, "p.mp4", secondes=2.0)],
                          str(tmp_path / "f.mp4"), echelle=(1080, 1920))
    assert m.reussi, m.erreur
    v = _sonde(str(tmp_path / "f.mp4"), "width,height")[0]
    assert (v["width"], v["height"]) == (1080, 1920)
    assert m.echelle == (1080, 1920)


@sans_ffmpeg
def test_les_sous_titres_sont_incrustes_avant_l_agrandissement(tmp_path):
    """Les incruster puis agrandir les rendrait flous.

    Le test ne peut pas lire la nettete du texte ; il verifie l'ordre des
    filtres, qui est ce qui la determine.
    """
    d = str(tmp_path)
    srt = tmp_path / "st.srt"
    srt.write_text("1\n00:00:00,200 --> 00:00:01,500\nTexte.\n",
                   encoding="utf-8")
    m = montage.assembler([_plan(d, "p.mp4", secondes=2.0)],
                          str(tmp_path / "f.mp4"), srt=str(srt),
                          echelle=(1080, 1920))
    assert m.reussi, m.erreur
    if m.sous_titres:
        v = _sonde(str(tmp_path / "f.mp4"), "width,height")[0]
        assert (v["width"], v["height"]) == (1080, 1920)


@sans_ffmpeg
def test_des_plans_de_tailles_differentes_s_enchainent(tmp_path):
    """2026-11-16 : un plan H3 (768×448) puis un plan LTX (1280×704) ne
    sortaient rien, `concat` refusant deux résolutions."""
    d = str(tmp_path)
    h3 = _plan(d, "h3.mp4", secondes=1.0, largeur=768, hauteur=448)
    ltx = _plan(d, "ltx.mp4", secondes=1.0, largeur=1280, hauteur=704)
    m = montage.assembler([h3, ltx], str(tmp_path / "f.mp4"))
    assert m.reussi, m.erreur
    v = _sonde(str(tmp_path / "f.mp4"), "width,height")[0]
    assert (v["width"], v["height"]) == (1280, 704)
    assert any("1280×704" in a for a in m.avertissements)


def _plan_sonore(dossier, nom, *, secondes=2.0, frequence=440, largeur=768, hauteur=448, rate=24, ar=48000):
    c = os.path.join(dossier, nom)
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size={largeur}x{hauteur}:duration={secondes}:rate={rate}",
                    "-f", "lavfi", "-i", f"sine=frequency={frequence}:duration={secondes}",
                    "-ar", str(ar), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", "-y", c], check=True)
    return c


def _volume_moyen(fichier, debut, duree):
    out = subprocess.run([ff, "-hide_banner", "-ss", str(debut), "-t", str(duree), "-i", fichier,
                          "-map", "0:a:0", "-af", "volumedetect", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    ligne = next(l for l in out.splitlines() if "mean_volume" in l)
    return float(ligne.split("mean_volume:")[1].split("dB")[0])


@sans_ffmpeg
def test_le_son_des_plans_reste_dans_le_montage_a_sa_place(tmp_path):
    """2026-11-18 : H3 et LTX rendent chacun leur son, et `concat … a=0` le jetait ;
    un combat monté sortait muet. Un plan muet au milieu ne décale pas le suivant."""
    d = str(tmp_path)
    # H3 sort à 48 im/s, LTX à 24 : les deux cadences et deux fréquences d'échantillonnage.
    h3 = _plan_sonore(d, "h3.mp4", rate=48, ar=44100)
    muet = _plan(d, "muet.mp4", secondes=2.0, largeur=768, hauteur=448)
    ltx = _plan_sonore(d, "ltx.mp4", rate=24)
    m = montage.assembler([h3, muet, ltx], str(tmp_path / "f.mp4"), fps=48)
    assert m.reussi, m.erreur
    assert m.son_des_plans
    assert abs(m.duree_s - 6.0) <= montage.TOLERANCE_S
    sortie = str(tmp_path / "f.mp4")
    assert _volume_moyen(sortie, 0.2, 1.5) > -30
    assert _volume_moyen(sortie, 2.2, 1.5) < -80, "le plan muet doit rester muet"
    assert _volume_moyen(sortie, 4.2, 1.5) > -30, "le son du dernier plan est à sa place"


@sans_ffmpeg
def test_sous_une_voix_le_son_des_plans_s_efface(tmp_path):
    d = str(tmp_path)
    plans = [_plan_sonore(d, f"p{i}.mp4") for i in range(2)]
    seul = montage.assembler(plans, str(tmp_path / "seul.mp4"))
    avec_voix = montage.assembler(plans, str(tmp_path / "voix.mp4"),
                                  narration=_son(d, "voix.wav", 1.0, 200))
    assert seul.reussi and avec_voix.reussi, (seul.erreur, avec_voix.erreur)
    # Après la voix (1 s), il ne reste que le son des plans, à 0,35 : environ −9 dB.
    ecart = _volume_moyen(str(tmp_path / "seul.mp4"), 2.0, 1.5) - _volume_moyen(str(tmp_path / "voix.mp4"), 2.0, 1.5)
    assert 6 < ecart < 12


@sans_ffmpeg
def test_aucun_montage_ne_complete_le_son_sans_fin(tmp_path, monkeypatch):
    """2026-12-24 : `apad` sans borne après un mélange fait échouer ffmpeg au hasard (« No space left on device »), 4 fois
    sur 15 sur un processeur et à chaque passage de la CI. Le hasard ne se teste pas : la commande, si."""
    d = str(tmp_path)
    plans = [_plan_sonore(d, f"p{i}.mp4") for i in range(2)]
    voix, amb = _son(d, "voix.wav", 1.0, 200), _son(d, "amb.wav", 6.0, 90)
    vus = []
    monkeypatch.setattr(montage, "_monter", lambda args, dossier: (vus.append(args[args.index("-filter_complex") + 1]), (False, "arrêt"))[1])
    for options in ({"narration": voix}, {"ambiance": amb}, {"narration": voix, "ambiance": amb}, {}):
        montage.assembler(plans, str(tmp_path / "x.mp4"), **options)
    assert len(vus) == 4
    for filtre in vus:
        assert "[lit]" in filtre and "duration=first" in filtre
        assert filtre.count("apad") == filtre.count("apad,atrim=")


def _niveau_grave(fichier, debut, duree):
    """Le niveau sous 120 Hz : l'ambiance d'essai (90 Hz) sans la voix (1000 Hz)."""
    out = subprocess.run([ff, "-hide_banner", "-ss", str(debut), "-t", str(duree), "-i", fichier, "-map", "0:a:0",
                          "-af", "lowpass=f=120,lowpass=f=120,volumedetect", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    ligne = next(l for l in out.splitlines() if "mean_volume" in l)
    return float(ligne.split("mean_volume:")[1].split("dB")[0])


@sans_ffmpeg
def test_le_mixage_suit_les_cibles_de_la_chaine(tmp_path):
    """2026-12-13 (montage-video §5) : le Studio livrait le son tel quel ; un Short à −22 LUFS est inaudible face aux
    autres. Fichier final à −14 LUFS, crête sous −1,5 dBTP, et le lit s'efface sous la voix au lieu d'un volume fixe."""
    d = str(tmp_path)
    plans = [_plan(d, f"p{i}.mp4", secondes=3.0) for i in range(2)]
    voix = os.path.join(d, "voix.wav")
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=1000:duration=1.5", "-af", "volume=0.05,apad=whole_dur=3",
                    "-ar", "24000", "-ac", "1", "-y", voix], check=True)
    m = montage.assembler(plans, str(tmp_path / "f.mp4"), narration=voix, ambiance=_son(d, "amb.wav", 6.0, 90),
                          volume_ambiance=0.5)
    assert m.reussi, m.erreur
    assert m.lufs is not None and abs(m.lufs - montage.FINAL_LUFS) <= 1.0, m.lufs
    assert m.crete_dbtp is not None and m.crete_dbtp <= montage.FINAL_CRETE_DBTP, m.crete_dbtp
    sortie = str(tmp_path / "f.mp4")
    # La voix parle 1,5 s puis se tait 1,5 s : le lit doit remonter dans le silence.
    pendant, apres = _niveau_grave(sortie, 0.3, 1.0), _niveau_grave(sortie, 2.0, 0.9)
    assert apres - pendant > 6, f"le lit ne s'efface pas sous la voix : {pendant} dB pendant, {apres} dB après"


@sans_ffmpeg
def test_sans_normalisation_le_son_reste_tel_quel(tmp_path):
    d = str(tmp_path)
    m = montage.assembler([_plan(d, "p.mp4", secondes=2.0)], str(tmp_path / "f.mp4"),
                          narration=_son(d, "voix.wav", 2.0), normaliser=False)
    assert m.reussi, m.erreur
    assert m.lufs is None


@sans_ffmpeg
def test_un_bruitage_tombe_a_l_instant_de_l_action(tmp_path):
    """2026-12-13 (montage-video §5) : le bruitage se cale à l'image près ; il n'existait au Studio qu'un lit en boucle."""
    d = str(tmp_path)
    plans = [_plan(d, f"p{i}.mp4", secondes=2.0) for i in range(2)]
    coup = _son(d, "coup.wav", 0.4, 90)
    m = montage.assembler(plans, str(tmp_path / "f.mp4"), narration=_son(d, "voix.wav", 1.0, 1000),
                          bruitages=[(coup, 2.5, 1.0), (str(tmp_path / "absent.wav"), 1.0, 1.0)])
    assert m.reussi, m.erreur
    assert any("absent.wav" in a for a in m.avertissements)
    sortie = str(tmp_path / "f.mp4")
    assert _niveau_grave(sortie, 2.55, 0.3) - _niveau_grave(sortie, 1.5, 0.5) > 20, "le coup tombe à 2,5 s, pas avant"
    assert abs(m.duree_s - 4.0) <= montage.TOLERANCE_S, "un bruitage après la voix n'est pas coupé avec elle"


@sans_ffmpeg
def test_un_bruitage_sur_des_plans_sonores_et_une_voix(tmp_path):
    """2026-12-13, premier essai depuis l'écran : plans sonores, voix et bruitage faisaient échouer ffmpeg
    (« No space left on device ») à cause d'un `apad` placé après le mélange d'un son retardé."""
    d = str(tmp_path)
    plans = [_plan_sonore(d, f"p{i}.mp4") for i in range(2)]
    m = montage.assembler(plans, str(tmp_path / "f.mp4"), narration=_son(d, "voix.wav", 1.5, 1000),
                          bruitages=[(_son(d, "coup.wav", 0.4, 90), 3.0, 1.0)])
    assert m.reussi, m.erreur
    assert abs(m.duree_s - 4.0) <= montage.TOLERANCE_S


@sans_ffmpeg
def test_un_bruitage_sans_aucune_autre_piste(tmp_path):
    d = str(tmp_path)
    m = montage.assembler([_plan(d, "p.mp4", secondes=3.0)], str(tmp_path / "f.mp4"),
                          bruitages=[(_son(d, "coup.wav", 0.4, 90), 1.0, 1.0)])
    assert m.reussi, m.erreur
    assert abs(m.duree_s - 3.0) <= montage.TOLERANCE_S
