"""Un relecteur qui parle avant de conclure n'est pas un relecteur qui échoue.

Test du site de présentation, 2026-10-21 : CODE_REVIEW (qwen3.8-27b-iq2s) a
rendu « Je commence par inspecter le workspace… » puis `VERDICT: PASS` avec ses
sections ; l'ancien lecteur, qui exigeait le verdict en première ligne, a
déclaré `verdict_invalide` et bloqué le travail. Faux échec de l'instrument.
Contrat remplacé avec l'accord explicite de l'opérateur (2026-10-21) : le
dernier bloc de verdict compte, la narration qui le précède est ignorée.
"""
from __future__ import annotations

from backend.factory import revues

SECTIONS = "\n\n## Findings\nAucun.\n\n## Notes\n- vérifié sur le disque"
CHANGES = "VERDICT: CHANGES\n\n## Findings\n1. src/calc.py:3 — add ne gère pas les flottants\n\n## Notes\n"


def test_la_narration_avant_le_verdict_est_ignoree():
    sortie = ("Je commence par inspecter le workspace réel.\n\n\n\nLes fichiers sont là.\n\n"
              "Toutes les validations passent. Je rédige le verdict.\n\nVERDICT: PASS" + SECTIONS)
    assert revues.lire_verdict(sortie).verdict == "PASS"


def test_un_changes_apres_narration_garde_ses_findings():
    v = revues.lire_verdict("Je relis le diff.\n\n" + CHANGES)
    assert v.verdict == "CHANGES" and v.findings[0]["emplacement"] == "src/calc.py:3"


def test_deux_verdicts_qui_se_contredisent_sont_invalides():
    sortie = "VERDICT: PASS\nVERDICT: CHANGES\n\n## Findings\n1. a.py:1 — x\n\n## Notes\n"
    assert revues.lire_verdict(sortie).verdict == "INVALIDE"


def test_un_verdict_cite_dans_la_narration_ne_vaut_pas_un_pass():
    # L'agent annonce ce qu'il écrira, puis conclut autrement : la contradiction gagne.
    sortie = "Je ne rendrai pas VERDICT: PASS sans preuve.\nVERDICT: CHANGES\n\n## Findings\nAucun.\n\n## Notes\n"
    assert revues.lire_verdict(sortie).verdict == "INVALIDE"


def test_un_verdict_sans_ses_sections_est_invalide():
    assert revues.lire_verdict("tout va bien\nVERDICT: CHANGES").verdict == "INVALIDE"
    assert revues.lire_verdict("VERDICT: PASS\n## Findings\nAucun.").verdict == "INVALIDE"


def test_une_reponse_sans_verdict_n_est_jamais_un_pass():
    for sortie in ("", "Le code me semble bon.", "VERDICT: APPROVE" + SECTIONS):
        assert revues.lire_verdict(sortie).verdict == "INVALIDE"


def test_un_pass_nu_sans_sections_est_accepte():
    """Test du site, 2026-10-22 : UX_REVIEW (gpt-oss) répondait `VERDICT: PASS`
    seul ; refusé faute de sections, le travail finissait BLOCKED
    verdict_invalide alors que le verdict était net."""
    v = revues.lire_verdict("Inspection faite.\nVERDICT: PASS")
    assert v.verdict == "PASS" and v.findings == []


def test_un_changes_nu_ou_un_pass_a_moitie_structure_reste_invalide():
    assert revues.lire_verdict("VERDICT: CHANGES").verdict == "INVALIDE"
    assert revues.lire_verdict("VERDICT: PASS\n## Findings\n").verdict == "INVALIDE"
