# Modèles : choix, mesure, routage

Quels modèles servent, comment on les juge et comment on les règle. Les chiffres valent pour la machine de référence (RX 6800 16 Go, 32 Go de RAM).
Allégé le 2026-12-29 : les campagnes passées sont résumées en fin de document, leur détail est dans git (`git show 1fa7be22:docs/MODELES.md`).
Les dossiers `experiments/` et `.scratch/` cités plus bas gardent les mesures brutes de l'auteur ; ils ne sont pas livrés dans le dépôt public.

## Flotte en service (relevée dans `config/models.yaml` le 2026-12-29)

Source de vérité : `config/models.yaml` (rôles, routage, fenêtres, `vram_gb` et `vram_gb_max`). Ce tableau en est un cliché ; le
pourquoi de chaque choix est dans le `CHANGELOG`. L'opérateur peut changer un rôle dans Arsenal :
c'est alors son choix qui sert.

| Rôle | Modèle (tag) | Contexte | VRAM déclarée | Écriture : code / réédition | Lecture | Note |
|---|---|---:|---:|---:|---:|---|
| `standard`, `swift` | `bonsai2.5-27b-mtp-196k` | 196608 | 11,85 Gio | 109 / 201 tok/s | 434 tok/s | conversation courante (Ternary Bonsai 2.5 27B, MTP et `ngram-mod`) |
| `standard_qualite`, `orchestrator`, `code`, `code_agentic`, `reasoning`, `security`, `advanced_analysis` | `mistral-5-nano-compact-262k` | 262144 | 14,30 Gio | 38 / – | 361 à 415 | Strata, 16 Gio de RAM ; première moyenne du banc avec Muse (7,1 sur 8) |
| `double_check`, `reasoning_escalation` | `muse-glimmer-1.5-30b-262k` | 262144 | 14,05 Gio | 45 à 50 / 76 | 324 | tout sur la carte ; un autre modèle que celui qui a travaillé |
| `chat_long` (et `standard` chez l'opérateur) | `swift-heretic-35b-512k` | 524288 | 14,83 Gio | 104 à 76 / – | 1 421 à 1 584 | Strata, KV q4_0, 17 Gio de RAM, ou 6,5 en léger quand elle manque ; rappel 5/5 à cinq profondeurs |
| `vision` | `swift-heretic-35b-262k` | 262144 | 14,77 Gio | 73 à 91 / – | 1 400 à 1 492 | la version légère : 5,6 Gio de RAM ; en dessous, `bonsai2.5-27b-vision-131k` (`repli_ram`) |
| `perception` | `wevisone-vl-4b` | 65536 | 10,20 Gio | 79 / – | 2 011 | comptage, localisation, lecture d'images |
| `reranker`, `ocr` | `qwen3-reranker-0.6b`, `lightonocr-2-1b` | 4096 / 8192 | 2,45 / 2,23 Gio | – | – | outils explicites, jamais automatiques |
| `embedding` | `granite-embedding-r2-311m` | 4096 | 0 (CPU) | – | – | `hermes-os-embedding`, port 8095 |
| `resume_fond`, sous-agents du chat | `lfm3-1.7b-agents` | 65536 | 0 (CPU) | – | – | `hermes-os-resume`, port 8096 |
| rôles de l'Atelier | Mistral construit, Muse relit, Swift-Heretic léger regarde l'interface | 262144 | – | – | – | replis : Muse, puis Bonsai |

Swift-Heretic (décision de l'opérateur, 2026-12-30) remplace Heretic et Agent-Venus, retirés du disque : 6,25 sur 8 au banc, contre 6,23 et 5,57
(code 4,0, contexte long 7,6 ; détail au CHANGELOG). Un seul fichier, deux régimes choisis par son lanceur : experts en RAM (512k, 17 Gio), ou
laissés au cache de fichiers (262k, et 512k si la RAM libre passe sous 19,5 Gio). L'admission compte le minimum (`ram_gb_min`).

Débits du 2026-12-24 (affichés dans l'Arsenal par le champ `vitesse` de chaque modèle, à redater à chaque nouvelle mesure), lecture sur 4 800 à 6 900 jetons : `experiments/vitesse-2026-12/RAPPORT.md`.

**Jarvis** (voix) charge trois modèles ensemble : Ternary Bonsai 2.5 27B pour comprendre et rédiger (`bonsai2.5-27b-jarvis`,
port 8092, depuis le 2026-11-27 ; Saluki avant), LFM3-1.7B pour le travail des sous-agents (port 8090), LFM3-Omni 2B pour l'oeil
et le repli (port 8091, texte sur le processeur). Réglages : `config/jarvis.yaml`. Chaque `llama-server` part avec
`GPU_MAX_HW_QUEUES=1` : sans lui, un modèle chargé et muet double le temps de calcul des autres (1,18 s au lieu de 0,66 s pour
lire une phrase, 2026-12-25).

**Studio.** Le réécrivain des consignes et le chat du Studio passent par `swift-heretic-35b-262k` (Strata,
fenêtre de 262 144 jetons : 73 à 91 tok/s en écriture, 1 492 en lecture, images lues par `strata-vision`).

**Moteurs.** llama.cpp sert les rôles de travail sur le port 8090 avec un binaire compilé avec `GGML_CUDA_FA_ALL_QUANTS`
(`LLAMACPP_BINARY`). Strata sert les modèles que llama.cpp ne lit pas ou lit trop lentement (Mistral 5 Nano, Swift-Heretic) par une
entrée du catalogue qui porte `lanceur:` (`packaging/omarchy/strata-*.sh`). L'admission
refuse ce qui déborderait sur la RAM, occupation du bureau comprise (carte entière, 15,98 Gio, depuis le 2026-12-27 ; 95 % avant).

Routage : type de tâche par règles puis par le classifieur Decide (`HERMES_CLASSIFIEUR=laya` pour l'ancien Laya) ; une
conversation jugée exigeante va à `standard_qualite` ; une requête plus longue que la fenêtre du premier candidat passe au
suivant. Chaque type de tâche a sa liste ordonnée de rôles dans la section `routing` du YAML.

## Le critère qui décide : la mesure locale

La liste courte vient des fiches et des classements publics ; la décision vient d'ici, sur trois questions :

1. **Mène-t-il une vraie tâche d'agent ?** `backend/model_intelligence/agentic_probe.py` fait écrire un fichier par Hermes Agent et lit le verdict
   **sur le disque**. Trois essais minimum, un modèle à la fois, verrou exclusif.
2. **À quel niveau ?** Le banc de l'Arsenal (ci-dessous).
3. **Tient-il dans la machine à sa fenêtre ?** Carte et RAM mesurées sous charge, rappel 5/5 jusqu'au bout.

```bash
.venv/bin/python scripts/sonder_modeles.py mon-modele:tag --essais 3
.venv/bin/python scripts/sonder_modeles.py --catalogue
```

Le script enregistre le verdict (`<racine d'état>/db/agentic_probe_results.json`) ; `probe()` appelé à la main ne garde rien. **Un modèle jamais sondé
est tenu pour incapable** : l'Atelier le remplace sans le dire. Sonder chaque nouveau tag. Un `0/3` veut dire « n'a pas mené une écriture à
bien », pas « incapable » : lire la réponse brute et vérifier l'adresse appelée avant de conclure.

Ce qui ne prédit rien : le nombre de paramètres, la déclaration `tools`, les scores publiés, la fenêtre annoncée. Ce qui prédit : un
post-entraînement sur des scénarios d'outils, et une tenue complète en mémoire à la fenêtre servie.

## Le banc de l'Arsenal : niveaux et duels (2026-12-24)

Arsenal → Bancs. Code : `backend/benchmark_suite/echelle/`, tests : `backend/tests/test_banc_echelle.py`. Il remplace dans l'écran
la qualification (plus bas) : 9 de ses 35 campagnes de rôle étaient allées au bout, et huit modèles tenaient entre 67 et 74 % : elle ne départageait plus.

- **Sept compétences, cinq niveaux** : outils, code, raisonnement, relecture, rédaction, contexte, vision. Chaque épreuve est engendrée par
  une graine avec sa réponse exacte ; deux modèles reçoivent les mêmes. Aucun juge IA.
- **La note** va de 0 à 8 (sept niveaux depuis le 2026-12-25) : à la note N, une épreuve de niveau N est réussie une fois sur deux. On part du niveau 3, on monte ou on descend,
  on s'arrête quand la bascule est encadrée : 12 épreuves environ, ± 0,45 niveau (simulé sur 400 modèles de force connue).
  Depuis le 2026-12-28, un modèle bloqué joue encore deux épreuves à chacun des deux niveaux du dessus, et continue s'il en réussit une.
  Sur 1 500 modèles simulés : mesure rapide 10,8 épreuves au lieu de 7,4, erreur 0,56 au lieu de 0,63 ; fine 16,5 au lieu de 13,6, 0,41
  au lieu de 0,44. Les profils d'avant se complètent, leurs réponses restent valables.
- **Le duel** joue les mêmes épreuves aux deux modèles, par lots de dix, et s'arrête quand l'écart est vingt fois plus vraisemblable qu'une
  égalité, ou à 80. Sur deux modèles identiques il se trompe 1,2 % du temps ; un niveau d'écart se voit 78 fois sur 100 en 56 épreuves.
- **Une réponse n'est jouée qu'une fois** par réglage (fichier, fenêtre, cache, drapeaux). Une mesure coupée reprend à l'épreuve près ;
  un réglage changé marque la note « à remesurer », une autre version du moteur la garde et le dit. La file rend la carte dès que le chat attend, et celle de nuit s'arrête à
  4 h 30.
- **Une mesure n'affecte jamais un rôle.** « Mettre à ce rôle » le fait, confirmé par l'opérateur.
- **Il conseille seul depuis le 2026-12-28** (`echelle/conseil.py`, `GET /banc/conseils`). Un autre modèle n'est « nettement mieux » que si
  l'écart dépasse 1,5 fois l'incertitude des deux notes réunies ; entre modèles que rien ne sépare, le plus rapide. Un modèle en place sans
  toutes ses notes répond « à mesurer d'abord », jamais « il y a mieux ». L'ancienne qualification reste lisible et ne conseille plus rien.
- **La nuit** (`POST /banc/nuit`, bouton « Lancer les bancs cette nuit ») joue pour chaque modèle ce qui lui manque, du plus rapide au plus
  lent, avec trois essais du chemin réel de l'agent quand il n'a jamais été sondé. Demandée le soir elle part aussitôt, en journée elle
  attend minuit ; elle s'arrête à 4 h 30 et ne repart pas d'elle-même la nuit suivante.
- **Ce qu'il ne dit pas** : le style, la voix, la tenue d'une vraie mission. Les épreuves d'outils passent par une boucle propre au banc, sur
  un monde simulé ; `agentic_probe.py` reste le juge du chemin réel par Hermes Agent.

Rôles et compétences : `echelle/roles.py`. Routes : `GET /banc`, `POST /banc/mesures` (`tri`, `role`, `duel`), `POST /banc/mesures/{id}/arreter`,
`GET /banc/reponses…`, `GET /banc/conseils`, `POST /banc/nuit`, `POST /banc/cas`, `POST /banc/appliquer`. Événements : `banc.mesure.started`, `banc.epreuve`, `banc.mesure.completed`.

## Échantillonnage et réflexion, par modèle

Chaque entrée de `llamacpp:` (`config/models.yaml`) peut porter `sampling:` (`temperature`, `top_p`, `top_k`, `min_p`,
`repeat_penalty`, `presence_penalty`). `llamacpp_catalog.resolve_profile` les ajoute à `extra_args` en `--temp`,
`--top-p`… : ce sont les **défauts de `llama-server`**. Une requête qui porte sa propre valeur (mission, banc à
`temperature=0`) l'emporte ; un drapeau déjà écrit dans `extra_args` n'est pas doublé. Effet au prochain chargement du
modèle (le profil change, donc `ensure` recharge). Hermes Agent n'envoie aucune température : ces défauts sont ce qu'il
reçoit. Une valeur introuvable reste absente.

`generation_defaults` ne sert qu'aux modèles sans fiche (cloud). Depuis le 2026-12-28, tout passe par `backend/runtime/reglages_modele.py` :

- `sampling_sans_reflexion:` au catalogue : l'autre réglage de la fiche, envoyé quand la réflexion est coupée (Bonsai : 0,7 / 0,8 / 20,
  présence 1,5). Strata le fait seul pour Swift-Heretic. Sans la pénalité de présence quand la sortie suit un schéma.
- `reflexion:` au catalogue : effort et limite de réflexion **du modèle**, pour deux usages. `direct` (une question) : 32 000 jetons, au-dessus
  de la plus longue réponse juste du banc par niveaux (31 041), sous les boucles (32 768) ; 8 000 pour Bonsai vision (réussites sous 1 720).
  `agent` (un appel d'un tour d'outils) : 8 000. Un réglage écrit sur un rôle l'emporte.

| Modèle | Réflexion (fiche) | Sans réflexion (fiche) | Effort direct / agent |
|---|---|---|---|
| Swift-Heretic | 1,0 / 0,95 / 20 | 0,7 / 0,8 / 20, présence 1,5 | xhigh / xhigh (mesuré ainsi par ses auteurs) |
| Bonsai 2.5 | 1,0 / 0,95 / 20 | 0,7 / 0,8 / 20, présence 1,5 | xhigh / xhigh (« low » n'est pas pris en charge) |
| Mistral 5 Nano | 1,0 / 1,0, min_p 0,005 | – | high / high |
| Muse Glimmer 1.5 | 1,0 / 0,95 / 64 | – | xhigh / high |
| LFM3 1.7B | 0,1 / top_k 50 / répétition 1,1 | idem | – |

**Mots chinois en français, réflexion coupée** (2026-12-28) : Agent-Venus 5 réponses sur 42, Heretic 2 sur 42, Bonsai 0 sur 42. Aucun réglage
d'échantillonnage n'y change rien de net. Non mesuré sur Swift-Heretic.

## Routage local ou cloud

Toutes les missions passent par le même exécuteur de tâches
(`RealTaskExecutor`) : une politique, un point d'entrée, les deux modes.

### Les réglages

Défauts livrés : `config/routage_hybride.yaml`. Réglages de l'opérateur :
vue d'exécution → « Politique de routage » (`PUT /api/v1/executions/routage`),
écrits dans la racine d'état (`config/routage_hybride.json`, 0600, écriture
atomique). « Défauts livrés » les efface.

| Stratégie | Effet |
|---|---|
| `local_uniquement` | jamais de cloud |
| `local_d_abord` (défaut) | le cloud seulement si aucun modèle local ne convient (VRAM, contexte, capacités) — le comportement d'avant |
| `hybride` | en plus, le cloud est préféré pour les types de tâche listés, une complexité ≥ seuil, ou un contexte ≥ seuil |
| `cloud_d_abord` | le cloud est préféré pour toute tâche |

`repli_local` (vrai par défaut) : si le cloud ne sert pas — clé absente, quota
(HTTP 429), accord Aegis refusé ou expiré, erreur — la tâche reprend sur un
modèle local. Faux : la tâche s'arrête avec `RuntimeUnavailableError` et
la cause (« le cloud n'a pas servi la tâche (…) et le repli local est
désactivé par la politique de routage »), que la mission affiche.

### Par exécution

Le formulaire de lancement propose une stratégie et un
modèle : local (les tags que `/system/models` sert) ou cloud (les modèles
OpenRouter `:free` ouverts). Envoyés dans `routage` de `POST /executions`, posés
sur `mission.metadata["routage"]`, relus
pour chaque tâche. Un modèle nommé l'emporte sur le routeur au premier essai ;
une reprise après échec revient au routeur.

### Ce qui ne change pas

Aucune stratégie n'ouvre un fournisseur : le cloud passe par Hermes Agent
(`ral/cloud_par_agent.py`), OpenRouter gratuit seulement tant qu'aucun plafond
de dépense n'existe, *(amendé le 2026-10-23 : l'abonnement Claude, plugin DirectSDK de Hermes Agent, est aussi proposé comme fournisseur du sélecteur cloud sans clé API depuis `eee685f` ; le routage vérifie le fournisseur du modèle demandé, et la mission reste exécutée par Hermes Agent)* accord Aegis `envoi_cloud` à chaque envoi, pare-feu de
données. Le classement des modèles reste au routeur, l'arbitrage à
`ral/arbitrage.py`.

### Changement de modèle en cours de tâche

Le repli rejoue **la même tâche avec le même prompt** (objectif de mission,
résultats amont, contrat de livrables) : l'état de la mission (DAG, tâches
déjà faites) n'est pas touché. Sur le chemin de l'agent, le modèle de repli
passe par `_modele_pour_l_agent`, qui vérifie qu'il porte le plancher de
contexte de l'agent et sait piloter ses outils, et le remplace sinon.

### Non démontré

Un tour cloud **accordé** de bout en bout dans une mission (§9.4). Les tests
couvrent la politique, le routeur, l'exécuteur (quota → repli, repli désactivé
→ arrêt expliqué), le câblage de production et le transport jusqu'aux deux
modes, avec de faux fournisseurs.

