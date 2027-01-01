"""L'installeur parle la langue de la machine (2026-12-31).

L'incident : la page GitHub anglaise donne une commande à taper, et cette commande ne répondait qu'en français. Une phrase ajoutée sans
sa traduction le referait pour une ligne ; elle échoue ici."""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from backend.installation import commandes
from installer import cli, langue, paquet, verifications
from installer.systeme import Execution

RACINE = Path(__file__).resolve().parents[2]
#: Ce qui s'affiche pendant `installer`, `verifier`, `modeles` et le diagnostic.
FICHIERS = ("installer/cli.py", "installer/etapes.py", "installer/systeme.py", "installer/verifications.py", "installer/modeles.py",
            "backend/runtime/moteur.py", "backend/diagnostic.py", "installer/windows.py", "installer/liaison_windows.py",
            "installer/a_la_demande.py", "installer/rapport.py", "installer/emplacement.py", "installer/paquet.py")
#: Lancés aussi par Hermes OS, qui montre leurs lignes à l'écran : elles se traduisent donc aussi dans le cockpit.
RELAYES = ("installer/studio_windows.py", "installer/studio_carte.py", "installer/moteurs_windows.py", "installer/moteurs_linux.py",
           "installer/petits_modeles.py", "packaging/windows/atelier_docker.py", "packaging/windows/strata_qwen4.py")
#: Questions et réponses du terminal : lancé par Hermes OS, ce programme ne les pose pas.
TERMINAL = {
    "10 à 20", "à vérifier", "Accepter les licences de Krea 2 et de ReCaVSR ?",
    "Installer aussi MiniMax H3, en ayant le droit de l'utiliser ?", "Rien n'a été téléchargé.",
    "ComfyUI connaît tous les nœuds du Studio.", "aucune utilisable", "Carte : {} ; moteur : {}", "prêt : {}", "{} : aucune source publique connue",
}
#: Contenus et questions donnés à un modèle, sous-phrases traduites dans leur phrase, descriptions de fonctions asynchrones.
CONTENUS = {"Voir [[Budget]].", "Celles du [[Projet Phare]].", "# Dépenses", "Explique en dix lignes ce qu'est une éclipse.", "La recette demande trois œufs.",
            "Hermes OS range ici ce qu'il apprend : notes de projets, décisions, résumés. Tu peux tout lire et tout modifier.",
            "Bonjour, le ciel est bleu ce matin.", "Cherche sur internet les dernières nouvelles de la mission Artemis",
            "Combien font 17 + 25 ? Réponds par le nombre seul.", "Comment réinitialiser mon mot de passe ?", "De quelle couleur est le disque ? Un mot.",
            "Le chat dort sur le canapé", "Le cours du pétrole a baissé", "Le train part à 8 h 12.", "Un félin sommeille dans le salon",
            "Mon programme Python plante avec une segmentation fault, aide-moi à le corriger", "Écris un poème sur l'automne",
            "Pour changer de mot de passe, ouvrez Compte puis Sécurité.", "installation de %s",
            "Résume en une phrase : la réunion de mardi est déplacée à jeudi 15 h, car Paul est absent.",
            ". Double-clique sur « {} » dans Documents\\HERMES : il te guide pas à pas", ". Personne ne l'a encore essayé sur une carte comme la tienne",
            "redémarre le PC", "WSL ou Docker Desktop ne s'est pas installé :", ", à {} jetons par seconde", "cette carte ({} Go) ou la mémoire du PC ne suffit pas :"}
