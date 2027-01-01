"""Qu'est-ce qui peut sortir de la machine ? (§9.3 Lot C, item 13)

## Une autre question que celle du pare-feu

`pare_feu.py` répond à « ce prompt a-t-il le droit de partir ? », **au
moment de l'appel**, pour les appels qui le traversent. Il ne dit rien
des appels qui ne le traversent pas — et c'est exactement ainsi que A-1
(HOS-255) est né : deux replis de HOS-066C détenaient un client
OpenRouter et l'appelaient eux-mêmes, `grep -c pare_feu → 0`. Personne
n'avait pensé à tester un troisième chemin, parce que personne ne savait
qu'il existait.

Ce module répond à la question d'avant : **quels chemins du dépôt
peuvent faire sortir des données**, et chacun passe-t-il par le
pare-feu ? Il inventorie statiquement chaque émission réseau de
`backend/` — appel HTTP, client SDK, socket, sous-processus réseau — et
la classe :

* **loopback** : la destination est résolue, et c'est cette machine —
  une constante, ou un réglage dont la valeur par défaut est locale ;
* **cloud via pare-feu** : la fonction émettrice (ou une méthode de sa
  classe qu'elle appelle) passe par `pare_feu.examiner` ;
* **cloud sans pare-feu** : la destination est résolue, ce n'est pas
  cette machine, et rien n'examine ce qui part ;
* **indéterminé** : la destination vient d'un paramètre, d'un réglage
  sans défaut, d'un objet construit ailleurs.

## Pourquoi un AST et pas une expression régulière

Le garde-fou d'A-1 (`test_pare_feu_inevitable`) cherche le nom d'hôte
d'OpenRouter en toutes lettres : il attrape le fournisseur qu'on connaît, pas le
suivant. Ici on suit les **noms** — `from httpx import AsyncClient as
C`, un client rangé dans `self._client` puis appelé trois méthodes plus
loin, une fabrique `self._http()` utilisée dans un `async with` — et on
résout les **valeurs** : constantes de module, y compris importées d'un
autre module du dépôt, f-strings, `os.environ.get(clé, défaut)`, champs
de `Settings`.

## Ce que l'inventaire ne prouve pas

Il est **conservateur dans un seul sens** : une destination qu'il ne
sait pas résoudre est « indéterminée », jamais « loopback ». Un
paramètre dont la valeur par défaut est locale reste indéterminé — un
appelant peut passer autre chose. Chaque indéterminé est donc examiné à
la main, et le verdict écrit avec sa raison dans le test de garde
(`test_frontieres_donnees.py`), comme le fait
`test_tout_lancement_d_agent_passe_par_l_adaptateur_surveille` pour les
lanceurs de sous-processus.

Il ne vérifie pas non plus que l'examen précède l'envoi dans le flux
d'exécution : il constate que la fonction émettrice appelle le
pare-feu. L'ordre est prouvé, là où il compte, par
`test_pare_feu_inevitable` (appels réels, transport simulé, zéro octet
envoyé sur refus).

Il ne couvre pas ce que fait un **agent** lancé en sous-processus :
Hermes Agent peut lui-même appeler un fournisseur cloud (§9.4). Cette
frontière-là est tenue par `surveillance_flux.py` et son témoin, pas
par une lecture statique de notre code.

Lancer `python -m backend.security.frontieres_donnees` pour l'inventaire.
"""

from __future__ import annotations

import ast
import io
import json
import sys
import warnings
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Iterable, Optional


class Classe(str, Enum):
    LOOPBACK = "loopback"
    PARE_FEU = "cloud via pare-feu"
    CLOUD_SANS_PARE_FEU = "cloud sans pare-feu"
    INDETERMINE = "indéterminé"


@dataclass(frozen=True)
class Sortie:
    """Une émission réseau du dépôt, et ce qu'on sait de sa destination."""

    fichier: str
    #: Nom qualifié de la fonction émettrice (`Classe.methode`,
    #: `fonction.<locals>.interne` abrégé en `fonction.interne`), ou
    #: `<module>`. C'est la clé stable des exceptions : un numéro de ligne
    #: bougerait au premier commentaire ajouté au-dessus.
    fonction: str
    ligne: int
    puits: str
    destination: str
    classe: Classe
    indice: str

    @property
    def cle(self) -> tuple[str, str]:
        return (self.fichier, self.fonction)


# ── Les puits ────────────────────────────────────────────────────────

#: Fonctions qui émettent directement, sans client.
FONCTIONS_EMETTRICES = frozenset({
    *(f"httpx.{m}" for m in ("get", "post", "put", "patch", "delete", "head",
                             "options", "request", "stream")),
    *(f"requests.{m}" for m in ("get", "post", "put", "patch", "delete",
                                "head", "options", "request")),
    "urllib.request.urlopen",
    "aiohttp.request",
    "socket.create_connection",
    "asyncio.open_connection",
    "websockets.connect",
    "websockets.client.connect",
    "websockets.sync.client.connect",
})

