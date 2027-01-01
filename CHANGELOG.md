
## Les jauges de Windows vont aussi vite que celles de Linux, watts compris (2027-01-01)

Signalé par l'opérateur : sous Windows, les barres VRAM, RAM et GPU défilaient au ralenti et la case « Watts » restait vide.

- **Une mise à jour toutes les 0,6 s au lieu de 11,6 s**, mesurée sur une RX 6800 avec le même essai, avant et après. Chaque relevé ouvrait plusieurs
  PowerShell de 3 à 4 s, l'un après l'autre, tant que Hermes OS restait ouvert. Les mêmes compteurs se lisent maintenant dans `pdh.dll`, en 0,4 ms : même
  occupation que PowerShell à l'instant près, donc rien ne change pour l'admission. PowerShell reste le repli.
- **Les watts d'une carte AMD** viennent de son pilote, dans la lecture qui donnait déjà la température : 14 W au repos. Le code ne connaissait que le capteur
  de Linux. Comme là-bas, c'est la puce, pas la carte entière.
- **NVIDIA sous Windows : simulé, pas démontré.** `nvidia-smi` donnait déjà les watts dans le code ; un test le tient, aucune carte ne l'a confirmé ici. La
  puissance du processeur reste absente : Windows ne la donne pas sans pilote ajouté.

## La suite de tests repart sur GitHub (2027-01-01)

Sur GitHub, les tests du backend s'arrêtaient avant le premier : trois lignes s'écrivaient d'une façon que Python n'accepte que depuis la 3.12 (une barre
oblique inverse ou les mêmes guillemets dans l'accolade d'une f-string), et la CI tourne en 3.11. En 3.13, rien ne se voyait. Les trois sont réécrites sans
changer ce qu'elles rendent (`mini.py`, `essai.py`, `bureau_windows.py`). Une CI rouge à chaque envoi ne prévenait plus de rien.

Amendé le même jour : la suite allait au bout, et douze tests y tombaient (12 675 verts). Aucun ne montrait un défaut. Ils s'appuyaient sans le dire sur ce qui
est installé chez l'opérateur : modèles téléchargés, bibliothèque de skills, détecteur de parole, earshot. Chacun pose maintenant son décor, sans une
vérification en moins : le défaut qu'il garde, remis exprès dans le code, le fait toujours rougir.

## L'installeur Windows va au bout du premier coup (2027-01-01)

Installé trois fois de suite sur un Windows 11 allégé avec une Radeon RX 6800, tout effacé entre deux passes. La troisième, entièrement à la souris, est
allée au bout en 8 minutes ; après le redémarrage, les 14 éléments de la formule complète ont réussi leur essai, mission de l'agent comprise, sans
intervention. C'est un seul PC : les autres cartes restent à essayer.

- **WSL se dit prêt dès qu'il est posé, mais Docker ne démarre qu'après le redémarrage.** Il était lancé quand même, attendu cinq minutes, puis abandonné sans
  être repris. Hermes OS attend maintenant le redémarrage, même là où Hyper-V servait déjà et où la machine virtuelle paraît prête.
- **Ouvert depuis PowerShell 7, l'installeur léguait ses dossiers de modules au PowerShell de Windows**, qui n'y trouvait plus `Get-FileHash` ni
  `Get-AuthenticodeSignature` : ni Docker ni Hermes Agent ne s'installaient. La variable s'efface à chaque porte d'entrée.
- **`next start` réinstallait TypeScript et 300 paquets chez l'utilisateur**, pour lire `next.config.ts` : sans réseau, le cockpit ne s'ouvrait pas. La
  configuration passe en JavaScript (`next.config.mjs`), que Next lit sans rien ajouter.
- **Un fichier resté d'une version d'avant faisait reconstruire le cockpit** avec des outils que le paquet ne livre pas. L'installeur vide ces dossiers avant de
  poser les siens. Précaution : la panne n'a pas été vue.
- **La première ouverture figeait la page 25 secondes**, le temps que la carte compile les effets de la figure. Ils se compilent à part, la page reste libre et la
  figure arrive quand ils sont prêts.
- **Sans Edge ni Chrome, Hermes OS s'ouvrait en simple onglet.** Brave lui donne aussi sa fenêtre, que la désinstallation sait fermer.

## Des voix au choix, le vrai logo et Windows en une ligne (2027-01-01)

- **Un catalogue de voix dans l'onglet Voix.** Une installation neuve n'avait qu'une ou deux voix, dans la seule langue du PC. Kyutai en publie 27 par langue,
  prêtes et sans compte (4 à 8 Mo). 24 sont proposées, à écouter avant de les ajouter : l'écoute passe par la vraie voix dans la langue choisie, car presque
  toutes sont nées en anglais et c'est l'accent que l'on juge. Trois manquent : Kyutai ne dit pas leur licence. Deux interdisent l'usage commercial, et le disent.
- **L'autre langue s'ajoute du même écran** (0,2 Go) ; il fallait réinstaller la voix.
- **L'installeur, le bureau et le menu portaient encore l'ancien « H » dans un hexagone.** Ils prennent le logo choisi pour l'application. À 16 et 24 pixels le
  visage devient une tache : il reste le O et le S.
- **Windows s'installe aussi en une ligne de PowerShell.** Elle reçoit le même `.exe`, compare son empreinte à celle publiée, puis le lance sans page à cliquer. Un
  second chemin aurait eu ses propres pannes. L'installeur silencieux ne posait ni WSL ni Docker, pensé pour les mises à jour : depuis le terminal, il les pose.
- **Essayé dans un Windows 11 neuf, ce qui a montré cinq défauts d'écran.** L'erreur du catalogue s'affichait sous 24 voix, hors de l'écran : elle passe
  au-dessus. « Préparation… » élargissait le bouton et le clic suivant sur « Ajouter » tombait à côté. « Pocket TTS n'est pas installé » se lisait sous une
  voix Pocket TTS qui parlait : il s'agit du moteur des voix créées, et c'est écrit. Le débit mesuré s'écrivait « 66.4 » en français.
  À la première ouverture, le pied de page disait en rouge « Connexion au serveur perdue » : le serveur démarrait, et c'est ce qu'il dit.


## « , et 7 autres commandes » restait en français (2027-01-01)

- **Une étape du chat réunit les commandes qui se suivent, et sa fin ne se traduisait pas** : « ls -la, et 7 autres commandes » dans une interface
  anglaise. Le traducteur lit un texte entier, et celui-ci collait la commande, qui ne se traduit jamais, à la phrase, qui se traduit. Ce sont
  maintenant deux textes. Vu en filmant la démonstration anglaise.

## Un Ubuntu neuf, avec son bureau (2027-01-01)

Les essais Linux du 31 décembre tournaient dans des conteneurs : ni bureau, ni navigateur, ni redémarrage. Refait dans une machine virtuelle, sur
l'Ubuntu 26.04.1 que télécharge un nouvel utilisateur, avec le zip de GitHub et les gestes de la page d'accueil. L'installation allait au bout en quatre
minutes et personne n'aurait pu ouvrir Hermes OS.

- **« Hermes OS » n'était pas dans le menu des applications.** Le raccourci nommait `hermes-os-session` sans son dossier. Ubuntu n'ajoute
  `~/.local/bin` à la session qu'à la connexion suivante, et GNOME cache un raccourci dont il ne trouve pas le programme : la recherche partait sur le web.
  Le raccourci nomme son programme et son logo en entier. Le logo manquait aussi : c'était celui de l'application de Hermes Agent.
