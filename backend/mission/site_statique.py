"""Un site livré qu'on ouvre vraiment dans un navigateur (2026-10-07).

## L'incident

Run 8, le site vitrine de Hermes OS : 6/6 tâches réussies, cinq fichiers
créés, verdict `reussi`. Ouvert dans Chromium, la FAQ ne s'ouvrait pas —
`initFaq` cherchait le bouton dans le `<h3>` qui le contenait, et le clic
ne faisait rien. Au run 9, les compteurs affichaient « 01 » à « 04 » au
lieu de 16, 10, 128 et 0. Rien de tout cela ne se lit dans le diff : les
fichiers existent, ils ne sont pas vides, et un site statique n'a pas de
tests que `runner_pour` saurait lancer.

## Ce qui contredit un succès, et ce qui ne fait qu'avertir

Contredit — chaque cas est une preuve positive, observée au navigateur :

* une exception JavaScript non rattrapée (`pageerror`) ;
* une ressource **locale** introuvable (script, feuille, image du
  workspace) ;
* une image locale qui ne se décode pas ;
* un bouton `aria-expanded` visible dont l'état ne change pas au clic —
  la forme exacte du défaut de la FAQ.

Avertit seulement : un débordement horizontal sur mobile. Il se voit, mais
un carrousel volontaire ou un élément décoratif le produisent aussi ; en
faire un échec fabriquerait des faux échecs, et ce dépôt en a mesuré cinq
sur huit défauts d'instrument.

Le réseau est coupé : une police Google qui ne charge pas sur une machine
hors ligne n'est pas un défaut du site, et un vérificateur ne doit pas
appeler l'extérieur.

Ne lève jamais. Sans Chromium, `{"ran": False}` : on ne conclut pas de ce
qu'on n'a pas mesuré.
"""
from __future__ import annotations

import concurrent.futures
import logging
import re
from pathlib import Path
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

EXTENSIONS_WEB = {".html", ".htm", ".css", ".js", ".mjs"}
_IGNORES = {".hermes", "node_modules", ".git", "dist", "build"}
MAX_PAGES = 5
DELAI_PAGE_MS = 15_000
VUES = (("bureau", 1440, 900), ("mobile", 390, 844))
#: Une page que le serveur remplit (Jinja, EJS, Handlebars) ne s'ouvre pas seule : son `/static/style.css` passait pour absent (2026-12-28).
_GABARIT = re.compile(r"\{%|<%|\{\{[#/>]")


def _pages(base: Path, touches: Iterable[str]) -> list[Path]:
    """Les pages à ouvrir : les HTML touchés, sinon l'`index.html` racine
    quand seuls ses CSS ou JS ont changé."""
    touches = [str(t).replace("\\", "/") for t in touches]
    if not any(Path(t).suffix.lower() in EXTENSIONS_WEB for t in touches):
        return []
    pages = [base / t for t in touches
             if Path(t).suffix.lower() in {".html", ".htm"}
             and not set(Path(t).parts) & _IGNORES and (base / t).is_file()
             and not _GABARIT.search((base / t).read_text(encoding="utf-8", errors="replace"))]
    if not pages and (base / "index.html").is_file():
        pages = [base / "index.html"]
    return sorted(set(pages))[:MAX_PAGES]


#: Un `<br>` masqué sur téléphone sans espace autour colle les mots : « Une histoirede geste etde paysage ». Vu par l'opérateur le
#: 2026-12-31, sur un site noté 28/28 et validé par deux relectures.
MOTS_COLLES = """() => [...document.querySelectorAll('br')].filter(b => {
    const p = b.parentElement;
    if (getComputedStyle(b).display !== 'none' || !p || !p.getClientRects().length) return false;
    const suite = (n, sens) => { while ((n = n[sens]) && n.nodeType === 8); return n; };
    const collable = n => n && (n.nodeType === 3 || (n.nodeType === 1 && getComputedStyle(n).display.startsWith('inline')));
    const a = suite(b, 'previousSibling'), c = suite(b, 'nextSibling');
    if (!collable(a) || !collable(c) || !a.textContent || !c.textContent) return false;
    return !/\\s$/.test(a.textContent) && !/^\\s/.test(c.textContent);
}).map(b => b.parentElement.innerText.trim().slice(0, 120)).filter((t, i, tous) => t && tous.indexOf(t) === i)"""


