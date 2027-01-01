"""Quels fichiers portent un secret (§9.3 Lot C, item 15).

Une seule liste, lue par deux gardes :

* Aegis (`backend/security/aegis_engine.py`), pour les outils de Hermes OS
  — `files_read` et consorts, par MCP ou par le Cockpit ;
* le hook `pre_tool_call` de l'agent (`config/hooks/garde_workspace.py`),
  pour ses outils natifs `read_file`, `search_files`, `write_file`,
  `patch`.

D'où son emplacement et sa discipline : bibliothèque standard seulement.
Le hook tourne sous l'interpréteur de l'agent, qui n'a pas les
dépendances de `backend` — `backend/security/__init__.py` importe
SQLAlchemy, et c'est ainsi qu'un hook est déjà mort en silence une fois
(voir `config/hermes-agent-managed/config.yaml`, 2026-09-19).

## Ce que la liste couvre, et pourquoi par le nom

On ne lit pas le contenu pour décider : lire un secret pour savoir si
c'en est un, c'est déjà l'avoir lu. Le nom et le dossier suffisent pour
les formats qui n'existent que pour porter une clé — et ce sont eux que
`.env` seul, la liste d'avant, laissait passer : clés SSH, certificats,
`.netrc`, `.pgpass`, les jetons des outils en ligne de commande, et le
propre jeton d'API de Hermes OS.

Les gabarits (`.env.example`, `id_ed25519.pub`) ne sont pas des secrets :
ils sont exclus nommément, sans quoi le garde bloquerait ce qu'un projet
documente, et on finirait par le désarmer.
"""
from __future__ import annotations

import posixpath

# Noms exacts (comparés en minuscules).
NOMS = frozenset({
    ".env", ".netrc", "_netrc", ".pgpass", ".npmrc", ".pypirc", ".git-credentials",
    ".htpasswd", ".my.cnf", ".boto", ".s3cfg", ".dockercfg", ".vault-token",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "id_ecdsa_sk", "id_ed25519_sk",
    "credentials.db", "access_tokens.db", "application_default_credentials.json",
    "api_token",       # ~/.config/hermes-os/api_token (item 11)
    # ~/.config/hermes-os/skills_ed25519 (item 14) : la clé qui signe les
    # Skills. L'agent tourne sous le même utilisateur ; 0600 ne l'arrête
    # pas, ce garde si — sans lui il pourrait signer ses propres Skills.
    "skills_ed25519",
    "auth.json",       # ~/.hermes/auth.json — identifiants OAuth de l'agent
    "secrets.yaml", "secrets.yml", "secrets.json",
})
# Extensions d'un fichier qui n'existe que pour porter une clé.
# `.asc`/`.gpg` n'y sont pas : clé publique ou fichier chiffré le plus
# souvent, et un garde qui crie à tort finit désarmé.
SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".ppk")
# Dossiers dont tout le contenu est sensible.
DOSSIERS = frozenset({".ssh", ".gnupg", ".password-store", ".aws", ".azure", ".kube",
                      ".docker", "gcloud", "keyrings"})
# Le fichier se lit comme un secret seulement sous ce parent.
PAIRES = frozenset({("gh", "hosts.yml"), (".hermes", ".env"), ("hermes-os", "environment")})
# Jamais sensibles, même si le reste de la règle les attraperait.
GABARITS = (".example", ".sample", ".template", ".dist", ".pub")
PUBLICS = frozenset({"known_hosts", "authorized_keys", "config.pub"})


def _parties(chemin: str) -> list[str]:
    texte = chemin.replace("\\", "/")
    return [p.lower() for p in posixpath.normpath(texte).split("/") if p not in ("", ".")]


def motif_sensible(chemin: str) -> str | None:
    """Le motif qui rend `chemin` sensible, ou `None`. Le motif, jamais
    le contenu : il sert à dire *pourquoi* on refuse."""
    if not chemin or not isinstance(chemin, str):
        return None
    parties = _parties(chemin)
    if not parties:
        return None
    nom = parties[-1]
    if nom in PUBLICS or nom.endswith(GABARITS):
        return None
    for dossier in parties[:-1]:
        if dossier in DOSSIERS:
            return f"dossier {dossier}/"
    if nom in NOMS:
        return nom
    if nom.startswith(".env."):
        return ".env.*"
    for suffixe in SUFFIXES:
        if nom.endswith(suffixe):
            return f"*{suffixe}"
    if len(parties) >= 2 and (parties[-2], nom) in PAIRES:
        return f"{parties[-2]}/{nom}"
    return None
