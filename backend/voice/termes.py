"""Les termes anglais et techniques, réécrits comme une voix française doit les lire (demande du 2026-12-30).

La voix du briefing apprend le français : « llama.cpp » sortait « lama, cup », « ROCm pour Ubuntu » n'était plus une phrase, « Hermes OS » devenait
« Hermès Ouest ». Chaque écriture ci-dessous a été dite par cette voix puis réécoutée par Whisper, et gardée parce qu'elle s'entendait mieux que
l'original. Un terme absent d'ici se disait déjà bien (Hugging Face, benchmark, GPU, AMD, RTX) : ne pas l'ajouter sans l'avoir écouté.

Cinquante briefings relus le même jour : 176 termes et 250 vraies phrases redits. Whisper connaît les marques et écrit « NVIDIA » même quand la voix
l'abîme : pour elles, l'oreille de l'opérateur passe avant (NVIDIA et jeuxvideo.com sont ici à sa demande).

Le piège qui revient : une fin en -om, -en, -ent ou -on se lit du nez (« point com » sortait « point con », « rézident » sortait « résidents »).
L'écrire avec sa consonne doublée ou un e muet : « comme », « rézidènnte », « bènnche ».

Rien ici n'est réécrit à l'écran ni sur Telegram. Le dictionnaire de l'utilisateur passe avant : sa règle gagne.
"""
from __future__ import annotations

import re

#: Respecter la casse : « ai » est un verbe, « os » et « moe » sont des mots.
_EXACTS = {
    "AI": "a i", "OS": "o èsse", "API": "a pé i", "APIs": "a pé i", "LLM": "elle elle ème", "LLMs": "elle elle ème", "GGUF": "gé gé u èffe", "MoE": "M o E",
    "JSON": "djézonne", "CUDA": "kouda", "ROCm": "rokème", "RX": "ère ixe", "MiniCPM": "mini cé pé ème", "LocalLLM": "local L L M",
    "FPSNews": "èfe pé èsse niouze", "MIT": "ème, i, té", "Ti": "té-i", "RAG": "rague", "CLI": "cé elle i", "GRE": "G R E", "AWS": "a double vé èsse",
    "ASUS": "assousse", "GOG": "gogue", "SaaS": "sasse", "FAQ": "èfe a cu", "NVMe": "ène vé aime eu", "SQLite": "èsse cu elle laïte",
    "SGLang": "èsse gé langg", "vLLM": "vé èl èl èmme", "macOS": "maque o èsse", "README": "ride mi", "Steam": "stîme", "SteamDB": "stim dé bé",
    "Epic": "épik", "Theft": "tèfte", "Series": "sirise", "Players": "pleilleurse", "Channels": "tchannelze", "Legends": "lèdgeundz",
    "Research": "risseurtche", "Together": "tougaizeur", "Strata": "strata", "Wan": "ouane", "Whisper": "ouispeur", "Bonsai": "bonzaï", "Evil": "ivol",
    "Opus": "opusse", "Switch": "souitche", "MCP": "ème cé pé", "DLC": "dé elle cé", "Bench": "bènnche",
}
_LIBRES = {
    "llama.cpp": "lama point cé pé pé", "Qwen": "kouenne", "DeepSeek": "dipe sike", "Gemma": "djemma", "Gemini": "djéminaï", "Ollama": "o lama",
    "OpenAI": "opène a i", "OpenCode": "opène code", "Crimson Desert": "crimsonne dézeurte", "Pearl Abyss": "peurle, abisse",
    "Red Dead Redemption": "red dède ridempcheune", "Phantom Blade": "fantome bléde", "Radeon": "radéone", "Ryzen": "raïzène", "GeForce": "dji force",
    "Vulkan": "voulkane", "Ubuntu": "oubountou", "TechPowerUp": "tèque paoueur eupe", "Tom's Hardware": "tomme zarde ouère", "Tom’s Hardware": "tomme zarde ouère",
    "VideoCardz": "vidéo cardze", "TrendForce": "trènde force", "Reddit": "rédite", "Games": "guéïmz", "prefill": "préfile", "changelog": "changelogue",
    "NVIDIA": "enne vidia", "jeuxvideo.com": "jeux vidéo point comme", "PlayStation": "plé stécheune", "Take-Two": "téke tou", "Take Two": "téke tou",
    "Resident": "rézidènnte", "Rayman": "réïmane", "Hollow Knight": "hollo naïte", "Silksong": "silk songue", "DokeV": "doquévi", "Newegg": "niou ègue",
    "DeepMind": "dipe maïnde", "Tencent": "tène sènnte", "Zhipu": "djipou", "Unsloth": "eunn sloss", "Geoff Keighley": "djèfe kili", "PyTorch": "paille torche",
    "TechRadar": "tèque radar", "Notebookcheck": "notebouque tchèque", "Tom's Guide": "tommze gaïdde", "Tom’s Guide": "tommze gaïdde",
    "Wccftech": "double vé cé cé èfe tèque", "Hacker News": "akeur niouze", "JetBrains": "djette bréïnze", "GitLab": "guitte labe", "AppImage": "ape imaje",
    "LocalLLaMA": "local lama", "Adrenalin": "adrénaline", "computer use": "compiouteur youze", "gamer": "guèmeur", "gamers": "guèmeurs",
    "teaser": "tizeur", "remake": "rimèque", "roguelike": "rogue laïke", "leaker": "likeur", "driver": "draïveur", "drivers": "draïveurs",
    "skateboard": "skète borde", "sandbox": "sandeboxe", "quantization": "kouantizécheune", "kernel": "keurnèle",
    "pull request": "poule riquouest", "pull requests": "poule riquouest",
    "GitHub": "guite heubbe", "gateway": "guéte oué", "gateways": "guéte oué", "token": "tokenne", "tokens": "tokennes",
    "Nemotron": "némotronne", "Black Friday": "blaque fraïdé", "Eurogamer": "euro guèmeur", "Muse Glimmer": "miouze glimeur", "Z.ai": "zède a i",
    "hotfix": "hote fixe", "TweakTown": "touique taoune", "Anthropic": "anthropique", "SenseNova": "sènnse nova", "SWE-bench": "soui bènnche",
}
_PAR_MINUSCULE = {k.lower(): v for k, v in _LIBRES.items()}


