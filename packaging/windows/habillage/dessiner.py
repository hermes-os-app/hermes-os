"""Dessine l'habillage de l'installeur Windows. À relancer à la main quand la Nuée ou la palette change ; les images produites
sont dans le dépôt, la fabrication du `.exe` n'a donc besoin ni de carte graphique ni de Chromium.

    python packaging/windows/habillage/dessiner.py            # cockpit ouvert sur 3000, Playwright, ImageMagick
    python packaging/windows/habillage/dessiner.py --logos    # les icônes seules, sans la Nuée

La Nuée vient du vrai rendu (`mobile/js/figure.js`), pas d'une copie : l'installeur montre la figure du Foyer. Les polices sont
celles du cockpit (`frontend/src/app/polices`), décompressées par `woff2_decompress`, car Windows ne lit pas le woff2.
"""
from __future__ import annotations

import asyncio
import base64
import subprocess
import sys
from pathlib import Path

from playwright.async_api import async_playwright

ICI = Path(__file__).resolve().parent
FOND, BRAISE, TEXTE, SOURDINE, FILET = "#0d0908", "#ff6a26", "#fff4ec", "#a8998f", "#43342d"
# Les tailles demandées par Inno Setup pour un écran à 100, 125, 150, 175, 200 et 225 %.
COTE = (164, 202, 269, 336, 403)
PETITE = (58, 77, 97, 116, 143)
#: Le logo choisi par l'opérateur, celui de l'application Android : le visage d'Hermès dans le O, et le S. L'installeur et le bureau
#: gardaient l'ancien « H » dans un hexagone (2027-01-01).
LOGO = '<img src="data:image/png;base64,{image}" style="display:block;width:{t}px;height:{t}px;border-radius:{rayon}px">'
#: À 16 et 24 pixels le visage devient une tache : il reste le O et le S.
SIMPLE = (f'<svg viewBox="0 0 32 32" style="display:block;width:{{t}}px;height:{{t}}px"><rect width="32" height="32" rx="5" fill="{FOND}"/>'
          f'<circle cx="13.5" cy="13.5" r="9.5" fill="none" stroke="{BRAISE}" stroke-width="5"/>'
          f'<path d="M29 15.5 H18.5 V22 H28 V29 H17" fill="none" stroke="{FOND}" stroke-width="8"/>'
          f'<path d="M29 15.5 H18.5 V22 H28 V29 H17" fill="none" stroke="{TEXTE}" stroke-width="3.6"/></svg>')


async def nuee(nav) -> bytes:
    page = await nav.new_page(viewport={"width": 560, "height": 640}, device_scale_factor=3)

    async def vide(route):
        await route.fulfill(content_type="text/html", body="<body style='margin:0;background:#000'><div id=p "
                            "style='position:relative;width:560px;height:640px'></div></body>")
    await page.route("**/capture-nuee", vide)
    await page.goto("http://127.0.0.1:3000/capture-nuee")
    await page.evaluate("""async () => {
        const { figure } = await import('/mobile/js/figure.js');
        figure(document.getElementById('p'), () => ({ graves: 0, medium: 0, aigus: 0, parle: false }), () => {
            document.body.dataset.repli = 'oui'; }).imposer('repos'); }""")
    await page.wait_for_timeout(16000)  # la figure se rassemble, puis se tourne vers nous
    if await page.evaluate("document.body.dataset.repli || ''"):
        raise SystemExit("pas de WebGL : la Nuée ne s'est pas dessinée")
    return await page.screenshot()


async def principal() -> None:
    police = base64.b64encode((ICI / "chakra-petch-600.ttf").read_bytes()).decode()
    tete = f"<style>@font-face{{font-family:C;src:url(data:font/ttf;base64,{police})}}*{{box-sizing:border-box}}body{{margin:0}}</style>"
    async with async_playwright() as p:
        nav = await p.chromium.launch(channel="chromium", args=["--use-angle=gl-egl", "--ignore-gpu-blocklist"])
        logos_seuls = "--logos" in sys.argv
        figure = "" if logos_seuls else base64.b64encode(await nuee(nav)).decode()
        logo = base64.b64encode((ICI / "logo.png").read_bytes()).decode()

        async def image(corps: str, large: int, haut: int, echelle: float, nom: str) -> None:
            page = await nav.new_page(viewport={"width": large, "height": haut}, device_scale_factor=echelle)
            await page.set_content(tete + corps)
            await page.wait_for_timeout(400)
            await page.screenshot(path=ICI / nom, omit_background=True)
            await page.close()

        cote = f"""<div style="position:relative;width:164px;height:314px;background:{FOND};overflow:hidden">
          <img src="data:image/png;base64,{figure}" style="position:absolute;width:300px;left:-70px;top:-22px;mix-blend-mode:screen">
          <div style="position:absolute;left:14px;right:14px;bottom:16px;border-top:1px solid {FILET};padding-top:11px;
            font:600 21px/1 C;color:{TEXTE};letter-spacing:.02em">Hermes OS</div>
          <div style="position:absolute;right:0;top:0;bottom:0;width:1px;background:{FILET}"></div></div>"""
        for large in () if logos_seuls else COTE:
            await image(cote, 164, 314, large / 164, f"cote-{large}.png")
        for large in PETITE:
            await image(LOGO.format(image=logo, t=58, rayon=8), 58, 58, large / 58, f"petite-{large}.png")
        tailles = (16, 24, 32, 48, 64, 256)
        for t in tailles:
            await image(SIMPLE.format(t=t) if t <= 24 else LOGO.format(image=logo, t=t, rayon=round(t * .16)), t, t, 1, f"ico-{t}.png")
        # L'onglet, la fenêtre du cockpit et le menu de Linux prennent la même icône.
        await image(LOGO.format(image=logo, t=512, rayon=82), 512, 512, 1, "onglet.png")
        await nav.close()
    (ICI / "onglet.png").replace(ICI.parents[2] / "frontend" / "src" / "app" / "icon.png")
    morceaux = [ICI / f"ico-{t}.png" for t in tailles]
    subprocess.run(["magick", *map(str, morceaux), str(ICI / "hermes-os.ico")], check=True)
    for m in morceaux:
        m.unlink()


if __name__ == "__main__":
    asyncio.run(principal())
