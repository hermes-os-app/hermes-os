<p align="center"><img src="docs/images/banniere.svg" alt="Hermes OS. L'assistant IA privé qui fait le travail, puis le prouve sur ton disque." width="100%"></p>

<p align="center">
  <a href="#installer"><b>Installer</b></a> ·
  <a href="#ce-quil-fait"><b>Ce qu'il fait</b></a> ·
  <a href="#mesuré-pas-promis"><b>Mesures</b></a> ·
  <a href="#comment-ça-marche"><b>Fonctionnement</b></a> ·
  <a href="README.md"><b>English</b></a>
</p>

La plupart des assistants te disent que c'est fait. **Hermes OS regarde ton disque et vérifie.**

Il fait tourner des modèles d'IA sur ta propre carte graphique et leur confie du vrai travail : ranger des fichiers, construire de petites
applications, préparer des réponses aux mails, organiser la semaine, fabriquer des films. Après chaque travail, il compare le dossier avant et
après, lance les tests et te montre les fichiers. Un travail qui se dit réussi sans avoir rien écrit est marqué **non vérifié**, quoi qu'en dise le
modèle.

<p align="center"><img src="docs/images/tour.webp" alt="Une visite de 16 secondes : un chat qui liste les fichiers écrits, l'Atelier, la mémoire, le Studio et les modèles" width="100%"></p>

## Ce qu'il fait

<table>
<tr>
<td width="50%"><img src="docs/images/workshop.webp" alt="L'Atelier, dessiné comme une forge : un travail passe du plan à la construction puis aux contrôles"><br><b>Prend en charge les longs travaux.</b> L'Atelier écrit le plan, construit, fait relire le résultat par un autre modèle, démarre l'application pour de vrai, et seulement là dit « terminé ».</td>
<td width="50%"><img src="docs/images/memory.webp" alt="La mémoire, dessinée comme une galaxie de notes et de tâches"><br><b>Se souvient, dans des fichiers lisibles.</b> Ce qu'il retient attend ton accord. Les notes restent en Markdown, dans ton coffre Obsidian si tu en as un.</td>
</tr>
<tr>
<td><img src="docs/images/studio.webp" alt="Le Studio : les plans d'un court film, leurs images et leurs réglages"><br><b>Fabrique des images et des films.</b> Du texte au découpage, aux plans et au montage, avec voix, sons et sous-titres, par ComfyUI.</td>
<td><img src="docs/images/daily.webp" alt="La journée en anneau : rendez-vous, repas, mail à répondre"><br><b>Tient la maison.</b> Agenda, repas, courses avec leurs prix, factures, mails qui attendent une réponse. Il prépare, tu envoies.</td>
</tr>
<tr>
<td><img src="docs/images/arsenal.webp" alt="L'Arsenal : chaque modèle est un nuage de points, à la taille de la mémoire qu'il prend"><br><b>Trouve le modèle qui va à ta carte.</b> Parcours Hugging Face dans l'application, vois ce qui tient, télécharge, essaie, donne-lui un rôle.</td>
<td><img src="docs/images/guard.webp" alt="La Garde : niveau d'autonomie, services et autorisations"><br><b>Demande d'abord.</b> Tu choisis ce qu'il peut faire seul. Effacer, envoyer ou aller en ligne attend ton oui, à l'écran ou sur ton téléphone.</td>
</tr>
</table>

Tu peux aussi lui parler. L'écoute, le modèle et la voix tournent tous sur le PC, et il répond pendant qu'il travaille.

**Ce que « contrôlé » veut dire.** Sous la réponse : les fichiers vraiment trouvés sur le disque, et un bouton qui annule tout le tour.

<p align="center"><img src="docs/images/chat.webp" alt="Sous la réponse : contrôlé sur le disque, 5 fichiers créés, Vérifier, Annuler ce tour" width="100%"></p>

<sub>Chaque écran vient de la vraie application, en anglais ici, remplie de noms et de fichiers inventés. Les vitesses sont réelles.</sub>

## Tout Hermes OS sur ton téléphone

<p align="center"><img src="docs/images/phone-full.webp" alt="Sept écrans de téléphone en éventail : Foyer, Dialogue, Atelier, Arsenal, Mémoire, Studio et Garde, soit Hermes OS en entier" width="100%"></p>