#: « Le temps est un ingrédient. » : le guillemet fermant seul sur sa ligne, au téléphone (l'opérateur, 2026-12-31). Mesuré sur les
#: lignes réellement affichées, donc jamais signalé là où l'espace ordinaire ne coupe pas.
PONCTUATION_ISOLEE = r"""() => {
    const trouves = new Set(), marche = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const haut = (n, i) => { const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 1);
                             const b = r.getClientRects()[0]; return b && b.width ? b.top : null; };
    for (let n; (n = marche.nextNode());) {
        const p = n.parentElement;
        if (!p || /^(SCRIPT|STYLE|CODE|PRE|TEXTAREA)$/.test(p.tagName)) continue;
        for (const m of n.data.matchAll(/\S[ \n\t]+[»:;!?](?=\s|$)|(?<=^|\s)«[ \n\t]+\S/g)) {
            const a = haut(n, m.index), c = haut(n, m.index + m[0].length - 1);
            if (a !== null && c !== null && c - a > 4) trouves.add(p.innerText.trim().slice(0, 120));
        }
    }
    return [...trouves];
}"""


def _ouvrir(pages: list[Path], base: Path) -> dict:
    from playwright.sync_api import sync_playwright

    defauts: list[dict] = []
    avertissements: list[dict] = []
    racine = base.resolve().as_uri()

    def locale(url: str) -> bool:
        return url.startswith("file://")

    from backend.applications.navigateur import pour_playwright

    with sync_playwright() as p:
        navigateur = p.chromium.launch(**pour_playwright(p))
        try:
            for page_html in pages:
                nom = str(page_html.relative_to(base))
                for vue, largeur, hauteur in VUES:
                    page = navigateur.new_page(viewport={"width": largeur, "height": hauteur})
                    page.route("http*://**", lambda route: route.abort())
                    page.on("pageerror", lambda e, v=vue: defauts.append(
                        {"page": nom, "vue": v, "genre": "erreur_js", "detail": str(e)[:300]}))
                    page.on("requestfailed", lambda r, v=vue: locale(r.url) and defauts.append(
                        {"page": nom, "vue": v, "genre": "ressource_absente",
                         "detail": r.url.replace(racine + "/", "")}))
                    page.goto(page_html.resolve().as_uri(), wait_until="load",
                              timeout=DELAI_PAGE_MS)
                    # Faire défiler : les animations à l'apparition et les
                    # compteurs ne s'exécutent qu'une fois vus.
                    page.evaluate("""async () => {
                        for (let y = 0; y < document.body.scrollHeight; y += 600) {
                            window.scrollTo(0, y); await new Promise(r => setTimeout(r, 60)); }
                        window.scrollTo(0, 0); }""")
                    page.wait_for_timeout(400)
                    for src in page.eval_on_selector_all(
                            # `src=""` (une lightbox vide) se résout en URL de
                            # la page : pas une image cassée, mesuré sur le
                            # site du run 8.
                            "img", "is => is.filter(i => (i.getAttribute('src') || '').trim()"
                                   " && i.complete && i.naturalWidth === 0)"
                                   ".map(i => i.currentSrc || i.src)"):
                        if locale(src):
                            defauts.append({"page": nom, "vue": vue, "genre": "image_illisible",
                                            "detail": src.replace(racine + "/", "")})
                    for texte in page.evaluate(MOTS_COLLES):
                        defauts.append({"page": nom, "vue": vue, "genre": "mots_colles",
                                        "detail": f"« {texte} » : un <br> masqué colle les mots, mettre une espace avant"})
                    for texte in page.evaluate(PONCTUATION_ISOLEE):
                        defauts.append({"page": nom, "vue": vue, "genre": "ponctuation_isolee",
                                        "detail": f"« {texte} » : signe rejeté seul à la ligne, mettre une espace insécable (&nbsp;)"})
                    if vue == "mobile":
                        deborde = page.evaluate(
                            "document.documentElement.scrollWidth - window.innerWidth")
                        if deborde > 1:
                            avertissements.append({"page": nom, "vue": vue, "genre": "debordement",
                                                   "detail": f"{deborde} px de trop en largeur"})
                    for bouton in page.locator("[aria-expanded]:visible").all()[:8]:
                        avant = bouton.get_attribute("aria-expanded")
                        try:
                            bouton.click(timeout=2000)
                        except Exception:  # noqa: BLE001 - masqué ou recouvert : pas de verdict
                            continue
                        page.wait_for_timeout(250)
                        if bouton.get_attribute("aria-expanded") == avant:
                            defauts.append({"page": nom, "vue": vue, "genre": "bouton_inerte",
                                            "detail": (bouton.inner_text() or "")[:80].strip()
                                                      or (bouton.get_attribute("aria-label") or "?")})
                        else:
                            bouton.click(timeout=2000)  # le remettre dans son état
                    page.close()
        finally:
            navigateur.close()
    return {"ran": True, "pages": [str(p.relative_to(base)) for p in pages],
            "defauts": defauts, "avertissements": avertissements}


