# -*- coding: utf-8 -*-
"""Garde anti-données inventées dans les Centers (G-40, HOS-289).

La règle est simple : un état opérationnel affiché comme une mesure doit
provenir d'une source réelle. Les tableaux qui décrivent uniquement la
présentation ou l'architecture restent autorisés, mais doivent être
explicitement identifiés et ne peuvent pas porter de quantité affichée en
dur.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]
CENTERS = sorted(
    p
    for p in (RACINE / "frontend" / "src" / "features").rglob("*.tsx")
    if ".test." not in p.name
    and (p.name.endswith("-center.tsx") or p.name.endswith("-view.tsx"))
)

_TABLEAU = re.compile(r"\{\[\s*\n(.*?)\n\s*\]\.map\(", re.DOTALL)
_CHAINES = re.compile(r'"[^"]*"|\'[^\']*\'|`[^`]*`')
_VIVANT = re.compile(
    r"\$\{|<[A-Za-z]|=>|\b[A-Za-z_$][\w$]*\s*\.\s*[A-Za-z_$]"
)
_MARQUEUR = re.compile(
    r"/\*(?:(?!\*/).)*?\bdescription\b(?:(?!\*/).)*?\*/",
    re.DOTALL | re.IGNORECASE,
)
_PORTEE_EXEMPTION = 420
_CLE_NUMERIQUE = re.compile(r"\b(\w+)\s*:\s*-?\d")
_PORTEE_CORPS = 1400


def _nombre_hors_mise_en_page(bloc: str, corps: str) -> list[str]:
    """Retourne les champs numériques qui atteignent le rendu texte."""
    fautives: list[str] = []
    for cle in sorted(set(_CLE_NUMERIQUE.findall(_CHAINES.sub('""', bloc)))):
        usages = [
            ligne
            for ligne in corps.splitlines()
            if re.search(r"\.\s*" + re.escape(cle) + r"\b", ligne)
        ]
        if not usages:
            fautives.append(cle)
            continue
        if not all(("style=" in ligne or "className=" in ligne) for ligne in usages):
            fautives.append(cle)
    return fautives


def _declare_descriptif(source: str, debut: int) -> bool:
    """Un commentaire « description » couvre-t-il le bloc proche ?"""
    return any(
        0 <= debut - commentaire.end() <= _PORTEE_EXEMPTION
        for commentaire in _MARQUEUR.finditer(source)
    )


def _inventes(source: str) -> list[str]:
    trouves: list[str] = []
    for match in _TABLEAU.finditer(source):
        bloc = match.group(1)
        if _VIVANT.search(_CHAINES.sub('""', bloc)):
            continue
        corps = source[match.end() : match.end() + _PORTEE_CORPS]
        ligne = source[: match.start()].count("\n") + 1
        if _declare_descriptif(source, match.start()):
            fautives = _nombre_hors_mise_en_page(bloc, corps)
            if not fautives:
                continue
            trouves.append(
                "ligne %d : declare « description » mais chiffre %s"
                % (ligne, ", ".join("`%s`" % cle for cle in fautives))
            )
            continue
        trouves.append(
            "ligne %d : %s" % (ligne, bloc.strip().replace("\n", " ")[:60])
        )
    return trouves


@pytest.mark.parametrize("center", CENTERS, ids=lambda p: p.name)
def test_aucun_tableau_operationnel_ecrit_en_dur(center: Path) -> None:
    """Aucune mesure opérationnelle ne peut être un tableau littéral."""
    inventes = _inventes(center.read_text(encoding="utf-8"))
    assert not inventes, (
        f"{center.name} rend un tableau de litteraux — "
        + " | ".join(inventes)
        + " — indiscernable d'une donnee mesuree."
    )


@pytest.mark.parametrize("center", CENTERS, ids=lambda p: p.name)
def test_aucune_donnee_recuperee_n_est_jetee(center: Path) -> None:
    """Une donnée réseau récupérée doit avoir une utilisation visible."""
    source = center.read_text(encoding="utf-8")
    orphelines: list[str] = []
    for match in re.finditer(
        r"const (\w+) = [^;\n]*\b(?:data|Array\.isArray)\b[^;\n]*;",
        source,
    ):
        nom = match.group(1)
        if len(re.findall(r"\b" + re.escape(nom) + r"\b", source)) == 1:
            orphelines.append(
                "ligne %d : `%s`" % (source[: match.start()].count("\n") + 1, nom)
            )
    assert not orphelines, (
        f"{center.name} lie une donnee recuperee et ne la rend jamais — "
        + " | ".join(orphelines)
    )


def test_le_corpus_couvre_bien_les_centers() -> None:
    """La garde doit couvrir un corpus non trivial et connu."""
    noms = {p.name for p in CENTERS}
    assert len(CENTERS) >= 24, (
        "le corpus est tombe a %d fichiers : la garde ne couvre plus les Centers."
        % len(CENTERS)
    )
    for attendu in (
        # Refonte Braise (2026-10-28) : System, Security et Governance Center
        # sont fondus dans Garde › Services, Sécurité et Registre.
        "services-view.tsx",
        "securite-view.tsx",
        "evolution-view.tsx",
        "registre-garde-view.tsx",
    ):
        assert attendu in noms, f"{attendu} est sorti du corpus de la garde"


def test_le_tools_center_utilise_le_nombre_mcp_vivant() -> None:
    """Arsenal › Capacités affiche le total provenant de la réponse MCP live.

    Le Tools Center a été fondu dans `capacites-*` (refonte Braise,
    2026-10-28) ; la surface MCP se construit dans `capacites-logique.ts`.
    """
    centre = (
        RACINE / "frontend" / "src" / "features" / "arsenal" / "capacites-logique.ts"
    ).read_text(encoding="utf-8")

    assert "surface.total" in centre, (
        "Capacités n'utilise plus le total de la réponse MCP live comme "
        "source du nombre d'outils MCP"
    )
    assert "serveur MCP" in centre, (
        "le Tools Center ne distingue plus explicitement la surface MCP"
    )
    assert not re.search(r"\b(?:71|81) outils\b", centre), (
        "un ancien compteur MCP littéral subsiste dans le Tools Center"
    )

    serveur = (
        RACINE / "backend" / "mcp_server" / "server.py"
    ).read_text(encoding="utf-8")
    liste = re.search(r"_ALL_TOOLS = \[(.*?)\n\]", serveur, re.DOTALL)
    assert liste, "`_ALL_TOOLS` est introuvable dans le serveur MCP"
    reels = [
        nom
        for nom in (x.strip().rstrip(",") for x in liste.group(1).split("\n"))
        if re.fullmatch(r"[A-Za-z_]\w*", nom)
    ]
    assert reels, "le serveur MCP ne contient aucun outil déclaré"


def test_le_system_center_ne_revendique_pas_le_graphe_de_dependances() -> None:
    """Pas de compteurs de graphe sans source backend correspondante."""
    sante = (
        RACINE / "backend" / "core" / "bootstrap" / "health.py"
    ).read_text(encoding="utf-8")
    retour = re.search(
        r"def health\(self\).*?\n        return \{(.*?)\n        \}",
        sante,
        re.DOTALL,
    )
    assert retour, "la charge utile de `health()` est introuvable"
    cles = set(re.findall(r'"(\w+)":', retour.group(1)))

    centre = (
        # Le graphe des sous-systèmes se lit désormais au bornier de
        # Garde › Services (refonte Braise, 2026-10-28).
        RACINE / "frontend" / "src" / "features" / "garde" / "services-bornier.tsx"
    ).read_text(encoding="utf-8")
    rendu = re.sub(r"/\*.*?\*/", "", centre, flags=re.DOTALL)

    for mot, cle in (
        ("arêtes?", "edges"),
        ("cycliques?", "cycles"),
        ("ordre topologique", "topological_order"),
    ):
        chiffre = re.search(
            r"(?<!\{)\b\d[\d\s.,]*\s*[^<>{}\n]{0,40}?\b" + mot,
            rendu,
            re.IGNORECASE,
        )
        if chiffre:
            assert cle in cles, (
                "le System Center chiffre « %s » alors que `health()` ne rend "
                "pas `%s`" % (chiffre.group(0).strip(), cle)
            )


def test_la_garde_attrape_les_defauts_connus() -> None:
    """Les motifs historiques restent effectivement détectés."""
    menaces = """
        <Card title=\"Active Threats\">
          {[
            { type: \"Unauthorized file access\", level: \"medium\", source: \"agent.unknown_dev\", count: 3 },
            { type: \"Sandbox violation attempt\", level: \"high\", source: \"agent.tool_x\", count: 1 },
          ].map((threat, i) => (
            <div key={i}>{threat.type}</div>
          ))}
        </Card>
    """
    assert _inventes(menaces)

    exemption_abusive = """
        {/* description */}
        <Card title=\"Optimization Patterns\">
          {[
            { pattern: \"High latency\", freq: 12, rate: 0.85, gain: 22 },
          ].map((pt, i) => (<div key={i}>{pt.pattern}</div>))}
        </Card>
    """
    assert _inventes(exemption_abusive)

    legitime = """
            {[
              { header: \"Quand\", cell: (o) => <span>{o.horodatage}</span> },
              { header: \"Action\", cell: (o) => <Badge>{o.action}</Badge> },
            ].map((c) => (
              <th key={c.header}>{c.header}</th>
            ))}
    """
    assert not _inventes(legitime)

    decrite = """
            {/* description des couches, pas une mesure */}
            {[
              { layer: \"Core\", items: \"Event Hub\", level: 0 },
              { layer: \"Runtime\", items: \"EventBus\", level: 1 },
            ].map((x) => (
              <div key={x.layer} style={{ paddingLeft: `${x.level * 16}px` }}>{x.layer}</div>
            ))}
    """
    assert not _inventes(decrite)
