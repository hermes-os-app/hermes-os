"""Une conversation neuve ne relit pas les consignes de l'agent (2026-12-23).

« Bonjour » a attendu 76 s, dont 42 à relire 19 092 jetons identiques à ceux de la conversation d'avant : le contexte
restauré était celui de cette conversation, et Tiel ne revient pas en arrière. Ces tests tiennent la règle : une base
arrêtée à la fin des consignes, restaurée pour une conversation neuve, jamais posée par-dessus un contexte que le serveur
sait encore servir.
"""
from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from backend.runtime import contexte_de_base as cdb
from backend.runtime.llamacpp_catalog import LlamaCppProfile

SYSTEME = "Tu es Hermes. " * 800


class FauxServeur:
    """Ce que `ContexteDeBase` attend du gestionnaire, avec un llama-server de papier."""

    base_url = "http://faux"

    def __init__(self, dossier: Path) -> None:
        self._dossier_slots = dossier
        self.current_profile = LlamaCppProfile(tag="tiel-essai", model_path="/x.gguf", ctk="q8_0", ctv="q8_0", context=65536)
        self.actions: list[tuple[str, str]] = []

    def _slot_persistant(self, profile) -> bool:
        return True

    def nom_du_slot(self, profile) -> str:
        return f"{profile.tag}-0123456789ab.bin"

    async def _action_slot(self, action: str, nom: str):
        self.actions.append((action, nom))
        if action == "save":
            (self._dossier_slots / nom).write_bytes(b"kv")
            return {"n_saved": 17000}
        return {"n_restored": 17000} if (self._dossier_slots / nom).is_file() else None

    def repondre(self, requete: httpx.Request) -> httpx.Response:
        import json

        corps = json.loads(requete.content)
        if requete.url.path == "/apply-template":
            texte = "".join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in corps["messages"])
            return httpx.Response(200, json={"prompt": texte + "<|im_start|>assistant\n"})
        self.actions.append(("lire", corps["prompt"][-12:]))
        assert corps["n_predict"] == 0 and corps["cache_prompt"] is True
        return httpx.Response(200, json={})