def verdict(racine: str, touches: Optional[Iterable[str]] = None) -> Optional[dict]:
    """Le site ouvert au navigateur, ou None s'il n'y a pas de site touché."""
    base = Path(racine)
    if touches is None or not base.is_dir():
        return None
    pages = _pages(base, touches)
    if not pages:
        return None
    try:
        # L'API synchrone de Playwright refuse de tourner dans une boucle
        # asyncio, et la vérification est appelée depuis celle du backend.
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as fil:
            return fil.submit(_ouvrir, pages, base).result(timeout=180)
    except Exception as exc:  # noqa: BLE001 - la mesure principale ne doit pas tomber
        logger.debug("site statique non vérifié dans %r", racine, exc_info=True)
        return {"ran": False, "reason": f"{type(exc).__name__}: {exc}"[:300]}


def contredit(resultat: Optional[dict]) -> bool:
    """Seul un défaut observé contredit ; « pas ouvert » ne contredit rien."""
    return bool(resultat) and bool(resultat.get("ran")) and bool(resultat.get("defauts"))


#: Les mesures d'un rendu, prises dans la page ouverte : des faits que le navigateur donne exactement, que ni un
#: modèle de vision (qui estime « un contraste correct ») ni un relecteur du diff ne donnent. Une valeur qu'on ne peut
#: pas calculer (fond en dégradé ou en image) est ignorée, jamais devinée.
MESURES_JS = """() => {
  const parse = c => { const m = (c||'').match(/rgba?\\(([^)]+)\\)/); if (!m) return null;
    const v = m[1].split(',').map(x => parseFloat(x)); return {r:v[0], g:v[1], b:v[2], a: v.length > 3 ? v[3] : 1}; };
  const lum = ({r,g,b}) => { const f = x => { x/=255; return x <= .03928 ? x/12.92 : Math.pow((x+.055)/1.055, 2.4); };
    return .2126*f(r) + .7152*f(g) + .0722*f(b); };
  const fond = el => { for (let n = el; n; n = n.parentElement) { const cs = getComputedStyle(n);
      if (cs.backgroundImage !== 'none') return null; const c = parse(cs.backgroundColor);
      if (c && c.a > .95) return c; } return {r:255,g:255,b:255,a:1}; };
  const visibles = [...document.querySelectorAll('body *')].filter(e => { const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && parseFloat(cs.opacity) > .05; });
  const textes = visibles.filter(e => [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim().length > 1));
  let faibles = [], mesures = 0, petit = null;
  for (const e of textes.slice(0, 600)) { const cs = getComputedStyle(e), px = parseFloat(cs.fontSize);
    if (petit === null || px < petit) petit = px;
    const fg = parse(cs.color), bg = fond(e); if (!fg || !bg) continue; mesures++;
    const a = lum(fg), b = lum(bg), ratio = (Math.max(a,b) + .05) / (Math.min(a,b) + .05);
    const grand = px >= 24 || (px >= 18.66 && parseInt(cs.fontWeight) >= 700);
    if (ratio < (grand ? 3 : 4.5)) faibles.push({texte: e.textContent.trim().slice(0, 40), ratio: Math.round(ratio*100)/100}); }
  const imgs = [...document.images];
  return { debordement_horizontal: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
    largeur_contenu: document.documentElement.scrollWidth,
    // Ce qui déborde, à la source : un élément qui sort de la fenêtre alors que son parent y tient. m5 du 2026-11-13 : le
    // diagnostic, sans cette mesure, a accusé un `max-width: 62ch` par calcul de tête ; la barre de navigation (546 px, sans
    // retour à la ligne) est restée large de 563 px après deux réparations.
    elements_debordants: (() => { const lim = document.documentElement.clientWidth + 1, nom = e => e.tagName.toLowerCase() +
        (e.id ? '#' + e.id : '') + (typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\\s+/).join('.') : '');
      return visibles.filter(e => e.getBoundingClientRect().right > lim && (!e.parentElement || e.parentElement === document.body ||
          e.parentElement.getBoundingClientRect().right <= lim))
        .map(e => { const r = e.getBoundingClientRect(), p = e.parentElement;
          return {element: (p && p !== document.body ? nom(p) + ' > ' : '') + nom(e), largeur: Math.round(r.width), droite: Math.round(r.right)}; })
        .filter((x, i, t) => t.findIndex(y => y.element === x.element) === i).slice(0, 4); })(),
    police_min_px: petit, textes_mesures: mesures, contrastes_faibles: faibles.length, exemples_contraste: faibles.slice(0, 4),
    images: imgs.length, images_cassees: imgs.filter(i => i.complete && i.naturalWidth === 0).length,
    images_sans_alt: imgs.filter(i => !i.hasAttribute('alt')).length,
    h1: document.querySelectorAll('h1').length, langue: document.documentElement.lang || '',
    titre: document.title || '', viewport: !!document.querySelector('meta[name=viewport]'),
    boutons_sans_nom: [...document.querySelectorAll('button, a[href]')].filter(b => !(b.innerText||'').trim() && !b.getAttribute('aria-label') && !b.querySelector('img[alt]')).length,
    cibles_tactiles_petites: [...document.querySelectorAll('button, a[href], input, select')].filter(b => { const r = b.getBoundingClientRect(); return r.width > 0 && (r.width < 24 || r.height < 24); }).length,
    // Un bandeau fixe qui occupe presque toute la hauteur n'est pas une barre : `inset: 0 auto 0 0` (colonne pleine hauteur
    // qui floute la page, site Aube de Tiel-Coder du 2026-10-31) passait toutes les revues.
    bandeaux_envahissants: [...document.querySelectorAll('header, nav, [role=banner]')].filter(e => ['fixed', 'sticky'].includes(getComputedStyle(e).position)).map(e => { const r = e.getBoundingClientRect(); return {balise: e.tagName.toLowerCase(), largeur: Math.round(r.width), hauteur: Math.round(r.height), fenetre: innerHeight}; }).filter(b => b.hauteur > 0.4 * b.fenetre) };
}"""

