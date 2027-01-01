"""Un site livré, ouvert dans Chromium (`backend/mission/site_statique.py`).

Incident nommé : run 8 du 2026-10-07, site vitrine vérifié `reussi` au-dessus
d'une FAQ dont aucun bouton ne s'ouvrait — `initFaq` cherchait le bouton à
l'intérieur du `<h3>` qui le contenait.
"""
from __future__ import annotations

from pathlib import Path

from backend.mission import site_statique
from backend.mission.verification import snapshot, verify

FAQ_CASSEE = """<!doctype html><html><body>
<h3><button aria-expanded="false" class="q">Question ?</button></h3><div hidden>R</div>
<script>
  // L'effet du run 8 : le script cherche ses boutons là où le HTML ne les
  // met pas, n'accroche aucun écouteur, et ne lève rien.
  document.querySelectorAll('.faq__item > button').forEach(b =>
    b.addEventListener('click', () => b.setAttribute('aria-expanded', 'true')));
</script></body></html>"""

FAQ_SAINE = FAQ_CASSEE.replace("'.faq__item > button'", "'h3 > button'")


def _site(racine: Path, html: str, **fichiers: str) -> Path:
    (racine / "index.html").write_text(html, encoding="utf-8")
    for nom, contenu in fichiers.items():
        (racine / nom).write_text(contenu, encoding="utf-8")
    return racine


def test_le_bouton_inerte_de_la_faq_du_run_8_est_vu(tmp_path):
    r = site_statique.verdict(str(_site(tmp_path, FAQ_CASSEE)), ["index.html"])
    assert r["ran"] and site_statique.contredit(r)
    assert {d["genre"] for d in r["defauts"]} == {"bouton_inerte"}


def test_la_faq_reparee_passe(tmp_path):
    r = site_statique.verdict(str(_site(tmp_path, FAQ_SAINE)), ["index.html"])
    assert r["ran"] and r["defauts"] == [] and not site_statique.contredit(r)


def test_erreur_js_et_script_local_absent(tmp_path):
    html = ('<!doctype html><html><body><script src="js/absent.js"></script>'
            '<script>null.x()</script></body></html>')
    r = site_statique.verdict(str(_site(tmp_path, html)), ["index.html"])
    genres = {d["genre"] for d in r["defauts"]}
    assert genres == {"erreur_js", "ressource_absente"}


def test_une_police_distante_n_est_pas_un_defaut_et_le_reseau_est_coupe(tmp_path):
    # Hors ligne, Google Fonts échoue : ce n'est pas le site qui est cassé.
    html = ('<!doctype html><html><head><link rel="stylesheet" '
            'href="https://fonts.googleapis.com/css2?family=Inter"></head><body>ok</body></html>')
    r = site_statique.verdict(str(_site(tmp_path, html)), ["index.html"])
    assert r["defauts"] == []


def test_une_lightbox_vide_n_est_pas_une_image_cassee(tmp_path):
    # Mesuré sur le site du run 8 : `src=""` se résout en URL de la page.
    html = '<!doctype html><html><body><img class="lightbox" src="" alt=""></body></html>'
    assert site_statique.verdict(str(_site(tmp_path, html)), ["index.html"])["defauts"] == []


def test_un_css_touche_fait_ouvrir_l_index(tmp_path):
    _site(tmp_path, FAQ_CASSEE, **{"style.css": "body{}"})
    assert site_statique.verdict(str(tmp_path), ["style.css"])["pages"] == ["index.html"]


def test_rien_de_web_touche_rien_d_ouvert(tmp_path):
    _site(tmp_path, FAQ_CASSEE, **{"notes.md": "x"})
    assert site_statique.verdict(str(tmp_path), ["notes.md"]) is None


def test_sans_navigateur_on_ne_conclut_rien(tmp_path, monkeypatch):
    def _absent(*_a):
        raise RuntimeError("Executable doesn't exist")
    monkeypatch.setattr(site_statique, "_ouvrir", _absent)
    r = site_statique.verdict(str(_site(tmp_path, FAQ_CASSEE)), ["index.html"])
    assert r["ran"] is False and not site_statique.contredit(r)