def _alternance(termes: dict[str, str]) -> str:
    return "|".join(re.escape(t) for t in sorted(termes, key=len, reverse=True))


# Un chiffre collé (« Qwen4 », « b13808 ») n'empêche pas de reconnaître le nom ; une lettre, si.
_RX = re.compile(rf"(?<![^\W_])(?:(?P<exact>{_alternance(_EXACTS)})|(?P<libre>(?i:{_alternance(_LIBRES)})))(?![^\W\d_])")
#: « jeuxvideo.com », « Node.js » : le point d'un nom se dit. Celui qui finit une phrase est suivi d'une espace.
_POINT = re.compile(r"(?<=[^\W\d_])\.(?=[a-z]{2,6}\b)")
#: « com » seul se lit « con ».
_COM = re.compile(r"(?<=[^\W_])\.com\b")
#: « GTA VI », « Diablo IV » : un chiffre romain après un nom se lit comme un nombre, pas lettre à lettre.
_ROMAIN = re.compile(r"(?<=[\w’']{2} )(II|III|IV|VI|VII|VIII|IX|XVI)\b(?! ?[%€$])")
_ROMAINS = {"II": "deux", "III": "trois", "IV": "quatre", "VI": "six", "VII": "sept", "VIII": "huit", "IX": "neuf", "XVI": "seize"}
#: « r/LocalLLaMA » : le « r/ » de Reddit se dit par son nom, sauf quand la phrase vient de le dire.
_REDDIT = re.compile(r"(?P<deja>(?:sub)?reddit,? )?(?<![\w/])r/(?=[A-Za-z])", re.IGNORECASE)
#: « L'Epic Games Store » ouvrait une phrase en « les pique game » : neuf fois sur douze, quelle que soit l'écriture. Le mot « store » passe devant.
_EPIC = re.compile(r"\b(?P<avant>de |à )?l['’]Epic Games(?: Store)?\b", re.IGNORECASE)
_AVANT_EPIC = {"de ": "du", "à ": "au", None: "le"}
#: Ce qui précède l'ouverture d'une phrase.
_OUVERTURE = re.compile(r"(?:^|[.!?…] |\n)$")
_PAR_SECONDE = re.compile(r"(?<=[^\W\d_])/s\b")


def _dit(m: re.Match[str]) -> str:
    """Un nom garde sa majuscule à l'ouverture d'une phrase : en minuscules, la voix la commençait de travers (« Dock Evie » pour DokeV)."""
    mot = _EXACTS[m["exact"]] if m["exact"] else _PAR_MINUSCULE[m["libre"].lower()]
    ouvre = m[0][0].isupper() and _OUVERTURE.search(m.string[max(0, m.start() - 2):m.start()] if m.start() else "")
    return mot[0].upper() + mot[1:] if ouvre else mot


def _epic(m: re.Match[str]) -> str:
    article = _AVANT_EPIC[m["avant"] and m["avant"].lower()]
    return (article.capitalize() if m[0][0].isupper() else article) + " store Epic Games"


def appliquer(texte: str) -> str:
    texte = _PAR_SECONDE.sub(" par seconde", re.sub(r"\bto?k?/s\b", "tokens/s", texte.replace("`", "")))
    texte = _REDDIT.sub(lambda m: m["deja"] or "Reddit, ", texte)
    texte = _ROMAIN.sub(lambda m: _ROMAINS[m[1]], texte)
    texte = _EPIC.sub(_epic, texte)
    lu = _RX.sub(_dit, texte)
    return re.sub(r"(?<=\w)_(?=\w)", " ", _POINT.sub(" point ", _COM.sub(" point comme", lu)))
