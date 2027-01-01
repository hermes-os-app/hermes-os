"""L'aperçu d'un livrable dans l'interface (C4, E1 de la Factory v4).

* **Site statique** : servi en lecture seule depuis le workspace, rien n'est exécuté.
* **App** (API, Node) : lancée dans le conteneur de l'atelier en `--network none`, arrêtée après 15 min sans usage.

Pourquoi un socket Unix : sur un réseau Docker `--internal`, le conteneur est bien coupé d'Internet mais l'hôte ne le joint
pas non plus (mesuré le 2026-11-14 : `curl` vers 172.20.0.2:8000 → aucune réponse). Publier un port demande un réseau qui
sort. Un petit relais dans le conteneur expose donc l'app sur un socket monté depuis l'hôte : l'app reste sans aucun réseau,
et le backend la joint par le fichier.

Jamais public : la route vit sous `/api/v1`, derrière le jeton que seul le proxy du Cockpit détient (`security/jeton_api.py`),
donc joignable sur le PC et par Tailscale comme le Cockpit lui-même.

Jamais avec les droits du Cockpit non plus (2026-12-23). La page est écrite par un modèle et servie sur l'adresse du Cockpit,
dont le proxy ajoute le jeton : ses scripts pouvaient appeler toute l'API, jusqu'à approuver leur propre demande à Aegis.
`ISOLEMENT` lui donne une origine à part, que le proxy refuse partout sauf sur l'aperçu lui-même.
"""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from backend.factory import atelier, essai_reel
from backend.security.conteneurs import DURCI

logger = logging.getLogger("hermes_os.factory.apercu")

#: Posé par le serveur et pas seulement sur l'`<iframe>` : « Ouvrir à part » charge la page sans cadre.
ISOLEMENT = {
    "Content-Security-Policy": "sandbox allow-scripts allow-forms allow-modals allow-popups allow-downloads",
    # Sans origine propre, la page est étrangère à ses propres fichiers : modules, polices et appels à son app en dépendent.
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "*",
    "Access-Control-Allow-Methods": "*",
}
#: Une page isolée n'a pas de stockage : `localStorage` y lève une erreur, et la moitié des petites apps s'arrêtent là. Celui-ci
#: vit le temps de la page, ce qui suffit à un aperçu.
_STOCKAGE = b"""<script>(()=>{for(const n of ["localStorage","sessionStorage"]){try{window[n]}catch{const m=new Map();\
Object.defineProperty(window,n,{configurable:true,value:{getItem:k=>m.has(String(k))?m.get(String(k)):null,\
setItem:(k,v)=>{m.set(String(k),String(v))},removeItem:k=>{m.delete(String(k))},clear:()=>m.clear(),\
key:i=>[...m.keys()][i]??null,get length(){return m.size}}})}}})()</script>"""

#: « Montrer du doigt » (2026-12-26) : le cadre du Cockpit demande à la page de viser, l'élément touché lui est décrit. La page est
#: étrangère au Cockpit : elle ne peut rendre que du texte, relu et envoyé par l'opérateur.
_VISEE = b"""<script>(()=>{let actif=false,vu=null;const c=document.createElement("div");\
c.style.cssText="position:fixed;z-index:2147483647;pointer-events:none;border:2px solid #ff6b14;display:none";\
const chemin=e=>{const p=[];for(let x=e;x&&x!==document.body&&p.length<5;x=x.parentElement){\
p.unshift(x.id?x.tagName.toLowerCase()+"#"+x.id:x.tagName.toLowerCase()+(x.classList.length?"."+x.classList[0]:""));if(x.id)break}return p.join(" > ")};\
const fin=()=>{actif=false;vu=null;c.style.display="none";document.documentElement.style.cursor=""};\
addEventListener("message",e=>{if(e.source!==parent||!e.data||e.data.hermes!=="viser")return;\
if(e.data.actif){actif=true;document.documentElement.append(c);document.documentElement.style.cursor="crosshair"}else fin()});\
addEventListener("mousemove",e=>{if(!actif)return;vu=e.target;const r=vu.getBoundingClientRect();\
Object.assign(c.style,{display:"block",left:r.left+"px",top:r.top+"px",width:r.width+"px",height:r.height+"px"})},true);\
for(const n of ["mousedown","mouseup","pointerdown","pointerup"])addEventListener(n,e=>{if(actif){e.preventDefault();e.stopPropagation()}},true);\
addEventListener("click",e=>{if(!actif)return;e.preventDefault();e.stopPropagation();const x=e.target;\
parent.postMessage({hermes:"element",page:location.pathname.split("/").slice(-1)[0]||"index.html",chemin:chemin(x),\
texte:(x.innerText||x.alt||x.placeholder||x.value||"").trim().slice(0,120),html:x.outerHTML.slice(0,300)},"*");fin()},true);\
addEventListener("keydown",e=>{if(actif&&e.key==="Escape"){fin();parent.postMessage({hermes:"abandon"},"*")}},true)})()</script>"""