## Check-list avant toute mesure KV cache / contexte

Liste à parcourir avant de mesurer un nouveau
modèle — chaque point a déjà coûté une mesure fausse ou incomplète sur ce
dépôt (voir `experiments/kv-cache-q8-hip-fix/RAPPORT.md` pour le détail
Q4/Q4 vs Q4/f16 par tête d'attention) :

- **K et V séparément** — pas de comportement commun garanti pour une même
  quantification ; mesurer chaque paire (ctk, ctv), pas juste « KV=Q4 ».
- **F16/F32 vs Q8_0 vs Q6_K vs Q4_0** — une quantification plus agressive
  réduit la VRAM mais ajoute un coût de déquantification qui peut annuler
  le gain en tok/s.
- **Kernel réellement emprunté** — le gain théorique d'un format KV
  n'existe que si le backend GPU a un chemin efficace pour ce format (cf.
  le patch `nthreads_KQ_q` : sans lui, RDNA2 fixe le nombre de threads à 2
  quelle que soit `head_dim`).
- **Flash Attention** — son activation change fortement le coût du cache
  KV ; noter systématiquement si elle est on/off dans la mesure.
- **VRAM réellement utilisée** — regarder la marge restante sur la carte,
  pas seulement la taille du modèle ou `/api/ps` (qui ne compte que les
  poids, voir plus bas).