#: Captures du rendu : où les poser, combien, et à quelle taille. Le rôle de vision reçoit des
#: images de l'ordre d'un écran, pas une page de 10 000 px écrasée en vignette — il n'y verrait rien.
DOSSIER_RENDU = ".hermes/rendu"
MAX_CAPTURES = 5
TRANCHES_BUREAU = 4


def _capturer(pages: list[Path], base: Path, dossier: Path) -> dict:
    from playwright.sync_api import sync_playwright

    dossier.mkdir(parents=True, exist_ok=True)
    for ancienne in dossier.glob("*.png"):
        ancienne.unlink()
    prises: list[dict] = []
    mesures: list[dict] = []
    from backend.applications.navigateur import pour_playwright

    with sync_playwright() as p:
        navigateur = p.chromium.launch(**pour_playwright(p))
        try:
            for page_html in pages[:2]:
                nom = page_html.relative_to(base).as_posix().replace("/", "_").rsplit(".", 1)[0]
                for vue, largeur, hauteur in VUES:
                    page = navigateur.new_page(viewport={"width": largeur, "height": hauteur})
                    page.route("http*://**", lambda route: route.abort())
                    page.goto(page_html.resolve().as_uri(), wait_until="load", timeout=DELAI_PAGE_MS)
                    page.evaluate("""async () => {
                        for (let y = 0; y < document.body.scrollHeight; y += 600) {
                            window.scrollTo(0, y); await new Promise(r => setTimeout(r, 60)); }
                        window.scrollTo(0, 0); }""")
                    page.wait_for_timeout(500)
                    try:
                        mesures.append({"page": str(page_html.relative_to(base)), "vue": vue, "largeur": largeur,
                                        **page.evaluate(MESURES_JS)})
                    except Exception:  # noqa: BLE001 — une mesure manquée ne fait pas perdre les captures
                        logger.debug("mesures du rendu impossibles", exc_info=True)
                    total = page.evaluate("document.documentElement.scrollHeight")
                    n = TRANCHES_BUREAU if vue == "bureau" else 1
                    pas = max(hauteur, (total - hauteur) // max(1, n - 1)) if n > 1 else 0
                    for i in range(n):
                        if len(prises) >= MAX_CAPTURES:
                            break
                        y = min(i * pas, max(0, total - hauteur))
                        page.evaluate(f"window.scrollTo(0, {y})")
                        page.wait_for_timeout(300)
                        fichier = dossier / f"{nom}-{vue}-{i + 1}.png"
                        page.screenshot(path=str(fichier))
                        prises.append({"fichier": fichier, "page": str(page_html.relative_to(base)), "vue": vue,
                                       "largeur": largeur, "hauteur": hauteur, "y": y, "page_hauteur": total})
                    page.close()
        finally:
            navigateur.close()
    return {"ran": True, "captures": prises, "mesures": mesures}


def capturer(racine: str, touches: Optional[Iterable[str]] = None) -> Optional[dict]:
    """Photographie le site touché (bureau en tranches, mobile en tête de page) sous
    `.hermes/rendu/` du workspace. `None` s'il n'y a pas de page ; `{"ran": False}` sans Chromium."""
    base = Path(racine)
    if touches is None or not base.is_dir():
        return None
    pages = _pages(base, touches)
    if not pages:
        return None
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as fil:
            return fil.submit(_capturer, pages, base, base / DOSSIER_RENDU).result(timeout=180)
    except Exception as exc:  # noqa: BLE001
        logger.debug("rendu non photographié dans %r", racine, exc_info=True)
        return {"ran": False, "reason": f"{type(exc).__name__}: {exc}"[:300]}
