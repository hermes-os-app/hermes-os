"""Le client de ComfyUI, et ce qu'il refuse d'affirmer (HOS-190).

Aucun de ces tests n'a besoin d'un serveur : ils portent sur les décisions
que le client prend à partir de ce qu'il a lu, et c'est là qu'un client se
trompe silencieusement. Le transport, lui, est éprouvé par le rendu réel.
"""

from __future__ import annotations

from backend.studio.comfyui import EtatComfy, Rendu, _fichiers_de

GIO = 2**30
VRAM = 15.98 * GIO


def test_un_pic_non_mesure_ne_vaut_pas_absence_de_debordement():
    """La distinction qui porte tout le module.

    Zéro octet relevé signifie « la sonde n'a rien rendu », jamais « le
    rendu n'a rien consommé ». Rendre False est le comportement voulu —
    mais l'appelant doit tester `pic_vram_octets` avant d'y croire, et
    ce test existe pour que la nuance reste écrite quelque part.
    """
    muet = Rendu(identifiant="x", acheve=True, pic_vram_octets=0)
    assert muet.a_deborde(int(VRAM)) is False
    assert muet.pic_vram_octets == 0, (
        "c'est ce champ, et non a_deborde(), qui dit si la mesure a eu lieu"
    )


def test_le_seuil_de_debordement_est_sous_la_vram_totale():
    """98,5 % et non 100 %.

    ROCm complète en mémoire système avant que le compteur n'atteigne le
    total : un seuil à 100 % ne se déclencherait jamais, et le
    débordement resterait invisible — ce qu'il est déjà sans ce module.
    """
    total = int(VRAM)
    assert Rendu("x", pic_vram_octets=int(total * 0.97)).a_deborde(total) is False
    assert Rendu("x", pic_vram_octets=int(total * 0.99)).a_deborde(total) is True


def test_sans_vram_totale_connue_on_ne_conclut_pas():
    """Sur une machine dont on ignore la capacité, aucune conclusion.

    Comparer un pic à zéro rendrait « déborde » systématiquement vrai.
    """
    assert Rendu("x", pic_vram_octets=20 * GIO).a_deborde(0) is False


def test_letat_lit_les_drapeaux_au_lieu_de_les_supposer():
    """`--use-quad-cross-attention` décide du pic mémoire.

    Mesuré le 2026-08-27 à 16 384 jetons : sans lui, l'attention par
    défaut réclame 20,16 Gio sur une carte de 15,98 et met 3 226 ms au
    lieu de 187. Un Studio Center qui suppose le drapeau posé plutôt que
    de le lire afficherait « tout va bien » sur une configuration qui
    déborde à chaque rendu.
    """
    avec = EtatComfy(joignable=True,
                     arguments=("main.py", "--use-quad-cross-attention"))
    sans = EtatComfy(joignable=True, arguments=("main.py", "--cache-none"))
    assert avec.attention_sub_quadratique is True
    assert sans.attention_sub_quadratique is False


def test_un_serveur_injoignable_ne_pretend_pas_avoir_de_vram():
    injoignable = EtatComfy(joignable=False, detail="connexion refusée")
    assert injoignable.vram_totale == 0
    assert injoignable.attention_sub_quadratique is False


def test_les_fichiers_produits_sont_extraits_de_tous_les_noeuds():
    """Un graphe peut avoir plusieurs sorties — vidéo, images, audio.

    N'en lire qu'une laisserait des rendus inaccessibles depuis le
    Cockpit alors qu'ils existent sur le disque.
    """
    entree = {
        "outputs": {
            "14": {"video": [{"filename": "banc/LTX25_00001.mp4"}]},
            "12": {"images": [{"filename": "apercu_001.png"},
                              {"filename": "apercu_002.png"}]},
            "20": {"texte": "pas une liste"},
            "21": {"vide": []},
        }
    }
    assert _fichiers_de(entree) == [
        "banc/LTX25_00001.mp4", "apercu_001.png", "apercu_002.png",
    ]


def test_un_historique_sans_sortie_ne_leve_pas():
    assert _fichiers_de({}) == []
    assert _fichiers_de({"outputs": {}}) == []
    assert _fichiers_de({"outputs": {"1": {"images": [{"pas_de_nom": 1}]}}}) == []


