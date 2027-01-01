"""Le bureau de Windows : ce que `uwsm`, `xdg-open`, `notify-send`, `loginctl` et `wpctl` font sous Linux (2026-12-28).

Ce qui s'ouvre passe par l'Explorateur : le logiciel appartient alors à la session de l'opérateur. Lancé par le serveur, il serait
fermé avec lui à chaque redémarrage (`installer.windows.mourir_ensemble`).
"""
from __future__ import annotations

import base64
import codecs
import functools
import json
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from xml.sax.saxutils import quoteattr, escape

logger = logging.getLogger(__name__)

SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ADRESSE = "http://127.0.0.1:3000/dashboard"
#: Les vues de l'application du téléphone (`mobile/notifications.py`), et celles du cockpit.
VUES = {"accords": "governance", "missions": "factory", "jarvis": "conversation", "bancs": "bancs"}
#: Ce que le téléphone reçoit et qui, sur le PC, ferait du bruit pour rien.
PAS_SUR_LE_PC = frozenset(("execution.failed", "benchmark.completed", "benchmark.failed", "ecrans.audit.pire"))
#: Ouvrir un fichier, c'est lancer ce que Windows lui associe : un script écrit par un modèle s'exécuterait.
SANS_RISQUE = frozenset((
    ".pdf .txt .md .csv .rtf .doc .docx .odt .xls .xlsx .ods .ppt .pptx .odp .png .jpg .jpeg .webp .gif .bmp .tif .tiff .heic "
    ".mp4 .mov .mkv .webm .avi .mp3 .wav .flac .ogg .m4a .blend .kdenlive .psd .srt").split())
_ECARTES = re.compile(r"uninstall|d[ée]sinstall", re.I)
_verrou = threading.Lock()
_vues: tuple[float, list[dict[str, str]]] = (0.0, [])


# ── Ce que les autres programmes écrivent ────────────────────────────────

def _page_de_la_console(faute: UnicodeError) -> tuple[str, int]:
    if not isinstance(faute, UnicodeDecodeError):
        raise faute
    return faute.object[faute.start:faute.end].decode("oem", "replace"), faute.end


def lire_en_utf8() -> None:
    """Sans encodage déclaré, `subprocess` lit en cp1252 sous Windows ; Git, ffmpeg, Docker et l'agent écrivent en UTF-8.

    « résumé.md » devenait « rÃ©sumÃ©.md » : « revenir » ne retrouvait pas le fichier que l'agent venait de créer, et la sortie entière se
    perdait au premier « É » (constaté le 2026-12-28, une centaine d'appels). Ce qui n'est pas de l'UTF-8 vient d'un outil de Windows et se
    lit dans la page de la console, sans jamais lever."""
    origine = subprocess.Popen.__init__
    if getattr(origine, "en_utf8", False):
        return
    codecs.register_error("page-de-la-console", _page_de_la_console)

    @functools.wraps(origine)
    def ouvrir(self, *args, **options) -> None:
        if (options.get("text") or options.get("universal_newlines")) and not options.get("encoding"):
            options["encoding"] = "utf-8"
            if options.get("errors") in (None, "strict", "replace"):
                options["errors"] = "page-de-la-console"
        origine(self, *args, **options)

    ouvrir.en_utf8 = True
    subprocess.Popen.__init__ = ouvrir


def _litteral(texte: str) -> str:
    return "'" + str(texte).replace("'", "''") + "'"


def _powershell(script: str, delai: float = 25.0) -> str:
    entete = "$ProgressPreference = 'SilentlyContinue'\n$ErrorActionPreference = 'Stop'\n[Console]::OutputEncoding = [Text.Encoding]::UTF8\n"
    code = base64.b64encode((entete + script).encode("utf-16-le")).decode("ascii")
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-OutputFormat", "Text", "-EncodedCommand", code],
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=delai, creationflags=SANS_FENETRE)
    if r.returncode:
        raise OSError((r.stderr or r.stdout).decode("utf-8", "replace").strip()[:300] or "PowerShell a échoué")
    return r.stdout.decode("utf-8", "replace").strip()


