"""`/quotidien` — la semaine du foyer (audit E2). Tout reste sur l'ordinateur."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Body, File, Form, HTTPException, UploadFile

from fastapi.responses import FileResponse

from backend.jarvis import comprendre
from backend.quotidien import agendas, courriels, courriels_gestes, courriels_suivi, courriels_tri, courses, demandes, dossiers, maison_connectee, menus, papiers, prix, rappels, rendez_vous
from backend.quotidien import repas, reunions, semaine as S, tickets
from backend.quotidien.connexions import ConnexionRefusee

router = APIRouter(prefix="/quotidien", tags=["quotidien"])


def _ou_refus(faire: Any) -> Any:
    try:
        return faire()
    except (S.SaisieRefusee, ConnexionRefusee) as exc:
        raise HTTPException(422, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, "introuvable") from exc


async def _attendre(coro: Any) -> Any:
    try:
        return await coro
    except (S.SaisieRefusee, ConnexionRefusee) as exc:
        raise HTTPException(422, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, "introuvable") from exc


@router.get("")
def lire(semaine: str = "") -> dict[str, Any]:
    return _ou_refus(lambda: {**S.lire(semaine), "travail": menus.etat()})


@router.get("/resume")
def lire_en_bref(semaine: str = "") -> dict[str, Any]:
    return _ou_refus(lambda: S.resume(semaine))


@router.get("/foyer")
def lire_pour_le_foyer(semaine: str = "") -> dict[str, Any]:
    """La semaine vue du téléphone d'un proche."""
    return _ou_refus(lambda: S.pour_le_foyer(semaine))