- **Le clic n'ouvrait rien avec Firefox.** Le lanceur ne connaissait que la famille de Chromium. Sans elle, il ouvre un onglet du navigateur par défaut, et
  les services restent : la fermeture d'un onglet ne se voit pas. Une page demandée à la voix suit la même règle.
- **Hermes OS s'ouvre à la fin de l'installation**, quand quelqu'un est devant l'écran.
- **Entrée annulait l'installation.** Après « Les installer maintenant ? [O/n] », « Installer Hermes OS ici ? » valait non.
- **Le terminal parlait à un développeur** : une alerte avec des lignes à compiler pour un moteur que Hermes OS pose seul, la liste des rôles sans modèle,
  quinze alertes à la fin. Il dit maintenant « ENSUITE » pour ce qui vient après, et n'affiche à la fin que les échecs.
- **Hermes Agent n'était proposé nulle part après « Commencer léger »**, même sur un PC capable du grand modèle. L'accueil le propose, avec son bac à sable.
- **Sans carte graphique, « Essentiel » recevait 6 Go d'agent et d'atelier qui ne pouvaient rien faire** : Hermes Agent refuse un modèle sous 64 000
  jetons de contexte, le petit modèle en sert 16 000 (0 mission sur 3, arrêtées en deux secondes). L'écran dit que l'Atelier demande une carte, et ne les
  télécharge plus. Servi en 64 000 jetons dans la même machine, le petit modèle a réussi 3 missions sur 3 (79 s, puis 15 s) : l'agent, Docker et son
  atelier marchent donc sur un Ubuntu neuf. Ce n'est qu'un fichier à écrire, et rien n'est changé à son réglage.
- **La recherche par le sens, le résumé et le classement ne répondaient jamais sur un Linux neuf.** Leurs modèles arrivaient, et rien n'ouvrait leur port :
  seul un préréglage choisi à la main le faisait, comme sur la machine de l'opérateur. L'installation ouvre la socket de chaque petit modèle, et la ferme
  avant de le retirer.
- **La voix s'affichait « en échec » une fois sur huit alors qu'elle marchait** : elle change un peu à chaque lecture, et Whisper entendait « le célèbre »
  pour « le ciel est bleu ». L'essai recommence jusqu'à trois fois ; une voix cassée rate les trois.
- **Le terminal dit de garder le dossier** : le zip s'ouvre dans « Téléchargements », que l'on vide un jour, et tout Hermes OS y vit.
- **Trois phrases de l'accueil** : « la tienne en a 0 » sur un PC sans carte, « déjà installé » pendant que ça arrivait, et « Régler » pour une attente qui
  se résout seule.
- **« Tokyo. Autre ?</think>Tokyo. »** : la première réponse du petit modèle. Le nettoyage existait pour les résumés seulement ; le client du chat l'a aussi.
- **Second passage, sur un Ubuntu remis à neuf avec ces corrections** : 2 min 30 du premier « Entrée » à Hermes OS ouvert dans Firefox, sans autre geste que
  le mot de passe du système ; l'icône et son logo dans le menu ; après un redémarrage, tout repart seul et chaque composant a passé son essai. Non
  essayé : une vraie carte graphique sous un Linux neuf, le Studio, et l'installation entière sur une autre famille de Linux.

## Les images d'exemple ont une licence relevée (2027-01-01)

- **Les six images du phare, sur la page d'accueil, viennent de Ray Artshoot, et son auteur ne permet pas de vendre les images produites.** La recette
  enregistrée dans les fichiers l'a confirmé. Le projet est gratuit et ne les vend pas : elles restent, et `docs/LICENCES.md` dit qu'elles ne sont pas
  à revendre. Pour des images destinées à la vente, Krea Noct le permet.

## L'écran de voix du téléphone parle anglais (2027-01-01)

- **Hermes OS était en anglais et son écran de voix en français, dans la même vidéo.** L'application prend la langue choisie dans Hermes OS si elle est
  connue, sinon celle du téléphone. Le traducteur est celui de l'interface, transpilé comme la palette et les noms (`build:mobile-partage`), avec les
  seules phrases du téléphone : 18 Ko au lieu de 500, chargés seulement en anglais.
- **Ce que l'opérateur et Hermes disent ne se traduit pas.** Trois comparaisons relisaient leur propre texte dans la page ; traduit, il n'était plus
  jamais égal (le bouton du micro se redessinait sans fin, la voix simple gardait « Touche pour parler »). L'état se retient, il ne se relit plus.
- **« Hermes Hermes Eyes regarde l'image… »**, dans les deux langues : cette activité portait déjà son sujet.
- Reste en français : la voix elle-même, les notifications et les textes propres à l'application Android.

## Ranger un fichier n'est plus « le supprimer » (2027-01-01)

- **Douze factures rangées dans des dossiers par mois s'affichaient « 12 fichiers créés, 12 fichiers supprimés ».** Rien n'était perdu, mais la ligne
  disait le contraire. Un fichier retrouvé ailleurs avec exactement le même contenu se dit maintenant « déplacé », dans la preuve du tour comme dans la
  liste des fichiers de la conversation. S'il a changé en route, il reste compté supprimé d'un côté et créé de l'autre : la ligne ne suppose rien.

## Installer une dépendance a son nom dans la Garde (2027-01-01)

- **« L'agent : acquisition dependances pdf-lib » devient « L'agent : installer pdf-lib »** : c'était le geste le plus courant resté sans nom, en français
  comme en anglais. Vu en tournant la démonstration.

## « I checked the folder » passait sans avertissement (2027-01-01)

- **La ligne « aucun outil n'a tourné » n'existait qu'en français.** En tournant la démonstration anglaise, l'agent a répondu « I checked the folder,
  everything is in order. » sans rien ouvrir, et rien ne s'est affiché : les trois règles de `preuve_des_dires.py` (vérification annoncée, action
  promise, réussite malgré un échec) ne lisaient que des phrases françaises. Elles lisent maintenant les deux langues. « I'll create it once you
  confirm » et « This can be checked with… » ne déclenchent rien.
- **Le résumé des étapes restait en français dans l'interface anglaise** (« 6 commandes, 5 dossiers parcourus ») : un seul mot sans traduction
  suffisait à laisser toute la liste. « 12 fichiers deleted » devient « 12 files deleted ». L'avertissement n'ouvre plus par « pour fermer par ".
- **Chaque écran filmé a été relu mot à mot** : « 9 repas to choose », « verification contredite », « Pass in shot mode » et une dizaine d'autres sont
  traduits, et `restes-anglais.test.ts` les garde. Reste une limite de fond, non corrigée : les prix des courses ne reconnaissent que des articles
  nommés en français, dans des enseignes françaises. En anglais, la page affiche « without a price ».

## Les outils nécessaires sont posés avant Hermes OS (2026-12-31)

- **Un PC neuf n'a pas ce qu'il faut, et l'installeur le disait un outil à la fois.** `./install.sh` (Linux) liste ce qui manque et à quoi ça sert,
  demande une fois, installe, puis lance l'installeur. `sudo` demande le mot de passe lui-même. Le contrat « Hermes OS ne lance jamais `sudo` » est
  remplacé, à la demande de l'opérateur : il ne le lance qu'après avoir montré la liste et reçu l'accord.
- **Essayé sur des systèmes nus** : Ubuntu 22.04 et 24.04, Debian 12, Fedora, Arch, openSUSE Leap et Tumbleweed. Deux échecs futurs trouvés au passage :
  nos bibliothèques n'existent pas pour Python 3.15 (Fedora), ni la voix et Decide pour 3.11 (Debian 12). Hors de 3.12 à 3.14, ou avec un Node trop
  ancien (Ubuntu 22.04), la version officielle se pose dans le dossier de Hermes OS, vérifiée par son empreinte ; le système n'est pas touché.