- **Débordement CPU involontaire** — une petite fraction qui déborde en RAM
  fait chuter les tok/s dans des proportions disproportionnées par rapport
  à sa taille.
- **`n_gpu_layers`** — vérifier que toutes les couches prévues sont bien
  sur le GPU, pas seulement demandées.
- **`n_ctx`** — un contexte très grand augmente fortement la pression KV et
  peut changer les performances relatives entre configurations.
- **`n_batch` / `n_ubatch`** — surtout déterminant pour le prompt
  processing, mais peut aussi perturber les mesures globales.
- **pp (prompt processing) vs tg (génération) séparés** — les mesurer
  ensemble mélange deux goulots d'étranglement différents.
- **Fenêtre réellement exercée** — une quantification KV peut sembler
  excellente à 4k et se comporter différemment à 32k/64k+ ; sweeper sur
  plusieurs paliers de contexte, pas un seul.
- **Occupation GPU / puissance / fréquence** — permet de distinguer un
  goulot de calcul d'un goulot mémoire.
- **Bande passante mémoire** — sur une RX 6800, elle peut peser plus que la
  quantité brute de VRAM disponible.
- **KV Q4_0 spécifique au backend** — tous les formats KV ne sont pas
  équivalents selon la version ROCm/llama.cpp utilisée.