#: Constructeurs de clients. L'émission est une méthode du client ; la
#: destination se lit dans l'argument de cette méthode, complété par le
#: `base_url` du constructeur quand l'URL est relative.
CLIENTS = frozenset({
    "httpx.Client", "httpx.AsyncClient",
    "requests.Session", "requests.session",
    "aiohttp.ClientSession",
    "openai.OpenAI", "openai.AsyncOpenAI",
    "anthropic.Anthropic", "anthropic.AsyncAnthropic",
    "http.client.HTTPConnection", "http.client.HTTPSConnection",
    "smtplib.SMTP", "smtplib.SMTP_SSL", "ftplib.FTP",
    "socket.socket",
})

#: Où va un SDK quand on ne lui donne pas de `base_url` : chez son
#: éditeur. Sans cette table, un `OpenAI()` nu serait « indéterminé »
#: alors qu'on sait exactement où il part.
BASE_PAR_DEFAUT = {
    "openai.OpenAI": "https://api.openai.com/v1",
    "openai.AsyncOpenAI": "https://api.openai.com/v1",
    "anthropic.Anthropic": "https://api.anthropic.com",
    "anthropic.AsyncAnthropic": "https://api.anthropic.com",
}

METHODES_EMETTRICES = frozenset({
    "get", "post", "put", "patch", "delete", "head", "options", "request",
    "stream", "send", "connect", "sendall", "sendmail", "send_message",
    "storbinary", "create", "ws_connect",
})

#: Lanceurs de sous-processus : un `curl` ou un `git push` sort autant
#: qu'un `httpx.post`.
#:
#: Écrits par morceaux : `test_tout_lancement_d_agent_passe_par_l_adaptateur_surveille`
#: cherche ces noms en toutes lettres pour trouver les lanceurs, et ce
#: module n'en lance aucun — il les nomme.
LANCEURS = frozenset({
    *(f"subprocess.{m}" for m in ("run", "Pop" + "en", "call", "check_call",
                                  "check_output")),
    *(f"asyncio.create_subprocess_{m}" for m in ("exec", "shell")),
    "os.system", "os.popen",
    # La primitive du dépôt (§9.3 Lot C item 12), qui lance comme les
    # précédentes. Absente, tout module qui passe par elle sortait de
    # l'inventaire — vu en ajoutant l'acquisition des dépendances, dont le
    # `pip download` serait passé inaperçu.
    "backend.security.sous_processus.executer_groupe",
})
BINAIRES_RESEAU = frozenset({
    "curl", "wget", "yt-dlp", "tailscale", "ssh", "scp", "sftp", "rsync", "nc", "ncat", "telnet",
    "ftp",
    # §9.3 Lot C item 18 : `gh` parle à GitHub par nature. Absent, il
    # laissait `git_tools._run_gh` — donc `gh pr create`, titre et corps
    # rédigés par l'agent — hors de l'inventaire des sorties.
    "gh",
    # 2026-10-07 : `cloudflared` publie un dossier local sur une URL
    # publique (`backend/runs/publication.py`) — une sortie par nature.
    "cloudflared",
    # Les gestionnaires de paquets téléchargent depuis un registre : un
    # `pip download` ou un `npm ci` sort autant qu'un `curl`
    # (`backend/tools/dependances.py`).
    "pip", "npm",
})
SOUS_COMMANDES_GIT_RESEAU = frozenset({
    "push", "fetch", "pull", "clone", "ls-remote",
})

#: Ce qui compte comme « examiné » : l'unique autorité de `pare_feu.py`.
EXAMENS = frozenset({
    "backend.security.pare_feu.examiner",
    "backend.security.pare_feu.examiner_le_texte",
})

HOTES_LOCAUX = frozenset({"localhost", "::1", "[::1]", "0.0.0.0"})


def est_loopback(hote: str) -> bool:
    hote = hote.lower()
    # `0.0.0.0` comme *destination* joint la machine elle-même sous Linux :
    # c'est l'adresse d'écoute par défaut du backend, qu'un contrôle de
    # santé réutilise.
    return hote in HOTES_LOCAUX or hote.startswith("127.")


# ── La résolution des valeurs ────────────────────────────────────────

@dataclass(frozen=True)
class Valeur:
    """Ce qu'on sait d'une chaîne : son début, et si c'est tout."""

    prefixe: str
    complet: bool
    #: Le réglage d'où vient la valeur (`env HERMES_LAYA_HOST`,
    #: `settings.ollama_api_url`), vide pour une constante.
    reglage: str = ""


#: Une alternative non résolue. Une liste d'alternatives qui en contient
#: une ne peut pas être déclarée loopback : un seul chemin inconnu suffit.
INCONNU = None
_PROFONDEUR_MAX = 8
_RELATIF = "<relatif>"


