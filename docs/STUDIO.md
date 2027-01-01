# Studio : images, plans vidéo et voix

Ce que fait le Studio aujourd'hui, comment il est construit, et les pièges payés. Allégé le 2026-12-29 : le cahier d'origine (LTX, SDXL, Chatterbox,
Ollama, Windows) ne décrivait plus rien de présent ; il reste lisible par `git show 1fa7be22:docs/STUDIO.md`.

## 1. Ce qui sert

- **Écran** (`frontend/src/features/studio/studio-canevas.tsx`) : l'accueil montre les films. Un film ouvert a trois temps, « Fabriquer »,
  « Monter », « Publier ». Sous « Fabriquer » : à gauche tout son contenu (`liste.tsx`), au centre l'image et ses essais (`etabli.tsx`), en bas
  la bande des plans (`bande.tsx`), et **toujours à droite** les réglages, l'avis et le fichier de ce qui est ouvert, plan, planche ou rush
  (`panneau.tsx`). « Nouveau » commence, « Demander » ouvre l'assistant, « File » tient la file, la carte et ComfyUI.
- **Regarder un essai n'est pas le garder** : un clic montre l'essai avec **ses** réglages (`ficheDeLEssai`, d'après sa recette) ; seul
  « Garder dans le film » change celui que le film joue. Un projet par film ou par Short ; son état vit dans son `.studio.json`.
- **Chaîne de rendu** : Krea 2 (image), H3 Image (image clé), H3 cuit (vidéo avec son), ReCaVSR (agrandissement). LTX est retiré depuis
  le 2026-12-05.
- **Voix** : Drama 3 seul (§ 5). **Texte** : Swift-Heretic léger (`swift-heretic-35b-262k`) réécrit les consignes et tient le chat du Studio ; il
  voit les images. L'opérateur choisit toujours entre sa consigne et la réécriture.
- **Carte** : un travail à la fois. Le Studio prend un bail de l'ordonnanceur (`runtime_id="comfyui"`, `arbitrage.carte_reservee`), tenu
  jusqu'à la fin du rendu ; ComfyUI rend ses poids (`/free`) avant que le bail parte. « Tout arrêter » arrête vraiment le rendu.

## 2. Rendu

Neuf workflows (`backend/studio/workflows/*.api.json`), remplis par `workflows.py` :

| Étape | Workflow |
|---|---|
| Image, retouche, passe | `krea2_image`, `krea2_retouche`, `krea2_passe` |
| Image clé, puis plan vidéo | `h3_image_cle`, `h3_brouillon` |
| Petits visages | `h3_visages` |
| Agrandir une vidéo, une image | `recavsr` ; `recavsr_image` (vite) ou `kandinsky_image` (détail) |

- **Réglages** : le workflow porte les valeurs validées ; `reglages.py` dit où chaque réglage se pose, comment le montrer et s'il est
  essentiel. L'écran dessine ce que rend `GET /studio/templates` : un réglage ajouté là apparaît sans toucher au frontend.
  `reglages.VARIANTES` pose en un clic ceux d'un modèle H3 (actuel, Singularity v2).
- **Modèle absent** : `/studio/templates` le dit (`manquants`), et le rendu est refusé avant d'être soumis.
- **Continuation sans couture** : un rush envoyé vers « Clip à prolonger ». Ses 22 dernières images (5 à 56) ouvrent le rendu, puis
  `continuation.py` recolle en un encodage tous les morceaux d'origine, son compris, couleurs calées sur le recouvrement.
- **Petits visages** : SAM3 suit le visage, H3 le refait en 512 ou 768 d'après une photo, puis il est recollé. Compter 5,6 s par image en 512
  à 4 pas. Le détail du rendu montre avant et après.
- **Grande image** : ReCaVSR refuse 1536×2720 d'un bloc (19 Gio) ; `HermesDecouperTuiles` la coupe en quatre tuiles recouvrantes,
  `HermesRecollerTuiles` les recolle (`packaging/comfyui/noeuds/hermes_etapes`).
- **Pose Studio** : `frontend/public/pose-studio.html`, logé par `features/studio/pose.tsx`. L'import de photo (SAM3D) reste dans ComfyUI,
  parce qu'il prend la carte hors du bail.
- **Hors de l'écran, voulu** : la cuisson des LoRA dans un modèle (`cuire_loras.py`), les tuiles DENO, l'agrandisseur vidéo H3.

### Carte de 8 Go : le profil léger

Choisi d'office sous 11 Gio de carte, ou par `HERMES_STUDIO_PROFIL=leger|complet`. Les graphes restent les mêmes ; `profil_leger.py` y remplace les
chargeurs, et l'écran ne propose que ce qui tient.

| Étape | Fichier | Preuve |
|---|---|---|
| Image Krea 2 | Q4_K_S | 1344×768 en 236 s, RX 6800 avec environ 7 Gio libres |
| Agrandissement ReCaVSR ×2 | int8 | 480×864 vers 960×1728, 73 images en 236 s, 8,18 Gio ; sans Triton, bien plus lent |
| Image clé H3 | Q4_K_M | **non vérifié ici** |
| Vidéo H3 | Singularity v2 élagué Q4_K_M, LoRA turbo 4 pas | **non vérifié ici** |

Sur la RX 6800, le chargement des GGUF de H3 se bloque à la copie du premier poids ; cause non établie, le chemin int8 de l'opérateur ne passe pas
par là. La licence de MiniMax H3 exclut l'Union européenne sans accord écrit. Installation, Windows et Linux, NVIDIA et AMD :
`installer/studio_windows.py` ; ce qui dépend de la carte est dans `installer/studio_carte.py`. Sur Radeon hors RX 6800, **non vérifié**.

### Vidéo : MiniMax H3 ou LTX 2.5

| | MiniMax H3 | LTX 2.5 |
|---|---|---|
| Licence | interdit l'Union européenne, le Royaume-Uni, la Corée du Sud et les États-Unis sans accord écrit | aucun territoire exclu ; gratuite sous 10 millions de dollars de revenus par an ; dire qu'une vidéo est créée par IA |
| Part de | une image, des planches de personnages, une voix, une vidéo | une image, une dernière image, une voix |
| Durée | 2 à 7 s conseillées, puis « Prolonger ce plan » | réglable de 1 à 20 s, sans prolongement |
| Taille | 544×960 ou 960×544, puis agrandissement | multiples de 32 (480×832 par défaut), puis agrandissement |
| État | en service | **graphe composé et contrôlé, pas encore rendu ici** |

`workflows/ltx_video.api.json` suit le graphe officiel de Lightricks en une passe : 8 pas, modèle distillé, le son généré avec l'image. Une voix fournie
est ancrée dans le son et n'est pas réécrite. Installer : `installer/studio_windows.py --ltx`, l'accueil, ou le catalogue ci-dessous (30,8 Go).

### Le catalogue : modèles et LoRA

« Modèles et LoRA » (menu « Nouveau », page des films, ou « Chercher d'autres LoRA » sous une étape) cherche sur Hugging Face et Civitai pour les
quatre familles que les étapes savent charger : Krea 2, LTX 2.5, MiniMax H3, H3 Image (`backend/studio/magasin.py`).

- **Contrôlé avant de descendre** : l'en-tête du fichier est lu à distance et ses couches comparées à celles de la famille. Refusés avec leur raison :
  un modèle d'une autre famille, les formats SVDQuant, Diffusers et MLX, les versions que le graphe ne conduit pas (LTX « dev », H3 « fl2va »).
- **La licence de la famille s'accepte à l'écran**, et le serveur refuse sans elle.
- **Un compte est demandé par l'auteur** (fréquent sur Civitai) : télécharger depuis sa page, puis « Ranger mon téléchargement » vérifie l'empreinte et
  déplace le fichier. Hermes OS ne demande ni ne garde de compte.
- **Rangé à part**, dans `models/<type>/catalogue/<famille>/` ; « Retirer » n'efface que ce que le catalogue a reçu.

## 3. File, relecture et rushes

- **Une seule file**, de jour comme de nuit (`file_de_nuit.py`). `POST /studio/night` avec `ajouter: true` y joint des plans, `POST
  /studio/night/cancel` en retire un ; `depend_de` transmet l'image ou la vidéo d'une étape à la suivante. Le journal est réécrit après chaque
  plan. Elle s'arrête après trois échecs de suite, et aucun plan ne part s'il finirait moins de 30 min avant le briefing.
- **Un plan terminé n'est pas un plan réussi** : rendu et non relu, il est `indetermine`, jamais `retenu`.
- **Relecteur** (`relecteur.py`) : le modèle du rôle `vision` compare trois images du plan (15, 50 et 85 % de la durée) à la consigne. Sujet,
  décor, moment et lumière décident ; un détail absent va dans `missing`. Une seule image fausse condamne le plan. Il se qualifie sur des
  consignes **fausses** : un relecteur qui approuve tout fabrique de la confiance.
- **Mémoire des rendus** : `<racine>/.travail/nuit/rendus.jsonl`. Elle sert « Reprendre ces réglages » et la durée annoncée (médiane des cinq
  derniers).
- **Décortiqueur** (menu « Nouveau », `tools/decortiqueur/`, environnement à part) : une vidéo de référence, et chaque plan sort avec sa durée,
  sa caméra, son cadrage, ses effets et une planche, dans `Projets/<projet>/decortique/<vidéo>/`. 106 plans (78 s) : 14,4 min. Limite : une
  coupe cachée par un flash se rate encore.

## 4. Fichiers

- **Racine** : `HERMES_STUDIO_GENERATIONS` (`/mnt/HDD1/YouTube` sur la machine de référence), aussi donnée à ComfyUI. Un rendu va dans
  `Projets/<projet>/<type>/`, sinon dans `Studio-sans-projet/<type>/` (`cles`, `brouillons`, `agrandis`, `visages`, `krea`). Les rushes ne lisent que
  `Projets/`, `Studio-sans-projet/`, `Essais/` et `Bibliotheque/`.
- **Déplacer ou renommer** passe par `projets.py`, qui emmène la jumelle muette, l'aperçu et la recette.
- **`.travail/`** (caché) : journal, latents, vignettes, copies de lecture. Les latents de plus de N jours sont purgés
  (`HERMES_STUDIO_PURGE_TRAVAIL_JOURS`, 7 sur la machine de référence).
- **Lecture** : `/studio/preview` sert une copie H.264 légère au-delà de 1920 px ou de 16 Mb/s. Télécharger, Telegram et « Ouvrir dans le
  lecteur » servent l'original.
- Un média se nomme par son nom (entrée de ComfyUI) ou par son chemin sous la racine ; rien d'autre n'est servi ni lu.

## 5. Finir une vidéo

| Étape | Où | Ce qu'elle fait | Code |
|---|---|---|---|
| Voix off | Voix off → choix de la voix | **Drama 3** sur la carte, consignes de jeu entre crochets, 3 graines par phrase, prise réentendue juste par Whisper puis débit proche de 3,6 syll/s | `drama3.py`, `narration.synthetiser`, `GET /studio/voices` |
| Bruitage | Montage → Bruitage | banque `Bibliotheque/sons`, puis Openverse CC0 ou domaine public, puis `earshot make` ; pose à l'instant voulu | `bruitage.trouver`, `POST /studio/sounds/find` |
| Mixage | Montage → « Son aux normes de la chaîne » | voix −16 LUFS, lit sous la voix, final −14 LUFS / −1,5 dBTP en deux passes, mesure du fichier écrit | `montage.assembler`, `montage.normaliser_sonie` |
| Contrôle | Rushes → « Planche de contrôle » | 12 images numérotées, 8 questions, verdict écrit ; le montage signale les plans sans verdict OK | `controle.py`, `GET/POST /studio/control` |

Une voix est un dossier `Bibliotheque/voix/drama/<nom>/` avec `reference.wav`, `reference.txt` (ce qui y est dit) et `voix.json` (`nom`, `langue`) ; en
ajouter une ne touche pas au code. La voix off prend toute la carte : elle est refusée pendant un rendu. Une réplique de plus de 120 syllabes est
refusée : sur une tirade, le modèle répète des phrases.

## 6. Construction

- **ComfyUI est un moteur, pas une application voisine** : il s'enregistre dans la couche RAL (`GenerationCapability`), ce qui donne à Hermes OS le
  droit d'arbitrer la carte. Service séparé, en HTTP (options : `EXPLOITATION.md`, § 3).
- **Le Studio remplit des formulaires, il ne raisonne pas.** Un gabarit prend des paramètres explicites ; rien n'est déduit de la consigne. Garde :
  `backend/tests/test_studio_gabarits.py`.
- **L'agent délègue par les outils MCP `studio_*`.** Les enregistrer ne suffit pas : `tools.include` dans la configuration de l'agent est une liste
  **blanche**, et `cache/mcp_schema_cache.json` garde l'ancienne.
- **L'éditeur de ComfyUI** s'ouvre par `/comfy/`, relayé par le cockpit. `src/middleware.ts` vérifie `Host`, `Origin` et `Sec-Fetch-Site`
  **avant** de retirer l'`Origin` ; dans l'autre ordre, une page tierce traversait jusqu'à ComfyUI (2026-09-30).

## 7. Pièges payés

- **ffmpeg rend 0 sans faire ce qu'on croit** : entrée manquante (vidéo plus courte), SRT dont la fin précède le début (sous-titre éternel),
  libass absent (pas de texte). `montage.py` refuse ou avertit, puis relit la durée du fichier écrit.
- **Un `apad` en aval d'un `amix`** qui reçoit un son retardé casse ffmpeg (« No space left on device ») : le mélange s'ouvre sur un lit silencieux
  de la durée de l'image.
- **Voix plus longue que l'image** : l'écart est rapporté, jamais corrigé en silence.
- **Le décodeur vidéo décide de la mémoire, pas le modèle** : le VAE sort toutes les images à la fois. Un décodage qui déborde ne s'arrête pas, il
  rampe sur la RAM, et `/interrupt` n'y mord pas : il faut relancer ComfyUI.
- **La mémoire ne se libère pas entre deux essais** : appeler `/free` avant chaque mesure, sinon la seconde déborde pour une raison étrangère.
- **« Plus grand ou plus vite » se mesure sur le même plan et la même graine** : la graine pèse plus que tous les réglages essayés.
- **Images extraites** : demander chaque image à un instant précis. Le filtre `thumbnail` rendait trois fois la même.
- **Un nom plausible n'est pas une garantie** : 8,6 Go d'encodeur téléchargés pour un autre logiciel, au nom presque identique.
