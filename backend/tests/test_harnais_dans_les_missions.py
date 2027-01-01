"""Qui exécute réellement une tâche de mission (HOS-138).

`_par_le_harnais` décide, à chaque tâche, entre la session vivante de la
mission et le mode jetable. La décision doit être **dite** dans tous les
cas : un repli silencieux vers un agent amnésique ressemble en tout point à
un succès, et c'est exactement ce défaut qui a laissé, des mois durant, des
missions contourner Hermes Agent — l'incident que
`test_hermes_agent_is_the_brain.py` garde sous le nom
`HERMES_AGENT_BYPASS_DETECTED`.

Deux règles y sont vérifiées, chacune payée par une mesure :

* un tour **non abouti** ne devient jamais une réponse. Le rendre ferait
  passer une session bloquée pour un modèle laconique ;
* le harnais ne s'active que si ses prérequis sont réunis. L'agent rappelle
  Hermes OS par MCP pour obtenir ses outils : backend éteint, il démarre
  avec zéro outil et le tour ne revient jamais.
"""
from __future__ import annotations

import asyncio

import pytest

from backend.execution.task_executor import RealTaskExecutor
from backend.ral.adapters.hermes_agent_acp import Tour


class _Prerequis:
    def __init__(self, pret: bool, explication: str = "backend éteint") -> None:
        self.pret = pret
        self._explication = explication

    def explication(self) -> str:
        return self._explication


class _RegistreFactice:
    def __init__(self, tour: Tour, *, disponible=(True, "")) -> None:
        self._tour = tour
        self._disponible = disponible
        self.appels: list[tuple] = []
        self.fermetures: list[str] = []
        self.tours_perdus = 0
        self.reparties: list[str] = []
        self.renouvellement_demande = False

    async def disponible_pour(self, cle):
        return self._disponible

    async def tour(self, cle, workspace, texte, *, amorce="", modele="",
                   delai=0, reglage=None):
        self.appels.append((cle, workspace, texte, amorce, modele))
        if isinstance(self._tour, Exception):
            raise self._tour
        return self._tour

    def tours_de(self, cle):
        return len(self.appels)

    # HOS-153 : le double suit l'interface reelle du registre. Rendre
    # `_apres_des_tours_perdus` tolerant a un double incomplet aurait cache
    # la derive au lieu de la signaler — c'est precisement ce que ce fichier
    # de tests existe pour attraper.
    def tours_perdus_de(self, cle):
        return self.tours_perdus

    def noter(self, cle, abouti):
        self.tours_perdus = 0 if abouti else self.tours_perdus + 1
        return self.tours_perdus

    async def fermer(self, cle):
        self.fermetures.append(cle)

    # HOS-165 : le double suit l'interface reelle du registre. Rendre
    # l'executeur tolerant a un double incomplet cacherait la derive au
    # lieu de la signaler.
    async def repartir_a_neuf(self, cle):
        self.reparties.append(cle)
        self.tours_perdus = 0

    def a_repartir_a_neuf(self, cle):
        self.renouvellement_demande = True

    def doit_repartir_a_neuf(self, cle):
        pose = self.renouvellement_demande
        self.renouvellement_demande = False
        return pose

    # 2026-10-07 : l'objectif n'est envoyé en entier qu'une fois par session.
    def objectif_transmis(self, cle, empreinte):
        return empreinte in getattr(self, "_objectifs", set())

    def noter_objectif(self, cle, empreinte):
        self._objectifs = getattr(self, "_objectifs", set()) | {empreinte}


@pytest.fixture
def contexte():
    return {"mission_id": "m-7", "workspace": "/ws", "task_id": "t-1"}


def _executeur(**kw):
    return RealTaskExecutor(chat=lambda **_: None, harnais_actif=True, **kw)