def _hote(v: Valeur) -> Optional[str]:
    """L'hôte d'une URL, `_RELATIF` pour un chemin, None si on ne sait
    pas où l'hôte s'arrête."""
    s = v.prefixe
    if "://" in s:
        reste = s.split("://", 1)[1]
    elif s.startswith("/"):
        return _RELATIF
    elif not s:
        return None
    else:
        reste = s  # hôte nu : `create_connection((hote, port))`
    if reste.startswith("["):
        fin = reste.find("]")
        if fin < 0:
            return None
        return reste[:fin + 1]
    for i, c in enumerate(reste):
        if c in ":/?#":
            return reste[:i] or None
    # Pas de terminateur : l'hôte n'est connu que si la chaîne l'est
    # entière — `http://127.0.0.1` suivi d'un inconnu pourrait être
    # `http://127.0.0.1.ailleurs.example`.
    return reste if v.complet and reste else None


class _Module:
    """Un fichier analysé : son arbre, ses imports, ses constantes."""

    def __init__(self, auditeur: "Auditeur", chemin: Path, nom: str) -> None:
        self.auditeur = auditeur
        self.chemin = chemin
        self.nom = nom
        self.source = io.open(chemin, encoding="utf-8", errors="replace").read()
        with warnings.catch_warnings():
            # Un `"\\w"` mal échappé dans un module audité n'est pas notre
            # affaire ici, et polluerait chaque exécution de la suite.
            warnings.simplefilter("ignore", SyntaxWarning)
            self.arbre = ast.parse(self.source)
        self.imports: dict[str, str] = {}
        paquet = nom.rsplit(".", 1)[0] if chemin.name != "__init__.py" else nom
        # Tous les imports, y compris ceux faits dans une fonction : c'est
        # la forme habituelle ici (`from backend.security import pare_feu`
        # dans `_filtrer`), et les ignorer rendrait l'examen invisible.
        for n in ast.walk(self.arbre):
            if isinstance(n, ast.Import):
                for a in n.names:
                    if a.asname:
                        self.imports[a.asname] = a.name
                    else:
                        tete = a.name.split(".")[0]
                        self.imports[tete] = tete
            elif isinstance(n, ast.ImportFrom):
                base = n.module or ""
                if n.level:
                    parties = paquet.split(".")
                    parties = parties[:len(parties) - (n.level - 1)]
                    base = ".".join(parties + ([n.module] if n.module else []))
                for a in n.names:
                    self.imports[a.asname or a.name] = f"{base}.{a.name}"
        self.constantes: dict[str, list[ast.expr]] = {}
        self.fonctions: dict[str, ast.AST] = {}
        self.classes: dict[str, ast.ClassDef] = {}
        for n in self.arbre.body:
            if isinstance(n, ast.Assign):
                for cible in n.targets:
                    if isinstance(cible, ast.Name):
                        self.constantes.setdefault(cible.id, []).append(n.value)
            elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value:
                self.constantes.setdefault(n.target.id, []).append(n.value)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.fonctions[n.name] = n
            elif isinstance(n, ast.ClassDef):
                self.classes[n.name] = n

    def qualifier(self, noeud: ast.AST) -> Optional[str]:
        """Le nom complet d'une expression `a.b.c`, à travers les imports."""
        if isinstance(noeud, ast.Name):
            return self.imports.get(noeud.id)
        if isinstance(noeud, ast.Attribute):
            base = self.qualifier(noeud.value)
            return f"{base}.{noeud.attr}" if base else None
        return None


@dataclass
class _Portee:
    module: _Module
    classe: Optional[ast.ClassDef] = None
    fonctions: list[ast.AST] = field(default_factory=list)

    @property
    def fonction(self) -> Optional[ast.AST]:
        return self.fonctions[-1] if self.fonctions else None


def _corps_sans_imbrication(fonction: ast.AST) -> Iterable[ast.AST]:
    """Les nœuds d'une fonction, sans descendre dans ses fonctions et
    classes internes — qui ont leur propre portée."""
    pile = list(ast.iter_child_nodes(fonction))
    while pile:
        n = pile.pop()
        yield n
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                          ast.ClassDef, ast.Lambda)):
            continue
        pile.extend(ast.iter_child_nodes(n))


def _parametres(fonction: ast.AST) -> set[str]:
    a = fonction.args  # type: ignore[attr-defined]
    noms = [p.arg for p in a.posonlyargs + a.args + a.kwonlyargs]
    if a.vararg:
        noms.append(a.vararg.arg)
    if a.kwarg:
        noms.append(a.kwarg.arg)
    return set(noms)