- **Version de llama.cpp** — les kernels et optimisations changent entre
  versions ; noter le commit/tag exercé avec chaque mesure.

## Optimiser un modèle sous llama.cpp : la méthode

Méthode écrite le 2026-11-27 pendant le banc de Ternary Bonsai 2.5 27B (`experiments/bonsai-2.5/`), pour être rejouée sur
tout nouveau modèle servi par llama.cpp sur cette machine (RX 6800 16 Gio, gfx1030 sans cœurs matriciels ni WMMA,
31 Gio de RAM avec zram). Sa sœur, plus bas (« Optimiser un modèle sous Strata »), vaut pour les modèles servis par Strata. Les leviers et
leurs sources sont recensés dans `experiments/bonsai-2.5/LEVIERS-LLAMACPP.md` ; cette page dit **dans quel ordre** et
**comment juger**.

Objectif, dans cet ordre : une fenêtre d'au moins 131 072 jetons (rien sous 131k pour un modèle de travail, décision de
l'opérateur), un rappel juste jusqu'au bout de cette fenêtre, puis la vitesse (écriture d'abord, lecture du prompt
ensuite), sans dépasser la marge d'admission de Hermes OS sur la carte (carte entière, 15,98 Gio, bureau compris, depuis le 2026-12-27 ; les campagnes de novembre visaient 95 %, 15,18 Gio). Un rôle
particulier (Jarvis, un résumeur) a ses propres critères, mesurés dans son trio réel (§ 5).

