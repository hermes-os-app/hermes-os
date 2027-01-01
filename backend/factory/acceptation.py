"""Les tests d'acceptation : écrits avant le code, par un autre rôle que le constructeur, et posés par Hermes OS.

Six essais réels (2026-11-01) : tests verts et revues PASS sur un bandeau cassé, Carnet jamais fini, et chaque revue payée
~5 min pour un avis qui ne prouvait rien. Le constructeur écrivait ses propres tests : il se corrigeait lui-même. Ici
TEST_DESIGNER rend le code des tests **dans sa réponse** (il reste en lecture seule) ; Hermes OS les pose dans
`.hermes/acceptation/`, les rejoue dans l'atelier après chaque incrément et rétablit ceux qu'un rôle aurait touchés. Le
dossier est hors de la découverte de pytest et hors des changements mesurés : un test d'une tâche à venir, encore rouge,
ne contredit pas la vérification d'une mission.

Rendre un test vert n'est pas un argument du modèle : c'est le disque, exécuté sans réseau.
"""
from __future__ import annotations

import ast
import builtins
import re
import sys
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

DOSSIER = ".hermes/acceptation"
FICHIER_DEPENDANCES = f"{DOSSIER}/requirements.txt"
#: Au-delà, le segment du prompt nomme les fichiers au lieu de les recopier : le constructeur les ouvre.
SEGMENT_MAX = 16_000
_BLOC = re.compile(r"^FICHIER:\s*`?([^\s`]+)`?\s*\n+```[\w+-]*\n(.*?)^```\s*$", re.M | re.S)
_DEPENDANCES = re.compile(r"^DEPENDANCES:\s*(.+)$", re.M)
_AUCUN = re.compile(r"^AUCUN_TEST:\s*(.+)$", re.M)
#: Fixtures partagées entre les fichiers de tests : posé et protégé comme eux, jamais compté comme un test.
CONFTEST = "conftest.py"
_NOM_PY = re.compile(r"^test_[A-Za-z0-9_]+\.py$")
_NOM_JS = re.compile(r"^[A-Za-z0-9_]+\.test\.mjs$")
_PAQUET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,_-]+\])?([<>=!~]=?[A-Za-z0-9.*]+)?$")


_BLOC_SANS_NOM = re.compile(r"^```(?:python|py)\s*\n(.*?)^```\s*$", re.M | re.S)
NOM_PAR_DEFAUT = "test_t1_acceptation.py"


class TestsIllisibles(ValueError):
    pass


_METADONNEE_EN_FIN = re.compile(r"\n[ \t]*DEPENDANCES:[^\n]*\s*\Z")


def _sans_metadonnee(contenu: str) -> str:
    """Retire une ligne `DEPENDANCES: …` écrite à la fin du bloc de code au lieu d'après lui.

    m9 du 2026-11-11 (fact_7745ed06b9a9) : posée dans `t1_….test.mjs`, elle y est une étiquette JavaScript valide suivie
    d'un nom inconnu — `ReferenceError: aucune is not defined`, les 24 tests en échec, et le constructeur a travaillé
    32 min contre un fichier de tests qu'il n'a pas le droit de corriger. La ligne reste lue comme métadonnée."""
    return _METADONNEE_EN_FIN.sub("\n", contenu)


def _mots_cles_traduits(contenu: str) -> str:
    """`en` → `in` et `pas en` → `not in`, sur les seuls noms du code (jamais dans une chaîne ni un commentaire).

    m4 du 2026-11-14 : sous une consigne en français, Tiel a écrit `for valeur en ligne:` et `assert "Chien" pas en titres`,
    deux fois ; les deux fichiers de tests ont été refusés, le travail est parti sans tests d'acceptation, et une revue
    muette l'a bloqué alors que le juge caché donnait 23/23. Le remplacement garde la longueur de chaque mot : il n'est
    gardé que si le fichier compile ensuite."""
    import io
    import tokenize

    try:
        jetons = [j for j in tokenize.generate_tokens(io.StringIO(contenu).readline) if j.type == tokenize.NAME]
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return contenu
    lignes = contenu.splitlines(keepends=True)
    for i, j in enumerate(jetons):
        suivant = jetons[i + 1] if i + 1 < len(jetons) else None
        neuf = "in" if j.string == "en" else "not" if j.string == "pas" and suivant and suivant.string == "en" else ""
        if neuf:
            (l, c) = j.start
            lignes[l - 1] = lignes[l - 1][:c] + neuf + lignes[l - 1][c + len(j.string):]
    return "".join(lignes)


