"""Ce que le banc retient : chaque réponse jugée, une fois par réglage de modèle, et la liste des mesures demandées.

À température 0, rejouer la même épreuve sur le même réglage a donné la même note dans presque tous les anciens bancs : la refaire
coûte de la carte et n'apprend rien. La clé est donc (réglage, épreuve). Changer de fichier, de fenêtre ou de cache change le
réglage : les anciennes notes restent lisibles, marquées « à remesurer », et ne se mélangent jamais aux nouvelles. Changer de
version du moteur ne périme rien : chaque réponse garde la sienne, et l'écran dit quand ce n'est plus celle qui sert.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterable, Optional

from sqlalchemy import Boolean, Float, Integer, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from backend.benchmark_suite.echelle.epreuve import a_jour
from backend.memory.db import Base

MAX_TEXTE = 16384
EN_ATTENTE, EN_COURS, TERMINEE, ARRETEE, ECHOUEE = "en_attente", "en_cours", "terminee", "arretee", "echouee"


class BancReponseRow(Base):
    __tablename__ = "banc_reponse"

    reglage: Mapped[str] = mapped_column(String(16), primary_key=True)
    epreuve: Mapped[str] = mapped_column(String(80), primary_key=True)
    modele: Mapped[str] = mapped_column(String(200), index=True)
    competence: Mapped[str] = mapped_column(String(24))
    niveau: Mapped[int] = mapped_column(Integer)
    graine: Mapped[int] = mapped_column(Integer)
    reussi: Mapped[bool] = mapped_column(Boolean)
    #: "finie", "coupee" (plafond de jetons), "trop_long" (délai), "tours" (n'a jamais cessé d'appeler des outils).
    fin: Mapped[str] = mapped_column(String(16), default="finie")
    raison: Mapped[str] = mapped_column(Text, default="")
    texte: Mapped[str] = mapped_column(Text, default="")
    jetons: Mapped[int] = mapped_column(Integer, default=0)
    vitesse: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    tours: Mapped[int] = mapped_column(Integer, default=1)
    duree_s: Mapped[float] = mapped_column(Float, default=0.0)
    le: Mapped[float] = mapped_column(Float, default=0.0)
    #: La version qui a répondu, « Strata 0.2.41 ». Hors de la clé : elle prévient, elle ne fait rien oublier.
    moteur: Mapped[str] = mapped_column(String(40), default="")


class BancPasseRow(Base):
    __tablename__ = "banc_passe"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    genre: Mapped[str] = mapped_column(String(12))
    role: Mapped[str] = mapped_column(String(60), default="")
    modeles_json: Mapped[str] = mapped_column(Text, default="[]")
    options_json: Mapped[str] = mapped_column(Text, default="{}")
    statut: Mapped[str] = mapped_column(String(12), index=True)
    resultat_json: Mapped[str] = mapped_column(Text, default="{}")
    message: Mapped[str] = mapped_column(Text, default="")
    cree_le: Mapped[float] = mapped_column(Float, default=0.0)
    commence_le: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fini_le: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class BancCasRow(Base):
    __tablename__ = "banc_cas"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    question: Mapped[str] = mapped_column(Text)
    attendus_json: Mapped[str] = mapped_column(Text, default="[]")
    interdits_json: Mapped[str] = mapped_column(Text, default="[]")
    #: "chat", "factory" ou "main" : d'où vient l'échec.
    source: Mapped[str] = mapped_column(String(24), default="main")
    le: Mapped[float] = mapped_column(Float, default=0.0)
    #: La version qui a répondu, « Strata 0.2.41 ». Hors de la clé : elle prévient, elle ne fait rien oublier.
    moteur: Mapped[str] = mapped_column(String(40), default="")


#: Ce qu'un profil dit sans rien changer à la réponse : reprendre un contexte du disque évite de le relire, c'est tout.
_SANS_EFFET = ("slots_disque",)


def reglage_de(tag: str) -> str:
    """L'empreinte du réglage qui sert ce modèle : fichier, fenêtre, cache, drapeaux.

    Sans la version du moteur (2026-12-29) : chaque mise à jour de Strata faisait oublier des nuits entières de mesures. La
    version se note à côté de la réponse (`moteur_de`), et l'écran prévient quand elle a changé. Seuls les champs qui
    s'écartent de leur défaut comptent, et le dépôt s'efface des chemins : ni un champ ajouté au profil, ni un dépôt
    déplacé ne doivent périmer une note."""
    from backend.runtime.llamacpp_catalog import resolve_profile

    profil = resolve_profile(tag, None, fenetre_de_banc=True)
    dits = {c.name: getattr(profil, c.name) for c in dataclasses.fields(profil)
            if c.name not in _SANS_EFFET and getattr(profil, c.name) != c.default}
    # « température servie » : les réponses d'avant le 2026-12-26 étaient à 0, elles ne valent plus pour ce banc.
    texte = f"{sorted(dits.items())!r}|température servie".replace(str(Path(__file__).resolve().parents[3]), "")
    return hashlib.sha256(texte.encode()).hexdigest()[:16]


def moteur_de(tag: str) -> str:
    """La version du moteur qui sert ce modèle aujourd'hui : « Strata 0.2.41 », « llama.cpp 1.2.0 ». Vide si elle est illisible."""
    from backend.core.config import get_settings
    from backend.runtime.llamacpp_catalog import moteur_strata, resolve_profile

    lanceur = resolve_profile(tag, None, fenetre_de_banc=True).lanceur
    nom, chemin = ("Strata", moteur_strata(lanceur)) if lanceur else ("llama.cpp", os.path.realpath(get_settings().llamacpp_binary))
    # Les deux moteurs s'installent dans un dossier à leur version ; celui d'un paquet système n'en a pas.
    m = re.search(r"/(?:moteur-|v)(\d+(?:\.\d+)+[^/]*)", chemin.replace(os.sep, "/"))
    return f"{nom} {m.group(1)}" if m else ""