### 0. Avant de mesurer quoi que ce soit

1. **Lire ce que l'éditeur publie** : carte du modèle (formats, build minimale, échantillonnage, presets), discussions
   Hugging Face, tickets du fork de l'éditeur et de l'amont. Le 2026-11-27, cette lecture a écarté le format le plus
   petit (PTQ1_0 : sous HIP, ni chemin de décodage rapide ni MMQ, prefill par un repli qui coûte en précision) et donné
   la build minimale (b11556 : avant, le Q2_0 se charge et sort du charabia sans un mot).
2. **Le format pour la carte, pas pour le chiffre affiché** : un format servi par un noyau HIP dédié (MMQ RDNA2,
   `vec_dot` HIP) bat un format plus petit servi par un repli. Les chiffres publiés sur NVIDIA ne se transposent pas.
3. **Vérifier le binaire qui sert**, pas celui qu'on croit : `LLAMACPP_BINARY` (`.env`), `llama-server --version` au-dessus
   de la build minimale, `GGML_CUDA_FA_ALL_QUANTS=ON` dans `build/CMakeCache.txt` (sans lui, une paire KV mixte retombe
   sur le processeur sans erreur : 4,9 contre 23,5 tok/s). `llama-bench` mesure le binaire qu'on lui donne : on ne s'en
   sert pas.
4. **Lire l'architecture dans le journal de chargement** (`-lv 4`) : nombre de couches à KV (un hybride n'en a qu'une
   sur quatre), état récurrent, tampons de calcul, contexte de brouillon. Le 2026-11-27, Bonzai 2.5 : KV sur 16 couches
   sur 64 (2,3 Gio à 131k en q4_0), état récurrent 0,6 Gio, et le MTP coûtant surtout deux tampons de calcul de 720 Mio.
5. **Préalables machine** : backend arrêté (avec l'accord de l'opérateur), carte au repos (~0,28 Gio), aucune suite
   pytest ni construction en cours, MemAvailable ≥ 20 Gio, zram relevé (`/sys/block/zram0/mm_stat`). Un port de banc
   relevé libre : jamais 8090-8092 (Jarvis) ni 8099 (Decide), `LlamaServerManager` tue qui tient son port.

### 1. Le banc

`experiments/kv-reel/mesure.py TAG --binaire <llama-server servi>` : le serveur part par `LlamaServerManager` avec le
profil du catalogue (le chemin servi), interrogé par `/v1/chat/completions` comme Hermes Agent. Le modèle reçoit d'abord
une entrée de banc dans `config/models.yaml` ; `--ctk/--ctv/--ctx/--extra/--gguf` varient un réglage sans la toucher
(`--extra` remplace les `extra_args` **et** les drapeaux d'échantillonnage : les remettre). Une campagne est un script
`experiments/<modèle>/serieN.sh` qui appelle `point.sh ETIQUETTE options` ; les résultats vont dans
`experiments/kv-reel/resultats.jsonl` avec la réponse brute.

Règles de mesure, chacune apprise sur un faux résultat :

- **Empreinte d'abord** (`--charge-seule`, quelques secondes par réglage) : elle trace la frontière fenêtre × KV × MTP
  avant tout point long. Un point qui dépasse au chargement coûte 3 s ; le découvrir au palier 25 coûte 30 min.
- **Le pic sous charge, pas au chargement** : MTP en 262k avec `-ub 64` chargeait à 14,82 Gio et a fait tomber le
  serveur dès le premier prompt long. Un réglage à moins de 0,3 Gio de la marge est rejeté.
- **Écran court, puis profondeur** : les leviers se trient sur `--ctx 131072 --paliers 0,50` (quelques minutes) ; seul
  le gagnant passe les 5 paliers à sa fenêtre (§ 3).
- **Un réglage à la fois** contre une référence mesurée dans la même série, la référence répétée en fin de série
  (dérive thermique ou de cache). Seuil : 5 % sur le débit, sans perte de rappel ni dépassement de marge.
- **Lire la réponse brute avant de conclure** : le 0/5 de Bonzai 2.5 à 260k était une sortie « 333333… » (défaut de
  noyau en très grande profondeur, déjà vu sur Bonsai 2 à 191k et sur gfx1151), pas un oubli.
- **Relever l'environnement** (MemAvailable, zram) en tête de chaque point : `point.sh` l'imprime.

### 2. L'ordre des leviers

1. **Fichier et binaire** : format servi par un noyau HIP (§ 0.2), build servie contre la plus récente.
2. **Fenêtre × KV** : `-ctk/-ctv` symétriques d'abord (q4_0, q8_0), puis mixtes (K q8_0 / V q4_0, V f16 si la VRAM le
   permet : sur les 27B, V quantifié a coûté cher en profondeur). Le débit **en profondeur** juge, pas le débit court.
3. **Prédiction spéculative** (`-mtp.gguf` : `--spec-type draft-mtp -ctkd q4_0 -ctvd q4_0`, `-np 1` obligatoire) :
   `--spec-draft-n-max` 2/3/4, `--spec-draft-p-min` 0/0,1/0,5. Noter l'acceptation (`draft_n`, `draft_acceptes`) ; sous
   ~50 %, la tête coûte plus qu'elle ne rend. `--spec-draft-n-ubatch` réduit son tampon de calcul (levier mémoire).
   Mesurer sur du code et sur de la prose.
