"""Un texte Markdown rendu en vrai fichier Word, Excel, PowerPoint ou PDF (2026-12-26).

Le chat savait lire ces formats et les convertir, pas en créer : « fais-moi un tableau Excel » finissait en texte à recopier.
Le modèle écrit du Markdown, ce qu'il fait bien ; la mise en forme est ici, donc toujours la même.

Excel et PowerPoint sont écrits directement (des archives XML) : deux bibliothèques de moins à installer chez l'acheteur.
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

FORMATS = ("docx", "xlsx", "pptx", "pdf")
Morceaux = list[tuple[str, str]]  # (texte, "" | "b" | "i" | "c")


class ContenuInvalide(ValueError):
    """Dit à l'agent tel quel, pour qu'il corrige."""


@dataclass
class Bloc:
    genre: str  # titre, texte, puce, numero, code, table
    niveau: int = 0
    morceaux: Morceaux = field(default_factory=list)
    lignes: list[list[Morceaux]] = field(default_factory=list)

    @property
    def texte(self) -> str:
        return plat(self.morceaux)


def plat(m: Morceaux) -> str:
    return "".join(t for t, _ in m)


def _en_ligne(jeton) -> Morceaux:
    sortie: Morceaux = []
    pile: list[str] = []
    for e in jeton.children or []:
        if e.type in ("strong_open", "em_open"):
            pile.append("b" if e.type[0] == "s" else "i")
        elif e.type in ("strong_close", "em_close"):
            pile.pop()
        elif e.type == "code_inline":
            sortie.append((e.content, "c"))
        elif e.type in ("softbreak", "hardbreak"):
            sortie.append((" " if e.type[0] == "s" else "\n", ""))
        elif e.content:
            sortie.append((e.content, pile[-1] if pile else ""))
    return sortie


def lire(contenu: str) -> list[Bloc]:
    from markdown_it import MarkdownIt

    blocs: list[Bloc] = []
    listes: list[str] = []
    titre = 0
    table: Bloc | None = None
    premier = False  # le premier paragraphe d'une puce porte la puce, les suivants non
    for j in MarkdownIt("commonmark").enable("table").parse(contenu):
        if j.type == "heading_open":
            titre = int(j.tag[1])
        elif j.type in ("bullet_list_open", "ordered_list_open"):
            listes.append("puce" if j.type[0] == "b" else "numero")
        elif j.type in ("bullet_list_close", "ordered_list_close"):
            listes.pop()
        elif j.type == "list_item_open":
            premier = True
        elif j.type == "table_open":
            table = Bloc("table")
            blocs.append(table)
        elif j.type == "table_close":
            table = None
        elif j.type == "tr_open" and table is not None:
            table.lignes.append([])
        elif j.type in ("fence", "code_block"):
            blocs.append(Bloc("code", morceaux=[(j.content.rstrip("\n"), "c")]))
        elif j.type == "inline":
            m = _en_ligne(j)
            if table is not None:
                table.lignes[-1].append(m)
            elif titre:
                blocs.append(Bloc("titre", titre, m))
                titre = 0
            elif listes:
                blocs.append(Bloc(listes[-1] if premier else "texte", len(listes) - 1, m))
                premier = False
            else:
                blocs.append(Bloc("texte", 0, m))
    if not blocs:
        raise ContenuInvalide("le contenu est vide")
    return blocs


# ── Word ─────────────────────────────────────────────────────────────

def word(blocs: list[Bloc], sortie: Path) -> None:
    import docx
    from docx.shared import Pt

    d = docx.Document()
    d.styles["Normal"].font.name, d.styles["Normal"].font.size = "Calibri", Pt(11)

    def ecrire(p, morceaux: Morceaux) -> None:
        for t, style in morceaux:
            r = p.add_run(t)
            r.bold, r.italic = style == "b" or None, style == "i" or None
            if style == "c":
                r.font.name, r.font.size = "Consolas", Pt(10)

    for b in blocs:
        if b.genre == "titre":
            ecrire(d.add_heading(level=min(b.niveau, 9)), b.morceaux)
        elif b.genre in ("puce", "numero"):
            base = "List Bullet" if b.genre == "puce" else "List Number"
            ecrire(d.add_paragraph(style=base if b.niveau == 0 else f"{base} {min(b.niveau + 1, 3)}"), b.morceaux)
        elif b.genre == "table":
            large = max(len(x) for x in b.lignes)
            t = d.add_table(rows=0, cols=large, style="Table Grid")
            for i, ligne in enumerate(b.lignes):
                cases = t.add_row().cells
                for case, m in zip(cases, ligne):
                    ecrire(case.paragraphs[0], [(x, "b") for x, _ in m] if i == 0 else m)
            d.add_paragraph()
        else:
            ecrire(d.add_paragraph(), b.morceaux)
    d.save(str(sortie))


# ── Excel ────────────────────────────────────────────────────────────

_NOMBRE = re.compile(r"^-?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?$|^-?\d+(?:[.,]\d+)?$")
_X = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
_R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
_TETE = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def nombre(texte: str) -> tuple[float, int] | None:
    """`(valeur, style)` : 0 brut, 2 pour cent, 3 euros. « 007 » et un numéro de téléphone restent du texte."""
    t, style = texte.strip(), 0
    if t.endswith("%"):
        t, style = t[:-1].strip(), 2
    elif t.endswith("€"):
        t, style = t[:-1].strip(), 3
    if not _NOMBRE.match(t) or re.match(r"^-?0\d", t):
        return None
    v = float(re.sub(r"[ \u00a0\u202f]", "", t).replace(",", "."))
    return (v / 100 if style == 2 else v), style


def _colonne(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _feuille(lignes: list[list[str]]) -> str:
    large = max(len(x) for x in lignes)
    cols = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{min(60, max(len(x[i]) for x in lignes if i < len(x)) + 3)}" customWidth="1"/>'
                   for i in range(large))
    corps = []
    for n, ligne in enumerate(lignes, 1):
        cases = []
        for i, t in enumerate(ligne):
            ref, val = f"{_colonne(i)}{n}", nombre(t) if n > 1 else None
            if n > 1 and t.startswith("=") and len(t) > 1:
                cases.append(f'<c r="{ref}"><f>{escape(t[1:])}</f></c>')
            elif val is not None:
                cases.append(f'<c r="{ref}" s="{val[1]}"><v>{val[0]!r}</v></c>')
            elif t:
                cases.append(f'<c r="{ref}" t="inlineStr" s="{1 if n == 1 else 0}"><is><t xml:space="preserve">{escape(t)}</t></is></c>')
        corps.append(f'<row r="{n}">{"".join(cases)}</row>')
    return (f'{_TETE}<worksheet {_X}><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
            f'</sheetView></sheetViews><cols>{cols}</cols><sheetData>{"".join(corps)}</sheetData></worksheet>')


def _types(parts: dict[str, str]) -> str:
    return (f'{_TETE}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
            + "".join(f'<Override PartName="{p}" ContentType="application/vnd.openxmlformats-officedocument.{t}+xml"/>' for p, t in parts.items()) + "</Types>")


def _liens(cibles: list[tuple[str, str]]) -> str:
    return (f'{_TETE}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(f'<Relationship Id="rId{i}" Type="{_REL}/{t}" Target="{c}"/>' for i, (t, c) in enumerate(cibles, 1)) + "</Relationships>")


def excel(blocs: list[Bloc], sortie: Path) -> None:
    feuilles: list[tuple[str, list[list[str]]]] = []
    dernier = ""
    for b in blocs:
        if b.genre == "titre":
            dernier = b.texte
        elif b.genre == "table":
            nom = re.sub(r"[\[\]:*?/\\]", " ", dernier).strip(" '")[:28] or f"Feuille {len(feuilles) + 1}"
            pris = {n.lower() for n, _ in feuilles}
            base, k = nom, 2
            while nom.lower() in pris:
                nom, k = f"{base} {k}", k + 1
            feuilles.append((nom, [[plat(m).strip() for m in ligne] for ligne in b.lignes]))
            dernier = ""
    if not feuilles:
        raise ContenuInvalide("un classeur Excel demande au moins un tableau Markdown (| colonne | colonne |) ; un titre avant chaque tableau nomme sa feuille")
    styles = (f'{_TETE}<styleSheet {_X}><numFmts count="1"><numFmt numFmtId="164" formatCode="#,##0.00\\ &quot;€&quot;"/></numFmts>'
              '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
              '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
              '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="4">'
              '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
              '<xf numFmtId="10" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
              '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs></styleSheet>')
    n = len(feuilles)
    with zipfile.ZipFile(sortie, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _types({"/xl/workbook.xml": "spreadsheetml.sheet.main", "/xl/styles.xml": "spreadsheetml.styles",
                                                 **{f"/xl/worksheets/sheet{i}.xml": "spreadsheetml.worksheet" for i in range(1, n + 1)}}))
        z.writestr("_rels/.rels", _liens([("officeDocument", "xl/workbook.xml")]))
        z.writestr("xl/workbook.xml", f'{_TETE}<workbook {_X} {_R}><sheets>' + "".join(
            f'<sheet name="{escape(nom, {chr(34): "&quot;"})}" sheetId="{i}" r:id="rId{i}"/>' for i, (nom, _) in enumerate(feuilles, 1))
            + '</sheets><calcPr calcId="0" fullCalcOnLoad="1"/></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", _liens([*[("worksheet", f"worksheets/sheet{i}.xml") for i in range(1, n + 1)], ("styles", "styles.xml")]))
        z.writestr("xl/styles.xml", styles)
        for i, (_, lignes) in enumerate(feuilles, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _feuille(lignes))


# ── PowerPoint ───────────────────────────────────────────────────────

_P = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" ' + _R)
LIGNES_PAR_PAGE = 8
_VIDE = '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'


@dataclass
class Page:
    titre: str
    blocs: list[Bloc] = field(default_factory=list)
    couverture: bool = False


def pages(blocs: list[Bloc]) -> list[Page]:
    """`#` ouvre la couverture, `##` une page. Une page trop pleine se poursuit sur la suivante, un tableau prend la sienne."""
    sortie: list[Page] = []
    for b in blocs:
        if b.genre == "titre" and b.niveau <= 2:
            sortie.append(Page(b.texte, couverture=b.niveau == 1 and not sortie))
            continue
        if not sortie:
            sortie.append(Page(""))
        p = sortie[-1]
        plein = sum(1 + len(x.texte) // 90 for x in p.blocs) + 1 + len(b.texte) // 90 > LIGNES_PAR_PAGE
        if p.blocs and (plein or b.genre == "table" or p.blocs[-1].genre == "table"):
            p = Page(p.titre if p.titre.endswith("(suite)") or not p.titre else f"{p.titre} (suite)")
            sortie.append(p)
        p.blocs.append(b)
    return sortie


def _traits(morceaux: Morceaux, taille: int, gras: bool = False) -> str:
    return "".join(f'<a:r><a:rPr lang="fr-FR" sz="{taille}"{" b=" + chr(34) + "1" + chr(34) if gras or s == "b" else ""}{" i=" + chr(34) + "1" + chr(34) if s == "i" else ""}>'
                   f'{"<a:latin typeface=" + chr(34) + "Consolas" + chr(34) + "/>" if s == "c" else ""}</a:rPr><a:t>{escape(t)}</a:t></a:r>' for t, s in morceaux)


def _cadre(ident: int, nom: str, x: int, y: int, l: int, h: int, paragraphes: str, ancre: str = "t") -> str:
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{ident}" name="{nom}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{l}" cy="{h}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr><p:txBody><a:bodyPr wrap="square" anchor="{ancre}"><a:normAutofit/></a:bodyPr><a:lstStyle/>{paragraphes}</p:txBody></p:sp>')


def _tableau(b: Bloc) -> str:
    large = max(len(x) for x in b.lignes)
    col = 10_972_800 // large
    rangs = "".join('<a:tr h="420000">' + "".join(
        f'<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p>{_traits(m, 1400, i == 0)}</a:p></a:txBody><a:tcPr/></a:tc>'
        for m in [*ligne, *[[]] * (large - len(ligne))]) + "</a:tr>" for i, ligne in enumerate(b.lignes))
    return (f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="4" name="Tableau"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr><p:xfrm><a:off x="609600" y="1600200"/>'
            f'<a:ext cx="10972800" cy="{420000 * len(b.lignes)}"/></p:xfrm><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl>'
            f'<a:tblPr firstRow="1" bandRow="1"><a:tableStyleId>{{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}}</a:tableStyleId></a:tblPr><a:tblGrid>{f"<a:gridCol w={chr(34)}{col}{chr(34)}/>" * large}</a:tblGrid>{rangs}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>')


def _page(p: Page) -> str:
    formes = ""
    if p.titre:
        y, h, t = (2_200_000, 1_600_000, 4400) if p.couverture else (420_000, 900_000, 3000)
        formes += _cadre(2, "Titre", 609_600, y, 10_972_800, h, f"<a:p>{_traits([(p.titre, '')], t, True)}</a:p>", "b")
    texte = ""
    for b in p.blocs:
        if b.genre == "table":
            formes += _tableau(b)
            continue
        taille = {"titre": 2200, "code": 1400}.get(b.genre, 2000 if b.niveau == 0 else 1700)
        marge = 342_900 + b.niveau * 400_000
        puce = {"puce": f'<a:pPr marL="{marge}" indent="-285750"><a:spcBef><a:spcPts val="700"/></a:spcBef><a:buChar char="•"/></a:pPr>',
                "numero": f'<a:pPr marL="{marge}" indent="-342900"><a:spcBef><a:spcPts val="700"/></a:spcBef><a:buAutoNum type="arabicPeriod"/></a:pPr>'}.get(
                    b.genre, '<a:pPr><a:spcBef><a:spcPts val="900"/></a:spcBef><a:buNone/></a:pPr>')
        for ligne in ([[(x, "c")] for x in b.texte.split("\n")] if b.genre == "code" else [b.morceaux]):
            texte += f"<a:p>{puce}{_traits(ligne, taille, b.genre == 'titre')}</a:p>"
    if texte:
        formes += _cadre(3, "Texte", 609_600, 3_900_000 if p.couverture else 1_500_000, 10_972_800, 1_800_000 if p.couverture else 4_700_000, texte)
    return f'{_TETE}<p:sld {_P}><p:cSld><p:spTree>{_VIDE}{formes}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'


def _theme() -> str:
    couleurs = "".join(f'<a:{n}><a:srgbClr val="{v}"/></a:{n}>' for n, v in (
        ("dk1", "1F1B18"), ("lt1", "FFFFFF"), ("dk2", "3A322C"), ("lt2", "F2EEEA"), ("accent1", "B4531F"), ("accent2", "5B6B73"), ("accent3", "8A7A3A"),
        ("accent4", "3F6E5A"), ("accent5", "7A4B6A"), ("accent6", "46596F"), ("hlink", "9A4419"), ("folHlink", "5B6B73")))
    police = '<a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/>'
    plein = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    return (f'{_TETE}<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Hermes"><a:themeElements><a:clrScheme name="Hermes">{couleurs}</a:clrScheme>'
            f'<a:fontScheme name="Hermes"><a:majorFont>{police}</a:majorFont><a:minorFont>{police}</a:minorFont></a:fontScheme><a:fmtScheme name="Hermes"><a:fillStyleLst>{plein * 3}</a:fillStyleLst>'
            f'<a:lnStyleLst>{f"<a:ln w={chr(34)}9525{chr(34)}>{plein}</a:ln>" * 3}</a:lnStyleLst><a:effectStyleLst>{"<a:effectStyle><a:effectLst/></a:effectStyle>" * 3}</a:effectStyleLst>'
            f'<a:bgFillStyleLst>{plein * 3}</a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>')


def powerpoint(blocs: list[Bloc], sortie: Path) -> None:
    toutes = pages(blocs)
    n = len(toutes)
    arbre = f"<p:spTree>{_VIDE}</p:spTree>"
    carte = ('bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" '
             'hlink="hlink" folHlink="folHlink"')
    parts = {"/ppt/presentation.xml": "presentationml.presentation.main", "/ppt/slideMasters/slideMaster1.xml": "presentationml.slideMaster",
             "/ppt/slideLayouts/slideLayout1.xml": "presentationml.slideLayout", "/ppt/theme/theme1.xml": "theme",
             **{f"/ppt/slides/slide{i}.xml": "presentationml.slide" for i in range(1, n + 1)}}
    with zipfile.ZipFile(sortie, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _types(parts))
        z.writestr("_rels/.rels", _liens([("officeDocument", "ppt/presentation.xml")]))
        z.writestr("ppt/presentation.xml", f'{_TETE}<p:presentation {_P}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:sldIdLst>'
                   + "".join(f'<p:sldId id="{255 + i}" r:id="rId{i + 1}"/>' for i in range(1, n + 1))
                   + '</p:sldIdLst><p:sldSz cx="12192000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
        z.writestr("ppt/_rels/presentation.xml.rels", _liens([("slideMaster", "slideMasters/slideMaster1.xml"),
                                                               *[("slide", f"slides/slide{i}.xml") for i in range(1, n + 1)], ("theme", "theme/theme1.xml")]))
        z.writestr("ppt/slideMasters/slideMaster1.xml", f'{_TETE}<p:sldMaster {_P}><p:cSld><p:bg><p:bgPr><a:solidFill><a:schemeClr val="bg1"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>'
                   f'{arbre}</p:cSld><p:clrMap {carte}/><p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>')
        z.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", _liens([("slideLayout", "../slideLayouts/slideLayout1.xml"), ("theme", "../theme/theme1.xml")]))
        z.writestr("ppt/slideLayouts/slideLayout1.xml", f'{_TETE}<p:sldLayout {_P} type="blank"><p:cSld name="Vide">{arbre}</p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>')
        z.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", _liens([("slideMaster", "../slideMasters/slideMaster1.xml")]))
        z.writestr("ppt/theme/theme1.xml", _theme())
        for i, p in enumerate(toutes, 1):
            z.writestr(f"ppt/slides/slide{i}.xml", _page(p))
            z.writestr(f"ppt/slides/_rels/slide{i}.xml.rels", _liens([("slideLayout", "../slideLayouts/slideLayout1.xml")]))


def nom_de_fichier(titre: str, blocs: list[Bloc]) -> str:
    brut = titre or next((b.texte for b in blocs if b.genre == "titre"), "") or "Document"
    return re.sub(r"\s+", " ", re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", brut)).strip(" .")[:80] or "Document"


ECRIVAINS = {"docx": word, "xlsx": excel, "pptx": powerpoint}