L'application Android s'ouvre sur Hermes, prêt à parler. **Un bouton, en haut à droite, ouvre Hermes OS en entier** : les sept mêmes lieux que sur le
PC, mis en page pour un téléphone. Lance un travail dans l'Atelier, parcours ta mémoire, continue un film au Studio ou change de modèle depuis le canapé ou le train.

<p align="center"><img src="docs/images/phone.webp" alt="Trois écrans de téléphone : l'Atelier au travail, l'écran de voix avec Hermes, et la Garde où deux demandes attendent un oui ou un non" width="100%"></p>

- **Tu choisis quels téléphones voient tout.** Un téléphone relié peut parler à Hermes, et accepter ou refuser une action à la fois. Hermes OS en entier ne s'ouvre que sur ceux que tu autorises, depuis la Garde, sur le PC.
- **Un seul QR code installe l'application et la relie.** Vise l'écran du PC avec l'appareil photo du téléphone, sur le même Wi-Fi. Ensuite, elle marche à la maison comme en 4G, sans compte ni réglage de réseau. Pas d'appareil photo ? Tape un code de huit caractères. Si ton réseau bloque la liaison directe, les échanges passent par un relais public qui ne voit que des données chiffrées. [Tailscale](https://tailscale.com) marche aussi, si tu l'utilises déjà.
- **Le travail reste sur le PC.** Ni modèle ni base de données sur le téléphone. PC éteint, l'application garde ce que tu écris et le lui donne à son retour.
- **Tu peux couper un téléphone** depuis le PC à tout moment. Celui qui ne sert plus perd son accès au bout de 90 jours.

Android 10 ou plus récent. L'application est en train d'être terminée : son fichier n'est pas encore dans ce dépôt, il faut pour l'instant la construire depuis `android/`.

<sub>Montages de vrais écrans, avec des données inventées.</sub>

## Mesuré, pas promis

Un seul PC, acheté pour jouer : Radeon RX 6800 (16 Go), Core i5-13500, 32 Go de RAM. Chaque chiffre vient d'un essai sur cette machine. La méthode
et les échecs sont dans [docs/MODELES.md](docs/MODELES.md) et [CHANGELOG.md](CHANGELOG.md).

| Ce qui a été mesuré | Résultat |
|---|---|
| Un modèle de 27 milliards de paramètres, fenêtre de 196 608 jetons, entièrement sur la carte de 16 Go | écrit du code à **109 jetons/s**, lit à 434 |
| Un modèle de 35 milliards, fenêtre de 524 288 jetons, partagé entre la carte et la RAM | **76 à 104 jetons/s**, retrouve l'information cachée à 5 profondeurs sur 5 |
| 30 questions du quotidien, posées trois fois à l'assistant complet | **93 %** de réponses justes (88 % avant la refonte de son harnais) |
| 59 phrases dites à voix haute : chacune est-elle partie au bon endroit ? | **58** oui |
| La voix : de la fin de ta phrase à ses premiers mots | **1,5 à 1,7 s** |

Et ce qui est lent : avant son premier mot écrit, l'agent du chat lit environ 22 000 jetons d'outils et de notes. Compte 10 à 20 secondes pour la première réponse, jusqu'à une minute si le modèle doit d'abord se charger. Ensuite, une question simple reçoit son premier mot en 2 à 3 secondes ; une dizaine de secondes ou plus s'il faut un outil.

## Les modèles utilisés

Voici les modèles qui tiennent chaque rôle sur ce même PC. Tu peux tous les changer dans l'Arsenal. Les vitesses sont en jetons par seconde :
« lit », c'est la vitesse à laquelle le modèle avale ton texte et tes fichiers ; « écrit », celle à laquelle il répond. Un jeton fait un peu moins d'un mot.

| Rôle | Modèle | Fenêtre | Mémoire | Lit | Écrit |
|---|---|---:|---|---:|---:|
| **Chat**, proposé pour une carte de 16 Go | Ternary Bonsai 2.5 27B | 196 608 | 11,9 Go, tout sur la carte | 434 | 109 code, 57 prose |
| **Chat**, très longues conversations | Swift-Heretic 35B ¹ | 524 288 | 14,8 Go de carte + 17 Go de RAM | 1 421 à 1 584 | 76 à 104 |
| **Voix** : comprend et répond | Ternary Bonsai 2.5 27B | 65 536 | 9,9 Go | non mesuré | 78 code, 56 prose |
| **Voix** : fait le travail en arrière-plan | LFM3 1.7B | 65 536 | 2,5 Go | 2 287 | environ 150 |
| **Atelier** : construit | Mistral 5 Nano (NemoChonk 95B Compact) | 262 144 | 14,3 Go de carte + 16 Go de RAM | 361 à 415 | 38 à 39 |
| **Atelier** : relit le code | Muse Glimmer 1.5 30B | 262 144 | 14,1 Go, tout sur la carte | environ 323 | 45 à 50 code, 31 à 37 prose |
| **Atelier** : regarde les écrans construits | Swift-Heretic 35B, réglage léger ¹ | 262 144 | 14,8 Go de carte + 5,6 Go de RAM | 1 400 à 1 492 | 73 à 91 |

¹ Une variante communautaire de Qwen4 **sans filtre de contenu**. C'est un choix personnel sur ce PC, pas le modèle proposé à l'installation.

<details>
<summary><b>Les réglages exacts</b></summary>

| Modèle | Moteur | Cache (KV) | Accélération | Échantillonnage |
|---|---|---|---|---|
| Ternary Bonsai 2.5 27B (Q2_0) | llama.cpp | q4_0 | MTP + ngram-mod | température 1,0, top_p 0,95, top_k 20 (0,7 / 0,8 / 20 sans réflexion ; température 0,7 pour la voix) |
| Swift-Heretic 35B | Strata, experts en RAM | q4_0 | MTP (`--spec 4`) | température 1,0, top_p 0,95, top_k 20 |
| LFM3 1.7B (Q8_0) | llama.cpp, `-ub 32` | q4_0 | aucune | température 0,1, top_k 50, répétition 1,1 |
| Mistral 5 Nano | Strata, experts en RAM | q8_0 | aucune | température 1,0, top_p 1,0, min_p 0,005, effort élevé |
| Muse Glimmer 1.5 30B (IQ3_S) | llama.cpp | q4_0 | brouillon DFlash + ngram-mod | température 1,0, top_p 0,95, top_k 64 |

</details>

Autour d'eux, de petits modèles font le reste : faster-whisper small écoute et Pocket TTS parle, tous deux sur le processeur, LFM3-Omni 2B regarde
les images pour la voix, et granite-embedding-r2 311M cherche dans tes notes par le sens.

Un seul gros modèle tient la carte à la fois : quand l'Atelier démarre, le modèle du chat lui laisse la place.

## Comment ça marche

<p align="center"><img src="docs/images/fonctionnement.svg" alt="Tu demandes. Hermes Agent prévoit et choisit ses outils. Un modèle local écrit sur ta carte. Aegis retient ce qui est risqué jusqu'à ton accord. Le disque est comparé avant et après, et tu peux revenir en arrière." width="100%"></p>

- **[Hermes Agent](https://github.com/NousResearch/hermes-agent)**, de Nous Research, est le cerveau. Il réfléchit et choisit ses outils. Hermes OS ne décide jamais à sa place : un test échoue si du code s'y essaie.
- **Hermes OS** est tout ce qu'il y a autour : modèles, espace de travail, sécurité, mémoire, contrôles, écran.
- **[llama.cpp](https://github.com/ggml-org/llama.cpp)** et Strata font tourner les modèles. Un seul gros modèle tient la carte à la fois, et rien ne se charge sans réservation.
- **Son terminal est un conteneur** sans privilèges, dont le réseau passe par une liste d'adresses permises.

[ARCHITECTURE.md](ARCHITECTURE.md) donne la vue complète, et [docs/SECURITE.md](docs/SECURITE.md) dit ce qui est protégé et ce qui reste ouvert.


## Installer

**Linux** (Ubuntu, Debian, Fedora, openSUSE, Arch, et [Omarchy](https://omarchy.org), où il est né). Télécharge ce dépôt (Code, puis Download
ZIP) et décompresse-le là où tu veux le garder, ou clone-le. Ouvre un terminal dans ce dossier (dans la plupart des gestionnaires de fichiers : clic droit
dans le dossier, puis « Ouvrir dans un terminal ») et lance :

```bash
./install.sh
```

Il liste d'abord les outils qui manquent à ton système (Git, Node.js, Docker, le pilote graphique…), dit à quoi chacun sert, et les installe si tu
es d'accord. Ton système demande lui-même ton mot de passe. `./install.sh --a-blanc` montre seulement ce qui serait fait.

Hermes OS reste dans ce dossier : ne l'efface pas et ne le déplace pas ensuite.

Sous Omarchy, lance plutôt `./packaging/omarchy/bootstrap.sh` : il suit aussi ton thème et ajoute l'entrée au menu. Pour voir d'abord ce qui
manque : `python3 -m installer verifier`.

**Windows 10 et 11** : télécharge l'installateur depuis la page [Releases](../../releases). Aucun terminal à ouvrir. Il apporte ce qu'il lui faut, et installe
d'abord WSL et Docker Desktop s'ils manquent : Windows demande ton accord une fois, puis un redémarrage.

Ou en une ligne dans PowerShell, sans page à cliquer. Elle reçoit le même installateur, vérifie son empreinte et le lance :

```powershell
irm https://raw.githubusercontent.com/hermes-os-app/hermes-os/main/install.ps1 | iex
```

Le premier écran regarde ta carte graphique et propose les modèles qui y tiennent, avec leur taille et leur licence. Rien ne se télécharge sans
ton accord.

| Carte graphique | Modèle proposé d'abord |
|---|---|
| 8 Go | un 35 milliards partagé avec 32 Go de RAM, ou un 27 milliards avec 16 Go (lent : environ 10 jetons/s) |
| 12 à 16 Go | le même, ou un 27 milliards entièrement sur la carte, jusqu'à 196 000 jetons de fenêtre |
| 24 à 32 Go | le 35 milliards dans des versions plus fines |
| 48 Go et plus | un 95 milliards |

Sans carte graphique, le chat marche avec un petit modèle, mais l'Atelier, qui construit des applications, n'est pas disponible.

Vraiment essayés à ce jour : une RX 6800 sous Linux et sous Windows, et une RTX 3060 Ti sous Windows. Les autres tailles sont choisies par calcul, et plusieurs
cartes ensemble n'ont pas été essayées. [Dis-nous comment va la tienne](../../issues), en bien ou en mal. macOS est prévu.

Ensuite, « Hermes OS » s'ouvre depuis le menu des applications et démarre avec ta session. Si rien ne s'ouvre, la marche à suivre est dans
[docs/EXPLOITATION.md](docs/EXPLOITATION.md), partie « Dépannage ».

## Est-ce pour toi ?

**Oui**, si tu veux un assistant qui touche à de vrais fichiers, sur ta machine, et que tu veux voir les preuves.

**Pas encore**, si tu cherches seulement une fenêtre de discussion pour des modèles locaux. [LM Studio](https://lmstudio.ai),
[Ollama](https://ollama.com), [Open WebUI](https://github.com/open-webui/open-webui) et [Jan](https://github.com/janhq/jan) sont plus simples, et
bons. Hermes OS est aussi fait pour une personne et un PC : ce n'est pas un serveur d'équipe.

Un modèle local se trompe. C'est la raison des contrôles, ils ne sont pas là pour le cacher.

## Où lire quoi

| Pour… | Lis |
|---|---|
| utiliser l'application | [docs/UTILISATION.md](docs/UTILISATION.md) |
| installer, mettre à jour, réparer, sauvegarder | [docs/EXPLOITATION.md](docs/EXPLOITATION.md) |
| savoir quels modèles, et pourquoi | [docs/MODELES.md](docs/MODELES.md) |
| faire des images et des films | [docs/STUDIO.md](docs/STUDIO.md) |
| relier Telegram, Obsidian, ton agenda, ton téléphone | [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) |
| voir ce qui est fait et ce qui vient | [ROADMAP.md](ROADMAP.md) |
| savoir ce qui a changé, et pourquoi | [CHANGELOG.md](CHANGELOG.md) |

**Contribuer** : [CONTRIBUTING.md](CONTRIBUTING.md), puis `CLAUDE.md` (ce qui a coûté du temps de débogage). **Signaler une faille** :
[SECURITY.md](SECURITY.md). 

**Licence** : Hermes OS est un logiciel libre, sous [AGPL-3.0](LICENSE). Tu peux l'utiliser, le modifier et le partager. Si tu distribues une
version modifiée, ou si tu la proposes à d'autres par le réseau, tu dois en partager le code sous la même licence. Code et polices repris
d'autres projets : [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt). Chaque composant et chaque modèle : [docs/LICENCES.md](docs/LICENCES.md).
Deux limites à connaître : MiniMax H3, un des modèles vidéo, n'est pas autorisé dans l'Union européenne (LTX 2.5 le remplace), et le mot
d'éveil fourni est réservé à un usage non commercial.
