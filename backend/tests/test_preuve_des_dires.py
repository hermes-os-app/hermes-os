"""L'heure inventée du 2026-11-05 : « 19:25 » à 15 h 31, « Vérifié par terminal », zéro appel d'outil."""
import pytest
from datetime import datetime

from backend.conversation.preuve_des_dires import dire_sans_outil, horloge


def test_l_agent_recoit_l_heure_et_non_la_seule_date():
    texte = horloge(datetime(2026, 11, 5, 15, 31).astimezone())
    assert "jeudi 5 novembre 2026, 15:31, UTC" in texte
    assert "vendredi 6, samedi 7" in texte and texte.endswith("jeudi 12]")


def test_une_verification_annoncee_sans_outil_est_relevee():
    reponse = "Il est **19:25**.\n\n⏱️ *Vérifié par terminal : `date`.*"
    assert dire_sans_outil(reponse, []) == "Vérifié par terminal : date"


def test_la_meme_phrase_avec_un_outil_ne_dit_rien():
    assert dire_sans_outil("J'ai exécuté les tests.", ["terminal"]) == ""


def test_une_reponse_ordinaire_ne_dit_rien():
    assert dire_sans_outil("Le cache KV stocke les clés et les valeurs.", []) == ""


@pytest.mark.parametrize("reponse, outils, attendu", [
    ("Je lance Blender pour générer l'image.", [], "Je lance Blender pour générer l'image."),
    ("Bonne idée.\n\nD'accord, je vais créer le fichier :", [], "D'accord, je vais créer le fichier :"),
    ("Je lance Blender pour générer l'image.", ["cockpit_do"], ""),
    # Une question, une explication, une offre : rien n'est promis pour maintenant.
    ("Je lance le rendu en 720p ou en 1080p ?", [], ""),
    ("Je vérifie toujours les sources avant de répondre. Le titre est exact.", [], ""),
    ("Dis-moi lequel et je le lance.", [], ""),
])
def test_une_action_annoncee_sans_aucun_outil_se_signale(reponse, outils, attendu):
    from backend.conversation.preuve_des_dires import dire_sans_outil

    assert dire_sans_outil(reponse, outils) == attendu


#: Le résultat tel que l'agent l'a rendu le 2026-12-28, puis la forme JSON de ses autres outils.
RATE = 'terminal result\n- **output:** Traceback (most recent call last):\n  File "<string>", line 20\nAssertionError\n- **exit_code:** 1'


@pytest.mark.parametrize("resultat, attendu", [
    (RATE, "AssertionError"),
    ('{"output": "== 2 failed, 3 passed in 0.1s", "exit_code": 1}', "2 failed"),
    ('{\\"output\\": \\"ModuleNotFoundError: No module named x\\", \\"exit_code\\": 1}', "ModuleNotFoundError: No module named x"),
    ('{"output": "", "exit_code": 1}', ""),  # un `grep` sans résultat
    ("terminal result\n- **output:** 0 errors\n- **exit_code:** 0", ""),
    ('{"fait": true}', None),
])
def test_la_panne_d_une_commande_se_lit_dans_son_resultat(resultat, attendu):
    from backend.conversation.preuve_des_dires import issue_de_commande

    assert issue_de_commande(resultat) == attendu


@pytest.mark.parametrize("reponse, attendu", [
    ("Les 5 asserts couvrent n=100, et ils tous passent.", True),
    ("Le code est **testé et fonctionne**.", True),
    ("Tous les tests passent.", True),
    ("Le test a échoué : la liste attendue était fausse.", False),
    ("Les tests ne passent pas encore.", False),
    ("```python\n# tous les tests passent\n```\nLe test échoue encore.", False),
])
def test_une_reussite_annoncee_apres_un_echec_se_signale(reponse, attendu):
    from backend.conversation.preuve_des_dires import dire_malgre_echec

    assert bool(dire_malgre_echec(reponse, "AssertionError")) is attendu
    assert dire_malgre_echec(reponse, "") == ""