def _appel(executeur, registre, prerequis, contexte, monkeypatch):
    import backend.ral.adapters.prerequis_harnais as pre
    import backend.ral.adapters.sessions_de_mission as sess

    monkeypatch.setattr(pre, "verifier", lambda **_: prerequis)
    monkeypatch.setattr(sess, "registre", lambda: registre)
    return asyncio.run(executeur._par_le_harnais(
        [{"role": "user", "content": "écris le fichier"}],
        model="lfm2.5-2.6b-125k", runtime_ctx=contexte))


class TestQuandLeHarnaisSert:
    def test_un_tour_abouti_devient_la_reponse(self, contexte, monkeypatch):
        registre = _RegistreFactice(
            Tour(texte="fait", stop="end_turn", jetons_entree=15638,
                 jetons_sortie=64, pensee="x" * 1670))

        reponse = _appel(_executeur(), registre, _Prerequis(True), contexte,
                         monkeypatch)

        assert reponse.content == "fait"
        assert reponse.metadata["runtime"] == "hermes-agent-acp"
        assert reponse.metadata["input_tokens"] == 15638
        # Le raisonnement est separe a la source par l'agent ; les confondre
        # a deja fait compter 316 mots la ou le modele en avait ecrit 7.
        assert reponse.metadata["reasoning_chars"] == 1670

    def test_la_mission_et_le_workspace_sont_transmis(self, contexte,
                                                      monkeypatch):
        registre = _RegistreFactice(Tour(texte="fait", stop="end_turn"))

        _appel(_executeur(), registre, _Prerequis(True), contexte, monkeypatch)

        cle, workspace, _, amorce, modele = registre.appels[0]
        # Pas de `project_id` dans ce contexte : on retombe sur la mission,
        # prefixee pour dire sur quoi porte la continuite (HOS-141).
        assert (cle, workspace) == ("mission:m-7", "/ws")
        assert "m-7" in amorce, "le contexte de mission doit amorcer la session"
        # Le routeur de Hermes OS choisit un modele par tache. Une session
        # qui ne l'apprend jamais ferait de ce choix une decoration —
        # regression silencieuse par rapport au mode jetable, qui relancait
        # tout et appliquait donc le modele a chaque fois.
        assert modele == "lfm2.5-2.6b-125k"


class TestQuandOnRetombeSurLeModeJetable:
    """Chaque refus rend ``None`` — et le journalise."""

    def test_prerequis_absents(self, contexte, monkeypatch, caplog):
        registre = _RegistreFactice(Tour(texte="fait", stop="end_turn"))

        reponse = _appel(_executeur(), registre, _Prerequis(False), contexte,
                         monkeypatch)

        assert reponse is None
        assert registre.appels == [], "aucun tour ne doit partir"
        assert "backend éteint" in caplog.text

    def test_harnais_coupe(self, contexte, monkeypatch):
        registre = _RegistreFactice(Tour(texte="fait", stop="end_turn"))
        executeur = RealTaskExecutor(chat=lambda **_: None, harnais_actif=False)

        assert _appel(executeur, registre, _Prerequis(True), contexte,
                      monkeypatch) is None

    def test_sans_mission_ni_workspace(self, monkeypatch):
        registre = _RegistreFactice(Tour(texte="fait", stop="end_turn"))

        assert _appel(_executeur(), registre, _Prerequis(True),
                      {"mission_id": "", "workspace": ""}, monkeypatch) is None

    def test_un_tour_non_abouti_n_est_pas_une_reponse(self, contexte,
                                                      monkeypatch):
        """`end_turn` sans texte, ou du texte sans `end_turn`. Rendre l'un ou
        l'autre ferait passer une session bloquée pour un modèle laconique."""
        registre = _RegistreFactice(Tour(texte="", stop="end_turn"))

        assert _appel(_executeur(), registre, _Prerequis(True), contexte,
                      monkeypatch) is None

    def test_le_message_d_echec_de_l_agent_n_est_pas_une_reponse(
            self, contexte, monkeypatch):
        """Incident du 2026-09-30 : l'adaptateur ACP de Hermes Agent rend
        `end_turn` même quand le tour a échoué, avec son texte d'excuse.
        « This conversation has grown too long… » est devenu le résultat de
        la tâche « Validation finale » et la mission a compté 6/6."""
        registre = _RegistreFactice(Tour(
            texte="This conversation has grown too long for "
                  "lfm2.5-8b-a1b-128k to read, and Hermes couldn't shrink it "
                  "enough automatically. Start a new session with /new.",
            stop="end_turn"))

        assert _appel(_executeur(), registre, _Prerequis(True), contexte,
                      monkeypatch) is None

    def test_une_reponse_qui_cite_l_echec_plus_loin_reste_une_reponse(self):
        """La signature se cherche en tête : un rapport qui explique ce
        message d'erreur à la fin n'est pas lui-même un échec."""
        texte = "x" * 500 + " Hermes hit repeated errors "
        assert Tour(texte=texte, stop="end_turn").abouti

    def test_une_session_en_echec_est_fermee(self, contexte, monkeypatch):
        """Une session qui a levé ne doit pas être réutilisée telle quelle
        par la tâche suivante : on la ferme pour qu'elle se rouvre propre."""
        registre = _RegistreFactice(RuntimeError("tube fermé"))

        reponse = _appel(_executeur(), registre, _Prerequis(True), contexte,
                         monkeypatch)

        assert reponse is None
        assert registre.fermetures == ["mission:m-7"]