4. **Lots** : `-ub` (prefill et tampon de calcul), `-b = -ub` avec un seul slot.
5. **Slots et caches de service** (seulement pour un rôle à plusieurs slots ou une session d'agent) : `--kv-unified`,
   `--kv-unified-per-slot`, `--no-cache-idle-slots` (sinon les slots au repos sont vidés : 14 s par tour, sans message),
   `--ctx-checkpoints`/`--checkpoint-min-step` pour un modèle à état récurrent, `--cache-ram` (8 Gio de RAM par défaut).
   Jugés sur une conversation à plusieurs tours, au TTFT du deuxième tour.
6. **Robustesse** : prompt long, puis dix courts, puis un autre long, avec et sans MTP (blocage connu sur ROCm, fork
   PrismML #465).
7. **Raisonnement** : niveaux d'effort réellement acceptés par le gabarit (`high` a rendu HTTP 500 sur Bonsai 2),
   longueur de pensée, `-n` assez grand pour ne pas couper dans la pensée.
8. **Variables et recompilations en dernier** (`GGML_CUDA_DISABLE_GRAPHS`, `GGML_CUDA_FORCE_MMQ`, fork de l'éditeur) :
   seulement après un `test-backend-ops -b ROCm0` vert sur les opérations du format.

Sans effet sur cette carte, à ne pas rebancher : `GGML_HIP_ROCWMMA_FATTN` (exige WMMA, RDNA3+), `GGML_HIP_MMQ_MFMA`
(CDNA), `HSA_OVERRIDE_GFX_VERSION` (gfx1030 est une cible native), `--swa-full` hors modèle à SWA, `--cache-reuse` sur
un état récurrent.

### 3. Le rappel en fin de fenêtre

Pour le gagnant : `--paliers 0,25,50,75,100` à la fenêtre visée. Critère : 5/5 à chaque palier et au moins 15 tok/s
d'écriture à la profondeur maximale (critère de fenêtre du 2026-11). Si le dernier palier casse, la fenêtre servie est
le palier d'avant qui passe, jamais une interpolation : Bonzai 2.5 passe 5/5 jusqu'à 195k et sort « 3333 » à 260k, il
sert donc 196 608.

### 4. Le jugement d'un rôle

La vitesse et le rappel ne décident pas d'un rôle. Avant de remplacer un modèle :

- la sonde agentique (`backend/model_intelligence/agentic_probe.py`, 3 essais, un modèle à la fois) ;
- le banc propre au rôle, s'il existe : `experiments/contradictions/banc.py` (détecteur de contradictions),
  `experiments/bonsai-2.5/banc_jarvis.py` (rédacteur de Jarvis dans son trio), Benchmark Suite pour les rôles de mission ;
- le même banc sur le modèle remplacé, le même jour, si son fichier est encore là.

### 5. Mettre en service

1. Catalogue (`config/models.yaml`) : réglages retenus en `extra_args`, `vram_gb` mesuré (pic sous charge), `note` avec
   vitesse par palier et rappel, commentaire daté qui renvoie au banc.
2. Rôles : `config/models.yaml` (`roles:`), surcharges de l'opérateur (`~/.local/share/hermes-os/config/role_overrides.json`,
   par l'API `/api/v1/system/roles`), Factory (`factory_role_overrides.json`, `backend/factory/modeles.py`), constantes du
   code (`grep` du tag remplacé).
3. Vérifier par le chemin de Hermes OS : backend redémarré, une conversation par `/api/v1/conversation/stream` avec le
   modèle choisi, ligne de commande relevée dans `/proc/<pid>/cmdline`.
4. CHANGELOG avec les mesures, rapport de banc dans `experiments/<modèle>/`, coffre Obsidian.
5. Supprimer ce que la mesure a remplacé, après accord de l'opérateur.

## Optimiser un modèle sous Strata : la méthode

Méthode écrite le 2026-11-26 pendant la campagne Gyro S / Inkling 2 Mini (`experiments/moe-optimisation/`), pour être
rejouée sur tout nouveau modèle servi par Strata sur cette machine (RX 6800 16 Gio, gfx1030 sans cœurs matriciels,
31 Gio de RAM avec zram, SSD NVMe). Les leviers connus sont recensés dans `experiments/moe-optimisation/LEVIERS-STRATA.md`
(sources de Strata) et `LEVIERS-STRATA-WEB.md` (retours publiés) ; cette page dit **dans quel ordre** et **comment juger**.

Objectif, dans cet ordre : une fenêtre d'au moins 131 072 jetons (rien sous 131k, décision de l'opérateur), un rappel
juste jusqu'au bout de cette fenêtre, puis la vitesse (écriture d'abord, lecture du prompt ensuite), sans dépasser la
marge d'admission de Hermes OS sur la carte (carte entière, 15,98 Gio, bureau compris, depuis le 2026-12-27 ; les campagnes de novembre visaient 95 %, 15,18 Gio).

### 0. Avant de mesurer quoi que ce soit

1. **Lire ce que l'éditeur publie** sur le modèle et sur le format : carte Hugging Face du modèle et du pack, page
   `MODELS.md` du dépôt de Strata, tickets ouverts sur gfx1030 et sur le modèle (`github.com/Niko1221/Strata/issues?q=…`),
   notes de version postérieures à la nôtre. Le 2026-11-26, cette lecture a trouvé en dix minutes ce que dix points de
   banc n'auraient pas montré : le pack prévu pour notre carte (SQ-15 et non SQ-20 : 45,6 tok/s au lieu de 19,5), une
   révision du fichier (Gyro-S v2, KLD 0,331 au lieu de 0,401), un défaut d'échantillonnage (#7092) et deux plantages
   connus sur RX 6800 (#7108, #6755).
2. **Choisir la taille du fichier pour la carte, pas pour la qualité affichée** : un pack qui tient presque entier sur
   la carte bat un pack plus fidèle qui en laisse une part au processeur. Comparer la divergence (KLD) publiée : au-dessous
   de 0,01, l'écart de qualité ne se verra pas.
3. **Vérifier la mémoire du moteur dans son code**, pas dans la doc : le moteur Qwen3.6 de Strata copie *tous* les experts
   en RAM dès qu'ils ne tiennent pas sur la carte (`q36_engine.cu:4397`), ce qui le rend inutilisable ici quelle que soit
   la quantification. Une ligne lue évite un essai qui pousse la machine dans le zram.
4. **Préalables machine** : backend arrêté (avec l'accord de l'opérateur), carte au repos (~0,28 Gio), aucune suite
   pytest ni téléchargement ni construction en cours, MemAvailable ≥ 20 Gio, zram relevé (`/sys/block/zram0/mm_stat`).
   Un téléchargement de 58 Go pendant le banc a vidé le cache de fichiers et faussé trois points de Gyro.

### 1. Le banc

`experiments/moe-optimisation/banc_strata.py --lanceur packaging/omarchy/strata-<modèle>.sh` : le modèle part par **son
lanceur de production**, qui écrit lui-même sa configuration (le chemin servi, pas une copie à la main). Une campagne
est un script `experiments/moe-optimisation/strata-<version>-<date>.sh` qui liste des points `nom → lanceur, fenêtre,
variables`. Les variables de banc des lanceurs (`STRATA_GYRO_ARGS`, `STRATA_GYRO_KV`, `STRATA_INKLING_ARGS`,
`STRATA_INKLING_PACK`, et toute variable `STRATA_*` du moteur) ne servent jamais en production.

Règles de mesure, toutes apprises sur un faux résultat :

- **Chauffe avant mesure** : `--echauffe 3` (trois demandes pleines non comptées) puis `--rep 5`, médiane. Sans chauffe,
  Gyro allait de 14,7 à 37,2 tok/s dans le même point : son cache d'experts se remplit depuis le SSD.
- **Une référence par protocole** : un réglage ne se compare qu'à une référence mesurée le même soir avec les mêmes
  options de banc. Changer le protocole oblige à remesurer la référence.
- **Un réglage à la fois** contre la référence. Les combinaisons viennent après, seulement entre réglages gagnants.
- **Seuil** : un réglage est retenu s'il gagne au moins 5 % sur la médiane, sans perte de rappel ni dépassement de la
  marge de carte. En dessous, c'est du bruit (la doc de Strata garde 3 % avec 10 paires entrelacées ; nous en avons 5).
- **Plafond de carte du banc à 15,2 Gio** : le coupe-circuit arrête un point qui le dépasse. Un point coupé n'est pas
  un échec du réglage : relever le plafond d'experts (`--vram-experts-gb` pour Inkling, `--vram-reserve-mib` pour Gyro).
- **Lire la réponse brute avant de conclure** : le rappel d'Inkling affichait 1/3 alors que le modèle *refusait* de
  recopier un « code d'accès du coffre » qu'il avait trouvé. L'aiguille est maintenant neutre (« numéro de lot de la
  livraison ») ; toute aiguille doit l'être.
- **Relever l'environnement** : MemAvailable au départ, zram entamé, charge. Un zram qui grossit pendant un point le
  rend invalide (Gyro : 33 → 7 tok/s le 2026-11-12).

### 2. L'ordre des leviers

1. **Fichier** : taille du pack (cf. § 0.2), révision publiée la plus récente.
2. **Placement** : part des experts sur la carte (`--vram-experts-gb`, `--expert-cache auto` + `--vram-reserve-mib`).
   C'est le levier le plus fort, et celui qui décide de la marge d'admission. Balayer du plus haut qui passe le plafond
   vers le bas, par pas de 0,5 Gio.
3. **KV** : format (`--kv` : fp16, fp8, k8v4, int8, q4_0 selon le moteur) et résidence (`--kv-resident`, `--kv-grow`).
   Le format choisi seul par le moteur se lit dans son journal (« Auto-selected … KV cache »). Un KV plus petit rend de
   la place aux experts ; un KV quantifié peut coûter du rappel, donc toujours jugé par l'aiguille en fin de fenêtre.
4. **Prédiction spéculative** : MTP (`--spec`, `--spec-min-p`, `--mtp-q4`), DSpark (`--draft dspark|off`), recherche dans
   le prompt (`--lookup-*`, `--suffix-draft`). Mesurer aussi sur du code ou du JSON, pas seulement sur de la prose :
   DSpark annonce 1,2 à 2,4× sur le code et 3 à 17 % de perte sur la prose.
5. **Processeur** : fils (`--pool-workers`, `--cpu-threads`, `--aux-cpus`). Balayage court : la valeur optimale est
   rarement le nombre de cœurs.
6. **Réglages AMD** (`STRATA_SELECT_SIMT`, `STRATA_HC_PERSIST`, `STRATA_I8_DEFER`, tables rocBLAS) : non bit à bit pour la
   plupart, donc gardés seulement avec le rappel intact. Ne jamais reprendre une valeur mesurée sur une 7900 XTX.
7. **Caches de service** (conversations, prompts, lignes n-gram) : jugés sur une session d'agent (`--session-convs`),
   pas sur des demandes isolées.
8. **Lectures sur le SSD** (modèles dont une part vit sur le disque, comme la table n-gram de Gyro) :
   `STRATA_EXPERTS_SEQ_READAHEAD`, `STRATA_IO_THREADS`, `--ple-row-cache`. Les juger après un cache de fichiers vidé *et*
   après chauffe : ce sont deux situations de service différentes.

Les outils intégrés de Strata (`strata tune auto`, `setup.sh --calibrate`, `engine calibrate`) refusent Inkling et
n'essaient aucune variable propre à HIP : ils servent de contrôle pour la famille Flash-Next, jamais de juge. Les
variables `STRATA_INK_*` et `--draft-beam` ne sont lues que par le moteur CUDA d'Inkling ; sur notre carte, elles ne
font rien (LEVIERS-STRATA.md § 2).

### 3. Le rappel en fin de fenêtre

Pour chaque réglage retenu, puis pour la combinaison finale : `--rappel-pp` à ~95 % de la fenêtre servie et
`--paliers 0,25,50,75,100`. Critère : 5/5 et au moins 15 tok/s d'écriture à la profondeur maximale (critère de fenêtre
des MoE, 2026-11). Un prompt de 250 000 jetons se lit en plusieurs minutes : ce test se fait une fois, sur le gagnant.