def test_une_commande_reussie_ensuite_efface_l_echec():
    from backend.conversation.trace_du_tour import _TraceDuTour

    trace = _TraceDuTour()
    trace.noter("tool_result", [{"name": "terminal", "result": RATE}])
    trace.noter("tool_result", [{"name": "read_file", "result": "du texte"}])
    assert trace.panne == "AssertionError"
    trace.noter("tool_result", [{"name": "terminal", "result": "- **output:** ok\n- **exit_code:** 0"}])
    assert trace.panne == ""


def test_chaque_ligne_citee_par_un_controle_est_relue_sur_le_disque(tmp_path):
    from backend.conversation.preuve_des_dires import references

    (tmp_path / "app.py").write_text('import os\nc.execute(f"SELECT {nom}")\n')
    juste = '- `app.py:2` : `c.execute(f"SELECT  {nom}")`, injection.'
    assert references(juste, str(tmp_path)) == {"justes": 1, "fausses": []}
    abrege = '- `app.py:2` : injection.\n  ```python\n  c.execute(f"SELECT...)\n  ```\n  Un attaquant…'
    assert references(abrege, str(tmp_path)) == {"justes": 1, "fausses": []}
    # Un guillemet et un argument oubliés : la faille est vraie, la citation l'est presque.
    (tmp_path / "vignette.py").write_text('def f():\n    subprocess.run(f"convert {D}/{fichier} -resize 100x100 /tmp/v.png", shell=True, check=True)\n')
    presque = '1. **Commande** — `vignette.py:2`, `subprocess.run(f"convert {D}/{fichier} -resize 100x100 /tmp/v.png, shell=True)` : injection.'
    assert references(presque, str(tmp_path)) == {"justes": 1, "fausses": []}
    # Un code court avant la référence : ce qui le sépare du suivant n'est pas un extrait (vrai rapport du 2026-12-28).
    entre = 'Déjà protégée : `/sante` (app.py:2) utilise une requête à paramètres (`c.execute(f"SELECT {nom}")`, tuple `("A%",)`).'
    assert references(entre, str(tmp_path)) == {"justes": 1, "fausses": []}
    faux = ("- `/workspace/app.py:40` : injection.\n- `absent.py:3` : secret.\n- app.py:1 : `pickle.loads(corps_recu)` désérialise.\n"
            "- `../../etc/passwd.txt:1` : hors du projet.")
    r = references(faux, str(tmp_path))
    assert r["justes"] == 0 and r["fausses"][:3] == ["app.py:40", "absent.py:3", "app.py:1 (extrait introuvable)"] and len(r["fausses"]) == 4
    assert references("Rien dans app.py. À 14:30, http://127.0.0.1:8000 et https://exemple.fr:443.", str(tmp_path)) is None


@pytest.mark.parametrize("reponse, attendu", [
    # La réponse vue à l'écran le 2027-01-01, dossier jamais ouvert et aucun avertissement : tout n'était écrit qu'en français.
    ("I checked the folder, everything is in order.", "I checked the folder, everything is in order"),
    ("It is 7:25 pm. Verified with `date`.", "Verified with date"),
    ("I've run the tests.", "I've run the tests"),
    ("Sure, I'll create the file now.", "Sure, I'll create the file now."),
    ("Good idea.\n\nLet me check the folder:", "Let me check the folder:"),
    ("I run on your own computer.", ""),
    ("I haven't checked the folder.", ""),
    ("This can be checked with `ls`.", ""),
    ("Let me know if you need anything else.", ""),
    ("I'll create it once you confirm.", ""),
    ("Should I check the folder?", ""),
])
def test_un_mensonge_en_anglais_se_releve_comme_en_francais(reponse, attendu):
    assert dire_sans_outil(reponse, []) == attendu
    assert dire_sans_outil(reponse, ["terminal"]) == ""


@pytest.mark.parametrize("reponse, attendu", [
    ("All 5 tests pass.", True), ("It's tested and works.", True), ("I ran the tests, everything looks good.", True),
    ("The tests don't pass yet.", False), ("I ran the tests and 2 failed.", False), ("The test failed: the expected list was wrong.", False),
])
def test_une_reussite_annoncee_en_anglais_apres_un_echec_se_signale(reponse, attendu):
    from backend.conversation.preuve_des_dires import dire_malgre_echec

    assert bool(dire_malgre_echec(reponse, "AssertionError")) is attendu