def test_la_verification_de_mission_contredit_un_site_casse(tmp_path):
    avant = snapshot(str(tmp_path))
    _site(tmp_path, FAQ_CASSEE)
    resultat = verify("m-8", True, str(tmp_path), avant, snapshot(str(tmp_path)))
    assert resultat.site_casse and resultat.contradicted
    assert resultat.as_dict()["site"]["defauts"][0]["genre"] == "bouton_inerte"


def test_un_echec_annonce_n_ouvre_pas_le_navigateur(tmp_path, monkeypatch):
    monkeypatch.setattr(site_statique, "_ouvrir", lambda *_: (_ for _ in ()).throw(AssertionError))
    avant = snapshot(str(tmp_path))
    _site(tmp_path, FAQ_CASSEE)
    assert verify("m", False, str(tmp_path), avant, snapshot(str(tmp_path))).site is None


BANDEAU_COLONNE = """<!doctype html><html lang="fr"><head><meta name="viewport" content="width=device-width"><title>t</title>
<style>.site-header { position: fixed; inset: 0 auto 0 0; background: rgba(0,0,0,.8); backdrop-filter: blur(10px); }</style></head>
<body><header class="site-header"><nav><a href="#a">Accueil</a></nav></header><main><h1>Titre</h1><p>Texte</p></main></body></html>"""

BANDEAU_BARRE = BANDEAU_COLONNE.replace("inset: 0 auto 0 0;", "inset: 0 0 auto 0;")


def test_le_bandeau_fixe_pleine_hauteur_du_site_aube_de_tiel_coder_est_mesure(tmp_path):
    """Site Aube du 2026-10-31 : `inset: 0 auto 0 0` fait du bandeau une colonne de toute la hauteur ; revues sans objection."""
    prises = site_statique.capturer(str(_site(tmp_path, BANDEAU_COLONNE)), ["index.html"])
    assert prises["ran"]
    assert any(m.get("bandeaux_envahissants") for m in prises["mesures"])
    saine = site_statique.capturer(str(_site(tmp_path / "ok" if (tmp_path / "ok").mkdir() is None else tmp_path, BANDEAU_BARRE)),
                                   ["index.html"])
    assert saine["ran"] and not any(m.get("bandeaux_envahissants") for m in saine["mesures"])


def _titre(corps: str) -> str:
    return f"<!doctype html><html><head><style>@media (max-width:700px){{ h2 br {{ display:none }} }}</style></head><body><h2>{corps}</h2></body></html>"


def test_les_mots_colles_sur_telephone_sont_vus(tmp_path):
    """2026-12-31 : « Une histoirede geste » livré, noté 28/28 et validé par deux relectures ; l'opérateur l'a vu en l'ouvrant."""
    r = site_statique.verdict(str(_site(tmp_path, _titre("Une histoire<br>de geste"))), ["index.html"])
    assert [(d["genre"], d["vue"]) for d in r["defauts"]] == [("mots_colles", "mobile")]
    assert "histoirede geste" in r["defauts"][0]["detail"] and site_statique.contredit(r)


def test_un_retour_masque_qui_garde_son_espace_n_est_pas_un_defaut(tmp_path):
    for corps in ("Une histoire <br>de geste", "Une histoire<br> de geste", "Une histoire<br>\n   de geste"):
        assert site_statique.verdict(str(_site(tmp_path, _titre(corps))), ["index.html"])["defauts"] == [], corps


def test_un_guillemet_rejete_seul_a_la_ligne_est_vu_seulement_quand_il_l_est(tmp_path):
    """2026-12-31 : le guillemet fermant de « Le temps est un ingrédient. » seul sur sa ligne, au téléphone."""
    page = "<!doctype html><html><body><p style='font:20px monospace;width:%s'>« Le temps est un ingrédient.%s»</p></body></html>"
    etroit = site_statique.verdict(str(_site(tmp_path, page % ("29ch", " "))), ["index.html"])
    assert {d["genre"] for d in etroit["defauts"]} == {"ponctuation_isolee"}
    assert site_statique.verdict(str(_site(tmp_path, page % ("40ch", " "))), ["index.html"])["defauts"] == []
    assert site_statique.verdict(str(_site(tmp_path, page % ("29ch", "&nbsp;"))), ["index.html"])["defauts"] == []