def test_un_rendu_non_acheve_porte_sa_raison():
    """Un rendu qui n'a pas fini doit dire pourquoi.

    Sans cela, l'écran affiche un rendu vide et l'opérateur relance —
    plusieurs minutes de carte, pour retrouver le même silence.
    """
    r = Rendu(identifiant="x", acheve=False, erreur="non achevé après 45 min")
    assert not r.acheve and r.erreur
    assert r.fichiers == []


# ── Défaut 4 du 2026-11-15 : un GPU Hang a tenu la carte jusqu'au
# redémarrage du backend, `attendre` patientant jusqu'à sa limite de 90 min.

from contextlib import ExitStack  # noqa: E402
from urllib import error as _err  # noqa: E402

from backend.studio import routes  # noqa: E402
from backend.studio.comfyui import ComfyUI  # noqa: E402


class _Muet(ComfyUI):
    """ComfyUI tombé avec la carte : plus aucune réponse."""

    def dossier_sortie(self) -> str:
        return ""

    def _lire(self, chemin, delai=None):
        raise _err.URLError("connexion refusée")


class _Amnesique(ComfyUI):
    """ComfyUI redémarré après le plantage : il répond, mais ignore le rendu."""

    def dossier_sortie(self) -> str:
        return ""

    def _lire(self, chemin, delai=None):
        return {"queue_running": [], "queue_pending": []} if chemin == "/queue" else {}


def test_un_comfyui_muet_libere_le_rendu_bien_avant_la_limite():
    r = _Muet().attendre("p1", minutes=90, periode=0, silence_max_s=0.05)
    assert not r.acheve and "ne répond plus" in r.erreur
    assert r.duree_s < 5


def test_un_rendu_oublie_par_comfyui_est_un_echec_pas_une_attente():
    r = _Amnesique().attendre("p1", minutes=90, periode=0)
    assert not r.acheve and "ne connaît plus" in r.erreur


def test_un_rendu_encore_en_file_n_est_pas_declare_perdu():
    class _EnFile(_Amnesique):
        tours = 0

        def _lire(self, chemin, delai=None):
            if chemin == "/queue":
                return {"queue_running": [[0, "p1", {}, {}, []]], "queue_pending": []}
            self.tours += 1
            if self.tours < 4:
                return {}
            return {"p1": {"status": {"completed": True}, "outputs": {}}}

    r = _EnFile().attendre("p1", minutes=90, periode=0)
    assert r.acheve and not r.erreur


class _FigeApresOom(ComfyUI):
    """ComfyUI du 2026-11-16 : « Got an OOM, unloading all loaded models. », puis plus rien, le rendu toujours en cours."""

    relances = 0

    instant_oom = None

    def dossier_sortie(self) -> str:
        return ""

    def _lire(self, chemin, delai=None):
        if chemin == "/queue":
            return {"queue_running": [[0, "p1", {}, {}, []]], "queue_pending": []}
        if chemin == "/internal/logs/raw":
            # Daté à la première lecture, donc pendant le rendu, puis figé : un OOM a lieu une fois, il ne se
            # répète pas à chaque lecture du journal (la doublure d'origine le redatait, et le test tournait sans fin).
            from datetime import datetime
            self.instant_oom = self.instant_oom or datetime.now().isoformat()
            return {"entries": [{"t": self.instant_oom, "m": "Got an OOM, unloading all loaded models.\n"}]}
        return {}

    def relancer(self) -> bool:
        self.relances += 1
        return True


def test_un_comfyui_fige_apres_un_oom_est_un_echec_et_il_est_relance():
    """Défaut 2 du 2026-11-16 : le serveur répondait, le rendu restait « en cours », le Studio attendait sa limite."""
    c = _FigeApresOom()
    r = c.attendre("p1", minutes=0.05, periode=0.01, apres_oom_max_s=0.05)
    assert not r.acheve and r.bloque and "figé" in r.erreur and "relancé" in r.erreur
    assert c.relances == 1 and r.duree_s < 5