- **Docker répond sans attendre un redémarrage** : le groupe ne vaut qu'à la session suivante, un droit posé sur la prise couvre l'intervalle.
- **Windows** : le paquet contenait déjà Python, Node, Git et Visual C++. WSL et Docker Desktop restaient à la charge de l'utilisateur ; `outils.ps1` les
  pose avant la copie, en une seule demande de Windows, signature de Docker vérifiée. Après le redémarrage, l'installation reprend seule.
- **La fenêtre du `.exe` disait encore « préparé pour une carte NVIDIA RTX de 8 Go », et 24 Go de mémoire.** Vu par l'opérateur. Hermes OS servait déjà AMD
  et Intel et se contentait de 16 Go : seule la fenêtre l'ignorait. Elle lit maintenant la marque et la mémoire de la carte, et `test_paquet_windows.py`
  compare ses seuils à ceux de `principal.choisir` sur 112 couples carte et mémoire. Le Studio s'y propose aussi aux Radeon RX 6000 et suivantes.
- **Un pilote qui manque n'est plus le problème de l'utilisateur.** Sous Windows, `outils.ps1` le demande à Windows Update, qui sert les trois marques, et la
  page du fabricant s'ouvre s'il n'a rien. Sous Ubuntu, `ubuntu-drivers` ; ailleurs, la page de la distribution : une erreur y laisse un PC sans écran.
  Et un pilote arrivé après coup change le moteur : celui du processeur restait en place, la carte ne servait jamais.
- **Vulkan reste le moteur des Radeon, mesuré contre ROCm** (RX 6800, archives officielles b13368, `llama-bench`) : LFM3 187 contre 163 jetons/s en écriture,
  5355 contre 6965 en lecture ; Bonsai 27B 43,2 contre 40,0, et 374 contre 445. ROCm lit 19 à 30 % plus vite, Vulkan écrit 8 à 15 % plus vite, pèse
  29 Mo au lieu de 448 et ne demande que le pilote. CUDA pour NVIDIA et le ROCm du Studio viennent déjà avec leurs moteurs.
- **« 10 Go libres suffisent » était faux.** Mesuré sur un Windows neuf : programme 2 Go, Hermes Agent 10, WSL et Docker 10, petit modèle et voix 3. La
  fenêtre demande 25 Go pour commencer léger, 65 et 75 pour les formules suivantes.
- **Essayé en machine virtuelle** : WSL et Docker posés en 4 minutes, un conteneur lancé après le redémarrage, sans compte Docker. La voie de
  Windows Update a cherché, téléchargé et posé une vraie mise à jour ; aucun pilote n'existe pour une carte virtuelle, donc aucun n'a été posé.
- **Lancé depuis le `.exe`, `outils.ps1` échouait sur WSL et Docker, et rien ne le disait.** L'installeur est un programme 32 bits, son PowerShell aussi :
  Windows y cache `wsl.exe`, `nvidia-smi.exe` et le dossier de Docker. Lancés à la main, les mêmes scripts passaient. Trouvé en installant à la souris, avec
  la demande d'accord de Windows. Les deux scripts se relancent en 64 bits, et la dernière page dit ce qui manque ou demande de redémarrer.
- **La barre restait immobile cinq à dix minutes** pendant la pose de Hermes Agent, de quoi faire fermer la fenêtre. Elle avance avec le temps, et la durée
  écoulée s'affiche.
- **Refait de zéro avec les vrais téléchargements** (Ubuntu 24.04 sans git, curl, Python, Node ni Docker) : outils et Hermes OS en 2 min 18, Docker prêt en
  11 s, le modèle principal choisi pour la carte (Qwen4 35B compact) prêt en 11 min à 78 jetons/s, Hermes Agent et une vraie mission en 3 min 26, fichier
  vérifié sur le disque.
- **Trois restes trouvés par cet essai.** « Installé » s'affichait avant que Hermes OS réponde, et le premier clic recevait une erreur : `install.sh` attend
  la réponse. La voix, le tri des résultats et l'OCR, jamais demandés, comptaient quatre échecs au diagnostic : ce sont des alertes tant qu'aucun préréglage
  n'est choisi. « Code » s'écrit pareil en anglais, et cette égalité laissait en français toute la liste des rôles d'un modèle.
- **Le redémarrage de Windows, essayé à la souris (2027-01-01).** Hermes OS s'ouvre en moins de 10 s, les téléchargements reprennent seuls, Docker répond,
  LFM3 donne sa réponse en 7,7 s sans carte graphique. Quatre défauts ne se voyaient que là :
  - Windows couvrait Hermes OS d'une page « Bienvenue dans WSL » au premier lancement de Docker. L'installeur la déclare vue.
  - L'image de l'agent pouvait être refusée dans les minutes qui suivent le démarrage (« error getting credentials ») : Docker interroge le coffre
    d'identifiants de Windows, pas encore prêt, pour une image publique. Le second essai se passe de ce coffre.
  - L'essai de nuit affichait « Réponse prête : après 2 min de travail » à quelqu'un qui n'avait rien demandé. Il ne s'annonce plus.
  - Il lançait aussi un travail de l'Atelier sur un PC dont aucun modèle ne mène un travail, LFM3 offrant 16 384 jetons pour 65 536 voulus. Il le passe.
- **Refait de zéro avec 10 Go de mémoire** : 22 minutes du double-clic au redémarrage demandé, plus de page WSL, Docker prêt 2 min 17 après le démarrage,
  image de l'agent et conteneur vérifiés. Hermes Agent y a ouvert sa session et écrit un fichier, relu sur le disque (`essai_agent.py`, faux modèle).
  Aucun modèle capable d'une vraie mission ne tient dans cette machine sans carte graphique.
- **Un second double-clic ouvrait deux installations.** Windows analyse le fichier une trentaine de secondes avant la première fenêtre, le temps qu'on
  croie s'être trompé. Une seule installation tourne désormais à la fois.
- **L'Atelier acceptait un travail sur un PC sans modèle principal**, le préparait cinq minutes, puis essayait des modèles absents du disque. Il le
  refuse à la demande et dit où regarder.
- **Un refus du serveur s'affichait en brut** : sur la machine Windows d'essai, l'Atelier écrivait « 400 Bad Request: {"detail":… » autour de sa phrase.
  Chaque écran nettoyait ce texte à sa façon, ou pas du tout. Le client commun rend maintenant la phrase seule et garde le code à part (`ErreurApi.statut`) :
  les cinq écrans qui lisaient « 409 » ou « 403 » dans le texte lisent ce champ. La phrase seule se traduit aussi en anglais, ce que le texte brut empêchait.
- **Whisper, déjà installé, restait dans la liste à installer** tant que son essai attendait la voix. Ce qui est sur le disque n'y figure plus.
- **La page « Licences » ne citait Docker qu'à partir de la formule « Essentiel »**, alors qu'il est posé avec toutes, conditions acceptées. Il y figure toujours.
- **« Qwen 35 Md » s'écrit « Qwen 35B » en anglais**, et « 35 Md » seul devenait « 35 GB ». Vu au tournage de la vidéo anglaise.

## Windows en anglais, et Hermes OS essayé avec LFM3 sur un Linux neuf (2026-12-31)

