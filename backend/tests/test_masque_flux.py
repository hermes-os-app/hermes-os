"""Un secret recopié par le modèle, livré en morceaux (§9.3 Lot C, item 17).

L'incident empêché : `redact` appliqué morceau par morceau ne reconnaît
aucune clé coupée en deux — `sk-or-v1-` puis `3fa9…` passaient chacun, et
l'écran du Cockpit reconstituait la clé. Toutes les clés sont factices.
"""
from __future__ import annotations

import random

import pytest

from backend.core.audit_log import redact
from backend.security.masque_flux import MasqueFlux

_OPENROUTER = "sk-or-v1-" + "3fa9" * 16
_AWS = "AKIA" + "ABCDEFGHIJKLMNOP"
_GITHUB = "ghp_" + "a1B2c3D4e5F6g7H8i9J0"
_PEM = ("-----BEGIN RSA PRIVATE KEY-----\n"
        + "MIIEowIBAAKCAQEA" * 4 + "\n" + "q83hZkP0xYw2" * 5 + "\n"
        + "-----END RSA PRIVATE KEY-----")

TEXTES = [
    f"Voici la clé : {_OPENROUTER} — garde-la pour toi.",
    f"export OPENROUTER_API_KEY={_OPENROUTER}\nPuis relance.",
    f"api_key :   {_GITHUB} fin",
    f"Authorization: Bearer {_GITHUB}abcdef suite du texte",
    f"password = hunter2secret et le reste",
    f"clé AWS {_AWS} trouvée",
    f"Le fichier contient\n{_PEM}\net rien d'autre.",
]
SECRETS = [_OPENROUTER, _GITHUB, _AWS, "hunter2secret", "MIIEowIBAAKCAQEA",
           "q83hZkP0xYw2"]


def _livrer(texte: str, coupes: list[int]) -> str:
    masque, sortie, prec = MasqueFlux(), [], 0
    for c in sorted(coupes) + [len(texte)]:
        sortie.append(masque.pousser(texte[prec:c]))
        prec = c
    sortie.append(masque.vider())
    return "".join(sortie)


@pytest.mark.parametrize("texte", TEXTES)
def test_chaque_coupe_en_deux_masque_le_secret(texte):
    for c in range(len(texte) + 1):
        sortie = _livrer(texte, [c])
        assert sortie == redact(texte), f"coupe à {c}"


@pytest.mark.parametrize("texte", TEXTES)
def test_jeton_par_jeton_au_hasard(texte):
    alea = random.Random(texte)
    for _ in range(200):
        coupes = alea.sample(range(1, len(texte)), k=min(len(texte) - 1,
                                                         alea.randint(1, 40)))
        sortie = _livrer(texte, coupes)
        assert sortie == redact(texte)
        assert not any(s in sortie for s in SECRETS)


def test_temoin_redact_par_morceau_laisse_passer_la_cle():
    """Le défaut lui-même : masquer chaque morceau ne masque rien."""
    texte = TEXTES[0]
    milieu = texte.index(_OPENROUTER) + 12
    sortie = redact(texte[:milieu]) + redact(texte[milieu:])
    assert _OPENROUTER in sortie


def test_le_texte_ordinaire_avance_mot_par_mot():
    masque = MasqueFlux()
    assert masque.pousser("Bonjour ") == "Bonjour "
    assert masque.pousser("tout") == ""
    assert masque.pousser(" le monde") == "tout le "
    assert masque.vider() == "monde"


def test_un_bloc_pem_ouvert_est_retenu_jusqu_a_sa_fin():
    masque = MasqueFlux()
    livre = masque.pousser("avant\n" + _PEM[:60] + " ")
    assert livre == "avant\n"
    assert "MIIE" not in livre + masque.pousser(_PEM[60:] + "\napres ")
