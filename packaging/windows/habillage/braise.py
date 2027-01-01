"""Le style sombre livré avec Inno Setup, son bleu passé en braise et ses gris réchauffés. Tourne à la fabrication :

    python packaging/windows/habillage/braise.py <dossier d'Inno Setup> <braise.vsf>

Le style appartient à Embarcadero : il se lit sur la machine qui fabrique et n'entre pas au dépôt. Sans ce fichier,
`HermesOS.iss` garde le style sombre d'origine, au bleu près. Une version d'Inno qui changerait de format arrête ici.
"""
from __future__ import annotations

import re
import struct
import sys
import zlib
from pathlib import Path

TETE = b"VCL_STYLE 2.0"
NOM = "Windows11 Modern Dark".encode("utf-16le")
BRAISE = (0xFF, 0x6A, 0x26)


def _teinter(b: int, v: int, r: int) -> tuple[int, int, int]:
    """Bleu, vert, rouge d'un point ; l'image mêle du blanc et du noir aux bords, que la teinte garde."""
    haut, bas = max(b, v, r), min(b, v, r)
    if haut - bas > 24 and v == haut and v > b:  # le vert de la barre de progression, un aplat
        return BRAISE[2], BRAISE[1], BRAISE[0]
    if haut - bas > 24 and b == haut and r == bas:  # le bleu d'accent, jamais le rouge de la croix
        clair = haut / 255
        melange = min(1.0, (haut - bas) / (0xFF - 0x4C)) if haut else 0
        rr, vv, bb = (round((c * melange + 255 * (1 - melange)) * clair) for c in BRAISE)
        return bb, vv, rr
    if haut - bas <= 3 and 0x10 < haut < 0x80:
        return round(b * .76), round(v * .83), r
    return b, v, r


def _gris(m: re.Match[bytes]) -> bytes:
    b, v, r = bytes.fromhex(m[1].decode("utf-16le"))
    return m[0][:6] + "".join(f"{c:02X}" for c in _teinter(b, v, r)).encode("utf-16le")


def braiser(style: bytes) -> tuple[bytes, int]:
    donnees = bytearray(zlib.decompress(style[len(TETE):]))
    changes, vus = 0, {}
    images = list(re.finditer(rb"(?:[\x20-\x7e]\x00){2,40}\.\x00p\x00n\x00g\x00", bytes(donnees)))
    for image in images:
        large, haut = struct.unpack_from("<ii", donnees, image.end())
        if not (0 < large < 4000 and 0 < haut < 4000):
            raise SystemExit("format de style inconnu")
        debut = image.end() + 8
        for i in range(debut, debut + large * haut * 4, 4):
            point = bytes(donnees[i:i + 3])
            if point == b"\0\0\0":
                continue
            neuf = vus.get(point)
            if neuf is None:
                neuf = vus[point] = bytes(_teinter(*point))
            if neuf != point:
                donnees[i:i + 3] = neuf
                changes += 1
    # Les fonds de champ et de liste sont écrits en texte, bleu-vert-rouge : « $001F1F1F ».
    texte = re.sub(rb"\$\x000\x000\x00((?:[0-9A-Fa-f]\x00){6})", _gris, bytes(donnees))
    return TETE + zlib.compress(texte, 9), changes


def trouver(programme: bytes) -> bytes:
    for m in re.finditer(re.escape(TETE), programme):
        defaire = zlib.decompressobj()
        try:
            clair = defaire.decompress(programme[m.end():m.end() + 1_000_000])
        except zlib.error:
            continue
        if NOM in clair[:80]:
            return programme[m.start():m.end() + 1_000_000 - len(defaire.unused_data)] if defaire.eof else b""
    return b""


if __name__ == "__main__":
    style = trouver((Path(sys.argv[1]) / "SetupCustomStyle.e32").read_bytes())
    if not style:
        raise SystemExit("le style sombre d'Inno Setup est introuvable")
    neuf, points = braiser(style)
    if points < 1000:
        raise SystemExit(f"{points} points teintés seulement : le style a changé")
    Path(sys.argv[2]).write_bytes(neuf)
    print(f"style braise : {points} points teintés")