def test_un_oom_d_un_rendu_precedent_ne_condamne_pas_le_suivant():
    class _AncienOom(_FigeApresOom):
        tours = 0

        def _lire(self, chemin, delai=None):
            if chemin == "/internal/logs/raw":
                return {"entries": [{"t": "2026-11-16T07:20:51.000000", "m": "Got an OOM, unloading all loaded models.\n"}]}
            if chemin == "/queue":
                return super()._lire(chemin, delai)
            self.tours += 1
            return {"p1": {"status": {"completed": True}, "outputs": {}}} if self.tours >= 3 else {}

    c = _AncienOom()
    r = c.attendre("p1", minutes=90, periode=0, apres_oom_max_s=0)
    assert r.acheve and not r.bloque and c.relances == 0


class _SansFin(ComfyUI):
    """Rendu LTX du 2026-11-18 : FILM toujours en cours à la limite, 16,9 Go tenus dans ComfyUI."""

    interruptions = relances = 0
    obeit = True

    def dossier_sortie(self) -> str:
        return ""

    def _lire(self, chemin, delai=None):
        if chemin == "/queue":
            en_cours = not (self.obeit and self.interruptions)
            return {"queue_running": [[0, "p1", {}, {}, []]] if en_cours else [], "queue_pending": []}
        return {}

    def interrompre(self) -> bool:
        self.interruptions += 1
        return True

    def relancer(self) -> bool:
        self.relances += 1
        return True


def test_un_rendu_qui_atteint_sa_limite_est_arrete_avant_que_la_carte_soit_rendue():
    c = _SansFin()
    r = c.attendre("p1", minutes=0.01, periode=0, interruption_max_s=1)
    assert not r.acheve and not r.bloque and "interrompu" in r.erreur
    assert c.interruptions == 1 and c.relances == 0


def test_un_comfyui_qui_n_obeit_pas_a_l_interruption_est_relance():
    c = _SansFin()
    c.obeit = False
    r = c.attendre("p1", minutes=0.01, periode=0, interruption_max_s=0.05)
    assert not r.acheve and r.bloque and "relancé" in r.erreur
    assert c.interruptions == 1 and c.relances == 1


def test_le_bail_est_rendu_et_l_echec_retenu_apres_un_plantage():
    """Défauts 4 et 5 : la carte part, et l'écran sait que le rendu a échoué."""
    rendue = []
    pile = ExitStack()
    pile.callback(lambda: rendue.append(True))

    class _Rapide(_Muet):
        def attendre(self, identifiant, *, minutes=45.0, **_):
            return super().attendre(identifiant, minutes=minutes, periode=0, silence_max_s=0.05)

    fil = routes.tenir_jusqu_a_la_fin(pile, _Rapide(), "p-crash")
    assert routes.dernier_rendu()["etat"] in ("en_cours", "echec")
    fil.join(timeout=5)
    assert rendue == [True]
    d = routes.dernier_rendu()
    assert d["prompt_id"] == "p-crash" and d["etat"] == "echec" and "ne répond plus" in d["erreur"]


def test_un_montage_relatif_s_ecrit_sous_les_generations(tmp_path, monkeypatch):
    """Défaut 6 du 2026-11-15 : `montage/x.mp4` partait dans le dépôt, hors des rushes."""
    monkeypatch.setenv("HERMES_STUDIO_GENERATIONS", str(tmp_path))
    assert routes._sortie_sous_les_generations("montage/x.mp4") == str(tmp_path / "montage" / "x.mp4")
    assert routes._sortie_sous_les_generations("../../etc/x.mp4") == ""
    assert routes._sortie_sous_les_generations("/abs/x.mp4") == "/abs/x.mp4"