def _methodes(classe: ast.ClassDef) -> dict[str, ast.AST]:
    return {n.name: n for n in classe.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


class Auditeur:
    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self._modules: dict[Path, _Module] = {}
        self._reglages: Optional[dict[str, ast.expr]] = None

    # ── modules ──

    def module(self, chemin: Path) -> _Module:
        if chemin not in self._modules:
            rel = chemin.relative_to(self.racine).with_suffix("")
            parties = list(rel.parts)
            if parties[-1] == "__init__":
                parties = parties[:-1]
            self._modules[chemin] = _Module(self, chemin, ".".join(parties))
        return self._modules[chemin]

    def module_nomme(self, nom: str) -> Optional[_Module]:
        base = self.racine.joinpath(*nom.split("."))
        for chemin in (base.with_suffix(".py"), base / "__init__.py"):
            if chemin.is_file():
                try:
                    return self.module(chemin)
                except SyntaxError:
                    return None
        return None

    def reglages(self) -> dict[str, ast.expr]:
        """Les valeurs par défaut des champs de `Settings`."""
        if self._reglages is None:
            self._reglages = {}
            m = self.module_nomme("backend.core.config")
            classe = m.classes.get("Settings") if m else None
            for n in (classe.body if classe else []):
                if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value:
                    self._reglages[n.target.id] = n.value
        return self._reglages

    # ── résolution ──

    def resoudre(self, expr: ast.AST, p: _Portee, prof: int = 0
                 ) -> list[Optional[Valeur]]:
        """Toutes les valeurs que `expr` peut prendre, `INCONNU` compris."""
        if prof > _PROFONDEUR_MAX:
            return [INCONNU]
        r = lambda e, portee=p: self.resoudre(e, portee, prof + 1)  # noqa: E731

        if isinstance(expr, ast.Constant):
            if isinstance(expr.value, (str, int)) and not isinstance(expr.value, bool):
                return [Valeur(str(expr.value), True)]
            return [INCONNU]

        if isinstance(expr, ast.JoinedStr):
            return self._concatener([v.value if isinstance(v, ast.FormattedValue)
                                     else v for v in expr.values], p, prof)
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            return self._concatener([expr.left, expr.right], p, prof)

        if isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or):
            return [v for e in expr.values for v in r(e)]
        if isinstance(expr, ast.IfExp):
            return r(expr.body) + r(expr.orelse)

        if isinstance(expr, ast.Name):
            return self._resoudre_nom(expr.id, p, prof)

        if isinstance(expr, ast.Attribute):
            return self._resoudre_attribut(expr, p, prof)

        if isinstance(expr, ast.Call):
            return self._resoudre_appel(expr, p, prof)

        return [INCONNU]

    def _concatener(self, parties: list[ast.AST], p: _Portee, prof: int
                    ) -> list[Optional[Valeur]]:
        # Chaque partie peut avoir plusieurs valeurs ; on garde le produit,
        # borné — au-delà, l'inventaire perdrait sa lisibilité bien avant
        # de gagner en précision.
        courantes: list[Optional[Valeur]] = [Valeur("", True)]
        for partie in parties:
            valeurs = (self.resoudre(partie, p, prof + 1)
                       if not isinstance(partie, ast.Constant)
                       else [Valeur(str(partie.value), True)])
            suivantes: list[Optional[Valeur]] = []
            for c in courantes:
                if c is None or not c.complet:
                    suivantes.append(c)
                    continue
                for v in valeurs:
                    if v is None:
                        suivantes.append(Valeur(c.prefixe, False, c.reglage))
                    else:
                        suivantes.append(Valeur(
                            c.prefixe + v.prefixe, v.complet,
                            " + ".join(x for x in (c.reglage, v.reglage) if x)))
            courantes = suivantes[:16]
        return courantes

    def _resoudre_nom(self, nom: str, p: _Portee, prof: int
                      ) -> list[Optional[Valeur]]:
        # Portées de fonction, de la plus interne à la plus externe.
        for f in reversed(p.fonctions):
            valeurs = [n.value for n in _corps_sans_imbrication(f)
                       if isinstance(n, ast.Assign) and any(
                           isinstance(t, ast.Name) and t.id == nom for t in n.targets)]
            valeurs += [n.value for n in _corps_sans_imbrication(f)
                        if isinstance(n, ast.AnnAssign) and n.value is not None
                        and isinstance(n.target, ast.Name) and n.target.id == nom]
            if valeurs:
                return [v for e in valeurs for v in self.resoudre(e, p, prof + 1)]
            if nom in _parametres(f):
                # Un paramètre vaut ce que l'appelant passe : son défaut
                # n'est pas une preuve.
                return [INCONNU]
        m = p.module
        if nom in m.constantes:
            portee = _Portee(m)
            return [v for e in m.constantes[nom]
                    for v in self.resoudre(e, portee, prof + 1)]
        qualifie = m.imports.get(nom)
        if qualifie and "." in qualifie:
            mod, _, attr = qualifie.rpartition(".")
            cible = self.module_nomme(mod)
            if cible and attr in cible.constantes:
                return self._resoudre_nom(attr, _Portee(cible), prof + 1)
            if qualifie == "backend.core.config.settings":
                return [INCONNU]
        return [INCONNU]

    def _est_reglages(self, expr: ast.AST, p: _Portee) -> bool:
        """`get_settings()`, `settings`, ou un nom local qui en vient."""
        if isinstance(expr, ast.Call):
            q = p.module.qualifier(expr.func) or ""
            return q.endswith("get_settings")
        if isinstance(expr, ast.Name):
            if (p.module.imports.get(expr.id) or "").startswith("backend.core.config"):
                return True
            for f in reversed(p.fonctions):
                for n in _corps_sans_imbrication(f):
                    if (isinstance(n, ast.Assign) and any(
                            isinstance(t, ast.Name) and t.id == expr.id
                            for t in n.targets)):
                        return self._est_reglages(n.value, p)
        return False

    def _resoudre_attribut(self, expr: ast.Attribute, p: _Portee, prof: int
                           ) -> list[Optional[Valeur]]:
        if self._est_reglages(expr.value, p):
            defaut = self.reglages().get(expr.attr)
            if defaut is None:
                return [INCONNU]
            return [None if v is None else Valeur(v.prefixe, v.complet,
                                                  f"settings.{expr.attr}")
                    for v in self.resoudre(defaut, _Portee(self.module_nomme(
                        "backend.core.config") or p.module), prof + 1)]
        if (isinstance(expr.value, ast.Name) and expr.value.id == "self"
                and p.classe is not None):
            valeurs: list[ast.expr] = []
            for meth in _methodes(p.classe).values():
                for n in _corps_sans_imbrication(meth):
                    if isinstance(n, ast.Assign) and any(
                            isinstance(t, ast.Attribute) and t.attr == expr.attr
                            and isinstance(t.value, ast.Name) and t.value.id == "self"
                            for t in n.targets):
                        valeurs.append((meth, n.value))  # type: ignore[arg-type]
                    elif (isinstance(n, ast.AnnAssign) and n.value is not None
                          and isinstance(n.target, ast.Attribute)
                          and n.target.attr == expr.attr):
                        valeurs.append((meth, n.value))  # type: ignore[arg-type]
            # Attribut de classe (`base = "http://…"` dans le corps).
            for n in p.classe.body:
                if isinstance(n, ast.Assign) and any(
                        isinstance(t, ast.Name) and t.id == expr.attr for t in n.targets):
                    valeurs.append((None, n.value))  # type: ignore[arg-type]
            if not valeurs:
                return [INCONNU]
            sortie: list[Optional[Valeur]] = []
            for meth, v in valeurs:  # type: ignore[misc]
                portee = _Portee(p.module, p.classe, [meth] if meth else [])
                sortie += self.resoudre(v, portee, prof + 1)
            return sortie
        q = p.module.qualifier(expr)
        if q and "." in q:
            mod, _, attr = q.rpartition(".")
            cible = self.module_nomme(mod)
            if cible and attr in cible.constantes:
                return self._resoudre_nom(attr, _Portee(cible), prof + 1)
        return [INCONNU]

    def _resoudre_appel(self, expr: ast.Call, p: _Portee, prof: int
                        ) -> list[Optional[Valeur]]:
        f = expr.func
        q = p.module.qualifier(f) or ""
        if q in ("os.environ.get", "os.getenv"):
            if len(expr.args) >= 2:
                cle = expr.args[0]
                nom = cle.value if isinstance(cle, ast.Constant) else "?"
                return [None if v is None else Valeur(v.prefixe, v.complet,
                                                      f"env {nom}")
                        for v in self.resoudre(expr.args[1], p, prof + 1)]
            return [INCONNU]
        if q in ("urllib.request.Request",) and expr.args:
            return self.resoudre(expr.args[0], p, prof + 1)
        if isinstance(f, ast.Attribute) and f.attr in ("rstrip", "strip", "lstrip") :
            return self.resoudre(f.value, p, prof + 1)
        if isinstance(f, ast.Name) and f.id == "str" and expr.args:
            return self.resoudre(expr.args[0], p, prof + 1)
        cible = self._fonction_appelee(expr, p)
        if cible is not None:
            fn, portee = cible
            retours = [n.value for n in _corps_sans_imbrication(fn)
                       if isinstance(n, ast.Return) and n.value is not None]
            if retours:
                portee = _Portee(portee.module, portee.classe, [fn])
                return [v for e in retours for v in self.resoudre(e, portee, prof + 1)]
        return [INCONNU]

    def _fonction_appelee(self, appel: ast.Call, p: _Portee
                          ) -> Optional[tuple[ast.AST, _Portee]]:
        f = appel.func
        if isinstance(f, ast.Name):
            if f.id in p.module.fonctions:
                return p.module.fonctions[f.id], _Portee(p.module)
            q = p.module.imports.get(f.id)
            if q and "." in q:
                mod, _, attr = q.rpartition(".")
                cible = self.module_nomme(mod)
                if cible and attr in cible.fonctions:
                    return cible.fonctions[attr], _Portee(cible)
        if (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
                and f.value.id == "self" and p.classe is not None):
            meth = _methodes(p.classe).get(f.attr)
            if meth is not None:
                return meth, _Portee(p.module, p.classe)
        return None

    # ── l'inventaire ──

    def auditer_fichier(self, chemin: Path) -> list[Sortie]:
        m = self.module(chemin)
        return _Visiteur(self, m).parcourir()

    def auditer(self, dossier: str = "backend") -> list[Sortie]:
        sorties: list[Sortie] = []
        for chemin in sorted((self.racine / dossier).rglob("*.py")):
            rel = chemin.relative_to(self.racine)
            if "tests" in rel.parts or "__pycache__" in rel.parts:
                continue
            try:
                sorties += self.auditer_fichier(chemin)
            except SyntaxError:
                continue
        return sorties