def _imports_ajoutes(contenu: str) -> tuple[str, list[str]]:
    """Les `import` oubliés d'un module de la bibliothèque standard ou de pytest, ajoutés en tête : `(contenu, modules)`.

    Relecture du 2026-12-30 des 22 réponses refusées : `os`, `sqlite3` (deux fois) ou `pytest` jamais importé, et tout le travail partait
    sans ce fichier de tests. Un nom inconnu qui n'est pas un module reste un refus : lui seul le modèle sait ce qu'il voulait dire."""
    try:
        manquants = noms_inconnus(contenu)
        arbre = ast.parse(contenu)
    except SyntaxError:
        return contenu, []
    if not manquants or any(n != "pytest" and n not in sys.stdlib_module_names for n in manquants):
        return contenu, []
    # Après la docstring et les `from __future__`, qui doivent rester en tête.
    ligne = 0
    for noeud in arbre.body:
        if (isinstance(noeud, ast.Expr) and isinstance(noeud.value, ast.Constant) and isinstance(noeud.value.value, str)) \
                or (isinstance(noeud, ast.ImportFrom) and noeud.module == "__future__"):
            ligne = noeud.end_lineno or ligne
        else:
            break
    lignes = contenu.splitlines(keepends=True)
    if ligne and not lignes[ligne - 1].endswith("\n"):
        lignes[ligne - 1] += "\n"
    return "".join([*lignes[:ligne], *(f"import {n}\n" for n in manquants), *lignes[ligne:]]), manquants


def _defaut_du_fichier(nom: str, contenu: str) -> str:
    """Pourquoi ce fichier ne peut pas être posé ; vide s'il le peut."""
    if not (nom == CONFTEST or _NOM_PY.match(nom) or _NOM_JS.match(nom)):
        return f"nom de fichier hors contrat : {nom}"
    if nom.endswith(".py"):
        try:
            compile(contenu, nom, "exec", dont_inherit=True)
        except SyntaxError as exc:
            return f"{nom}:{exc.lineno} : {exc.msg}"
        inconnus = noms_inconnus(contenu)
        if inconnus:
            return f"{nom} : noms jamais importés ni définis : {', '.join(inconnus)}"
        oublis = fixtures_oubliees(contenu)
        if oublis:
            return f"{nom} : fixture lue sans être déclarée en paramètre : {', '.join(oublis)}"
    else:
        return _test_js_impossible(nom, contenu)
    return ""


#: Deux tests qu'aucun code ne peut réussir, et que le constructeur n'a pas le droit de corriger. Travail
#: fact_2bd0b76f7f6e (2026-12-23) : le module était bon en 13 min, puis plus d'une heure perdue sur ces deux lignes.
_OPPOSE_ATTENDU = re.compile(r"\b(?:strictEqual|deepStrictEqual|equal|deepEqual)\([^\n]*,\s*-\s*(?!Infinity\b)[A-Za-z_$(]")
_SUITE_DANS_UN_TEST = re.compile(r"""\bnpm(?:\.cmd)?['"]\s*,\s*\[\s*['"](?:test|t|run)\b|['"`]\s*(?:npm (?:run )?test|node --test)\b|\[\s*['"]--test['"]""")


