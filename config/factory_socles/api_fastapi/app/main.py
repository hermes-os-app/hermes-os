"""Socle d'API FastAPI : base SQLite, comptes, jeton bearer. À adapter aux noms de la demande (variable d'environnement,
routes, champs) ; les routes métier s'ajoutent dans `create_app`, protégées par `Depends(utilisateur)`."""
from __future__ import annotations

import os
import sqlite3
import time
from typing import Iterator, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, status
from pydantic import BaseModel, Field

from app import db, securite

#: La variable d'environnement qui donne le chemin de la base : à renommer selon la demande.
VARIABLE_BASE = "APP_DB"
BASE_PAR_DEFAUT = "app.db"


class Identifiants(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    password: str = Field(min_length=8, max_length=256)


class Connexion(BaseModel):
    email: str
    password: str


def create_app(chemin_base: Optional[str] = None) -> FastAPI:
    chemin = chemin_base or os.environ.get(VARIABLE_BASE, BASE_PAR_DEFAUT)
    db.initialiser(chemin)
    application = FastAPI()
    application.state.base = chemin

    def base() -> Iterator[sqlite3.Connection]:
        connexion = db.connecter(application.state.base)
        try:
            yield connexion
        finally:
            connexion.close()

    def utilisateur(requete: Request, connexion: sqlite3.Connection = Depends(base)) -> sqlite3.Row:
        entete = requete.headers.get("authorization", "")
        schema, _, jeton = entete.partition(" ")
        ligne = None
        if schema.lower() == "bearer" and jeton:
            ligne = connexion.execute(
                "select u.id, u.email from jetons j join utilisateurs u on u.id = j.utilisateur_id where j.jeton = ?",
                (jeton,)).fetchone()
        if ligne is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "jeton absent ou invalide",
                                headers={"WWW-Authenticate": "Bearer"})
        return ligne

    @application.post("/auth/register", status_code=status.HTTP_201_CREATED)
    def inscrire(corps: Identifiants, connexion: sqlite3.Connection = Depends(base)) -> dict:
        email = corps.email.strip().lower()
        try:
            curseur = connexion.execute("insert into utilisateurs (email, mot_de_passe) values (?, ?)",
                                        (email, securite.hacher(corps.password)))
            connexion.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(status.HTTP_409_CONFLICT, "email déjà utilisé") from None
        return {"id": curseur.lastrowid, "email": email}

    @application.post("/auth/login")
    def connecter(corps: Connexion, connexion: sqlite3.Connection = Depends(base)) -> dict:
        ligne = connexion.execute("select id, mot_de_passe from utilisateurs where email = ?",
                                  (corps.email.strip().lower(),)).fetchone()
        if ligne is None or not securite.verifier(corps.password, ligne["mot_de_passe"]):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "identifiants invalides")
        jeton = securite.nouveau_jeton()
        connexion.execute("insert into jetons (jeton, utilisateur_id, cree_le) values (?, ?, ?)",
                          (jeton, ligne["id"], time.time()))
        connexion.commit()
        return {"access_token": jeton, "token_type": "bearer"}

    @application.get("/auth/me")
    def moi(courant: sqlite3.Row = Depends(utilisateur)) -> dict:
        return {"id": courant["id"], "email": courant["email"]}

    return application


app = create_app()