### 4. Mettre en service

1. Lanceur : les réglages retenus deviennent ses valeurs par défaut, chacun avec son commentaire (mesure, date).
2. Catalogue (`config/models.yaml`) : `vram_gb` et `ram_gb` mesurés, `note` avec vitesse et rappel, `available: true`.
3. Vérifier par le chemin de Hermes OS (`experiments/moe-optimisation/verifier_hermes.py`, puis une conversation par le
   backend redémarré) que le modèle charge, répond, appelle un outil et s'arrête.
4. Rapport de campagne (`experiments/moe-optimisation/RAPPORT-<modèle>-<date>.md`), entrée de CHANGELOG avec les mesures,
   la section « Strata » de `docs/INTEGRATIONS.md` à jour.
5. Supprimer ce que la mesure a remplacé (ancien pack, ancien moteur), après accord de l'opérateur.

## Ancienne qualification (2026-10-14 au 2026-12-24)

Remplacée par le banc de l'Arsenal, elle ne conseille plus rien. Ses résultats restent lisibles, repliés dans l'écran, et son code en place
(`backend/benchmark_suite/qualif/`, routes `/api/v1/models/qualification`, tests `test_qualification_modeles.py`). À savoir pour la relire :

- Un rôle s'y juge par des portes explicites (`roles.yaml`), jamais par un score universel. Les seuils sont restés provisoires.
- Un tri rapide (`QUICK`) ne qualifie jamais. Une réponse tronquée, un délai dépassé ou une panne de l'évaluateur ne compte pas comme un échec.
- Une exécution close ne se modifie plus ; deux exécutions ne se comparent qu'à benchmark, version, mode et réglages identiques.
- Une licence ambiguë bloque un benchmark tant que l'opérateur ne l'a pas acceptée par écrit. Rien ne s'applique à un rôle sans son geste.
- IFBench : une réponse « {} » satisfait 32 % des consignes, d'où la métrique `prompt_strict_discriminant`.