#: Une application désigne ses fichiers et ses formulaires depuis sa racine (`/static/style.css`, `action="/articles"`). Dans l'aperçu, cette racine
#: est le Cockpit : la page arrivait sans mise en forme, et son premier formulaire ouvrait le Cockpit dans le cadre (2026-12-28).
_CHEZ_ELLE = r"https?://(?:127\.0\.0\.1|localhost):8000"
_ABSOLU = re.compile((r"""((?:[\s.:](?:href|src|action|formaction|poster)\s*=\s*|\blocation\s*=\s*|\blocation\.(?:assign|replace)\(\s*|\bfrom\s+|"""
                      r"""\bimport\s*\(?\s*)["'`]|\burl\(\s*["']?|@import\s+["'])(?:""" + _CHEZ_ELLE + r")?/(?!/)").encode(), re.I)
#: Ce que la page demande une fois ouverte : appels, liens et formulaires qu'elle ajoute elle-même.
_SUIVI = b"""<script>(()=>{const R="RACINE",f=u=>{try{const a=new URL(u,document.baseURI);\
if(a.origin!==location.origin&&!/^https?:\\/\\/(127\\.0\\.0\\.1|localhost):8000$/.test(a.origin)||!/^http/.test(a.protocol))return u;\
return(a.pathname===R||a.pathname.startsWith(R+"/")?"":R)+a.pathname+a.search+a.hash}catch{return u}};\
const F=window.fetch;window.fetch=(r,o)=>F(r instanceof Request?r:f(String(r)),o);\
const O=XMLHttpRequest.prototype.open;XMLHttpRequest.prototype.open=function(m,u,...x){return O.call(this,m,f(String(u)),...x)};\
const g=(e,n)=>{const v=e&&e.getAttribute(n);if(v)e.setAttribute(n,f(v))};\
addEventListener("click",e=>g(e.target.closest&&e.target.closest("a[href]"),"href"),true);\
addEventListener("submit",e=>{g(e.target,"action");g(e.submitter,"formaction")},true)})()</script>"""

INACTIVITE_S = 15 * 60
DEMARRAGE_S = 45
SOCKET = "app.sock"
#: Hors du workspace : un socket n'est pas un livrable, et la comparaison avant/après des missions ne doit pas le voir.
RACINE_SOCKETS = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "hermes-os-apercu"

#: Dans le conteneur : lance l'app sur 127.0.0.1:8000, puis relaie le socket Unix monté vers ce port.
_RELAIS = r'''
import asyncio, json, os, subprocess, sys
plan = json.loads(sys.argv[1])
env = dict(os.environ, PORT="8000", HOST="127.0.0.1")
subprocess.Popen(plan["argv"], cwd=plan.get("dossier") or ".", env=env)
async def copier(r, w):
    try:
        while data := await r.read(65536):
            w.write(data)
            await w.drain()
    except Exception:
        pass
    finally:
        w.close()
async def client(r, w):
    for _ in range(100):
        try:
            ar, aw = await asyncio.open_connection("127.0.0.1", 8000)
            break
        except OSError:
            await asyncio.sleep(0.3)
    else:
        w.close()
        return
    await asyncio.gather(copier(r, aw), copier(ar, w))
async def main():
    chemin = "/run/apercu/%(socket)s"
    if os.path.exists(chemin):
        os.unlink(chemin)
    srv = await asyncio.start_unix_server(client, chemin)
    os.chmod(chemin, 0o666)
    async with srv:
        await srv.serve_forever()
asyncio.run(main())
''' % {"socket": SOCKET}