def test_la_vram_du_processus_se_lit_sous_linux_sans_double_compte(tmp_path):
    """Défaut 7 du 2026-11-15 : « VRAM du processus » ne marchait que sous Windows."""
    from backend.studio.arbitrage import _vram_par_fdinfo

    d = tmp_path / "42" / "fdinfo"
    d.mkdir(parents=True)
    bloc = "drm-driver:\tamdgpu\ndrm-pdev:\t0000:03:00.0\ndrm-client-id:\t{c}\ndrm-memory-vram:\t{k} KiB\n"
    (d / "5").write_text(bloc.format(c=7, k=1024))
    (d / "6").write_text(bloc.format(c=7, k=1024))  # même client, autre descripteur
    (d / "9").write_text(bloc.format(c=8, k=2048))
    (d / "3").write_text("pos:\t0\nflags:\t02\n")
    assert _vram_par_fdinfo(42, proc=str(tmp_path)) == 3 * 2**20
    assert _vram_par_fdinfo(43, proc=str(tmp_path)) is None


def test_un_rendu_interrompu_se_lit_en_clair():
    """2026-11-16 : un rendu interrompu affichait le JSON brut de l'historique."""
    from backend.studio.comfyui import _erreur_de

    etat = {"status_str": "error", "messages": [
        ["execution_start", {"prompt_id": "p"}],
        ["execution_interrupted", {"node_id": "passe1", "node_type": "SamplerCustomAdvanced"}]]}
    assert _erreur_de(etat) == "rendu interrompu pendant SamplerCustomAdvanced#passe1"



class _AuRepos(ComfyUI):
    """Après le rendu LTX du 2026-11-18, `/free` a tenu ComfyUI 25 min dans `munmap`."""

    def __init__(self, file_vide: bool = True, muet_apres_relance: int = 0) -> None:
        super().__init__()
        self.file_vide = file_vide
        self.muet = 0
        self.muet_apres_relance = muet_apres_relance
        self.relances: list[bool] = []
        self.postes: list[str] = []

    def _lire(self, chemin, delai=None):
        if self.muet:
            self.muet -= 1
            raise OSError("pas encore à l'écoute")
        occupe = [] if self.file_vide else [[0, "p1", {}, {}, []]]
        return {"queue_running": occupe, "queue_pending": []}

    def _poster(self, chemin, corps):
        self.postes.append(chemin)
        return {}

    def relancer(self, seulement_s_il_tourne: bool = False) -> bool:
        self.relances.append(seulement_s_il_tourne)
        self.muet = self.muet_apres_relance
        return True


def test_rendre_la_carte_relance_comfyui_au_lieu_de_free():
    c = _AuRepos(muet_apres_relance=3)
    assert c.liberer(joignable_max_s=5, periode=0)
    # `try-restart` : un ComfyUI arrêté par l'opérateur n'est pas démarré pour être « libéré ».
    assert c.relances == [True]
    assert "/free" not in c.postes


def test_rendre_la_carte_ne_tue_jamais_un_rendu_en_cours():
    c = _AuRepos(file_vide=False)
    assert not c.liberer(joignable_max_s=1, periode=0)
    assert c.relances == []


def test_un_comfyui_relance_qui_ne_revient_pas_n_est_pas_dit_libere():
    c = _AuRepos(muet_apres_relance=10**6)
    assert not c.liberer(joignable_max_s=0.05, periode=0.01)


class _Occupe(ComfyUI):
    """Purge mémoire de LTX du 2026-11-18 : le serveur laisse expirer, puis le rendu finit."""

    def __init__(self, expirations: int) -> None:
        super().__init__()
        self.expirations = expirations

    def dossier_sortie(self) -> str:
        return ""

    def _lire(self, chemin, delai=None):
        if self.expirations:
            self.expirations -= 1
            raise _err.URLError(TimeoutError("timed out"))
        return {"p1": {"status": {"completed": True, "status_str": "success"}, "outputs": {}}}


def test_un_comfyui_occupe_n_est_pas_declare_mort():
    import time as _t
    c = _Occupe(expirations=5)
    debut = _t.time()
    r = c.attendre("p1", minutes=1, periode=0.02, silence_max_s=0.01, occupe_max_s=30)
    assert r.acheve and not r.erreur, r.erreur
    assert _t.time() - debut < 5


def test_un_comfyui_occupe_trop_longtemps_finit_en_echec():
    r = _Occupe(expirations=10**6).attendre("p1", minutes=1, periode=0, occupe_max_s=0.05)
    assert not r.acheve and "ne répond plus" in r.erreur
