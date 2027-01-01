"""Lire une page web depuis le PC et n'en garder que le texte (D15).

C'est une sortie vers une adresse choisie par une page ou un résultat de recherche : sans garde, « lis ce lien » devient une
requête du PC vers son propre réseau. Toute adresse, redirections comprises, doit résoudre vers le web public.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Optional
from urllib.parse import urljoin, urlparse

import httpx

_OCTETS_MAX = 2 * 1024 * 1024
_REDIRECTIONS_MAX = 4
_IGNORES = frozenset({"script", "style", "noscript", "svg", "nav", "header", "footer", "aside", "form", "button", "iframe"})
_BLOCS = frozenset({"p", "h1", "h2", "h3", "h4", "li", "blockquote", "pre"})
_ENTETES = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) HermesOS-Jarvis/1.0", "Accept-Language": "fr,en;q=0.8"}


class PageRefusee(RuntimeError):
    pass


@dataclass(frozen=True)
class Page:
    url: str
    titre: str
    paragraphes: tuple[str, ...]

    @property
    def texte(self) -> str:
        return "\n\n".join(self.paragraphes)


class _Lecteur(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ignore = 0
        self.titre = ""
        self.dans_titre = False
        self.bloc: Optional[list[str]] = None
        self.paragraphes: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in _IGNORES:
            self.ignore += 1
        elif tag == "title":
            self.dans_titre = True
        elif tag in _BLOCS and not self.ignore:
            self._fermer()
            self.bloc = []

    def handle_endtag(self, tag: str) -> None:
        if tag in _IGNORES and self.ignore:
            self.ignore -= 1
        elif tag == "title":
            self.dans_titre = False
        elif tag in _BLOCS:
            self._fermer()

    def handle_data(self, data: str) -> None:
        if self.dans_titre:
            self.titre += data
        elif self.bloc is not None and not self.ignore:
            self.bloc.append(data)

    def _fermer(self) -> None:
        if self.bloc is not None:
            texte = " ".join(" ".join(self.bloc).split())
            if len(texte) > 25:
                self.paragraphes.append(texte)
            self.bloc = None


def extraire(html: str) -> tuple[str, tuple[str, ...]]:
    lecteur = _Lecteur()
    lecteur.feed(html)
    lecteur._fermer()
    return " ".join(lecteur.titre.split()), tuple(dict.fromkeys(lecteur.paragraphes))


async def _publique(url: str) -> None:
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise PageRefusee("adresse non web")
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, p.hostname, p.port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise PageRefusee(f"site introuvable : {p.hostname}") from exc
    for info in infos:
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise PageRefusee("adresse interne")


async def lire(url: str) -> Page:
    async with httpx.AsyncClient(timeout=10.0, headers=_ENTETES) as client:
        for _ in range(_REDIRECTIONS_MAX + 1):
            await _publique(url)
            async with client.stream("GET", url) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("location", ""))
                    continue
                r.raise_for_status()
                if "html" not in r.headers.get("content-type", "") and "text" not in r.headers.get("content-type", ""):
                    raise PageRefusee("ce n'est pas une page de texte")
                corps = bytearray()
                async for morceau in r.aiter_bytes():
                    corps += morceau
                    if len(corps) > _OCTETS_MAX:
                        break
                titre, paragraphes = extraire(bytes(corps).decode(r.encoding or "utf-8", "replace"))
                if not paragraphes:
                    raise PageRefusee("aucun texte lisible : la page dépend sans doute de JavaScript")
                return Page(url, titre, paragraphes)
    raise PageRefusee("trop de redirections")