@pytest.fixture
def serveur(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FauxServeur:
    faux = FauxServeur(tmp_path)
    vrai = httpx.AsyncClient
    monkeypatch.setattr(cdb.httpx, "AsyncClient",
                        lambda **k: vrai(transport=httpx.MockTransport(faux.repondre), timeout=k.get("timeout")))
    return faux


def _corps(question: str, systeme: str = SYSTEME) -> dict:
    return {"model": "tiel-essai", "tools": [{"type": "function", "function": {"name": "terminal"}}], "stream": True,
            "messages": [{"role": "system", "content": systeme}, {"role": "user", "content": question}]}


@pytest.mark.asyncio
async def test_la_deuxieme_conversation_restaure_les_consignes_au_lieu_de_les_relire(serveur: FauxServeur):
    base = cdb.ContexteDeBase(serveur)
    assert await base.poser(_corps("Bonjour"), "conversation:a") == "lu"
    lecture, sauvegarde = serveur.actions
    assert lecture[0] == "lire" and lecture[1].endswith("<|im_end|>\n")  # coupé avant la question
    assert sauvegarde[0] == "save" and "-base-" in sauvegarde[1]
    assert await base.poser(_corps("Une autre question"), "conversation:b") == "restaure"
    assert serveur.actions[-1] == ("restore", sauvegarde[1])


@pytest.mark.asyncio
async def test_une_conversation_que_le_serveur_sait_servir_n_est_pas_recouverte(serveur: FauxServeur):
    base = cdb.ContexteDeBase(serveur)
    await base.poser(_corps("Bonjour"), "conversation:a")
    avant = list(serveur.actions)
    assert await base.poser(_corps("La suite"), "conversation:a") == ""
    assert serveur.actions == avant
    # `b` a recouvert le contexte de `a` : à son retour, `a` repart de la base plutôt que de rien.
    await base.poser(_corps("Bonjour"), "conversation:b")
    assert await base.poser(_corps("Encore moi"), "conversation:a") == "restaure"


@pytest.mark.asyncio
@pytest.mark.parametrize("session,corps", [
    ("travail:fact_1:CODER", _corps("x")),
    ("conversation:a", {k: v for k, v in _corps("Donne un titre").items() if k != "tools"}),
    ("conversation:a", _corps("x", systeme="court")),
])
async def test_ni_la_factory_ni_un_appel_annexe_ni_des_consignes_courtes(serveur: FauxServeur, session: str, corps: dict):
    assert await cdb.ContexteDeBase(serveur).poser(corps, session) == ""
    assert not [a for a in serveur.actions if a[0] != "lire"]


@pytest.mark.asyncio
async def test_un_llama_server_qui_refuse_ne_fait_pas_echouer_la_question(serveur: FauxServeur, monkeypatch):
    monkeypatch.setattr(serveur, "repondre", lambda r: (_ for _ in ()).throw(httpx.ConnectError("parti")))
    assert await cdb.ContexteDeBase(serveur).poser(_corps("Bonjour"), "conversation:a") == ""


@pytest.mark.asyncio
async def test_le_lendemain_la_base_sert_encore(serveur: FauxServeur):
    """2026-12-24 : la date, écrite à la fin des consignes, périmait la base chaque nuit ; 33 s de relecture au premier
    message de la journée."""
    hier = SYSTEME + "\n\nConversation started: Tuesday, December 22, 2026 (CET)\n"
    aujourd_hui = SYSTEME + "\n\nConversation started: Wednesday, December 23, 2026 (CET)\n"
    assert await cdb.ContexteDeBase(serveur).poser(_corps("Bonjour", hier), "conversation:a") == "lu"
    assert serveur.actions[0][1].endswith("\n\n"), "la base s'arrête avant la date, saut de ligne compris"
    base = cdb.ContexteDeBase(serveur)  # le service a redémarré dans la nuit
    assert await base.poser(_corps("Salut", aujourd_hui), "conversation:b") == "restaure"


@pytest.mark.asyncio
async def test_une_base_posee_d_avance_n_est_ni_relue_ni_restauree(serveur: FauxServeur):
    base = cdb.ContexteDeBase(serveur)
    await base.poser(_corps("Bonjour"), "conversation:a")
    assert await base.devancer() == "restaure"
    avant = len(serveur.actions)
    assert await base.poser(_corps("Salut"), "conversation:b") == "devancee"
    assert len(serveur.actions) == avant


@pytest.mark.asyncio
async def test_deux_bases_au_plus_par_modele(serveur: FauxServeur, tmp_path: Path):
    base = cdb.ContexteDeBase(serveur)
    for n in range(4):
        await base.poser(_corps("x", SYSTEME + f"projet {n}"), f"conversation:{n}")
    assert len(list(tmp_path.glob("*-base-*.bin"))) == cdb.BASES_PAR_MODELE


def test_le_proprietaire_du_contexte_sauvegarde_se_retrouve_apres_une_bascule(serveur: FauxServeur, tmp_path: Path):
    base = cdb.ContexteDeBase(serveur)
    base.contenu = "conversation:a"
    base.noter_sauvegarde(tmp_path / "tiel.bin")
    relu = cdb.ContexteDeBase(serveur)
    relu.relire_sauvegarde(tmp_path / "tiel.bin")
    assert relu.contenu == "conversation:a"
    relu.relire_sauvegarde(tmp_path / "absent.bin")
    assert relu.contenu == ""


class FauxStrata(FauxServeur):
    """Pas de gabarit à demander : les consignes se lisent par une demande sans question."""

    def __init__(self, dossier: Path) -> None:
        super().__init__(dossier)
        self.current_profile = LlamaCppProfile(tag="qwen4-essai", model_path="/x.strata", ctk="q4_0", ctv="q4_0", context=1048576,
                                               lanceur="/strata.sh", slots_disque=True)

    def repondre(self, requete: httpx.Request) -> httpx.Response:
        import json

        corps = json.loads(requete.content)
        if requete.url.path == "/tokenize":
            return httpx.Response(200, json={"tokens": [248045]})
        assert requete.url.path == "/v1/chat/completions" and [m["role"] for m in corps["messages"]] == ["system"]
        # Sans la question ni l'ouverture d'une réponse, et le jeton produit est celui qui suivra de toute façon.
        assert corps["add_generation_prompt"] is False and corps["max_tokens"] == 1 and corps["logit_bias"] == {"248045": 100}
        self.actions.append(("lire", ""))
        return httpx.Response(200, json={})


@pytest.mark.asyncio
async def test_strata_lit_ses_consignes_une_fois_par_chargement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """2026-12-26 : 18 des 41 s d'un premier message étaient la relecture des mêmes 21 487 jetons. Tant que le serveur tourne, poser
    la base à chaque conversation effacerait les points de reprise des autres : une seule fois, donc."""
    faux = FauxStrata(tmp_path)
    vrai = httpx.AsyncClient
    monkeypatch.setattr(cdb.httpx, "AsyncClient", lambda **k: vrai(transport=httpx.MockTransport(faux.repondre)))
    base = cdb.ContexteDeBase(faux)
    assert await base.poser(_corps("Bonjour"), "conversation:a") == "lu"
    assert await base.poser(_corps("Salut"), "conversation:b") == ""
    base.contenu = ""  # rechargé
    assert await base.poser(_corps("Coucou"), "conversation:c") == "restaure"
    assert [a for a, _ in faux.actions] == ["lire", "save", "restore"]


def test_les_consignes_posees_d_avance_portent_la_date_du_jour():
    from datetime import date

    rendu = cdb.a_la_date_du_jour("avant\n\nConversation started: Thursday, December 24, 2020 (CET, UTC+01:00)\nModel: x")
    assert "December 24, 2020" not in rendu and f"{date.today().year} (CET, UTC+01:00)\nModel: x" in rendu