def _par_l_explorateur(cible: str) -> None:
    if '"' in cible:
        raise OSError("adresse refusée")
    # Entre guillemets : sans eux, l'Explorateur lit une virgule comme une option. Il rend toujours 1, même quand il a ouvert.
    subprocess.Popen(f'explorer.exe "{cible}"', stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ── Logiciels et fichiers ────────────────────────────────────────────────

def lister_applications() -> list[dict[str, str]]:
    """Le menu Démarrer, applications du Store comprises, sous leur nom affiché."""
    global _vues
    with _verrou:
        if _vues[1] and time.monotonic() - _vues[0] < 600:
            return [dict(a) for a in _vues[1]]
        lus = json.loads(_powershell("ConvertTo-Json -Compress -InputObject @(Get-StartApps | Select-Object Name, AppID)") or "[]")
        vues: dict[str, dict[str, str]] = {}
        for a in lus if isinstance(lus, list) else [lus]:
            nom, ident = str(a.get("Name") or "").strip(), str(a.get("AppID") or "")
            if nom and ident and "://" not in ident and not _ECARTES.search(f"{nom} {ident}"):
                vues.setdefault(nom.lower(), {"id": ident, "nom": nom, "role": "", "fichier": "oui"})
        _vues = (time.monotonic(), sorted(vues.values(), key=lambda a: a["nom"].lower()))
        return [dict(a) for a in _vues[1]]


def ouvrir_application(ident: str) -> None:
    _par_l_explorateur(f"shell:AppsFolder\\{ident}")


def ouvrir_fichier(fichier: str | Path) -> None:
    """Dans le logiciel que l'opérateur a choisi pour ce genre de fichier."""
    f = Path(fichier)
    if f.suffix.lower() not in SANS_RISQUE:
        raise OSError(f"un fichier {f.suffix or 'sans extension'} ne s'ouvre pas d'ici : Windows pourrait l'exécuter")
    if not f.is_file():
        raise OSError(f"fichier introuvable : {f}")
    _par_l_explorateur(str(f))


def ouvrir_page(url: str) -> None:
    if not url.startswith(("http://", "https://")):
        raise OSError("adresse non web")
    _par_l_explorateur(url)


# ── PDF ──────────────────────────────────────────────────────────────────

_STYLE = ("@page { size: A4; margin: 20mm 18mm } body { font: 11pt/1.5 Calibri, 'Segoe UI', sans-serif; color: #1a1a1a } h1 { font-size: 20pt } h2 { font-size: 15pt } "
          "h3 { font-size: 12.5pt } h1, h2, h3 { line-height: 1.25; margin: 1.1em 0 .4em; break-after: avoid } p { margin: .5em 0; white-space: pre-line } "
          "ul, ol { margin: .4em 0; padding-left: 1.6em } table { border-collapse: collapse; margin: .8em 0; width: 100% } tr { break-inside: avoid } "
          "th, td { border: 1px solid #999; padding: 5px 8px; text-align: left; vertical-align: top } th { background: #eee } "
          "code { font: 10pt Consolas, monospace } pre { background: #f4f4f4; padding: 8px; white-space: pre-wrap }")


def _ligne(morceaux) -> str:
    balise = {"b": "strong", "i": "em", "c": "code"}
    return "".join(f"<{balise[s]}>{escape(t)}</{balise[s]}>" if s in balise else escape(t) for t, s in morceaux)


def page(titre: str, blocs) -> str:
    """Les blocs de `applications/bureau.py` en une page. Tout est échappé : le texte vient d'un modèle."""
    corps, ouvertes = [], []

    def niveau(voulu: list[str]) -> None:
        while len(ouvertes) > len(voulu) or ouvertes != voulu[:len(ouvertes)]:
            corps.append(f"</{ouvertes.pop()}>")
        for genre in voulu[len(ouvertes):]:
            corps.append(f"<{genre}>")
            ouvertes.append(genre)

    for b in blocs:
        if b.genre in ("puce", "numero"):
            niveau([*ouvertes[:b.niveau], *["ul"] * (b.niveau - len(ouvertes[:b.niveau])), "ul" if b.genre == "puce" else "ol"])
            corps.append(f"<li>{_ligne(b.morceaux)}</li>")
            continue
        niveau([])
        if b.genre == "titre":
            corps.append(f"<h{min(b.niveau, 3)}>{_ligne(b.morceaux)}</h{min(b.niveau, 3)}>")
        elif b.genre == "table":
            corps.append("<table>" + "".join("<tr>" + "".join(f"<{'td' if i else 'th'}>{_ligne(c)}</{'td' if i else 'th'}>" for c in l) + "</tr>"
                                             for i, l in enumerate(b.lignes)) + "</table>")
        elif b.genre == "code":
            corps.append(f"<pre>{_ligne(b.morceaux)}</pre>")
        else:
            corps.append(f"<p>{_ligne(b.morceaux)}</p>")
    niveau([])
    return f"<!doctype html><html lang=\"fr\"><meta charset=\"utf-8\"><title>{escape(titre)}</title><style>{_STYLE}</style><body>{''.join(corps)}</body></html>"


def _navigateur() -> str:
    """Edge est sur tout Windows 11 ; à défaut, le Chromium de l'agent."""
    bases = [os.environ.get(v, "") for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    candidats = [Path(b) / r"Microsoft\Edge\Application\msedge.exe" for b in bases if b]
    candidats += sorted((Path.home() / ".hermes" / "tools").glob("chromium-*/chrome-win64/chrome.exe"), reverse=True)
    trouve = next((c for c in candidats if c.is_file()), None)
    if trouve is None:
        raise OSError("ni Edge ni le navigateur de l'agent : pas de PDF possible")
    return str(trouve)


def pdf(titre: str, blocs, sortie: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="hermes-pdf-", ignore_cleanup_errors=True) as d:
        source = Path(d) / "page.html"
        source.write_text(page(titre, blocs), encoding="utf-8")
        subprocess.run([_navigateur(), "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions", f"--user-data-dir={Path(d) / 'profil'}",
                        "--no-pdf-header-footer", f"--print-to-pdf={sortie}", source.as_uri()],
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=90, creationflags=SANS_FENETRE)
    if not sortie.is_file() or sortie.stat().st_size < 500:
        raise OSError("le PDF n'a pas été écrit")


_PAGES_EN_IMAGES = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
[void][Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
[void][Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$taches = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
$valeur = $taches | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$geste = $taches | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
function Obtenir($promesse, $type) { $t = $valeur.MakeGenericMethod($type).Invoke($null, @($promesse)); $t.Wait(); $t.Result }
$f = Obtenir ([Windows.Storage.StorageFile]::GetFileFromPathAsync($source)) ([Windows.Storage.StorageFile])
$pdf = Obtenir ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($f)) ([Windows.Data.Pdf.PdfDocument])
for ($i = 0; $i -lt [Math]::Min($pdf.PageCount, $pages); $i++) {
  $page = $pdf.GetPage($i); $flux = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
  $o = New-Object Windows.Data.Pdf.PdfPageRenderOptions; $grand = [Math]::Max($page.Size.Width, $page.Size.Height)
  $o.DestinationWidth = [Math]::Round($page.Size.Width * $cote / $grand); $o.DestinationHeight = [Math]::Round($page.Size.Height * $cote / $grand)
  $geste.Invoke($null, @($page.RenderToStreamAsync($flux, $o))).Wait()
  $lu = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($flux.GetInputStreamAt(0))
  $ecrit = [IO.File]::Create((Join-Path $dossier ('p-{0:000}.png' -f ($i + 1)))); $lu.CopyTo($ecrit); $ecrit.Close(); $page.Dispose()
}
"""


def pages_en_images(source: Path, dossier: Path, pages: int, cote: int) -> list[Path]:
    """Les premières pages d'un PDF en PNG, par le lecteur PDF de Windows : `pdftoppm` n'y existe pas, et un scan restait illisible (2026-12-28).
    `cote` : le grand côté, en pixels."""
    _powershell(f"$source = {_litteral(Path(source).resolve())}; $dossier = {_litteral(Path(dossier).resolve())}; $pages = {int(pages)}; $cote = {int(cote)}\n"
                + _PAGES_EN_IMAGES, delai=60.0)
    from PIL import Image

    trouvees = sorted(Path(dossier).glob("p-*.png"))
    for p in trouvees:  # Windows compte en unités d'écran : à 110 %, la page sort 10 % trop grande
        with Image.open(p) as image:
            image.load()
        if max(image.size) > cote:
            image.thumbnail((cote, cote))
            image.save(p)
    return trouvees


# ── Notifications ────────────────────────────────────────────────────────

def _toast(titre: str, corps: str, vue: str, reste: bool) -> str:
    lien = ADRESSE + (f"?vue={vue}" if re.fullmatch(r"[a-z]+", vue or "") else "")
    # « reminder » garde l'avis à l'écran jusqu'au clic : un rappel vu trop tard ne sert à rien. Il exige un bouton.
    scenario = ' scenario="reminder"' if reste else ""
    return (f"<toast launch={quoteattr(lien)} activationType=\"protocol\"{scenario}><visual><binding template=\"ToastGeneric\">"
            f"<text>{escape(titre[:120])}</text><text>{escape(corps[:300])}</text></binding></visual>"
            + ('<actions><action content="OK" arguments="dismiss" activationType="system"/></actions>' if reste else "") + "</toast>")


_FENETRE = r"""
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type -ReferencedAssemblies System.Windows.Forms -TypeDefinition 'public class Avis : System.Windows.Forms.Form { protected override bool ShowWithoutActivation { get { return true; } } }'
[System.Windows.Forms.Application]::EnableVisualStyles()
$fond, $encre, $orange = [System.Drawing.Color]::FromArgb(24, 14, 10), [System.Drawing.Color]::FromArgb(244, 236, 228), [System.Drawing.Color]::FromArgb(255, 122, 41)
$f = New-Object Avis
$f.Text = 'Hermes OS'; $f.TopMost = $true; $f.FormBorderStyle = 'FixedDialog'; $f.MaximizeBox = $false; $f.MinimizeBox = $false
$f.BackColor = $fond; $f.ClientSize = New-Object System.Drawing.Size(400, 150); $f.StartPosition = 'Manual'
$ico = 'ICONE'; if (Test-Path $ico) { $f.Icon = New-Object System.Drawing.Icon($ico) }
function Etiquette($texte, $y, $h, $police, $couleur) {
  $l = New-Object System.Windows.Forms.Label; $l.Text = $texte; $l.Font = $police; $l.ForeColor = $couleur; $l.UseMnemonic = $false
  $l.SetBounds(18, $y, 364, $h); $f.Controls.Add($l) }
Etiquette $titre 14 26 (New-Object System.Drawing.Font('Segoe UI Semibold', 12)) $orange
Etiquette $corps 44 58 (New-Object System.Drawing.Font('Segoe UI', 11)) $encre
$b = New-Object System.Windows.Forms.Button; $b.Text = 'OK'; $b.FlatStyle = 'Flat'; $b.BackColor = $orange; $b.ForeColor = $fond
$b.Font = New-Object System.Drawing.Font('Segoe UI Semibold', 10); $b.SetBounds(292, 108, 90, 30); $b.add_Click({ $f.Close() }); $f.Controls.Add($b)
$z = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$f.Location = New-Object System.Drawing.Point(($z.Right - $f.Width - 16), ($z.Bottom - $f.Height - 16))
"""


def _fenetre(titre: str, corps: str, *, image: str = "") -> bool:
    """Une petite fenêtre au-dessus des autres, sans prendre le clavier, jusqu'au clic. `image` : la dessiner dans un fichier."""
    icone = Path(__file__).resolve().parents[2] / "packaging" / "windows" / "habillage" / "hermes-os.ico"
    script = f"$titre = {_litteral(titre[:80])}; $corps = {_litteral(corps[:220])}\n" + _FENETRE.replace("ICONE", str(icone).replace("'", "''"))
    if image:
        _powershell(script + "$f.CreateControl(); $i = New-Object System.Drawing.Bitmap($f.Width, $f.Height); "
                    f"$f.Show(); $f.DrawToBitmap($i, (New-Object System.Drawing.Rectangle(0, 0, $f.Width, $f.Height))); $f.Close(); $i.Save({_litteral(image)})")
        return True
    script += "[System.Media.SystemSounds]::Exclamation.Play()\n[void]$f.ShowDialog()"
    code = base64.b64encode(("$ProgressPreference = 'SilentlyContinue'\n" + script).encode("utf-16-le")).decode("ascii")
    subprocess.Popen(["powershell.exe", "-NoProfile", "-Sta", "-EncodedCommand", code], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=SANS_FENETRE)
    return True


def avis(titre: str, corps: str = "", *, vue: str = "", reste: bool = False) -> bool:
    """Une notification de Windows, au nom de Hermes OS. `reste` : un rappel demandé, qui doit être vu.

    Quand l'opérateur a coupé les notifications de Windows, `Show` réussit et rien ne s'affiche (constaté le 2026-12-28). Son choix
    vaut pour les avis ordinaires ; un rappel qu'il a demandé passe alors par une fenêtre. Rend faux si rien n'a été montré ; ne lève jamais."""
    try:
        dit = _powershell("\n".join([
            "$id = (Get-StartApps | Where-Object { $_.Name -eq 'Hermes OS' } | Select-Object -First 1).AppID",
            "if (-not $id) { $id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe' }",
            "[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]",
            "[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime]",
            "$n = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id)",
            "if ($n.Setting -ne 'Enabled') { 'coupees'; exit 0 }",
            "$x = New-Object Windows.Data.Xml.Dom.XmlDocument",
            f"$x.LoadXml({_litteral(_toast(titre, corps, vue, reste))})",
            "$n.Show((New-Object Windows.UI.Notifications.ToastNotification $x))",
            "Start-Sleep -Milliseconds 400"]))
        if not dit:
            return True
    except (OSError, subprocess.SubprocessError):
        logger.warning("notification de Windows refusée", exc_info=True)
    try:
        return _fenetre(titre, corps) if reste else False
    except (OSError, subprocess.SubprocessError):
        logger.warning("fenêtre de rappel refusée", exc_info=True)
        return False


# ── Son et session ───────────────────────────────────────────────────────

_SON = r'''
Add-Type -TypeDefinition @"
using System; using System.Runtime.InteropServices;
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IVolume { int a(); int b(); int c(); int d(); int Regler(float v, Guid g); int e(); int Lire(out float v); int f(); int h(); int i(); int j();
  int Couper([MarshalAs(UnmanagedType.Bool)] bool m, Guid g); int Coupe([MarshalAs(UnmanagedType.Bool)] out bool m); }
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAppareil { int Activer(ref Guid id, int ctx, IntPtr p, [MarshalAs(UnmanagedType.IUnknown)] out object o); }
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IListe { int a(); int Defaut(int sens, int role, out IAppareil d); }
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class Liste { }
public static class Son {
  static IVolume V() { IAppareil d; object o; var id = typeof(IVolume).GUID;
    Marshal.ThrowExceptionForHR(((IListe)(new Liste())).Defaut(0, 1, out d)); Marshal.ThrowExceptionForHR(d.Activer(ref id, 23, IntPtr.Zero, out o)); return (IVolume)o; }
  public static float Volume { get { float v; Marshal.ThrowExceptionForHR(V().Lire(out v)); return v; } set { Marshal.ThrowExceptionForHR(V().Regler(value, Guid.Empty)); } }
  public static bool Muet { get { bool m; Marshal.ThrowExceptionForHR(V().Coupe(out m)); return m; } set { Marshal.ThrowExceptionForHR(V().Couper(value, Guid.Empty)); } }
}
"@
'''


def volume() -> int:
    return round(float(_powershell(_SON + "[Son]::Volume.ToString([Globalization.CultureInfo]::InvariantCulture)")) * 100)


def regler_volume(pourcentage: int) -> None:
    _powershell(_SON + f"[Son]::Volume = {max(0, min(int(pourcentage), 100)) / 100:.2f}")


def couper_son(couper: bool) -> None:
    _powershell(_SON + f"[Son]::Muet = ${'true' if couper else 'false'}")


def geste(commande: tuple[str, ...]) -> None:
    """Un geste de Jarvis (`backend/jarvis/pc.py`), écrit pour Linux, fait ici sous Windows. Liste fermée."""
    if commande[:1] == ("loginctl",):
        import ctypes

        if not ctypes.windll.user32.LockWorkStation():
            raise OSError("Windows a refusé de verrouiller la session")
    elif commande[:2] == ("wpctl", "set-volume"):
        regler_volume(int(commande[-1].rstrip("%")))
    elif commande[:2] == ("wpctl", "set-mute"):
        couper_son(commande[-1] == "1")
    elif commande[:1] == ("systemd-run",) and commande[-1].startswith("--app="):
        ouvrir_page(commande[-1].removeprefix("--app="))
    else:
        raise OSError(f"geste inconnu sous Windows : {commande[0]}")