class TestLeDefautVientDeLEnvironnement:
    """La suite coupe le harnais d'un seul endroit (`conftest.py`) : sans
    cela, un backend qui tourne sur le poste suffit à faire lancer un vrai
    agent par un test unitaire, qui mesure alors la machine."""

    @pytest.mark.parametrize("valeur,attendu", [
        ("0", False), ("false", False), ("non", False), ("off", False),
        ("1", True), ("", True), ("oui", True),
    ])
    def test_lecture(self, monkeypatch, valeur, attendu):
        from backend.execution.task_executor import _harnais_par_defaut

        monkeypatch.setenv("HERMES_HARNAIS", valeur)

        assert _harnais_par_defaut() is attendu

    def test_absent_vaut_actif(self, monkeypatch):
        from backend.execution.task_executor import _harnais_par_defaut

        monkeypatch.delenv("HERMES_HARNAIS", raising=False)

        assert _harnais_par_defaut() is True


class TestLesTagsDeModeleNommesDansLeCode:
    """Un tag mort reste invisible tant que personne ne l'emploie.

    `_HERMES_AGENT_FALLBACK_MODEL` a porte `lfm2.5-2.6b-128k` pendant toute
    la duree du mode jetable — un tag disparu du catalogue lors de la
    refonte HOS-104 a HOS-109, ou le modele a ete renomme en `-125k`. Le
    defaut ne se voyait pas : le mode jetable ne transmettait pas le modele
    a l'agent, qui retombait sur celui de sa propre configuration.

    Des que le harnais a commence a appliquer reellement le modele choisi,
    chaque tour a rendu `HTTP 404: model 'lfm2.5-2.6b-128k' not found`, et
    la mission n'a rien ecrit du tout.

    Ce test ne peut pas interroger Ollama — la suite est hermetique. Il
    verifie ce qu'il peut verifier sans reseau : que la constante s'accorde
    avec le catalogue versionne du depot, seule source de verite hors
    ligne.
    """

    def test_le_modele_de_repli_existe_au_catalogue(self):
        import io

        import yaml

        from backend.execution.task_executor import _HERMES_AGENT_FALLBACK_MODEL

        catalogue = yaml.safe_load(
            io.open("config/models.yaml", encoding="utf-8").read())
        connus = {spec.get("model") for spec in
                  (catalogue.get("roles") or {}).values()}

        assert _HERMES_AGENT_FALLBACK_MODEL in connus, (
            f"{_HERMES_AGENT_FALLBACK_MODEL!r} n'est affecte a aucun role du "
            f"catalogue ; connus : {sorted(c for c in connus if c)}")