#: Des morceaux, traduits une fois la phrase entière composée, ou des textes qui ne s'affichent pas ici.
MORCEAUX = {
    " : ne répond pas", " ; désactivé, sans préréglage qui le dise voulu", " ; le service est éteint, mais il ne pourrait pas démarrer",
    ", le reste n'a pas pu être joué", ", avec {}", "aucun moteur utilisable. À faire : {}", "écarté  {} {} : {}", "retenu  {} {} ({}, KV mixte {})",
    "  à blanc : ",
    "  Démarrage avec la session : ", "Nœuds inconnus de ComfyUI : ",
    # L'aide d'un programme que seule la fenêtre d'installation lance.
    "ce que Hermes OS téléchargera une fois ouvert", "celle de la fenêtre d'installation", "dossier des modèles, sur un autre disque ; il finit par {}",
    # Une description de tâche, un essai du modèle, une ligne de service.
    "Un passage : ouvrir ce qui vient d'être téléchargé, fermer ce qui a été retiré, endormir ce qui ne sert plus.",
    "Écris une fonction Python qui trie des versions sémantiques.", "[hermes-os] le moteur est sorti avant d'être prêt (code {}) : nouvel essai dans {} s",
    "# Ajouté par `python -m installer` : modifiable, jamais réécrit.",
}
FRANCAIS = re.compile(r"[éèàêçôûî]|\b(le|la|les|un|une|des|du|de|est|pas|pour|avec|sans|dans|ou|ce|ne|puis|aucune?|voir|sur)\b", re.I)


def _phrases(chemin: str) -> set[str]:
    arbre = ast.parse((RACINE / chemin).read_text(encoding="utf-8"))
    ecartes: set[int] = set()
    for n in ast.walk(arbre):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr):
            ecartes.add(id(n.body[0].value))
        if isinstance(n, ast.JoinedStr):
            ecartes |= {id(v) for v in n.values}
    trouvees = set()
    for n in ast.walk(arbre):
        if id(n) in ecartes:
            continue
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            trouvees.add(n.value)
        elif isinstance(n, ast.JoinedStr):
            trouvees.add("".join(str(v.value) if isinstance(v, ast.Constant) else "{}" for v in n.values))
    # Ni script PowerShell ni fichier de configuration : ce sont des programmes, pas des phrases.
    return {t for t in trouvees if " " in t.strip() and FRANCAIS.search(t) and "Get-ScheduledTask" not in t and "mcp_servers:" not in t}


@pytest.fixture
def anglais(monkeypatch):
    monkeypatch.setenv("HERMES_LANGUE", "en")


@pytest.mark.parametrize("chemin", FICHIERS + RELAYES)
def test_aucune_phrase_de_l_installeur_ne_reste_en_francais(chemin, anglais):
    oubliees = [p for p in sorted(_phrases(chemin) - MORCEAUX)
                for ligne in p.split("\n") if FRANCAIS.search(langue.tr(ligne.replace("{}", "7")))]
    assert not oubliees, f"à traduire dans installer/langue.py : {oubliees}"


def test_les_trous_sont_les_memes_dans_les_deux_langues():
    assert not [f for f, a in langue.ANGLAIS.items() if f.count("{}") != a.count("{}")]


def test_une_phrase_composee_est_traduite_jusque_dans_ses_trous(anglais):
    assert langue.tr("  MANQUE  Matériel : carte AMD, 16.0 Gio de VRAM") == "  MISSING Hardware: AMD card, 16.0 GiB of VRAM"
    assert langue.tr("aucun ne convient (binaire introuvable) : pas d'inférence locale") == "none is suitable (binary not found): no local inference"
    assert langue.tr("  LLAMACPP_GGUF_DIR : conservé") == "  LLAMACPP_GGUF_DIR: kept"  # vu en français sur un Ubuntu neuf
    assert langue.tr("/chemin/inconnu") == "/chemin/inconnu"


@pytest.mark.parametrize(("variables", "attendue"), [
    ({"LANG": "en_US.UTF-8"}, "en"), ({"LANG": "de_DE.UTF-8"}, "en"), ({"LANG": "fr_FR.UTF-8"}, "fr"), ({"LANG": "C.UTF-8"}, "en"), ({}, "en"),
    ({"LANG": "en_US.UTF-8", "LC_ALL": "fr_CA.UTF-8"}, "fr"), ({"LANG": "fr_FR.UTF-8", "HERMES_LANGUE": "en"}, "en"),
])
@pytest.mark.skipif(sys.platform == "win32", reason="Windows dit sa langue autrement")
def test_python_et_les_scripts_choisissent_la_meme_langue(variables, attendue, monkeypatch):
    for v in ("LANG", "LC_ALL", "LC_MESSAGES", "HERMES_LANGUE"):
        monkeypatch.delenv(v, raising=False)
    for v, valeur in variables.items():
        monkeypatch.setenv(v, valeur)
    assert langue.langue() == attendue
    for script in ("install.sh", "hermes-os-frontend"):
        source = (RACINE / "packaging" / "omarchy" / script).read_text(encoding="utf-8")
        fonction = source[source.index("dire() {"):]
        fonction = fonction[:fonction.index("\n}\n") + 3]
        assert subprocess.run(["bash", "-c", fonction + "dire fr en"], capture_output=True, text=True).stdout.strip() == attendue
        assert not re.search(r"^\s*echo \"[^\"$]*[éèà]", source, re.M), f"{script} : une phrase sans anglais, passer par `dire`"