Plus ancienne encore, la suite S1-S8 n'a plus d'écran ; ses tables (`benchmark_suite_run`, `model_bench_result`) sont intactes.

## Campagnes passées, une ligne chacune

| Date | Ce qui a été mesuré | Ce qui en reste |
|---|---|---|
| 2026-09-06 et 09-17 | dix-huit essais puis huit modèles du premier catalogue (Ornith, LFM2.5, gpt-oss, Gemma 4) | aucun n'est plus en service ; la taille ne prédisait rien (2,7 Md à 3/3, 11,9 Md à 0/3) |
| 2026-09-27 et 09-28 | vision : Mage-VL, InternVL3.5, Qwen3-VL, puis Qwen3.5-9B | remplacés par Heretic, Bonsai vision et WeVisOne |
| 2026-10-02 | Qwen3.8-27B Uncensored Q2, Mellum2 | écartés : raisonnement coupé, réponses en anglais |
| 2026-11-04 au 11-06 | le trio de Jarvis, 45 configurations | trois modèles chargés ensemble, œil sur le processeur, `-ub 32` pour l'agent ; Smart Turn non retenu |
| 2026-11-07 | rappel par paliers, ByteShape, Bonsai 2 | le débit dépend des jetons présents, pas de la fenêtre allouée |
| 2026-11-26 et 11-27 | Gyro S, Inkling 2 Mini sous Strata ; Ternary Bonsai 2.5 | Bonsai 2.5 sert ; Gyro et Inkling retirés le 2026-12-29 ; les deux méthodes ci-dessus en viennent |
| 2026-12-25 | LFM3-1.7B en sous-agent du chat, sur le processeur | 40 recherches justes sur 45, 7 s par tâche ; 30 tok/s en écriture à 3k jetons |