class TestLaContinuiteEntreLesSectionsDUnCahier:
    """Le cas qui motive HOS-141, verifie sur le chemin d'execution reel.

    `derouler_cahier.py` lance les 26 sections d'un cahier comme autant
    d'objectifs successifs sur un meme dossier. Chaque objectif devient une
    mission distincte : sans regroupement par projet, chaque section
    repartait d'un agent qui ne savait rien de la precedente.
    """

    def test_deux_missions_d_un_meme_projet_partagent_leur_session(
            self, monkeypatch):
        registre = _RegistreFactice(Tour(texte="fait", stop="end_turn"))
        executeur = _executeur()
        base = {"workspace": "/ws", "project_id": "p-cahier"}

        _appel(executeur, registre, _Prerequis(True),
               {**base, "mission_id": "section-3"}, monkeypatch)
        _appel(executeur, registre, _Prerequis(True),
               {**base, "mission_id": "section-4"}, monkeypatch)

        cles = {appel[0] for appel in registre.appels}
        assert cles == {"projet:p-cahier"}, (
            "deux sections d'un meme cahier doivent tomber sur une seule "
            f"session ; vues : {cles}")

    def test_la_mission_reste_lisible_dans_les_metadonnees(self, monkeypatch):
        """Grouper par projet ne doit pas effacer quelle mission a travaille
        — un rapport qui ne nomme plus sa mission est intracable."""
        registre = _RegistreFactice(Tour(texte="fait", stop="end_turn"))

        reponse = _appel(_executeur(), registre, _Prerequis(True),
                         {"workspace": "/ws", "project_id": "p-1",
                          "mission_id": "m-42"}, monkeypatch)

        assert reponse.metadata["mission_id"] == "m-42"
        assert reponse.metadata["session"] == "projet:p-1"


class TestLObjectifNEstPasRepeteATouteLaSession:
    """Run 8 du 2026-10-07 : ~15 000 caractères d'objectif (demande et
    annexe des images) renvoyés à chacune des six tâches, dans une session
    qui les avait déjà — la première source de remplissage du contexte."""

    def test_la_premiere_tache_recoit_tout_les_suivantes_un_rappel(self, tmp_path, monkeypatch):
        brief = "Crée le site vitrine. " + "Exigence détaillée. " * 200
        executeur = _executeur(mission_brief_for=lambda _t: brief)
        registre = _RegistreFactice(Tour(texte="fait", stop="end_turn"))
        contexte = {"mission_id": "m-8", "workspace": str(tmp_path), "task_id": "t-1"}

        def _tache(titre):
            import backend.ral.adapters.prerequis_harnais as pre
            import backend.ral.adapters.sessions_de_mission as sess

            monkeypatch.setattr(pre, "verifier", lambda **_: _Prerequis(True))
            monkeypatch.setattr(sess, "registre", lambda: registre)
            texte = f"Mission objective: {brief}\n\nYour task in that mission: {titre}"
            return asyncio.run(executeur._par_le_harnais(
                [{"role": "user", "content": texte}], model="m", runtime_ctx=contexte,
                task=object()))

        _tache("index.html")
        _tache("styles.css")
        premier, second = registre.appels[0][2], registre.appels[1][2]
        assert brief in premier
        assert brief not in second and "styles.css" in second
        assert ".hermes/objectif.md" in second
        assert (tmp_path / ".hermes" / "objectif.md").read_text(encoding="utf-8").strip() == brief.strip()

    def test_un_objectif_court_part_toujours_en_entier(self, monkeypatch, contexte):
        executeur = _executeur(mission_brief_for=lambda _t: "Crée note.txt")
        registre = _RegistreFactice(Tour(texte="fait", stop="end_turn"))
        for _ in range(2):
            _appel(executeur, registre, _Prerequis(True), contexte, monkeypatch)
        assert all("rappel" not in a[2] and "objectif.md" not in a[2] for a in registre.appels)