def _test_js_impossible(nom: str, contenu: str) -> str:
    for n, ligne in enumerate(contenu.splitlines(), 1):
        if _OPPOSE_ATTENDU.search(ligne):
            return (f"{nom}:{n} : l'opposé d'une valeur sert d'attendu ; quand elle vaut 0, `-0` et `0` sont différents pour "
                    "`node:assert/strict`. Vérifie que la somme des deux vaut 0")
        if "exec" in contenu and _SUITE_DANS_UN_TEST.search(ligne) and re.search(r"\b(?:exec|spawn)\w*\(", ligne):
            return (f"{nom}:{n} : la suite du projet est lancée depuis un test ; sous `node --test`, elle hérite de "
                    "NODE_TEST_CONTEXT et ne rend plus de résumé. Hermes OS lance déjà `npm test` lui-même : retire ce test")
    return ""


#: Un bloc nommé autrement que par `FICHIER:` : par un commentaire en première ligne du code, ou par une ligne qui ne porte
#: que le nom juste avant la clôture ouvrante (titre, gras, code en ligne).
_BLOC_COMMENTE = re.compile(
    r"^```[\w+-]*\n[ \t]*(?:#|//)\s*(?:FICHIER:\s*)?`?([\w./\\-]+\.(?:py|mjs))`?(?:[ \t]+[-—–:][^\n]*)?[ \t]*\n(.*?)^```\s*$",
    re.M | re.S)
_BLOC_TITRE = re.compile(
    r"^(?:#{1,4}[ \t]*|[-*][ \t]+)?(?:\*\*)?`?([\w./\\-]+\.(?:py|mjs))`?(?:\*\*)?[ \t]*:?[ \t]*\n+```[\w+-]*\n(.*?)^```\s*$",
    re.M | re.S)
#: La réponse coupée au milieu du dernier fichier : la clôture fermante n'est jamais venue.
_BLOC_COUPE = re.compile(r"^FICHIER:\s*`?<?([^\s`<>]+)>?`?\s*\n+```[\w+-]*\n((?:(?!^```).)*)\Z", re.M | re.S)
_DEBUT_DE_TEST = re.compile(r"^(?:(?:async\s+)?def\s+test\w*|class\s+Test\w*|(?:test|it|describe)\s*\()", re.M)


def _apres_redemarrage(nom: str, contenu: str) -> str:
    """Le fichier repris depuis son dernier redémarrage. `frole_4c834ae65512` (m4, 2026-11-07) : `test_t3.py` repartait
    au milieu d'une ligne, `client.get("/FICHIER: test_t3.py` puis une nouvelle clôture ouvrante."""
    m = None
    for m in re.finditer(r"FICHIER:\s*`?" + re.escape(nom) + r"`?[ \t]*\n```[\w+-]*\n", contenu):
        pass
    return contenu[m.end():] if m else contenu


def _sans_dernier_test(nom: str, contenu: str) -> str:
    """Le fichier d'une réponse coupée, privé de son dernier test, inachevé ; vide s'il n'en reste aucun."""
    debuts = [m.start() for m in _DEBUT_DE_TEST.finditer(contenu)]
    if len(debuts) < 2:
        return ""
    garde = contenu[:debuts[-1]].rstrip() + "\n"
    return garde if not _defaut_du_fichier(nom, garde) else ""