@router.post("/evenements")
def ajouter_evenement(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _ou_refus(lambda: S.ajouter_evenement(str(corps.get("titre") or ""), rendez_vous.moment(corps.get("debut"))))


@router.post("/rappels/proposer")
def proposer_un_rappel(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """L'échéance que contient cette phrase, s'il y en a une. Ne crée rien."""
    return {"proposition": rappels.proposer(str(corps.get("texte") or ""))}


@router.post("/rappels")
def ajouter_un_rappel(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        # Le chat écrit une date (« 2026-12-29T18:00 », « jeudi à 18 h »), l'écran des secondes.
        dite = _ou_refus(lambda: rendez_vous.moment(corps.get("quand")))
        moment = datetime.fromisoformat(dite).timestamp() if dite else float(corps.get("echeance") or 0)
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "moment illisible") from exc
    return _ou_refus(lambda: rappels.ajouter(str(corps.get("texte") or ""), moment))


@router.delete("/entrees/{ident}")
def retirer(ident: str) -> dict[str, bool]:
    """Un événement ou un article."""
    from backend.jarvis.carnet import carnet

    if not carnet().retirer(ident):
        raise HTTPException(404, "entrée inconnue")
    return {"ok": True}


# ── Les courses et le placard ───────────────────────────────────────


@router.post("/articles")
def ajouter_articles(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """`textes`, ou `articles` comme le chat le dit : des noms, ou des objets `{nom, quantite}`."""
    vus = corps.get("textes") or corps.get("articles") or []
    textes = [f"{x.get('quantite') or ''} {x.get('nom') or x.get('texte') or ''}".strip() if isinstance(x, dict) else x
              for x in (vus if isinstance(vus, list) else [vus])]
    return _ou_refus(lambda: {"ajoutes": courses.ajouter(textes)})


@router.post("/articles/retirer")
def retirer_des_articles(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    vises = corps.get("articles") or []
    return _ou_refus(lambda: {"retires": courses.retirer([str(x) for x in ([vises] if isinstance(vises, str) else vises)])})


@router.post("/articles/changer")
def changer_un_article_nomme(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Le chat ne connaît que le nom ; il peut aussi remplacer l'article ou corriger son prix."""
    valeurs = {k: corps[k] for k in ("fait", "rayon", "quantite", "texte", "prix", "enseigne") if corps.get(k) not in (None, "")}
    if not valeurs:
        raise HTTPException(422, "dis ce qui change : quantite, texte, prix ou fait")
    return _ou_refus(lambda: courses.changer(str(corps.get("article") or ""), valeurs))


@router.post("/articles/ranger")
def ranger_les_courses() -> dict[str, int]:
    return {"retires": courses.ranger()}


@router.put("/articles/{ident}")
def modifier_article(ident: str, corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _ou_refus(lambda: courses.changer(ident, corps))


@router.post("/articles/{ident}/placard")
def deja_a_la_maison(ident: str) -> dict[str, Any]:
    return _ou_refus(lambda: courses.deja_la(ident))


@router.get("/articles/{ident}/produits")
def produits_de_l_article(ident: str) -> dict[str, Any]:
    return _ou_refus(lambda: {"produits": prix.produits(courses.article(ident))})


@router.get("/photos/{code}")
def photo_d_un_produit(code: str) -> FileResponse:
    return FileResponse(_ou_refus(lambda: prix.photo(code)), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})


@router.post("/placard")
def mettre_au_placard(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _ou_refus(lambda: courses.au_placard(str(corps.get("texte") or ""), str(corps.get("limite") or ""), bool(corps.get("reste"))))


@router.post("/placard/retirer")
def retirer_du_placard(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _ou_refus(lambda: {"retire": courses.plus_au_placard(str(corps.get("article") or ""), bool(corps.get("racheter")))})


@router.post("/tickets")
async def lire_un_ticket(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Lu sur ce PC. Rien n'est retenu tant que les lignes n'ont pas été relues."""
    return await _attendre(tickets.lire(str(corps.get("nom") or ""), str(corps.get("contenu") or "")))


@router.post("/tickets/retenir")
def retenir_un_ticket(corps: dict[str, Any] = Body(...)) -> dict[str, int]:
    lignes = [x for x in corps.get("lignes") or [] if isinstance(x, dict)]
    return _ou_refus(lambda: tickets.retenir(str(corps.get("enseigne") or ""), str(corps.get("le") or ""), lignes))


# ── Les repas ───────────────────────────────────────────────────────


@router.put("/repas/{jour}")
def poser_repas(jour: str, corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Sans moment, le dîner : c'est ce qu'écrit l'application du téléphone. Une recette de restes arrive avec ses ingrédients et ses étapes."""
    etapes = [{"texte": str(e).strip()[:300], "minutes": 0} for e in corps.get("etapes") or [] if str(e).strip()][:25]
    return _ou_refus(lambda: repas.poser(jour, str(corps.get("plat") or ""), str(corps.get("moment") or "diner"),
                                         ingredients=menus.ingredients(corps.get("ingredients")), **({"etapes": etapes} if etapes else {})))


@router.post("/repas")
def poser_un_repas_dit(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Le jour se dit comme il le dit : « mercredi midi » porte aussi le moment."""
    def faire() -> dict[str, Any]:
        if corps.get("moment"):
            repas.moment_de(corps["moment"])  # « minuit » se refuse au lieu de devenir un dîner
        jour, moment = comprendre.case_a_venir(f"{corps.get('jour') or ''} {corps.get('moment') or ''}", datetime.now())
        # Sans la date écrite, le modèle annonçait « vendredi 2 janvier » pour le 1er (essai du 2026-12-30).
        return {**repas.poser(jour, str(corps.get("plat") or ""), moment), "dit": comprendre.dire_case(jour, moment, datetime.now(), date=True)}
    return _ou_refus(faire)


@router.post("/repas/retirer")
def enlever_un_repas_dit(corps: dict[str, Any] = Body(...)) -> dict[str, str]:
    """Par son plat, son jour, ou les deux. Dit ce qui a été enlevé, ou qu'il n'y avait rien."""
    plat, jour = str(corps.get("plat") or "").strip(), f"{corps.get('jour') or ''} {corps.get('moment') or ''}".strip()
    if not plat and not jour:
        raise HTTPException(422, "dis quel plat, ou quel jour")
    r = _ou_refus(lambda: comprendre.executer([{"operation": "retirer", "genre": "repas", "objet": plat, "quand": jour}]))
    return {"dit": comprendre.dite(r)}


@router.put("/repas/{jour}/{moment}")
def changer_un_repas(jour: str, moment: str, corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _ou_refus(lambda: repas.changer(jour, moment, corps))


@router.post("/repas/{jour}/{moment}/recette")
def ecrire_la_recette(jour: str, moment: str) -> dict[str, Any]:
    return _ou_refus(lambda: menus.recette(jour, moment))


@router.post("/menu")
def remplir_le_menu(corps: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Les cases vides de la semaine, ou seulement `cases` (« 2026-12-30:diner ») pour une autre idée."""
    def faire() -> dict[str, Any]:
        cases = None
        if isinstance(corps.get("cases"), list):
            cases = [(repas.jour_de(j).isoformat(), repas.moment_de(m)) for j, _, m in (str(x).partition(":") for x in corps["cases"][:28])]
        return menus.remplir(str(corps.get("semaine") or ""), str(corps.get("envies") or ""), cases)
    return _ou_refus(faire)


@router.post("/restes")
def proposer_restes(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _ou_refus(lambda: menus.proposer_restes(str(corps.get("restes") or "")))


@router.post("/minuteur")
def lancer_un_minuteur(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Celui d'une étape de recette : il sonne comme ceux de Jarvis."""
    from backend.jarvis.carnet import carnet

    minutes = corps.get("minutes")
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or not 0 < minutes <= 600:
        raise HTTPException(422, "entre 1 et 600 minutes")
    return carnet().ajouter_rappel(str(corps.get("texte") or "Cuisson").strip()[:120], time.time() + minutes * 60, "minuteur")


@router.post("/dire")
async def dire(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """La barre du Quotidien : une phrase, et c'est fait."""
    return await _attendre(asyncio.to_thread(demandes.dire, str(corps.get("phrase") or "")))


@router.put("/reglages")
def regler(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _ou_refus(lambda: S.regler(corps))


# ── Agendas extérieurs (2026-12-26) ─────────────────────────────────


@router.get("/agendas")
async def les_agendas() -> dict[str, Any]:
    return agendas.vue()


@router.post("/agendas")
async def relier_un_agenda(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    champs = {k: str(corps.get(k) or "") for k in ("nom", "genre", "url", "identifiant", "secret")}
    return await _attendre(asyncio.to_thread(agendas.ajouter, **champs, ecrire_ici=bool(corps.get("ecrire")), foyer=bool(corps.get("foyer"))))


@router.post("/agendas/relire")
async def relire_les_agendas() -> dict[str, Any]:
    return await _attendre(asyncio.to_thread(agendas.synchroniser))


@router.put("/agendas/{ident}/ecriture")
async def ecrire_dans_un_agenda(ident: str, corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(asyncio.to_thread(agendas.ouvrir_en_ecriture, ident, bool(corps.get("ecrire"))))


@router.get("/rendez-vous")
async def lire_les_rendez_vous(du: str = "", au: str = "") -> dict[str, Any]:
    return _ou_refus(lambda: rendez_vous.lire(du, au))


@router.get("/rendez-vous/creneaux")
async def trouver_un_creneau(du: str = "", au: str = "", minutes: int = 60) -> dict[str, Any]:
    return _ou_refus(lambda: rendez_vous.creneaux(du, au, minutes))


@router.post("/rendez-vous/deplacer")
async def deplacer_un_rendez_vous(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(asyncio.to_thread(rendez_vous.deplacer, str(corps.get("rendez_vous") or ""), str(corps.get("debut") or "")))


@router.post("/rendez-vous/annuler")
async def annuler_un_rendez_vous(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(asyncio.to_thread(rendez_vous.annuler, str(corps.get("rendez_vous") or "")))


@router.post("/rendez-vous/retablir")
async def retablir_un_rendez_vous() -> dict[str, Any]:
    return await _attendre(asyncio.to_thread(rendez_vous.retablir))


@router.delete("/agendas/{ident}")
async def delier_un_agenda(ident: str) -> dict[str, Any]:
    return _ou_refus(lambda: agendas.retirer(ident))


# ── Papiers et factures ─────────────────────────────────────────────


@router.get("/papiers")
async def les_papiers(cherche: str = "") -> dict[str, Any]:
    return {"papiers": papiers.lister(cherche)}


@router.post("/papiers")
async def deposer_un_papier(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(papiers.deposer(str(corps.get("nom") or ""), str(corps.get("donnees") or "")))


@router.get("/papiers/{ident}/fichier")
async def fichier_du_papier(ident: str) -> FileResponse:
    chemin = _ou_refus(lambda: papiers.fichier(ident))
    if not chemin.is_file():
        raise HTTPException(404, "ce fichier n'est plus sur le disque")
    return FileResponse(chemin)


@router.put("/papiers/{ident}")
async def corriger_un_papier(ident: str, valeurs: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _ou_refus(lambda: papiers.corriger(ident, valeurs))


@router.post("/papiers/{ident}/rappel")
async def rappeler_un_papier(ident: str) -> dict[str, Any]:
    return _ou_refus(lambda: papiers.rappeler(ident))


@router.delete("/papiers/{ident}")
async def retirer_un_papier(ident: str) -> dict[str, Any]:
    _ou_refus(lambda: papiers.retirer(ident))
    return {"retire": True}


# ── Maison (Home Assistant) ─────────────────────────────────────────


@router.get("/maison")
async def la_maison() -> dict[str, Any]:
    return await maison_connectee.etat()


@router.post("/maison")
async def relier_la_maison(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(maison_connectee.relier(str(corps.get("url") or ""), str(corps.get("secret") or "")))


@router.delete("/maison")
async def delier_la_maison() -> dict[str, Any]:
    maison_connectee.delier()
    return await maison_connectee.etat()


@router.post("/maison/agir")
async def agir_dans_la_maison(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    a = await _attendre(maison_connectee.agir(str(corps.get("appareil") or ""), str(corps.get("geste") or ""), corps.get("valeur")))
    return {"fait": True, "nom": a["nom"]}


# ── E-mails : lus et triés ici, jamais envoyés ; leur texte n'est jamais donné à l'agent ──


@router.get("/mails")
async def lister_les_mails(cherche: str = "") -> dict[str, Any]:
    """Pour le chat et Jarvis : de qui, quel objet, quand. Le texte reste ici."""
    return await _attendre(courriels_gestes.lister(cherche))


@router.post("/mails/demander")
async def demander_aux_mails(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(courriels_gestes.demander(*(str(corps.get(k) or "") for k in ("question", "cherche", "mail"))))


@router.post("/mails/ranger")
async def ranger_des_mails(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    vises = corps.get("mails") or []
    return await _attendre(courriels_gestes.ranger([str(x) for x in ([vises] if isinstance(vises, str) else vises)], str(corps.get("geste") or "")))


@router.get("/mails/tri")
async def trier_les_mails(jours: int = 0) -> dict[str, Any]:
    """Utile, publicités, réseaux, inutile. Rien ne bouge."""
    return await _attendre(courriels_tri.trier(jours))


@router.post("/mails/supprimer")
async def supprimer_des_mails(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """À la corbeille de la messagerie, jamais effacés."""
    vises = corps.get("mails") or []
    return await _attendre(courriels_tri.supprimer([str(x) for x in ([vises] if isinstance(vises, str) else vises)]))


@router.post("/mails/nettoyer")
async def nettoyer_la_boite(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(courriels_tri.nettoyer(str(corps.get("lot") or ""), str(corps.get("expediteur") or ""), corps.get("jours") or 0))


@router.get("/mails/regles")
async def les_regles_des_mails() -> dict[str, Any]:
    return courriels_suivi.regles()


@router.post("/mails/regles")
async def poser_une_regle(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(courriels_suivi.ajouter_regle(str(corps.get("expediteur") or ""), str(corps.get("geste") or "jeter")))


@router.post("/mails/regles/retirer")
async def retirer_une_regle(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    async def faire() -> dict[str, Any]:
        return courriels_suivi.retirer_regle(str(corps.get("regle") or ""))

    return await _attendre(faire())


@router.post("/mails/desabonner")
async def se_desabonner(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Le désabonnement en un clic de la RFC 8058 : aucun lien du texte d'un mail n'est jamais ouvert."""
    return await _attendre(courriels_suivi.desabonner(str(corps.get("expediteur") or "")))


@router.get("/mails/relances")
async def mails_sans_reponse(jours: int = 0) -> dict[str, Any]:
    return await _attendre(courriels_suivi.relances(jours))


@router.post("/mails/relancer")
async def relancer_quelqu_un(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(courriels_suivi.relancer(str(corps.get("a") or ""), str(corps.get("texte") or "")))


@router.post("/mails/papiers")
async def ranger_les_pieces_jointes(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    vises = corps.get("mails") or []
    return await _attendre(courriels_suivi.ranger_les_pieces([str(x) for x in ([vises] if isinstance(vises, str) else vises)], corps.get("jours") or 0))


@router.post("/mails/preparer")
async def preparer_les_reponses() -> dict[str, Any]:
    return await _attendre(courriels_gestes.preparer_les_reponses())


@router.post("/mails/repondre")
async def repondre_a_un_mail(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(courriels_gestes.repondre(*(str(corps.get(k) or "") for k in ("mail", "intention", "texte"))))


@router.post("/mails/ecrire")
async def ecrire_un_mail(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(courriels_gestes.ecrire(*(str(corps.get(k) or "") for k in ("a", "objet", "texte"))))


@router.post("/mails/rendez-vous")
async def rendez_vous_d_un_mail(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(courriels_gestes.rendez_vous(str(corps.get("mail") or "")))


@router.get("/courriels")
async def les_courriels(neuf: bool = False) -> dict[str, Any]:
    return await _attendre(courriels.lire(neuf=neuf))


@router.post("/courriels")
async def relier_la_boite(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(courriels.relier(*(str(corps.get(k) or "") for k in ("identifiant", "secret", "serveur"))))


@router.delete("/courriels")
async def delier_la_boite() -> dict[str, Any]:
    return courriels.delier()


@router.get("/courriels/{ident}")
async def ouvrir_un_courriel(ident: str) -> dict[str, Any]:
    return _ou_refus(lambda: courriels.ouvrir(ident))


@router.post("/courriels/{ident}/brouillon")
async def brouillon_de_reponse(ident: str, corps: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    return await _attendre(courriels.brouillon(ident, str(corps.get("intention") or "")))


# ── Dossiers surveillés ─────────────────────────────────────────────


@router.get("/dossiers")
async def les_dossiers() -> dict[str, Any]:
    return await asyncio.to_thread(dossiers.vue)


@router.post("/dossiers")
async def surveiller_un_dossier(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _attendre(asyncio.to_thread(dossiers.surveiller, str(corps.get("chemin") or ""), factures=bool(corps.get("factures", True)),
                                             deja_la=bool(corps.get("deja_la"))))


@router.delete("/dossiers/{ident}")
async def ne_plus_surveiller(ident: str) -> dict[str, Any]:
    return await asyncio.to_thread(dossiers.cesser, ident)


# ── Comptes rendus de réunion ───────────────────────────────────────


@router.get("/reunions")
async def les_reunions() -> dict[str, Any]:
    return {"reunions": reunions.lister()}


@router.post("/reunions")
async def deposer_une_reunion(fichier: UploadFile = File(...), titre: str = Form("")) -> dict[str, Any]:
    ident, chemin = _ou_refus(lambda: reunions.place(fichier.filename or ""))
    total = 0
    try:
        # Par morceaux, droit sur le disque : une heure de réunion n'a rien à faire en mémoire.
        with chemin.open("wb") as sortie:
            while morceau := await fichier.read(1024 * 1024):
                total += len(morceau)
                if total > reunions.OCTETS_MAX:
                    raise HTTPException(413, "cet enregistrement dépasse 300 Mo")
                await asyncio.to_thread(sortie.write, morceau)
        if not total:
            raise HTTPException(422, "enregistrement vide")
    except BaseException:
        chemin.unlink(missing_ok=True)
        raise
    return reunions.ajouter(ident, chemin, titre)


@router.get("/reunions/{ident}")
async def ouvrir_une_reunion(ident: str) -> dict[str, Any]:
    return _ou_refus(lambda: reunions.ouvrir(ident))


@router.post("/reunions/{ident}/relancer")
async def relancer_une_reunion(ident: str) -> dict[str, Any]:
    return _ou_refus(lambda: reunions.relancer(ident))


@router.delete("/reunions/{ident}")
async def retirer_une_reunion(ident: str) -> dict[str, Any]:
    _ou_refus(lambda: reunions.retirer(ident))
    return {"retire": True}