- **L'installation sous Windows parle la langue choisie dans la fenêtre du `.exe`** : étapes, journal, réparation, moteur, Studio, Docker, Qwen4. Ce que
  Hermes OS relance lui-même continue d'écrire en français, parce que son écran traduit selon son lecteur (`HERMES_LANGUE=fr` dans
  `installation/commandes.py`). L'écran « État de l'installation » et la mise à jour sous Windows gardaient une soixantaine de phrases françaises :
  traduites, et `test_installeur_anglais.py` refuse les suivantes.
- **Essayé sur un Ubuntu 24.04 neuf (podman), avec LFM3-1.7B seul** : moteur posé tout seul, chat juste sur le processeur (premier mot 21 s puis 0,4 s,
  28 jetons/s), image Docker de l'agent, et une vraie mission sur la carte par Vulkan : fichier écrit 2 fois sur 3. Les sept écrans s'ouvrent sans erreur.
- **Trois défauts que seul cet essai montrait.** Le modèle de base partage son fichier avec « Résumé » : déjà là, il se disait prêt sans être donné au
  chat, qui réclamait Bonsai. « Lance Docker » s'affichait aussi sans Docker installé : chaque cas a maintenant sa commande. Et le diagnostic comptait
  dix-huit échecs sur une installation légère qui marchait : une ligne dit combien de rôles attendent le modèle principal.
- Pas essayé : le `.exe` en anglais sur un vrai Windows, une carte NVIDIA sous Linux, et les grands modèles sur ce Linux neuf.

## L'installeur parle aussi anglais (2026-12-31)

- **La page GitHub anglaise menait à un terminal tout en français.** L'installeur, son diagnostic et les deux scripts qu'il lance suivent la langue du
  PC : le français s'il est en français, l'anglais sinon ; `HERMES_LANGUE` tranche. Un PC sans langue (`C.UTF-8`, celui d'un Ubuntu
  minimal ou de WSL) passait pour français, voix installée comprise : il compte maintenant pour anglais. La traduction se fait à l'affichage, dans
  `installer/langue.py`, et le code garde ses phrases.
- **Les commandes ont un nom anglais** (`install`, `check`, `models`…) et les anciennes restent. `test_installeur_anglais.py` relit le code et refuse une
  phrase sans sa traduction ; il en a trouvé quatre le premier jour.

## La Garde disait « The agent: supprimer duplicates » en anglais (2026-12-31)

- **Le geste d'une demande restait en français dans l'interface anglaise** : « L'agent : supprimer {} » est composé à partir du nom du geste, et aucune des
  phrases ainsi formées n'avait de traduction. La capture livrée quelques heures plus tôt sur la page d'accueil le montrait. Les 80 phrases possibles
  sont traduites, et la capture reprise.
- Un test compose chaque geste de `GESTES` et refuse celui qui n'a pas sa phrase anglaise : un nouveau geste ne pourra plus arriver à moitié traduit.

## Les images de la page GitHub, à jour de l'écran de voix et de la Garde (2026-12-31)

- **La Garde en anglais disait encore l'ancien texte** (« waiting needs your decision », « passent without you ») sur la capture de la page
  d'accueil, alors que le code était corrigé : reprise. En la relisant, un reste : « 10 on 32 without you » devient « 10 of 32 without you ».
- **Le téléphone montre l'écran de voix d'aujourd'hui**, avec sa couronne de braises et ses cinq boutons.
- **Les captures se prennent aussi en français** (`prive/vitrine/`, `LANGUE=fr`), pour le futur site de présentation. La fausse demande d'exemple
  portait une catégorie qui n'existe pas (`delete_file`) et s'affichait à moitié traduite : elle prend le vrai nom, `file_delete`.

## L'installation rejouée sur un Linux neuf (2026-12-31)

Essai dans un Ubuntu 24.04 jetable (Podman, systemd, une personne qui suit les commandes affichées). Hermes OS s'installe, s'ouvre par son lanceur et
répond ; deux défauts attendaient tout nouvel utilisateur.

- **Hermes Agent ne s'installait pas.** Son script prend un clone partiel puis demande tous les fichiers d'un coup ; git envoie cette demande par morceaux
  et GitHub la coupe (HTTP 408 après 51 s, à chaque essai avec git 2.43). `http.postBuffer` à 50 Mo la fait partir d'un bloc : 11 s. Le réglage vaut pour
  l'installation, ses mises à jour et la commande que l'installeur affiche.
- **Un refus passager de GitHub (429) arrêtait tout au premier clic**, sans nouvel essai. Il est redemandé trois fois, et l'échec dit quoi faire.
- **Un navigateur en anglais ouvrait une interface en français**, dont le réglage de langue était lui aussi en français. La première ouverture suit
  maintenant la langue du navigateur ; un Hermes OS déjà employé garde la sienne.

## Le dépôt relu comme par un inconnu, avant de l'ouvrir (2026-12-31)

- **Une licence : AGPL-3.0**, choisie par l'opérateur. Sans elle, personne n'avait le droit de réutiliser le code. `THIRD_PARTY_NOTICES.txt` garde les
  mentions que MIT, Apache et l'OFL demandent pour ce qui est recopié ici (three.js, ToolCall-15, OpenJarvis, l'adaptateur ACP, les polices).