def _blocs(texte: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Les `(nom, contenu)` de la réponse, et ce qui a été toléré pour les lire.

    Banc du 2026-10-29 au 11-12 : 13 réponses de TEST_DESIGNER illisibles (175 min perdues), dont 8 auraient été lues avec
    trois tolérances : le nom en commentaire de la première ligne du code ou en titre juste avant lui, le nom entre
    chevrons (`<test_x.py>`) ou laissé en gabarit (`<nom>`, ignoré), et le dernier test coupé par la fin de la réponse."""
    blocs, tolere = [], []
    vus: set[str] = set()
    for nom, contenu in _BLOC.findall(texte):
        nu = nom.strip("<>")
        if nu != nom:
            if "." not in nu:
                tolere.append(f"bloc gabarit « {nom} » ignoré : nom de fichier hors contrat")
                continue
            tolere.append(f"nom entre chevrons : {nom}")
        blocs.append((nu, contenu))
        vus.add(nu.replace("\\", "/").rsplit("/", 1)[-1])
    for motif, quoi in ((_BLOC_COMMENTE, "nom en commentaire"), (_BLOC_TITRE, "nom en titre")):
        nommes = set(vus)
        for nom, contenu in motif.findall(texte):
            court = nom.replace("\\", "/").rsplit("/", 1)[-1]
            if court in nommes:
                continue
            vus.add(court)
            blocs.append((nom, contenu))
            tolere.append(f"{quoi} : {court}")
    coupe = _BLOC_COUPE.search(texte)
    if coupe:
        court = coupe.group(1).replace("\\", "/").rsplit("/", 1)[-1]
        if court not in vus:
            garde = _sans_dernier_test(court, _sans_metadonnee(coupe.group(2)))
            if garde:
                blocs.append((court, garde))
                tolere.append(f"réponse coupée : dernier test de {court} retiré")
    if not blocs:
        # Un seul bloc de tests, sans son nom (m4 du 2026-11-07, 14 813 caractères justes et perdus) : il n'y a rien à deviner.
        seuls = [c for c in _BLOC_SANS_NOM.findall(texte) if _DEBUT_DE_TEST.search(c)]
        if len(seuls) == 1:
            blocs.append((NOM_PAR_DEFAUT, seuls[0]))
            tolere.append(f"bloc de tests sans nom : posé sous {NOM_PAR_DEFAUT}")
    return blocs, tolere


def lire_par_fichier(sortie: str) -> dict[str, Any]:
    """Comme `lire`, sans s'arrêter au premier défaut : `fichiers` porte ceux qui peuvent être posés, `refus` la raison de
    chacun des autres. Sert à redemander au concepteur le seul fichier refusé, dans sa session, au lieu de tout lui faire
    réécrire dans une autre (m4 du 2026-11-07 : 8 à 35 min par réponse rejetée, pour un nom de fichier)."""
    texte = sortie or ""
    aucun = _AUCUN.search(texte)
    fichiers: dict[str, str] = {}
    refus: dict[str, str] = {}
    blocs, tolere = _blocs(texte)
    for nom, contenu in blocs:
        # m4 du 2026-11-07 : quatre réponses sur huit rejetées pour `tests/conftest.py`, et le travail construit sans tests
        # d'acceptation. Le dossier n'engage rien (tout est posé à plat) et des fixtures partagées sont un besoin
        # légitime : seul le nom du fichier fait contrat.
        nom = nom.replace("\\", "/").rsplit("/", 1)[-1]
        contenu = _sans_metadonnee(contenu)
        if _AUCUN.match(contenu.lstrip()):
            continue  # « rien à tester pour cette tâche », écrit dans le bloc au lieu d'à côté
        contenu = _apres_redemarrage(nom, contenu)
        defaut = _defaut_du_fichier(nom, contenu)
        if defaut and nom.endswith(".py"):
            repare = _mots_cles_traduits(contenu)
            if repare != contenu and not _defaut_du_fichier(nom, repare):
                contenu, defaut = repare, ""
                tolere.append(f"mots-clés traduits en français rétablis : {nom}")
        if defaut and nom.endswith(".py"):
            complet, ajoutes = _imports_ajoutes(contenu)
            if ajoutes and not _defaut_du_fichier(nom, complet):
                contenu, defaut = complet, ""
                tolere.append(f"import oublié ajouté dans {nom} : {', '.join(ajoutes)}")
        # Rendu plusieurs fois (brouillon, puis version corrigée) : la dernière version l'emporte, refus compris.
        if defaut:
            refus[nom] = defaut
            fichiers.pop(nom, None)
        else:
            fichiers[nom] = contenu
            refus.pop(nom, None)
    dependances: list[str] = []
    m = _DEPENDANCES.search(texte)
    if m and not re.match(r"^\s*(aucune?|none|-)\s*\.?\s*$", m.group(1), re.I):
        dependances = [d.strip() for d in m.group(1).split(",") if _PAQUET.match(d.strip())]
    return {"fichiers": fichiers, "refus": refus, "dependances": dependances,
            "aucun": aucun.group(1).strip() if aucun else "", "blocs": len(fichiers) + len(refus), "tolere": tolere}


def lire(sortie: str) -> dict[str, Any]:
    """`{"fichiers": {nom: contenu}, "dependances": [...], "aucun": raison}`. Rien n'est deviné : un nom hors contrat, un
    fichier Python qui ne compile pas ou une réponse sans fichier est une erreur nommée."""
    lu = lire_par_fichier(sortie)
    if lu["refus"]:
        raise TestsIllisibles(next(iter(lu["refus"].values())))
    if not any(n != CONFTEST for n in lu["fichiers"]):
        if lu["aucun"]:
            return {"fichiers": {}, "dependances": [], "aucun": lu["aucun"]}
        if not lu["blocs"]:
            gabarit = next((x for x in lu["tolere"] if x.startswith("bloc gabarit")), "")
            raise TestsIllisibles(gabarit or "aucun bloc « FICHIER: nom » suivi de son code")
        raise TestsIllisibles("aucun fichier de tests : seulement des fixtures ou des blocs vides")
    return {"fichiers": lu["fichiers"], "dependances": lu["dependances"], "aucun": "", "tolere": lu["tolere"]}


def noms_inconnus(source: str) -> list[str]:
    """Les noms lus qu'aucune ligne du fichier ne définit. m6 du 2026-11-06 : `Decimal` utilisé sans import a coûté une réparation et
    un arbitrage ; rien ne s'exécute ici, et le coût est nul. Prudent : un nom défini n'importe où dans le fichier compte comme défini."""
    arbre = ast.parse(source)
    definis = set(dir(builtins)) | {"__file__", "__name__", "__doc__"}
    lus: set[str] = set()
    for n in ast.walk(arbre):
        if isinstance(n, ast.Name):
            (lus if isinstance(n.ctx, ast.Load) else definis).add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            definis.add(n.name)
        elif isinstance(n, ast.arg):
            definis.add(n.arg)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            definis.add(n.name)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                if a.name == "*":
                    return []
                definis.add((a.asname or a.name).split(".")[0])
    return sorted(lus - definis)


def fixtures_oubliees(source: str) -> list[str]:
    """`test_x(fixture_a)` qui lit `client` sans le recevoir : `test` lit alors la fonction de la fixture elle-même. Python ne
    voit rien, `noms_inconnus` non plus puisque le nom est défini. m4 du 2026-11-06 : 7 rouges que personne ne pouvait corriger."""
    arbre = ast.parse(source)
    fixtures = {f.name for f in arbre.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                and any("fixture" in ast.unparse(d) for d in f.decorator_list)}
    oublis: set[str] = set()
    for f in ast.walk(arbre):
        if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) or not f.name.startswith("test"):
            continue
        locaux = {a.arg for a in ast.walk(f) if isinstance(a, ast.arg)}
        locaux |= {n.id for n in ast.walk(f) if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load)}
        oublis |= {n.id for n in ast.walk(f) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
                   and n.id in fixtures and n.id not in locaux}
    return sorted(oublis)


def poser(workspace: str, lu: dict[str, Any]) -> None:
    dossier = Path(workspace) / DOSSIER
    dossier.mkdir(parents=True, exist_ok=True)
    for nom, contenu in lu["fichiers"].items():
        (dossier / nom).write_text(contenu, encoding="utf-8")
    if lu.get("dependances"):
        (Path(workspace) / FICHIER_DEPENDANCES).write_text("\n".join(lu["dependances"]) + "\n", encoding="utf-8")


def retablir(workspace: str, fichiers: dict[str, str]) -> list[str]:
    """Rétablit les tests modifiés ou effacés par un rôle : le constructeur ne déplace pas la ligne d'arrivée."""
    dossier = Path(workspace) / DOSSIER
    touches = []
    for nom, contenu in (fichiers or {}).items():
        f = dossier / nom
        try:
            actuel = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            actuel = None
        if actuel != contenu:
            dossier.mkdir(parents=True, exist_ok=True)
            f.write_text(contenu, encoding="utf-8")
            touches.append(nom)
    return touches


def _cle(tache_id: str) -> str:
    return tache_id.replace("-", "_")


def du_plan(fichiers: Iterable[str], faites: Iterable[str], tout_le_plan: Iterable[str]) -> list[str]:
    """Les fichiers de tests à jouer quand `faites` sont construites : ceux de ces tâches, plus ceux qui ne nomment aucune
    tâche du plan seulement quand tout le plan est fait (ils portent sur l'ensemble)."""
    # `conftest.py` n'est pas un test : pytest le charge de lui-même depuis le dossier, le nommer le ferait « jouer » à vide.
    noms = sorted(n for n in fichiers if n != CONFTEST)
    plan = {_cle(i) for i in tout_le_plan}
    fini = {_cle(i) for i in faites}

    def tache_de(nom: str) -> str:
        base = nom.removeprefix("test_")
        return max((c for c in plan if base == f"{c}.py" or base.startswith(f"{c}_") or base.startswith(f"{c}.")),
                   key=len, default="")

    gardes = []
    for nom in noms:
        cle = tache_de(nom)
        if (cle and cle in fini) or (not cle and plan <= fini):
            gardes.append(nom)
    return gardes


def segment(fichiers: dict[str, str]) -> str:
    """Ce que le constructeur et la réparation lisent : le code des tests, ou leurs noms quand ils sont trop gros."""
    if not fichiers:
        return ""
    entete = (f"Ces tests sont dans `{DOSSIER}/`, écrits avant ton code. Tu ne peux pas les modifier : Hermes OS les rétablit "
              "et les exécute lui-même dans l'atelier. Ton incrément est fini quand ceux de ta tâche sont verts. N'écris pas "
              "d'autres tests : ceux-ci suffisent. Si l'un d'eux te paraît contredire la demande, ne te bats pas contre lui : "
              "finis le reste, dis lequel dans ton rapport, et conclus avec STATUS: READY.\n")
    if sum(len(c) for c in fichiers.values()) > SEGMENT_MAX:
        return entete + "Ouvre-les avec read_file : " + ", ".join(sorted(fichiers))
    return entete + "\n".join(f"### {nom}\n```\n{c}\n```" for nom, c in sorted(fichiers.items()))


def executer(workspace: str, noms: list[str], projet_id: str,
             tester: Callable[[str, list[str], Optional[str]], dict[str, Any]]) -> dict[str, Any]:
    if not noms:
        return {"ran": False, "reason": "aucun test à jouer"}
    return tester(workspace, noms, projet_id or None)


_PASSES = re.compile(r"(\d+) passed")
_ECHECS = re.compile(r"(\d+) (?:failed|error)")
_NODE_PASS = re.compile(r"^# pass (\d+)", re.M)
_NODE_FAIL = re.compile(r"^# fail (\d+)", re.M)


def compter(sortie: str) -> tuple[int, int]:
    """`(verts, rouges)` lus dans la sortie de pytest et de `node --test`."""
    verts = sum(int(x) for x in _PASSES.findall(sortie)) + sum(int(x) for x in _NODE_PASS.findall(sortie))
    rouges = sum(int(x) for x in _ECHECS.findall(sortie)) + sum(int(x) for x in _NODE_FAIL.findall(sortie))
    return verts, rouges


def probleme(res: dict[str, Any]) -> str:
    """Le constat pour la réparation ; vide quand c'est vert ou que rien n'a pu être mesuré."""
    if not res.get("ran") or res.get("passed"):
        return ""
    return (f"Tests d'acceptation ({res.get('verts', 0)} verts, {res.get('rouges', '?')} rouges) — sortie réelle de l'atelier :\n"
            f"{str(res.get('output', ''))[-3000:]}")