def test_les_commandes_anglaises_font_la_meme_chose(monkeypatch):
    recues: list[tuple[str, bool]] = []
    for nom in cli.COMMANDES:
        monkeypatch.setitem(cli._ACTIONS, nom, lambda ex, args, nom=nom: recues.append((nom, ex.a_blanc)) or 0)
    for lang in ("fr", "en"):
        monkeypatch.setenv("HERMES_LANGUE", lang)
        for nom, autre in cli.EN_ANGLAIS.items():
            option = [] if nom == "verifier" else ["--dry-run"]
            assert cli.main([nom, *option]) == cli.main([autre, *option]) == 0
    assert recues == [(nom, nom != "verifier") for _ in range(2) for nom in cli.EN_ANGLAIS for _ in range(2)]


def test_verifier_s_affiche_en_anglais(anglais, capsys, monkeypatch):
    monkeypatch.setattr(verifications, "tout", lambda ex, b="": (
        [verifications.Point("Node.js", verifications.MANQUE, "introuvable", "sudo apt install nodejs")], None))
    assert cli.main(["check"], ex=Execution(systeme="Linux")) == 1
    assert "MISSING Node.js: not found" in capsys.readouterr().out


#: L'écran « État de l'installation » : ce que disent ses lignes.
ECRAN = tuple(f"backend/installation/{f}.py" for f in ("registre", "principal", "essais", "service", "agent", "commandes"))


@pytest.mark.parametrize("chemin", ("installer/maj_windows.py",) + RELAYES + ECRAN)
def test_ce_que_le_cockpit_relaie_est_traduit_dans_le_cockpit(chemin):
    """La mise à jour sous Windows affichait « Arrêt de Hermes OS » dans une interface en anglais (2026-12-31)."""
    cockpit = json.loads((RACINE / "frontend/src/langues/en.json").read_text(encoding="utf-8"))
    motifs = [re.compile("(.+?)".join(map(re.escape, k.split("{}")))) for k in cockpit if len(re.findall(r"[^\W\d_]", k.replace("{}", ""))) >= 5]  # « {} : {} » accepterait tout
    phrases = {ligne.strip() for p in _phrases(chemin) - MORCEAUX for ligne in p.split("\n") if FRANCAIS.search(ligne)}
    aide = {k for k in phrases if re.search(r"help=.*" + re.escape(k), (RACINE / chemin).read_text(encoding="utf-8"))}
    assert not [p for p in sorted(phrases - aide - TERMINAL - CONTENUS) if not any(m.fullmatch(p.replace("{}", "7")) for m in motifs)]


def test_la_fenetre_windows_transmet_sa_langue(monkeypatch):
    assert "-m installer.paquet --langue ' + ActiveLanguage" in (RACINE / "packaging/windows/HermesOS.iss").read_text(encoding="utf-8-sig")
    monkeypatch.setenv("HERMES_LANGUE", "fr")
    monkeypatch.setenv("HERMES_PAQUET_SUIVI", "1")
    vues = []
    monkeypatch.setattr(paquet, "installer", lambda *a, **k: vues.append(langue.langue()) or 0)
    assert paquet.main(["--langue", "en"]) == 0 and vues == ["en"]


def test_hermes_os_recoit_du_francais_que_son_ecran_traduit(monkeypatch):
    monkeypatch.setenv("HERMES_LANGUE", "en")
    lignes: list[str] = []
    commandes.executer([sys.executable, "-c", "from installer.langue import tr; print(tr('  prêt : 7'))"], lignes.append)
    assert lignes == ["prêt : 7"]