#: Sous Windows, un socket Unix ne traverse pas un dossier monte dans Docker : l'apercu d'une app attendait 45 s, puis echouait. Chaque requete
#: entre alors dans le conteneur par `docker exec` : l'app reste sans aucun reseau, comme ailleurs (2026-12-28).
PAR_DOCKER = os.name == "nt"
_LANCEUR = """
import json, os, subprocess, sys
plan = json.loads(sys.argv[1])
sys.exit(subprocess.call(plan["argv"], cwd=plan.get("dossier") or ".", env=dict(os.environ, PORT="8000", HOST="127.0.0.1")))
"""
_REQUETE = """
import base64, http.client, json, sys, time
d = json.loads(sys.stdin.buffer.read())
for _ in range(100):
    try:
        c = http.client.HTTPConnection("127.0.0.1", 8000, timeout=30)
        c.connect()
        break
    except OSError:
        time.sleep(0.3)
else:
    sys.exit("aucune reponse sur le port 8000")
c.request(d["methode"], d["url"], body=base64.b64decode(d["corps"]) or None, headers=d["entetes"])
r = c.getresponse()
corps = r.read()
print(json.dumps({"statut": r.status, "entetes": r.getheaders(), "corps": base64.b64encode(corps).decode()}))
"""


def _demander_par_docker(nom: str, methode: str, url: str, entetes: dict[str, str], corps: bytes):
    import base64

    import httpx

    envoi = json.dumps({"methode": methode, "url": url, "entetes": entetes, "corps": base64.b64encode(corps).decode()}).encode()
    try:
        p = subprocess.run([atelier._docker(), "exec", "-i", nom, "python3", "-c", _REQUETE], input=envoi, capture_output=True, timeout=90,  # noqa: S603
                           check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        r = json.loads(p.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return httpx.Response(502, text="l'app de l'aperçu ne répond pas : arrêtée, ou encore en démarrage")
    return httpx.Response(r["statut"], headers=[tuple(e) for e in r["entetes"]], content=base64.b64decode(r["corps"]))


@dataclass
class Apercu:
    tid: str
    genre: str
    workspace: str
    nom: str = ""
    socket: str = ""
    dernier_usage: float = field(default_factory=time.monotonic)


_actifs: dict[str, Apercu] = {}
_veilleur: Optional["threading.Thread"] = None


def _veiller() -> None:
    # Sans lui, l'arrêt après 15 min n'aurait lieu qu'au prochain appel : un aperçu ouvert puis oublié garderait sa
    # mémoire réservée jusqu'au redémarrage.
    while _actifs:
        time.sleep(60)
        try:
            nettoyer_inactifs()
        except Exception:  # noqa: BLE001 — le veilleur ne doit jamais mourir sur un docker indisponible
            logger.warning("ménage des aperçus impossible", exc_info=True)


def _lancer_veilleur() -> None:
    global _veilleur
    if _veilleur is None or not _veilleur.is_alive():
        _veilleur = threading.Thread(target=_veiller, name="apercu-veilleur", daemon=True)
        _veilleur.start()


def retirer_orphelins() -> list[str]:
    """Les conteneurs d'aperçu que ce processus ne connaît pas (backend redémarré) : personne ne les arrêterait."""
    p = subprocess.run([atelier._docker(), "ps", "--format", "{{.Names}}", "--filter", "name=hos-apercu-"],  # noqa: S603
                       capture_output=True, text=True, timeout=30, check=False, encoding="utf-8", errors="replace")
    connus = {a.nom for a in _actifs.values()}
    orphelins = [n for n in (p.stdout or "").split() if n.startswith("hos-apercu-") and n not in connus]
    for n in orphelins:
        arreter_conteneur(n)
    return orphelins


def _nom(tid: str) -> str:
    return "hos-apercu-" + "".join(c for c in tid if c.isalnum() or c in "-_")[:40]


def _statique(workspace: str) -> bool:
    return (Path(workspace) / "index.html").is_file()


def etat(tid: str) -> dict[str, Any]:
    a = _actifs.get(tid)
    if a is None:
        return {"actif": False}
    return {"actif": True, "genre": a.genre,
            "inactif_depuis_s": round(time.monotonic() - a.dernier_usage), "arret_apres_s": INACTIVITE_S}


def _demarrer_par_docker(tid: str, workspace: str, plan: dict[str, Any]) -> dict[str, Any]:
    nom = _nom(tid)
    subprocess.run([atelier._docker(), "rm", "-f", nom], capture_output=True, timeout=30, check=False)  # noqa: S603
    p = subprocess.run([atelier._docker(), "run", "-d", *DURCI, "--rm", "--name", nom, "--network", "none", "--cpus", "2",  # noqa: S603
                        "--memory", atelier.memoire_conteneur(), *atelier._monter(workspace), atelier.IMAGE, "python3", "-c", _LANCEUR,
                        json.dumps(plan)], capture_output=True, text=True, timeout=60, check=False, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        return {"ok": False, "raison": f"conteneur non lancé : {(p.stderr or p.stdout)[-400:]}"}
    _actifs[tid] = Apercu(tid, plan["genre"], workspace, nom)
    _lancer_veilleur()
    logger.info("aperçu %s (%s) démarré : %s", tid, plan["genre"], nom)
    return {"ok": True, **etat(tid)}


def demarrer(tid: str, workspace: str, projet_id: Optional[str] = None, *, aegis: Any = None) -> dict[str, Any]:
    """Prépare l'aperçu : rien pour un site statique, un conteneur pour une app. Idempotent."""
    nettoyer_inactifs()
    if tid in _actifs:
        _actifs[tid].dernier_usage = time.monotonic()
        return {"ok": True, **etat(tid)}
    plan = essai_reel.detecter(workspace)
    if plan is None or plan["genre"] == "cli":
        if _statique(workspace):
            _actifs[tid] = Apercu(tid, "statique", workspace)
            return {"ok": True, **etat(tid)}
        return {"ok": False, "raison": "rien à prévisualiser : ni site, ni app web"}
    prep = atelier.preparer(workspace, projet_id, aegis=aegis)
    if prep.get("statut") == "echec":
        return {"ok": False, "raison": f"atelier non préparé ({prep.get('cause')})"}
    refus = atelier._autoriser(workspace, projet_id, f"aperçu ({plan['genre']})", aegis)
    if refus:
        return {"ok": False, "raison": refus}
    if plan["genre"] == "api":
        # Les liens absolus de l'app (docs → /openapi.json) doivent passer par la route de l'aperçu.
        plan = {**plan, "argv": [*plan["argv"], "--root-path", f"/api/v1/factory/travaux/{tid}/apercu/app"]}
    retirer_orphelins()
    if PAR_DOCKER:
        return _demarrer_par_docker(tid, workspace, plan)
    dossier = RACINE_SOCKETS / _nom(tid)
    dossier.mkdir(parents=True, exist_ok=True)
    # Le socket d'un aperçu précédent survit au conteneur : sans ce ménage, l'attente ci-dessous le croyait ouvert et la
    # première requête tombait sur « connexion refusée » (essai du 2026-11-14).
    (dossier / SOCKET).unlink(missing_ok=True)
    nom = _nom(tid)
    subprocess.run([atelier._docker(), "rm", "-f", nom], capture_output=True, timeout=30, check=False)  # noqa: S603
    argv = [atelier._docker(), "run", "-d", "--rm", "--name", nom, "--network", "none", "--cpus", "2",
            "--memory", atelier.memoire_conteneur(), *atelier._monter(workspace), "-v", f"{dossier}:/run/apercu",
            atelier.IMAGE, "python3", "-c", _RELAIS, json.dumps(plan)]
    p = subprocess.run(argv, capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")  # noqa: S603 — argv fixe, Aegis a décidé
    if p.returncode != 0:
        return {"ok": False, "raison": f"conteneur non lancé : {(p.stderr or p.stdout)[-400:]}"}
    sock = dossier / SOCKET
    debut = time.monotonic()
    while not sock.exists() and time.monotonic() - debut < DEMARRAGE_S:
        time.sleep(0.2)
    if not sock.exists():
        arreter_conteneur(nom)
        return {"ok": False, "raison": f"le relais n'a pas ouvert son socket en {DEMARRAGE_S} s"}
    _actifs[tid] = Apercu(tid, plan["genre"], workspace, nom, str(sock))
    _lancer_veilleur()
    logger.info("aperçu %s (%s) démarré : %s", tid, plan["genre"], nom)
    return {"ok": True, **etat(tid)}


def arreter_conteneur(nom: str) -> None:
    subprocess.run([atelier._docker(), "rm", "-f", nom], capture_output=True, timeout=30, check=False)  # noqa: S603


def arreter(tid: str) -> bool:
    a = _actifs.pop(tid, None)
    if a is None:
        return False
    if a.nom:
        arreter_conteneur(a.nom)
    return True


def nettoyer_inactifs(maintenant: Optional[float] = None) -> list[str]:
    """Arrête les aperçus sans usage depuis 15 min ; rend leurs identifiants."""
    maintenant = time.monotonic() if maintenant is None else maintenant
    morts = [tid for tid, a in _actifs.items() if maintenant - a.dernier_usage > INACTIVITE_S]
    for tid in morts:
        arreter(tid)
    return morts


def fichier_statique(tid: str, chemin: str) -> Optional[Path]:
    """Le fichier du site à servir, ou None ; jamais hors du workspace ni dans `.hermes`/`.git`."""
    a = _actifs.get(tid)
    if a is None or a.genre != "statique":
        return None
    a.dernier_usage = time.monotonic()
    racine = Path(a.workspace).resolve()
    cible = (racine / (chemin or "index.html")).resolve()
    if cible.is_dir():
        cible = (cible / "index.html").resolve()  # la page d'accueil d'un sous-dossier peut être un lien
    if not cible.is_relative_to(racine) or {".hermes", ".git"} & set(cible.relative_to(racine).parts):
        return None
    return cible if cible.is_file() else None


def type_mime(chemin: Path) -> str:
    return mimetypes.guess_type(chemin.name)[0] or "application/octet-stream"


def avec_stockage(page: bytes) -> bytes:
    """La page, son stockage de remplacement posé avant tout autre script."""
    bas = page[:4096].lower()
    for balise in (b"<head", b"<html"):
        i = bas.find(balise)
        fin = page.find(b">", i) + 1 if i >= 0 else 0
        if fin:
            return page[:fin] + _STOCKAGE + _VISEE + page[fin:]
    # Avant le `<!doctype>`, le navigateur passerait en mode de compatibilité et la mise en page changerait.
    debut = page.find(b">") + 1 if bas.lstrip().startswith(b"<!doctype") else 0
    return page[:debut] + _STOCKAGE + _VISEE + page[debut:]


def racine(tid: str, genre: str) -> str:
    return f"/api/v1/factory/travaux/{tid}/apercu/{genre}"


def adresse(url: str, racine_: str) -> str:
    """Une adresse donnée depuis la racine de l'application, ramenée sous l'aperçu ; les autres telles quelles."""
    chemin = re.sub("^" + _CHEZ_ELLE + "(?=/|$)", "", url) or url and "/"
    if not chemin.startswith("/") or chemin.startswith("//") or chemin == racine_ or chemin.startswith(racine_ + "/"):
        return chemin
    return racine_ + chemin


def prete(corps: bytes, type_: str, racine_: str) -> bytes:
    """La page, la feuille ou le script, ses adresses ramenées sous l'aperçu ; une page reçoit aussi son stockage et la visée."""
    if not re.match(r"text/(?:html|css)\b|(?:text|application)/(?:x-)?javascript\b", type_):
        return corps
    base = racine_.encode()
    corps = _ABSOLU.sub(lambda m: m[1] + (b"" if m.string.startswith(base + b"/", m.end() - 1) else base) + b"/", corps)
    if not type_.startswith("text/html"):
        return corps
    return avec_stockage(corps).replace(_VISEE, _VISEE + _SUIVI.replace(b"RACINE", base), 1)


async def relayer(tid: str, methode: str, chemin: str, requete: str, entetes: dict[str, str], corps: bytes):
    """La réponse de l'app (`httpx.Response`), ou None si aucun aperçu d'app n'est actif."""
    import httpx

    a = _actifs.get(tid)
    if a is None or not (a.socket or (PAR_DOCKER and a.nom)):
        return None
    a.dernier_usage = time.monotonic()
    propres = {k: v for k, v in entetes.items()
               if k.lower() not in ("host", "x-hermes-token", "authorization", "cookie", "content-length")}
    if not a.socket:
        import asyncio

        return await asyncio.to_thread(_demander_par_docker, a.nom, methode, "/" + chemin.lstrip("/") + (f"?{requete}" if requete else ""),
                                       propres, corps)
    transport = httpx.AsyncHTTPTransport(uds=a.socket)
    async with httpx.AsyncClient(transport=transport, base_url="http://apercu", timeout=30) as client:
        url = "/" + chemin.lstrip("/") + (f"?{requete}" if requete else "")
        try:
            return await client.request(methode, url, headers=propres, content=corps)
        except httpx.ConnectError as exc:
            return httpx.Response(502, text=f"l'app de l'aperçu ne répond pas ({exc}) : arrêtée, ou encore en démarrage")