- **Bibliothèques avec des failles connues** (base OSV, 920 paquets relevés) : Pillow 13.0.0, urllib3 2.8.1, mcp 1.30.0, aiohttp 3.14.5, certifi, oauthlib,
  filelock, pydantic-settings, requests ; côté page, le PostCSS embarqué par Next (`npm audit` hors développement : 2 vulnérabilités, puis 0) ; côté téléphone,
  `compress` et `sftp`, qui entreront dans la prochaine application. **Restent sans correctif publié** : orjson (tiré par chromadb pour son mode serveur,
  que Hermes OS n'emploie pas) et un défaut d'`ImageMath` dans Pillow, jamais appelé. Les outils de développement (vitest, vite, pytest) n'ont pas bougé.
- **Le serveur écoute sur cette machine d'origine.** `.env.example`, deux réglages et deux scripts disaient `0.0.0.0` ; les lanceurs livrés passaient déjà
  `127.0.0.1`, mais un démarrage à la main pouvait ouvrir le backend au réseau.
- **`mettre-a-jour` dans le terminal prenait `origin/main` chez tout le monde**, quand l'écran attendait une version publiée. Les deux posent désormais la
  même question (`reference_a_suivre`), et un clone en avance sur la dernière version est à jour au lieu d'être refusé.
- **La suite était rouge dans la copie publique** : un test lisait un fichier d'`experiments/`, qui n'est pas livré. Ses libellés sont maintenant écrits dedans.
- **Anglais** : « 2 requests are waiting needs your decision », « passent without you » et la chouette d'Aegis traduite par « Nice ». Les deux premières
  phrases étaient traduites par morceaux ; elles le sont entières.
- Retirés : cinq images d'exemple de Next, deux images que plus rien n'affichait, et le logo de Hermes Agent, remplacé par celui de Hermes OS.

## Les boutons de la voix deviennent des braises, et un seul compte (2026-12-31)

- **Deux pastilles voisines, « 3 » et « 2 », disaient deux fois la même chose** : un travail de l'Atelier qui attend un accord apparaissait par la
  demande d'Aegis et par lui-même. La liste d'attente ne le compte plus qu'une fois, au Foyer et dans le widget aussi ; le bouclier l'écrit en
  toutes lettres, « 3 à décider », et ouvre l'écran où tout ce qu'il compte se voit.
- **La Couronne** : les boutons forment un arc sous la figure, icônes et anneaux dessinés en points comme elle (trois directions maquettées, celle-ci
  retenue par l'opérateur, avec les icônes de la deuxième). Chaque bouton porte son nom. Une seule toile à 24 images par seconde au plus, arrêtée
  sous une feuille ou écran éteint ; sans elle, les icônes au trait restent.
- **Le bouton du micro ne faisait rien hors conversation.** Au centre, il l'ouvre, puis coupe et rend le micro ; son anneau ne remue que lorsque le
  micro est ouvert.

## La page d'accueil nomme les modèles et montre tout Hermes OS sur le téléphone (2026-12-31)

- **La page d'accueil parle de l'application Android et nomme les modèles.** Elle donnait des vitesses sans dire de quel modèle ni de quel réglage elles
  venaient : chaque rôle (chat, voix, Atelier) a maintenant son modèle, sa fenêtre, sa mémoire, sa vitesse de lecture et d'écriture, et ses réglages
  exacts. Ce qui n'est pas mesuré est écrit « non mesuré ». L'application est dite « en train d'être terminée », sans téléchargement promis.
  Elle montre aussi Hermes OS en entier sur le téléphone : ne montrer que les écrans de l'application laissait croire à une version réduite.
- **Trois textes se coupaient au milieu d'un mot sur téléphone** : les boutons de l'accueil du Studio (« Résul / tats »), « Renommer » dans un film, et
  l'heure au centre de l'anneau du Quotidien (« 15:5 / 0 »). Vus en photographiant chaque page pour la page d'accueil ; les dix écrans relus à 412 et
  360 pixels n'en ont plus.
- **Le catalogue de l'Arsenal parcouru en entier depuis l'écran servi**, sur LFM3 déjà présent : essai en 15 s (5 épreuves sur 5, 154 jetons/s,
  2,49 Gio), emploi, réponse dans le chat à 65 536 jetons, retrait, fichier intact. Deux défauts vus là : « Essayer maintenant » laissait « prévu
  cette nuit » à l'écran et le résultat n'arrivait qu'en rechargeant ; l'essai portait le nom du Studio dans la barre d'état. Corrigés.

## Une seule touche pour mettre à jour l'application, et une seule interface (2026-12-31)

- **La première mise à jour échouait, la seconde passait.** Deux causes possibles, reproduites sur téléphone simulé : sans l'autorisation
  d'installer, la touche ouvrait les réglages d'Android et rien ne repartait au retour ; et une coupure pendant les 137 Mo perdait tout, sans nouvel
  essai. Laquelle a joué sur le téléphone de l'opérateur n'est pas prouvé : le PC n'en gardait aucune trace, il note maintenant chaque envoi.
- **Désormais** : la mise à jour repart seule au retour des réglages, reprend à l'octet près après une coupure (PC arrêté six secondes à 46 %,
  installée en une touche), et retente avec la fenêtre d'Android s'il refuse sans rien demander (ce dernier cas n'a pas été vu, seulement prévu).
  Android ferme l'application sans la rouvrir, ce qui ressemblait à un plantage : une notification dit qu'elle est à jour et la rouvre.
- **Le PC lisait les 137 Mo d'un bloc en mémoire** à chaque téléchargement ; il les envoie par morceaux de 256 Ko.
- **L'ancienne console du téléphone est retirée** : cinq onglets écrits avant que Hermes OS entier ne s'ouvre sur un téléphone, jamais tenus à jour
  depuis. Le bouclier, les tâches en cours, les notifications et le widget ouvrent le vrai Hermes OS, sur le bon écran.
- **Un téléphone sans l'accès complet** voit comment l'obtenir et ce qu'il peut déjà trancher ; l'écran s'ouvre seul quand le PC a dit oui.
  « Essayer ce téléphone » et « Désapparier » sont dans les options.

## Installer et relier son téléphone avec un seul QR, ou un code (2026-12-31)

- **Envoyer l'application au téléphone était la dernière étape de spécialiste** : télécharger un fichier sur le PC, puis le faire passer. Le QR de
  « Relier mon téléphone » ouvre maintenant, avec l'appareil photo du téléphone, une page qui l'installe puis la relie. Application déjà là : le
  même QR marche dedans.
- **Sans appareil photo, huit caractères suffisent** : « Taper le code ». La clé d'un PC en fait 64 ; le code en donne une provisoire, que le PC écoute
  tant qu'il vaut. Trouvé en 0,7 à 6 s sur téléphone simulé ; le premier jet en mettait 17, à attendre une annonce déjà faite.
- **Première page de Hermes OS à écouter hors de la machine** : trois fichiers, un chemin tiré au sort, un quart d'heure, une adresse privée
  seulement. Le code n'y passe pas : il reste dans le fragment de l'adresse, que le navigateur n'envoie pas.
- **Limites** : il faut le même Wi-Fi pour l'installation, et un pare-feu Linux bloque la page (l'écran donne la commande). Android avertit deux fois,
  comme pour toute application hors du Play Store : la page le dit d'avance.

## Relier son téléphone sans compte ni réglage (2026-12-31)

- **Tailscale demandait un compte, une installation et une adresse à recopier** : trop pour quelqu'un qui n'est pas du métier. « Relier mon
  téléphone », dans la Garde, affiche un QR ; l'application le scanne et le téléphone est relié, sans rien d'autre à toucher. Tailscale reste
  possible et ne change pas pour qui l'utilise.
- **Essayé d'abord sur le vrai téléphone de l'opérateur**, sans Tailscale : 46 ms aller-retour en 4G, 11 en Wi-Fi, aucun paquet perdu.
- **Le silence après une coupure passe de 6 s à une seconde environ** (téléphone simulé ; 0,1 à 1,2 s sur trois passages). Le protocole espace ses essais pendant le trou, et
  insister n'y changeait rien ; une connexion neuve s'ouvre aussitôt. Un passage direct du Wi-Fi à la 4G coupe de 0,2 à 0,9 s. Pas encore
  remesuré sur un vrai téléphone.
- **Ce que la porte refuse** : tout téléphone jamais appairé, hors des cinq minutes d'un code. Un téléphone retiré est coupé et le dit à l'écran :
  il gardait sinon la page en mémoire. Un lien reçu d'ailleurs demande confirmation, il pourrait mener au PC d'un autre.
- **Trois défauts vus seulement en essayant** : 40 ms ajoutées à chaque paquet par le mandataire local, trente secondes d'attente après un arrêt
  net du PC, et « JARVIS » encore écrit en haut de l'écran du téléphone.
- **Limites** : Android seulement.

## L'application et l'assistant s'appellent Hermes (2026-12-31)

- **« Jarvis » disparaît de tout ce qui se lit ou s'entend** : c'était le nom de l'inspiration, pas celui du projet. L'application Android 1.6
  s'appelle « Hermes OS ». Les noms du code, les adresses et l'identifiant de l'application restent : les changer aurait coûté l'appairage. Les phrases
  qui commencent par l'ancien nom sont toujours comprises.
- **Le mot d'éveil devient « Hermes », et il est mieux entendu** : 19 sur 20 contre 11 sur 20 pour « Jarvis », cinq voix, quatre phrases, avec le modèle
  même du téléphone. Vingt phrases proches (« tu fermes la porte », « des germes partout ») : aucun faux réveil. Voix de synthèse seulement, pas encore
  une vraie voix dans une pièce.
- **« Salut Hermes » ne cherche plus dans les notes**, « Hermes OS » si : le nom de l'assistant est aussi celui d'un projet.
- **Un logo** : le O entoure le visage en nuée, le S le ferme. Trois niveaux de détail selon la taille, une version d'une seule couleur pour les
  notifications (l'ancienne icône y donnait un carré plein).
- **La voix comprend aussi bien** : 58 phrases sur 59 bien aiguillées avec chaque nom, mesurées dans une session ouverte par le service, sur le même
  modèle. La phrase ratée est la même.
- **Un essai polluait les suivants** : celui de l'accueil laissait un prénom fictif dans le carnet commun de la suite, et deux essais de la voix
  échouaient selon l'ordre des fichiers. Il a maintenant son carnet à lui.

## L'Atelier prend le parcours court par défaut, et dit quel modèle a travaillé (2026-12-31)

- **Neuf essais par les deux parcours, mêmes notes** : le court met 40 % de temps en moins (2 h 40 contre 4 h 30, hors l'application Kanban, faussée
  par une RAM prise ailleurs). L'opérateur a préféré le site du complet et l'application du court : les deux restent au choix, le court d'avance, du
  chat comme de l'écran. Un exemple de chaque ne prouve pas une différence de qualité, et aucune règle n'en est tirée.
- **La durée s'affiche sous chaque parcours**, tirée des travaux réussis avec le constructeur d'aujourd'hui ; sous deux exemples, elle est dite inconnue.
- **Un modèle remplacé en route se lit dans le bilan.** Bonsai avait relu une interface à la place du modèle choisi, faute d'essai d'agent, sans que
  rien ne le dise. L'Arsenal signale maintenant un modèle jamais essayé, et ses bancs font passer cet essai aux modèles de vision qui tiennent une étape.
- **Trois défauts relevés pendant les bancs** : `app/routes/taches.py` déclenchait une revue d'interface (372 s pour rien) ; le rapport disait « non
  mesurée » un travail que la porte comptait vérifié ; le journal accusait un rôle de lecture quand les tests du projet étaient déjà rouges.

## Les composants ne se mettent à jour que chez l'auteur (2026-12-31)

- **Une copie Linux annonçait Strata et l'agent à n'importe qui, et les installait.** Une version neuve de l'un ou de l'autre peut casser Hermes OS ;
  seul le `.exe` en était protégé. L'agent, llama.cpp, Strata et Graphify ne se voient et ne s'installent plus que sur le PC qui tient la clé de
  publication. Ailleurs, le serveur refuse aussi l'appel direct, pas seulement le bouton.
- **Les autres suivent les versions publiées, plus `main`** : une étiquette `version-…` posée à la publication. Un simple envoi n'est pas une version.
- **Une version ne part pas avec un composant que l'auteur n'a pas essayé** : les numéros livrés sont comparés à ceux de son PC, et celui de son
  Graphify est inscrit dans la copie. Contrepartie assumée : une faille dans un composant attend la publication suivante.
- **Graphify et Obsidian étaient oubliés** (0.9.112 en place, 0.9.139 publiée). Graphify se pose à part et doit cartographier les mêmes fichiers sans
  rien perdre avant de prendre la place : 545 éléments contre 543 à l'essai réel. Obsidian est seulement annoncé, le système l'installe.
- **Cet essai a trouvé une faille** : Graphify se relance depuis le dossier qu'il cartographie, et y exécutait un fichier portant le nom d'un de ses
  modules. Un projet piégé sortait ainsi du bac à sable. Fermé par `PYTHONSAFEPATH`, avec un essai.

## Un site dont les mots se collent sur téléphone n'est plus livré (2026-12-31)

- **« Une histoirede geste etde paysage »** : le site masquait ses retours à la ligne sur téléphone, sans espace pour les remplacer. Noté 28/28,
  validé par la relecture du code et celle de l'interface ; l'opérateur l'a vu en l'ouvrant. Le contrôle de la page le mesure maintenant et le
  renvoie en réparation, comme un guillemet ou un « ? » rejeté seul à la ligne, trouvé par lui sur le même site. Rejoué sur les deux sites du banc : les deux titres fautifs trouvés, rien sur l'autre site.
- **Le banc notait 12/13 une application qui marchait** : le pare-feu de l'hôte coupait le pont de Docker, et le parcours du navigateur n'ouvrait
  jamais la page. L'application tourne maintenant sans réseau, jointe par une prise locale. Rejugée : 20/20.

## Plusieurs cartes, deux catalogues de modèles, la vidéo LTX 2.5 et une page d'accueil (2026-12-31)

- **Plusieurs cartes graphiques servent ensemble.** Règle reprise d'Ollama : un modèle qui tient sur une carte n'en prend qu'une (la deuxième
  ralentirait), sinon il se partage entre toutes celles de la même marque. Les tampons de chaque carte sont comptés, une carte de moins de 6 Gio ou
  d'une autre marque ne compte pas (`backend/runtime/moteur.py::placement`). Le Studio, lui, n'en emploie qu'une : ComfyUI ne partage pas un modèle.
  Pas essayé : aucune machine à deux cartes ici.
- **L'Arsenal a un catalogue** : Hugging Face, un dépôt GitHub, un lien direct ou un fichier déjà sur le disque. Chaque modèle dit d'abord s'il tient sur
  cette carte, s'il se partage avec la RAM ou s'il est trop gros. Après l'essai, « Employer ce modèle » l'ajoute aux rôles et aux bancs
  (`backend/candidats/catalogue.py`, `emploi.py`). Jusque-là un essai ne menait nulle part.
- **L'essai d'un modèle mesurait une petite fenêtre et abandonnait à la première erreur.** Il ouvre maintenant 65 536 jetons, la taille que l'agent
  demande, et réessaie avec un autre cache quand le moteur refuse le premier.
- **Le Studio a le sien** : modèles et LoRA de Hugging Face et de Civitai pour Krea 2, LTX 2.5, MiniMax H3 et H3 Image. « Compatible » se lit dans
  l'en-tête du fichier, à distance, avant de télécharger dix gigaoctets : le nom ne suffit pas. Deux fichiers sur 96 essayés trompaient la première
  version (une LoRA H3 qui ne touche pas à l'attention, un modèle compressé qui porte des couches « lora »). Refusés aussi, avec leur raison : SVDQuant,
  Diffusers, MLX (`backend/studio/magasin.py`).
- **Beaucoup de fichiers de Civitai demandent un compte.** Hermes OS n'en demande pas : la personne télécharge depuis sa page, puis « Ranger mon
  téléchargement » compare l'empreinte et range le fichier.
- **LTX 2.5 revient au Studio, pour l'Europe.** La licence de MiniMax H3 exclut l'Union européenne ; celle de LTX 2.5 n'exclut aucun territoire et reste
  gratuite sous 10 millions de dollars de revenus. Même place que H3 dans la chaîne : image de départ, dernière image, voix ancrée, agrandissement.
  « Prolonger ce plan » reste propre à H3. **Graphe composé et contrôlé, pas encore rendu sur une carte.**
- **Sous Windows, un modèle rangé en sous-dossier aurait été refusé** : ComfyUI le liste avec « \ » et le Studio l'écrivait avec « / ».
- **En anglais, les légendes dessinées restaient en français** (galaxie, nuées, frises) : elles se traduisent au tracé. « 2 appointment » et « 7 j »
  corrigés, deux suggestions de l'accueil du chat traduites. Vu en préparant les images de la page d'accueil.
- **Le Studio installé par Hermes OS sur une Radeon s'arrêtait au premier rendu** (« PassManager::run failed »). Les dépendances de ReCaVSR demandent
  `triton`, dont les fichiers écrasent ceux de `triton-rocm`, posés par PyTorch : les RX 6000 n'y sont pas connues. Il n'est plus demandé quand la
  version AMD est là (`installer/studio_carte.py::besoins_radeon`). L'installation, le démarrage et les tests étaient verts : seul un vrai calcul sur
  la carte l'a montré. Rejoué après correction, l'encodage du texte passe ; un rendu entier attend le modèle léger de Krea 2.
- **Les moteurs que l'installation reçoit ont tourné sur la RX 6800** : Qwen4 Compact par le Strata officiel (131k, 81 jetons/s, outils 3/3), Bonsai
  partagé comme sur une carte de 8 Go (10 jetons/s, outils 3/3). Chiffres et limites : `docs/EXPLOITATION.md`.
- **Vus dans un navigateur, les catalogues avaient quatre défauts** que les tests ne disaient pas : « Catalogue de modèles » cherché dans la palette
  ouvrait le Foyer ; une tête de brouillon de 1,5 Go et une LoRA vide passaient pour des versions du modèle ; la liste annonçait 6,7 Go pour un
  modèle dont la version conseillée en fait 12,7 (elle dit « à partir de ») ; des LoRA pour adultes sortaient en tête sans qu'on les cherche.
- **Ce qui sort des deux catalogues est contrôlé.** Le champ de recherche envoyait à Hugging Face et Civitai le texte tapé, clé ou chemin personnel
  collé par erreur compris : il passe le pare-feu de données. Un lien collé n'était vérifié qu'à sa première adresse, une redirection pouvait donc
  interroger la box de la maison : chaque saut l'est maintenant, téléchargement compris (`backend/candidats/fiche.py::ouvrir`).
- **Dix-huit écrans relus en anglais** : « Three decisions waiting for youent. », les constellations, les demandes d'Aegis et les preuves de l'Atelier
  restaient en français. Le traducteur accorde le verbe, compte un nom connu au singulier et trouve un texte à trou qui commence par une parenthèse.
- **La barre disait « Décision attend… »**, coupé dans les deux langues : l'état s'écrit en entier.
- **Sur un PC neuf, le Foyer disait « Studio illisible »** avant le premier rendu, et un rendez-vous de fin d'après-midi s'écrivait sur la date dans
  l'anneau du Quotidien.
- **Une page d'accueil pour le dépôt**, en anglais et en français : ce que ça fait, des mesures avec leur machine, ce qui est lent, pour qui ce n'est pas
  fait. Les images viennent d'une démonstration sur des données inventées.

## AMD et NVIDIA, de 8 à 96 Go, Linux et Windows (2026-12-31)

- **Une carte de 24, 32, 48 ou 96 Go recevait le même modèle qu'une carte de 16 Go, et une Radeon de 8 Go n'en recevait aucun.** Le choix ne
  connaissait que la machine de référence et une NVIDIA sous Windows. Chaque taille a maintenant le sien : Qwen4 Compact jusqu'à 16 Go, Balanced à 24,
  Ultra à 32, NemoChonk 95B à 48 et plus (`backend/installation/principal.py`, `CANDIDATS`).
- **Strata publie des moteurs prêts pour NVIDIA et AMD, sous Windows et Linux** : le même lanceur les reçoit partout
  (`packaging/windows/strata_qwen4.py`). Les cartes AMD acceptées sont celles que sa documentation nomme.
- **Une carte que Strata ne sert pas garde Bonsai par llama.cpp.** À 8 Go, le moteur mesure la place libre et met le reste en RAM
  (`placement: auto`) : `-ngl`, toujours donné jusque-là, empêchait ce réglage d'agir. Ce sera lent.
- **Un modèle déjà installé et qui tient n'est jamais remplacé par un plus gros.** Sans cette règle, une mise à jour aurait dit « modèle principal
  absent » à qui a déjà le sien, puis proposé des dizaines de Go.
- **Toute Radeon sous Linux se voyait proposer les moteurs compilés ici**, avec des fichiers que personne d'autre n'a. Ils ne valent plus que pour
  la machine de référence.
- **Arrêter un modèle servi par ce lanceur sous Linux aurait laissé son moteur sur la carte** : l'arrêt est maintenant transmis. Trouvé à la relecture.
- **Le Studio s'installe sur une Radeon RX 6000 ou plus récente, et sous Linux** (`installer/studio_carte.py`). ComfyUI publie un paquet Windows pour
  AMD ; sous Linux, le PyTorch de la carte est posé avant les dépendances, sinon pip prend celui de NVIDIA.
- **Au-dessus de 11 Go de carte, un Studio installé par Hermes OS demandait des modèles jamais reçus** : ceux, préparés à la main, de la machine de
  référence. Il emploie désormais ceux qu'il a téléchargés.
- **La copie publique reçoit les versions publiées** (`version-*`), chacune sur l'enregistrement qui a exactement son contenu. Si le miroir a déjà
  avancé, l'étiquette n'est pas posée : elle aurait donné du travail pas encore publié.
- **Pas essayé** : tout ce qui n'est pas une RX 6800 sous Linux ou une NVIDIA de 8 Go sous Windows. Les besoins des modèles de 24 Go et plus sont
  estimés, et l'application le dit avant de télécharger. Plusieurs cartes dans un même PC : voir l'entrée suivante.

## Aucune fin sans dire ce qui a été contrôlé (2026-12-31)

- **Le téléphone annonçait « toutes les tâches ont abouti » pour une mission que le disque contredisait.** Une fin porte maintenant l'un de quatre
  mots, les mêmes au téléphone, au Foyer, dans la fiche d'un projet et dans le chat : vérifié, vérifié en partie, non vérifié, le contrôle dit non
  (`backend/preuves.py`). Sans contrôle qui a tourné, c'est « non vérifié ».
- **« À toi » montre aussi ce qui tourne et ce qui est fini depuis hier**, Atelier, missions, Dialogue, Studio et automatismes réunis. Il fallait
  ouvrir quatre écrans. La liste s'ouvre seule quand un contrôle dit non.
- **Un dossier de preuves se télécharge** pour chaque travail de l'Atelier et chaque mission : rapport lisible, diff, sortie des tests, captures. Les
  secrets reconnus en sont retirés, et un lien posé dans le projet n'y fait rien entrer d'autre.
- **Onze parcours réels se rejouent d'une commande** (`scripts/validation/parcours_reels.py`), par le vrai Hermes OS ou par un neuf en bac à sable.
  Le premier joué a trouvé un défaut : sans modèle installé, le chat répondait par un nom d'erreur et un chemin de fichier. Il dit où l'installer.
- **La fiche d'un projet montre ses travaux de l'Atelier** et mène à ce que Hermes OS a retenu ; les états bruts en anglais ont disparu.
- **Prendre ses données** : conversations, souvenirs, quotidien, projets et papiers en fichiers ordinaires, à côté de « Changer de PC », dont le
  fichier ne s'ouvre qu'avec Hermes OS. Le mode Simple, déjà là, se choisit dès l'accueil.

## Installer Hermes OS sans ouvrir de terminal (2026-12-31)

- **Essayé pour de vrai dans un Ubuntu 24.04 vierge** (conteneur sans rien de cette machine) : l'agent s'installe d'un clic en 4 min (3,2 Go) à la
  bonne version, et le modèle de base répond juste. Quatre défauts trouvés en chemin, corrigés ci-dessous. Pas de mission d'agent dans cet essai : aucun
  modèle capable d'en mener une n'y tenait.
- **Sous Linux, rien n'installait le moteur des modèles.** 1,85 Go arrivaient, puis « No such file: /usr/bin/llama-server ». L'archive officielle de
  llama.cpp, comparée à son empreinte, se pose maintenant avant le premier modèle (`installer/moteurs_linux.py`) : CUDA selon le pilote, Vulkan sinon,
  processeur en dernier. Un moteur déjà là et qui convient n'est jamais remplacé. Sans pilote de carte, le modèle principal ne se télécharge pas : il
  dit quel paquet installer. CUDA et Vulkan sur une vraie carte : pas encore essayés.
- **Un agent bien installé était dit « en échec » faute de modèle.** Il attend, et dit lequel installer.
- **« Son gateway est tenu ailleurs » était une supposition.** La raison affichée est désormais celle que donne l'agent.
- **`~/.hermes` ouvert en écriture aux autres comptes empêche l'agent de démarrer** : l'installation le referme (il garde aussi ses clés).
- **Sans Hermes Agent, le serveur refusait de démarrer.** Quelqu'un qui clonait le dépôt ouvrait une page morte, et la page qui aurait pu l'aider ne
  s'affichait jamais. Il démarre, dit ce qui manque, et reprend l'agent dès qu'il est là, sans être relancé.
- **Sous Linux, l'agent s'installe d'un clic**, comme déjà sous Windows : le script officiel de NousResearch, au commit essayé ici, comparé à son
  empreinte avant d'être lancé (`backend/installation/agent.py`). Il est ensuite relié à Hermes OS. Écrit et testé avec un faux script : la vraie
  installation, 3,4 Go, reste à essayer sur une machine neuve.
- **L'accueil guidé s'ouvre aussi après un dépôt cloné**, à la première installation seulement. Il était réservé au `.exe`. Il demande le prénom et la
  ville de la météo, sans les exiger ; ils ne se réglaient que depuis le téléphone. La Garde, Installation, les garde.
- **Le Studio n'est plus proposé à une carte qui ne peut pas le faire.** Vu dans un vrai navigateur, sur un serveur sans modèle ni agent.
- **Un ComfyUI déjà relié n'est plus « impossible »** dans la Garde. Vu juste après la mise en service, sur une carte AMD dont le Studio marche. Ce qui
  est déjà installé ne figure plus non plus dans « non proposés, et pourquoi ».
- **Une mise à jour manquée laissait le cockpit éteint.** Le retour en arrière arrête le serveur, ce qui arrête aussi l'interface, puis ne relançait que
  lui quand l'interface n'avait pas changé. Trouvé en faisant la même erreur à la main (près de quatre minutes de page morte).
- **La Garde disait « absente » une voix qui parlait**, et proposait 1,1 Go à retélécharger : elle ne regardait que le dossier des modèles, pas celui
  que la voix lit.

## Sortir du bac à sable : sept portes trouvées, sept fermées (2026-12-31)

L'agent et les paquets d'un projet travaillent dans un conteneur. Le conteneur tenait ; c'est Hermes OS, sur la machine, qui ouvrait la porte en
relisant le projet.

- **Git exécutait ce que le projet écrivait dans sa configuration.** `.git` est inscriptible depuis le conteneur : une ligne `core.fsmonitor`, un
  crochet ou un filtre, et le `git status` suivant de Hermes OS, ou celui que Hermes Agent lance à chaque session, exécutait un programme hors du
  conteneur. Rejoué avec un témoin : `status`, `diff`, `add`, `commit` et `stash` le lançaient tous. Chaque réglage de ce genre est maintenant
  recouvert (`backend/security/git_sur.py`). Conséquence voulue : les crochets d'un projet ne tournent plus quand c'est Hermes OS qui enregistre.
- **Quatre lectures suivaient un lien hors du projet.** Un aperçu de site servait un fichier de la machine, une mise en ligne publiait un dossier
  entier si `dist` était un lien, un point de retour emportait le contenu d'un fichier privé, et revenir en arrière écrivait à travers un lien,
  donc jusque dans le dossier personnel.
- **Les conteneurs de dépendances, de tests et d'aperçu ont les protections du terminal de l'agent** : droits retirés, aucun gain de droit, nombre de
  processus borné. Essai rejouable : `scripts/validation/evasion.py`, 24 tentatives, 6 réussies avant, aucune après ; une vraie installation pip et
  npm passe toujours.
- **Les mots de passe des agendas, de la boîte mail et de la maison sont chiffrés**, la clé restant dans le trousseau de la session (DPAPI sous
  Windows). Sans trousseau, rien ne change. Restent en clair, en `0600` : les clés que l'agent doit lire lui-même et la configuration Telegram.
- **Un projet a son autonomie** : plus prudente ou plus large que le niveau général, depuis son espace dans le Dialogue. Les validations
  obligatoires et les fichiers sensibles ne bougent pas.

## Une coupure brutale ne perd rien et ne refait rien deux fois (2026-12-31)

- **Un briefing envoyé ne repart plus.** Son envoi n'était noté qu'à la toute fin de sa préparation : coupé entre Telegram et cette note, Hermes OS
  le renvoyait en entier au redémarrage. Chaque briefing, sa liste de sources et chaque message d'une règle ont maintenant une clé, prise avant
  l'envoi (`backend/services/envois_coupes.py`).
- **Un message coupé en plein envoi se montre au lieu d'être deviné.** Personne ne peut savoir s'il est arrivé : le Foyer propose « Renvoyer » ou
  « Il est arrivé », rien ne repart seul.
- **Un réglage s'écrit d'un bloc** (`ecriture_atomique.ecrire_texte`, déjà là pour la voix). Dix-neuf fichiers s'écrivaient directement : coupés au milieu, ils se relisaient vides
  et le choix fait revenait en silence à sa valeur d'origine.
- **L'essai est rejouable et garde la publication** (`scripts/validation/coupure.py`) : un vrai serveur en bac à sable reçoit un SIGKILL pendant que
  quatre clients écrivent, puis ses données font l'aller-retour avec la version précédente. Mesuré : redémarrage en 3,5 à 4,1 s, 3 102 écritures
  confirmées (tâches, souvenirs, conversations, courses), aucune perdue, aucune en double, et la version du 2026-12-29 rouvre des données écrites par
  celle-ci. Une version qui échoue à cet essai n'est pas publiée.

## Le dépôt ne nomme plus personne, et sa copie publique se fabrique seule (2026-12-31)

Hermes OS doit pouvoir s'ouvrir à d'autres. Relevé avant de toucher au code : 332 fichiers portaient un prénom, un chemin ou le nom d'un projet
professionnel, et les réglages de Jarvis nommaient les proches de l'opérateur.
- **Le prénom et la ville sont des réglages** (`backend/core/proprietaire.py`). Les consignes sont écrites pour « l'utilisateur » ; avec un prénom
  réglé, elles redeviennent mot pour mot celles d'avant. Les notes à lire et les mots à reconnaître se posent dans `config/jarvis.yaml` du dossier
  de données, hors du dépôt.
- **Un nom ajouté fait échouer la suite** (`test_rien_de_personnel.py`), au lieu d'être remplacé au passage. La liste vit dans `prive/` : l'écrire
  ailleurs la publierait.
- **La copie publique est une liste de ce qui part**, contrôlée fichier par fichier, messages compris. Elle a son propre historique, sous un auteur
  neutre. Un nom, une clé, et rien ne part.
- **La nuée de secours d'Aegis**, affichée sans accélération graphique, était échantillonnée sur une illustration sous droits. Elle l'est maintenant
  sur notre propre sculpture.