class Memoire:
    def __init__(self, session_factory: Any = None) -> None:
        if session_factory is None:
            from backend.core.config import get_settings
            from backend.memory.db import init_db, make_engine, make_session_factory

            engine = make_engine(get_settings().sqlite_path)
            init_db(engine)
            session_factory = make_session_factory(engine)
        self._sf = session_factory
        self._verrou = threading.RLock()

    # --- réponses -----------------------------------------------------------------------------------------------------------------

    def garder(self, **champs: Any) -> None:
        champs["texte"] = (champs.get("texte") or "")[:MAX_TEXTE]
        with self._verrou, self._sf() as db:
            db.merge(BancReponseRow(**champs, le=time.time()))
            db.commit()

    def reponse(self, reglage: str, epreuve: str) -> Optional[dict[str, Any]]:
        with self._sf() as db:
            r = db.get(BancReponseRow, (reglage, epreuve))
            return _dict(r) if r else None

    def reponses(self, *, modele: Optional[str] = None, reglage: Optional[str] = None,
                 competences: Optional[Iterable[str]] = None) -> list[dict[str, Any]]:
        # Sans le texte : l'écran relit des milliers de lignes et n'en montre qu'une à la fois.
        q = select(*[c for c in BancReponseRow.__table__.columns if c.name != "texte"])
        if modele:
            q = q.where(BancReponseRow.modele == modele)
        if reglage:
            q = q.where(BancReponseRow.reglage == reglage)
        if competences is not None:
            q = q.where(BancReponseRow.competence.in_(list(competences)))
        with self._sf() as db:
            return [dict(r) for r in db.execute(q.order_by(BancReponseRow.le)).mappings() if a_jour(r["epreuve"])]

    # --- mesures demandées --------------------------------------------------------------------------------------------------------

    def demander(self, genre: str, role: str, modeles: list[str], options: dict[str, Any]) -> str:
        pid = f"banc_{uuid.uuid4().hex[:12]}"
        with self._verrou, self._sf() as db:
            db.add(BancPasseRow(id=pid, genre=genre, role=role, modeles_json=json.dumps(modeles), options_json=json.dumps(options),
                                statut=EN_ATTENTE, cree_le=time.time()))
            db.commit()
        return pid

    def modifier(self, pid: str, **champs: Any) -> None:
        if "resultat" in champs:
            champs["resultat_json"] = json.dumps(champs.pop("resultat"), ensure_ascii=False)
        with self._verrou, self._sf() as db:
            r = db.get(BancPasseRow, pid)
            if r is None:
                return
            for k, v in champs.items():
                setattr(r, k, v)
            db.commit()

    def passe(self, pid: str) -> Optional[dict[str, Any]]:
        with self._sf() as db:
            r = db.get(BancPasseRow, pid)
            return _passe(r) if r else None

    def passes(self, limite: int = 40, statut: Optional[str] = None) -> list[dict[str, Any]]:
        q = select(BancPasseRow)
        if statut:
            q = q.where(BancPasseRow.statut == statut)
        with self._sf() as db:
            return [_passe(r) for r in db.scalars(q.order_by(BancPasseRow.cree_le.desc()).limit(limite))]

    # --- cas réels ----------------------------------------------------------------------------------------------------------------

    def ajouter_cas(self, question: str, attendus: list[str], interdits: list[str], source: str) -> str:
        cid = uuid.uuid4().hex[:10]
        with self._verrou, self._sf() as db:
            db.add(BancCasRow(id=cid, question=question, attendus_json=json.dumps(attendus, ensure_ascii=False),
                              interdits_json=json.dumps(interdits, ensure_ascii=False), source=source, le=time.time()))
            db.commit()
        return cid

    def retirer_cas(self, cid: str) -> bool:
        with self._verrou, self._sf() as db:
            r = db.get(BancCasRow, cid)
            if r is None:
                return False
            db.delete(r)
            db.commit()
            return True

    def cas(self) -> list[dict[str, Any]]:
        with self._sf() as db:
            return [{"id": r.id, "question": r.question, "attendus": json.loads(r.attendus_json), "interdits": json.loads(r.interdits_json),
                     "source": r.source, "le": r.le} for r in db.scalars(select(BancCasRow).order_by(BancCasRow.le))]

    def reprendre_apres_arret(self) -> int:
        """Une mesure en cours au moment d'un redémarrage retourne dans la file : ses réponses sont gardées, elle repart de là."""
        with self._verrou, self._sf() as db:
            lignes = list(db.scalars(select(BancPasseRow).where(BancPasseRow.statut == EN_COURS)))
            for r in lignes:
                r.statut = EN_ATTENTE
            db.commit()
            return len(lignes)


def _dict(r: BancReponseRow) -> dict[str, Any]:
    return {c.name: getattr(r, c.name) for c in BancReponseRow.__table__.columns}


def _passe(r: BancPasseRow) -> dict[str, Any]:
    return {"id": r.id, "genre": r.genre, "role": r.role, "modeles": json.loads(r.modeles_json), "options": json.loads(r.options_json),
            "statut": r.statut, "resultat": json.loads(r.resultat_json or "{}"), "message": r.message, "cree_le": r.cree_le,
            "commence_le": r.commence_le, "fini_le": r.fini_le}