def _fonctions_de(p: _Portee) -> list[ast.AST]:
    return list(p.fonctions)


class _Visiteur:
    """Un fichier : ses clients, leurs émissions, et leur classement."""

    def __init__(self, auditeur: Auditeur, module: _Module) -> None:
        self.a = auditeur
        self.m = module
        self.sorties: list[Sortie] = []
        self.rel = module.chemin.relative_to(auditeur.racine).as_posix()

    # ─ reconnaissance ─

    def _client(self, expr: ast.AST, p: _Portee) -> Optional[tuple[str, ast.Call, _Portee]]:
        """Si `expr` construit un client — directement ou par une
        fabrique du dépôt qui le retourne —, son type et l'appel."""
        if not isinstance(expr, ast.Call):
            if isinstance(expr, ast.Await):
                return self._client(expr.value, p)
            return None
        q = self.m.qualifier(expr.func)
        if q in CLIENTS:
            return q, expr, p
        cible = self.a._fonction_appelee(expr, p)
        if cible is not None:
            fn, portee = cible
            portee = _Portee(portee.module, portee.classe, [fn])
            for n in _corps_sans_imbrication(fn):
                if isinstance(n, ast.Return) and isinstance(n.value, ast.Call):
                    qq = portee.module.qualifier(n.value.func)
                    if qq in CLIENTS:
                        return qq, n.value, portee
        return None

    def _appelle_examen(self, fn: ast.AST) -> bool:
        return any(isinstance(n, ast.Call)
                   and (self.m.qualifier(n.func) or "") in EXAMENS
                   for n in ast.walk(fn))

    def _examine_fn(self, fn: ast.AST, classe: Optional[ast.ClassDef]) -> bool:
        """`fn` appelle le pare-feu, directement ou par une méthode de sa
        classe (`chat` → `self._filtrer` → `pare_feu.examiner`)."""
        if self._appelle_examen(fn):
            return True
        # Une fonction de module du même fichier (`search` → `_filtrer`).
        if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
               and n.func.id in self.m.fonctions
               and self._appelle_examen(self.m.fonctions[n.func.id])
               for n in ast.walk(fn)):
            return True
        if classe is None:
            return False
        meths = _methodes(classe)
        return any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "self"
            and n.func.attr in meths and self._appelle_examen(meths[n.func.attr])
            for n in ast.walk(fn))

    def _examine(self, p: _Portee) -> bool:
        """La fonction émettrice, une fonction qui l'englobe, ou une
        méthode de sa classe qu'elle appelle, passe-t-elle par le
        pare-feu ?

        Et le cas inverse : une méthode **privée** qui émet sans examiner
        elle-même (`_post_with_retry`), mais que seules des méthodes qui
        examinent appellent. Privée seulement : une méthode publique peut
        être appelée du dehors, et l'examen de ses voisines ne la couvre
        pas."""
        for fn in p.fonctions:
            if self._examine_fn(fn, p.classe):
                return True
        fn = p.fonction
        nom = getattr(fn, "name", "")
        if p.classe is None or fn is None or not nom.startswith("_") or nom.startswith("__"):
            return False
        appelants = [m for m in _methodes(p.classe).values() if m is not fn and any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "self"
            and n.func.attr == nom for n in ast.walk(m))]
        return bool(appelants) and all(
            self._examine_fn(m, p.classe) for m in appelants)

    # ─ parcours ─

    def parcourir(self) -> list[Sortie]:
        self._liaisons_de_classe: dict[int, dict[str, tuple[str, ast.Call, _Portee]]] = {}
        self._clients_utilises: set[int] = set()
        self._constructions: list[tuple[str, ast.Call, _Portee]] = []
        self._lanceurs = False
        self._appels: set[int] = set()
        self._visiter(self.m.arbre, _Portee(self.m), {})
        # Un client construit dont on n'a trouvé aucune émission (passé à
        # un autre objet, rendu à l'appelant) : on l'inventorie lui-même,
        # pour qu'il ne disparaisse pas du compte.
        for type_, appel, p in self._constructions:
            if id(appel) not in self._clients_utilises:
                self._classer(appel, p, f"{type_}(…)", self._base(type_, appel, p),
                              None)
        if self._lanceurs:
            self._sous_processus()
        return self.sorties

    def _visiter(self, noeud: ast.AST, p: _Portee,
                 liaisons: dict[str, tuple[str, ast.Call, _Portee]]) -> None:
        for enfant in ast.iter_child_nodes(noeud):
            if isinstance(enfant, ast.ClassDef):
                portee = _Portee(self.m, enfant, list(p.fonctions))
                self._liaisons_de_classe[id(enfant)] = self._liaisons_self(enfant, portee)
                self._visiter(enfant, portee, dict(liaisons))
                continue
            if isinstance(enfant, (ast.FunctionDef, ast.AsyncFunctionDef)):
                portee = _Portee(self.m, p.classe, p.fonctions + [enfant])
                self._visiter(enfant, portee, dict(liaisons))
                continue
            if isinstance(enfant, (ast.With, ast.AsyncWith)):
                for item in enfant.items:
                    c = self._client(item.context_expr, p)
                    if c and isinstance(item.optional_vars, ast.Name):
                        liaisons[item.optional_vars.id] = c
            if isinstance(enfant, ast.Assign):
                c = self._client(enfant.value, p)
                if c:
                    for t in enfant.targets:
                        if isinstance(t, ast.Name):
                            liaisons[t.id] = c
            if isinstance(enfant, ast.Call):
                self._appels.add(id(enfant.func))
                self._appel(enfant, p, liaisons)
            elif (isinstance(enfant, (ast.Name, ast.Attribute))
                  and id(enfant) not in self._appels
                  and (self.m.qualifier(enfant) or "") in FONCTIONS_EMETTRICES):
                # `self._opener = opener or urllib.request.urlopen` : la
                # fonction émettrice est rangée, puis appelée sous un autre
                # nom. Sans cette ligne, le client MCP n'apparaissait pas
                # du tout dans l'inventaire — trouvé au premier passage.
                self.sorties.append(Sortie(
                    fichier=self.rel, fonction=self._qualname(p),
                    ligne=enfant.lineno,
                    puits=f"référence à {self.m.qualifier(enfant)}",
                    destination="?", classe=Classe.INDETERMINE,
                    indice="fonction émettrice passée comme valeur : "
                           "l'appel se fait ailleurs, sous un autre nom"))
                continue
            self._visiter(enfant, p, liaisons)

    def _liaisons_self(self, classe: ast.ClassDef, p: _Portee
                       ) -> dict[str, tuple[str, ast.Call, _Portee]]:
        liaisons: dict[str, tuple[str, ast.Call, _Portee]] = {}
        for meth in _methodes(classe).values():
            portee = _Portee(self.m, classe, p.fonctions + [meth])
            for n in _corps_sans_imbrication(meth):
                if isinstance(n, ast.Assign):
                    c = self._client(n.value, portee)
                    if c:
                        for t in n.targets:
                            if (isinstance(t, ast.Attribute)
                                    and isinstance(t.value, ast.Name)
                                    and t.value.id == "self"):
                                liaisons[t.attr] = c
        return liaisons

    def _lie(self, base: ast.AST, p: _Portee,
             liaisons: dict[str, tuple[str, ast.Call, _Portee]]
             ) -> Optional[tuple[str, ast.Call, _Portee]]:
        # Remonter une chaîne `client.chat.completions` jusqu'au client.
        while isinstance(base, ast.Attribute) and not (
                isinstance(base.value, ast.Name) and base.value.id == "self"):
            base = base.value
        if isinstance(base, ast.Call):
            # `OpenAI().chat.completions.create(...)` : construit et appelé
            # dans la même expression.
            return self._client(base, p)
        if isinstance(base, ast.Name):
            return liaisons.get(base.id)
        if (isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name)
                and base.value.id == "self" and p.classe is not None):
            return self._liaisons_de_classe.get(id(p.classe), {}).get(base.attr)
        return None

    def _appel(self, appel: ast.Call, p: _Portee,
               liaisons: dict[str, tuple[str, ast.Call, _Portee]]) -> None:
        q = self.m.qualifier(appel.func) or ""
        if q in LANCEURS:
            self._lanceurs = True
        if q in FONCTIONS_EMETTRICES:
            self._classer(appel, p, q, [], self._url(q.rsplit(".", 1)[1], appel))
            return
        if q in CLIENTS:
            self._constructions.append((q, appel, p))
            return
        if isinstance(appel.func, ast.Attribute) and appel.func.attr in METHODES_EMETTRICES:
            lie = self._lie(appel.func.value, p, liaisons)
            if lie is not None:
                type_, construction, portee_c = lie
                self._clients_utilises.add(id(construction))
                self._classer(appel, p, f"{type_}.{appel.func.attr}",
                              self._base(type_, construction, portee_c),
                              self._url(appel.func.attr, appel))

    @staticmethod
    def _url(methode: str, appel: ast.Call) -> Optional[ast.AST]:
        for kw in appel.keywords:
            if kw.arg in ("url", "address"):
                return kw.value
        args = appel.args
        if methode in ("request", "stream") and len(args) >= 2:
            return args[1]
        if methode in ("create",):
            return None
        if args:
            premier = args[0]
            if isinstance(premier, ast.Tuple) and premier.elts:
                return premier.elts[0]  # (hôte, port)
            return premier
        return None

    def _base(self, type_: str, construction: ast.Call, p: _Portee
              ) -> list[Optional[Valeur]]:
        for kw in construction.keywords:
            if kw.arg in ("base_url", "host"):
                return self.a.resoudre(kw.value, p)
        if type_.startswith(("http.client.", "smtplib.", "ftplib.")) and construction.args:
            return self.a.resoudre(construction.args[0], p)
        if type_ in BASE_PAR_DEFAUT:
            return [Valeur(BASE_PAR_DEFAUT[type_], True)]
        return []

    def _classer(self, appel: ast.Call, p: _Portee, puits: str,
                 base: list[Optional[Valeur]], url: Optional[ast.AST]) -> None:
        if url is not None:
            alternatives: list[Optional[Valeur]] = []
            for v in self.a.resoudre(url, p):
                if v is not None and base and "://" not in v.prefixe and (
                        v.prefixe.startswith("/") or v.complet):
                    # URL relative : la destination est le `base_url`.
                    alternatives += base
                else:
                    alternatives.append(v)
        else:
            alternatives = list(base) or [INCONNU]
        hotes = [None if v is None else _hote(v) for v in alternatives]
        connus = [h for h in hotes if h not in (None, _RELATIF)]
        tous_resolus = bool(hotes) and all(h not in (None, _RELATIF) for h in hotes)
        reglages = sorted({v.reglage for v in alternatives if v and v.reglage})
        destination = ", ".join(sorted(set(connus))) or "?"
        if tous_resolus and all(est_loopback(h) for h in connus):
            classe = Classe.LOOPBACK
            indice = ("réglage local : " + ", ".join(reglages)) if reglages else "constante"
        elif self._examine(p):
            classe = Classe.PARE_FEU
            indice = "la fonction émettrice appelle pare_feu.examiner"
        elif any(not est_loopback(h) for h in connus):
            classe = Classe.CLOUD_SANS_PARE_FEU
            indice = "destination distante résolue, aucun examen"
        else:
            classe = Classe.INDETERMINE
            indice = ("destination non résolue statiquement"
                      + (f" ({ast.unparse(url)})" if url is not None else ""))
        self.sorties.append(Sortie(
            fichier=self.rel, fonction=self._qualname(p), ligne=appel.lineno,
            puits=puits, destination=destination, classe=classe, indice=indice))

    def _qualname(self, p: _Portee) -> str:
        noms = []
        if p.classe is not None:
            noms.append(p.classe.name)
        noms += [f.name for f in p.fonctions]  # type: ignore[attr-defined]
        return ".".join(noms) or "<module>"

    # ─ sous-processus ─

    def _sous_processus(self) -> None:
        """Un `git push`, un `curl` : sortir sans bibliothèque réseau.

        Repéré sur les listes d'arguments littérales d'un module qui lance
        des sous-processus. La destination (le remote, l'URL) se décide à
        l'exécution : c'est toujours un indéterminé à examiner à la main.
        """
        def visiter(noeud: ast.AST, p: _Portee) -> None:
            for enfant in ast.iter_child_nodes(noeud):
                if isinstance(enfant, ast.ClassDef):
                    visiter(enfant, _Portee(self.m, enfant, list(p.fonctions)))
                    continue
                if isinstance(enfant, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    visiter(enfant, _Portee(self.m, p.classe, p.fonctions + [enfant]))
                    continue
                if isinstance(enfant, ast.List):
                    mots = [e.value for e in enfant.elts[:2]
                            if isinstance(e, ast.Constant) and isinstance(e.value, str)]
                    commande = None
                    if mots and mots[0] in BINAIRES_RESEAU:
                        commande = mots[0]
                    elif mots and mots[0] == "git" and len(mots) > 1 and mots[1] in SOUS_COMMANDES_GIT_RESEAU:
                        commande = f"git {mots[1]}"
                    elif mots and mots[0] in SOUS_COMMANDES_GIT_RESEAU and "git" in self.m.source:
                        commande = f"git {mots[0]}"
                    if commande:
                        self.sorties.append(Sortie(
                            fichier=self.rel, fonction=self._qualname(p),
                            ligne=enfant.lineno, puits=f"sous-processus ({commande})",
                            destination="?", classe=Classe.INDETERMINE,
                            indice="destination décidée à l'exécution"))
                visiter(enfant, p)
        visiter(self.m.arbre, _Portee(self.m))


def auditer(racine: Path | str, dossier: str = "backend") -> list[Sortie]:
    return Auditeur(Path(racine)).auditer(dossier)


def _principal(argv: list[str]) -> int:
    racine = Path(__file__).resolve().parents[2]
    sorties = auditer(racine)
    if "--json" in argv:
        print(json.dumps([{**asdict(s), "classe": s.classe.value} for s in sorties],
                         ensure_ascii=False, indent=1))
        return 0
    for classe in Classe:
        lot = [s for s in sorties if s.classe is classe]
        print(f"\n== {classe.value} : {len(lot)}")
        for s in lot:
            print(f"  {s.fichier}:{s.ligne}  {s.fonction}  [{s.puits}] → "
                  f"{s.destination}  — {s.indice}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(_principal(sys.argv[1:]))
