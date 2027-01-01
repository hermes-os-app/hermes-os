# Licences

> Écrit par `scripts/licences.py` : ne pas corriger à la main. Les dépendances viennent des métadonnées
> installées, les modèles et composants de [`config/licences.yaml`](../config/licences.yaml), où chaque ligne
> porte sa source. « Non trouvée » veut dire non trouvée. Ce n'est pas un avis juridique.
>
> Généré le **2026-12-31**.

## À régler avant de vendre

Tout ce qui n'est pas librement permis dans un produit commercial fermé, le plus bloquant d'abord. Le détail et le
remplaçant éventuel sont dans les tableaux suivants.

| Élément | Type | Licence | Usage commercial |
|---|---|---|---|
| Underdog-Saluki 27B 1.0 (ConwayResearch) | modèle | [CC-BY-NC-4.0](https://huggingface.co/ConwayResearch/Underdog-Saluki-27B-1.0) | non |
| openWakeWord, les modèles pré-entraînés (`hey_mycroft`…) | composant | [CC-BY-NC-SA-4.0](https://github.com/dscripka/openWakeWord#license) | non |
| MiniMax H3 | composant | [MiniMax H3 Community License](https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE) | non |
| Qwen3.8-Flash-Next Gyro-S (Agention) | modèle | [Qwen Community License 1.0](https://huggingface.co/Qwen/Qwen3.8-Flash-Next/blob/main/LICENSE) | conditions |
| Mistral 5 Nano, pack Compact (Mistral AI, Strata) | modèle | [Mistral 5 Ecosystem Open-Weight License (MIT modifiée)](https://huggingface.co/strata-engine/NemoChonk-Nano-95B-A7B-Preview-Strata) | conditions |
| NemoChonk-Nano 95B-A7B, pack Ultra (Mistral AI, Strata) | modèle | [Mistral 5 Ecosystem Open-Weight License (MIT modifiée)](https://huggingface.co/strata-engine/NemoChonk-Nano-95B-A7B-Preview-Strata) | conditions |
| LFM3 1.7B et LFM3-Omni 2B (Liquid AI) | modèle | [LFM Open License 1.0](https://huggingface.co/LiquidAI/LFM3-1.7B/blob/main/LICENSE) | conditions |
| LFM2.5 2.6B et 24B-A2B (Liquid AI) | modèle | [LFM Open License 1.0](https://huggingface.co/LiquidAI/LFM2.5-2.6B/blob/main/LICENSE) | conditions |
| ComfyUI | composant | [GPL-3.0](https://github.com/Comfy-Org/ComfyUI/blob/master/LICENSE) | conditions |
| LTX 2.5 | composant | [LTX-2.x Community License (11 août 2026, amendée le 11 novembre 2026)](https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2_x) | conditions |
| Krea 2 | composant | [Krea 2 Community License](https://huggingface.co/krea/Krea-2-Turbo/blob/main/LICENSE.pdf) | conditions |
| Drama 3 (Fish Audio) | composant | [Fish Audio Community License](https://huggingface.co/fishaudio/drama-3/blob/main/LICENSE) | conditions |
| Flint 40B-A2.5B | modèle | [Apache-2.0 d'après ses dérivés](https://huggingface.co/mradermacher/Flint-40B-A2.5B-abliterated-GGUF) | à vérifier |
| Autres modèles du Studio (LoRA Civitai, SAM 3.1, YOLO visages, RIFE, FILM, VAE) | composant | non relevée | à vérifier |
| iroh 2.0.0 | dépendance | non trouvée | à vérifier |

## Modèles de `config/models.yaml`

| Modèle | Tags | Rôles tenus | Licence | Commercial | Note |
|---|---|---|---|---|---|
| Ternary Bonsai 2.5 27B (PrismML) | `bonsai2.5-27b-mtp-196k`, `bonsai2.5-27b-vision-131k`, `bonsai2.5-27b-jarvis`, `bonsai2.5-27b-partage-64k` | swift, standard | [Apache-2.0](https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF) | oui | Dérivé de Qwen3.8-27B, Apache-2.0 aussi. |
| Tiel-Coder 35B A3B (peculiar-ragdoll) | `tiel-coder-35b-a3b-mtp` | aucun | [MIT](https://huggingface.co/peculiar-ragdoll/Tiel-Coder-35B-A3B-GGUF-MTP) | oui | Dérivé d'Ornith-1.5-35B-A3B, MIT aussi. |
| Muse Glimmer 1.5 30B (Meta, compressé par ISTA-DASLab) | `muse-glimmer-1.5-30b-262k` | reasoning_escalation, double_check | [Apache-2.0](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B) | oui |  |
| Qwen3.8-Flash-Next Gyro-S (Agention) | `qwen3.8-flash-gyro-s-262k`, `qwen3.8-flash-gyro-s-131k` | aucun | [Qwen Community License 1.0](https://huggingface.co/Qwen/Qwen3.8-Flash-Next/blob/main/LICENSE) | conditions | **Bloquant probable pour la vente.** La clause 2 exige une licence séparée de Qwen à qui fait commerce d'un « AI Work Assistant », défini comme un produit surtout conçu pour le code ou la bureautique assistés. L'usage interne du licencié en est dispensé. À faire trancher par un juriste. Remplaçant déjà mesuré au catalogue : Bonsai 2.5 (Apache-2.0) ; Tiel (MIT) l'était aussi, son fichier est retiré depuis le 2026-12-25. Le dépôt d'Agention ne publie plus ce fichier sous ce nom. |
| Inkling-2-Mini (Thinking Machines) | `inkling-2-mini-q4-64k`, `inkling-2-mini-q4-131k`, `inkling-2-mini-sq15-262k` | aucun | [Apache-2.0](https://huggingface.co/thinkingmachines/Inkling-2-Mini) | oui |  |
| Mistral 5 Nano, pack Compact (Mistral AI, Strata) | `mistral-5-nano-compact-262k` | standard_qualite, orchestrator, code, code_agentic, reasoning, security, advanced_analysis | [Mistral 5 Ecosystem Open-Weight License (MIT modifiée)](https://huggingface.co/strata-engine/NemoChonk-Nano-95B-A7B-Preview-Strata) | conditions | Clause 2 : accord séparé de Mistral pour qui propose le modèle en service, ou dépasse 1 milliard de dollars de revenus sur douze mois. L'attribution « 2026 - Mistral » est à garder. |
| NemoChonk-Nano 95B-A7B, pack Ultra (Mistral AI, Strata) | `nemochonk-95b-a7b-ultra-48go` | aucun | [Mistral 5 Ecosystem Open-Weight License (MIT modifiée)](https://huggingface.co/strata-engine/NemoChonk-Nano-95B-A7B-Preview-Strata) | conditions | Mêmes conditions que Mistral 5 Nano : accord séparé pour qui propose le modèle en service, attribution « 2026 - Mistral ». |
| Qwen4-35B-A3B, packs Compact, Balanced et Ultra (Qwen, Strata) | `qwen4-35b-a3b-compact-1m`, `qwen4-35b-a3b-compact-8go`, `qwen4-35b-a3b-balanced-24go`, `qwen4-35b-a3b-ultra-32go` | aucun | [Apache-2.0](https://huggingface.co/Qwen/Qwen4-35B-A3B) | oui | Heretic v3 est une variante dont les refus ont été retirés. La licence le permet ; la mettre entre les mains d'un acheteur est une question de responsabilité, pas de licence. |
| Swift-Heretic 35B-A3B (Qwen4-35B-A3B, UkisAI, OS-Software) | `swift-heretic-35b-512k`, `swift-heretic-35b-262k` | chat_long, vision | [Apache-2.0](https://huggingface.co/OS-Software/Swift-Qwen4-35B-A3B-Uncensored-Heretic-GGUF) | oui | Apache-2.0 sur les fiches des trois maillons : Qwen4-35B-A3B, Swift d'UkisAI, puis la décensure d'OS-Software (2026-12-29). |
| Qwen3-Reranker 0.6B (Qwen) | `qwen3-reranker-0.6b` | reranker | [Apache-2.0](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B) | oui |  |
| LightOnOCR-2 1B (LightOn) | `lightonocr-2-1b` | ocr | [Apache-2.0](https://huggingface.co/lightonai/LightOnOCR-2-1B) | oui |  |
| WeVisOne-VL 4B (Tencent) | `wevisone-vl-4b` | perception | [Apache-2.0](https://huggingface.co/tencent/WeVisOne-VL-4B) | oui |  |
| LFM3 1.7B et LFM3-Omni 2B (Liquid AI) | `lfm3-1.7b-agents`, `lfm3-1.7b-base`, `lfm3-omni-2b` | resume_fond | [LFM Open License 1.0](https://huggingface.co/LiquidAI/LFM3-1.7B/blob/main/LICENSE) | conditions | Usage commercial permis sous 10 M$ de chiffre d'affaires annuel. Le seuil vaut pour chaque utilisateur commercial : un acheteur professionnel au-dessus n'est pas couvert. Embarquer ces modèles, c'est les redistribuer. |
| LFM2.5 2.6B et 24B-A2B (Liquid AI) | `lfm2.5-2.6b-125k`, `lfm2.5-24b-a2b-64k`, `lfm2.5-24b-a2b-128k` | aucun | [LFM Open License 1.0](https://huggingface.co/LiquidAI/LFM2.5-2.6B/blob/main/LICENSE) | conditions | Même seuil de 10 M$. Le 2.6B est le modèle de démarrage pressenti par la roadmap (§3, phase 2) : la condition 1 reste ouverte. À **proposer**, pas à embarquer, tant qu'un juriste n'a pas relu la redistribution. |
| Granite Embedding 311M multilingual r2 (IBM) | `granite-embedding-r2-311m` | embedding | [Apache-2.0](https://huggingface.co/ibm-granite/granite-embedding-311m-multilingual-r2) | oui | Le GGUF local n'a pas de source connue. Celui-ci porte les mêmes poids (24 extraits sur 24 identiques, 2026-12-25) avec un en-tête plus court de 32 octets : la qualité mesurée vaut pour lui. |
| gpt-oss 20B (OpenAI) | `gpt-oss-20b-128k` | aucun | [Apache-2.0](https://huggingface.co/openai/gpt-oss-20b) | oui |  |
| Qwen3.8-27B, quantifications GSQ-RCO et ByteShape | `qwen3.8-27b-iq2s-mtp-128k`, `qwen3.8-27b-iq3s-mtp-64k`, `qwen3.8-27b-bs-iq3s-mtp-128k`, `qwen3.8-27b-bs-iq4xs-mtp-64k` | aucun | [Apache-2.0](https://huggingface.co/Qwen/Qwen3.8-27B) | oui |  |
| Qwen3.6-35B-A3B (Qwen) | `qwen3.6-35b-a3b-q4xl`, `qwen3.6-35b-128k` | aucun | [Apache-2.0](https://huggingface.co/Qwen/Qwen3.6-35B-A3B/blob/main/LICENSE) | oui |  |
| Ternary Bonsai 2 27B (PrismML) | `bonsai2-27b-q2-262k` | aucun | [Apache-2.0](https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf) | oui |  |
| Ornith-1.5 9B (Ornith AI) | `ornith-1.5-9b-mtp-192k` | aucun | [MIT](https://huggingface.co/ornith-ai/Ornith-1.5-9B/blob/main/LICENSE) | oui |  |
| Mellum2.1 12B-A2.5B Thinking (JetBrains) | `mellum2.1-12b-a2.5b-q8` | aucun | [Apache-2.0](https://huggingface.co/JetBrains/Mellum2.1-12B-A2.5B-Thinking) | oui |  |
| MiniCPM-OCR 1.0 (OpenBMB) | `minicpm-ocr-1.0-q8` | aucun | [Apache-2.0](https://huggingface.co/openbmb/MiniCPM-OCR-1.0-gguf) | oui |  |
| Spark-X2.6 4B (XHToken) | `spark-x2.6-4b`, `spark-x2.6-4b-agents` | aucun | [Apache-2.0](https://huggingface.co/XHToken/Spark-X2.6-4B-GGUF) | oui |  |
| Muse-Glimmer 30B (Meta) | `muse-glimmer-64k` | aucun | [Apache-2.0](https://huggingface.co/meta-models/Muse-Glimmer-30B) | oui |  |
| Flint 40B-A2.5B | `flint-40b-a2.5b-q3xl` | aucun | [Apache-2.0 d'après ses dérivés](https://huggingface.co/mradermacher/Flint-40B-A2.5B-abliterated-GGUF) | à vérifier | Dépôt d'origine non trouvé. Sans rôle, retiré du catalogue servi. |
| Underdog-Saluki 27B 1.0 (ConwayResearch) | `saluki-27b-iq2-mtp-128k`, `saluki-27b-jarvis` | aucun | [CC-BY-NC-4.0](https://huggingface.co/ConwayResearch/Underdog-Saluki-27B-1.0) | non | **Interdit.** Des conversions GGUF l'affichent sous Apache-2.0, mais une quantification ne change pas la licence de sa source. Déjà retiré du catalogue servi (fichier supprimé le 2026-11-27) : ne pas le rétablir dans un produit vendu. |

## Agent, moteurs, voix et Studio

| Composant | Rôle | Licence | Commercial | Note |
|---|---|---|---|---|
| Hermes Agent | le cerveau des missions, son propre environnement | [MIT](https://github.com/NousResearch/hermes-agent/blob/main/LICENSE) | oui | Mention de copyright. Son avis ajoute qu'une redistribution doit employer son propre client OAuth Google Cloud, pas celui de Nous Research. |
| llama.cpp | moteur d'inférence | [MIT](https://github.com/ggml-org/llama.cpp/blob/master/LICENSE) | oui |  |
| Strata | moteur des modèles à cache d'experts (`.strata`) | [MIT](https://github.com/Niko1221/Strata/blob/main/LICENSE) | oui | Lue aussi dans le paquet installé. |
| ComfyUI | moteur d'images et de vidéos du Studio, service séparé appelé en HTTP | [GPL-3.0](https://github.com/Comfy-Org/ComfyUI/blob/master/LICENSE) | conditions | Jamais embarqué : un service à part, que l'utilisateur installe. `packaging/comfyui/noeuds/` est chargé **dans** ComfyUI : ces nœuds devraient être publiés sous une licence compatible GPL-3.0 s'ils sont distribués. |
| Whisper small (poids) et faster-whisper | transcription | [MIT](https://huggingface.co/Systran/faster-whisper-small) | oui |  |
| Silero VAD | détection de parole | [MIT](https://github.com/snakers4/silero-vad/blob/master/LICENSE) | oui |  |
| openWakeWord, le code | mot d'éveil | [Apache-2.0](https://github.com/dscripka/openWakeWord/blob/main/LICENSE) | oui |  |
| openWakeWord, les modèles pré-entraînés (`hey_mycroft`…) | mot d'éveil | [CC-BY-NC-SA-4.0](https://github.com/dscripka/openWakeWord#license) | non | **Bloquant.** Remplaçant proposé le 2026-12-28, non installé : `hey_jarvis.onnx` de LiveKit WakeWord 2 (~7 Mo), code et poids sous Apache-2.0 selon l'éditeur. Il lui faut son propre lecteur, celui d'openWakeWord ne le lit pas. Sinon, livrer sans mot d'éveil. |
| Pocket TTS (Kyutai) | synthèse vocale du chat et de Jarvis | [CC-BY-4.0 (poids), MIT (code)](https://huggingface.co/kyutai/pocket-tts) | oui | Attribution à Kyutai. Le dépôt sans clonage, livré avec les voix « estelle » (français) et « alba » (anglais), est ouvert ; celui de clonage demande d'accepter ses conditions sur Hugging Face. |
| Qwen3-TTS | synthèse vocale à la demande | [Apache-2.0](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base) | oui |  |
| GLiNER2.5-Decide (Fastino) | classifieur de routage | [Apache-2.0](https://huggingface.co/fastino/GLiNER2.5-Decide) | oui |  |
| Laya (ConvAI Innovations) | ancien classifieur de routage, sélectionnable | [Apache-2.0](https://huggingface.co/convaiinnovations/laya) | oui |  |
| iroh | liaison du téléphone, sur le PC et dans l'application Android | [Apache-2.0](https://github.com/n0-computer/iroh/blob/main/LICENSE-APACHE) | oui | MIT au choix. Le paquet Python livre les deux textes sans déclarer de licence, d'où « non trouvée » dans les dépendances. |
| zxing-android-embedded | application Android | [Apache-2.0](https://github.com/journeyapps/zxing-android-embedded/blob/master/COPYING) | oui |  |
| sherpa-onnx et androidx.webkit | application Android | [Apache-2.0](https://github.com/k2-fsa/sherpa-onnx/blob/master/LICENSE) | oui | La licence d'androidx.webkit n'a pas été relevée ici. |
| MiniMax H3 | vidéos du Studio | [MiniMax H3 Community License](https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE) | non | **Bloquant, et pas seulement pour la vente.** Le territoire de la licence **exclut l'Union européenne**, le Royaume-Uni, la Corée du Sud et les États-Unis ; la clause IV.4 y interdit l'usage des poids **et des rendus**, même gratuit. Une autorisation se demande à api@minimax.io. |
| LTX 2.5 | vidéos du Studio, l'autre moteur | [LTX-2.x Community License (11 août 2026, amendée le 11 novembre 2026)](https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2_x) | conditions | **Aucun territoire exclu, Union européenne comprise.** Gratuite pour une entreprise sous 10 M$ de revenus annuels ; au-delà, licence payante. Une vidéo créée par IA doit être annoncée comme telle, et ses marques d'origine ne s'enlèvent pas. Un produit concurrent de ceux de Lightricks demande une licence à part. Le montage du Studio inscrit l'origine IA dans chaque film. |
| Krea 2 | images du Studio | [Krea 2 Community License](https://huggingface.co/krea/Krea-2-Turbo/blob/main/LICENSE.pdf) | conditions | Sous 1 M$ de chiffre d'affaires annuel, et avec un filtre de contenu obligatoire (§4.2). |
| Ray Artshoot v7 | images d'exemple du Studio (`docs/images/`, le phare) | [permissions de l'auteur sur Civitai](https://civitai.com/models/2574319), relevées le 2027-01-01 | conditions | Dérivé de Krea 2, donc sa licence s'applique aussi. Aucun crédit exigé, mais **la vente des images produites n'est pas permise** : celles de `docs/images/` illustrent ce projet gratuit et ne sont pas à revendre. |
| Krea Noct v6 | images du Studio, au choix | [permissions de l'auteur sur Civitai](https://civitai.com/models/2952260), relevées le 2027-01-01 | conditions | Dérivé de Krea 2. La vente des images produites est permise. |
| Drama 3 (Fish Audio) | voix off du Studio | [Fish Audio Community License](https://huggingface.co/fishaudio/drama-3/blob/main/LICENSE) | conditions | Sous 500 000 $ de chiffre d'affaires annuel, compté aussi chez le client à qui l'on livre une copie. Un service de synthèse vocale hébergé est exclu. |
| Autres modèles du Studio (LoRA Civitai, SAM 3.1, YOLO visages, RIFE, FILM, VAE) | Studio | non relevée | à vérifier | Hors du périmètre de ce relevé. À faire avant de vendre le Studio. |

## Dépendances Python directes (`requirements.txt`)

| Paquet | Version | Licence | Commercial |
|---|---|---|---|
| fastapi | 0.133.1 | MIT | oui |
| uvicorn | 0.41.0 | BSD-3-Clause | oui |
| pydantic | 2.13.4 | MIT | oui |
| pydantic-settings | 2.13.1 | MIT | oui |
| PyYAML | 6.0.3 | MIT | oui |
| SQLAlchemy | 2.0.51 | MIT | oui |
| chromadb | 1.5.9 | Apache-2.0 | oui |
| pypdf | 7.4.2 | BSD-3-Clause | oui |
| python-docx | 1.2.0 | MIT | oui |
| markdown-it-py | 4.2.0 | MIT | oui |
| lxml | 6.2.1 | BSD-3-Clause | oui |
| python-dateutil | 2.9.0.post0 | BSD ou Apache-2.0 | oui |
| httpx | 0.28.1 | BSD-3-Clause | oui |
| requests | 2.33.0 | Apache-2.0 | oui |
| urllib3 | 2.7.0 | MIT | oui |
| aiohttp | 3.14.3 | Apache-2.0 AND MIT | oui |
| certifi | 2026.7.22 | MPL-2.0 | oui, fichiers modifiés à publier |
| filelock | 4.0.3 | MIT | oui |
| oauthlib | 3.3.1 | BSD-3-Clause | oui |
| mcp | 1.28.1 | MIT | oui |
| psutil | 7.2.2 | BSD-3-Clause | oui |
| cryptography | 50.0.1 | Apache-2.0 OR BSD-3-Clause | oui |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | oui |
| Pillow | 12.3.0 | MIT-CMU | oui |
| segno | 1.6.6 | BSD | oui |
| pywebpush | 2.5.0 | MPL-2.0 | oui, fichiers modifiés à publier |
| py-vapid | 1.9.4 | MPL-2.0 | oui, fichiers modifiés à publier |
| iroh | 2.0.0 | non trouvée | à vérifier |
| http-ece | 1.2.1 | MIT | oui |
| playwright | 1.63.0 | Apache-2.0 | oui |
| pytest | 8.3.2 | MIT | oui |
| pytest-asyncio | 0.24.0 | Apache-2.0 | oui |
| pytest-timeout | 2.4.0 | MIT | oui |
| ruff | 0.17.4 | MIT | oui |
| faster-whisper | 1.2.1 | MIT | oui |
| av | 18.1.1 | BSD-3-Clause | oui |
| websockets | 17.1 | BSD-3-Clause | oui |

## Dépendances Node directes (`frontend/package.json`)

« Développement » : employée pour construire ou tester, non livrée.

| Paquet | Version | Licence | Commercial | Livrée |
|---|---|---|---|---|
| @tanstack/react-query | 5.103.1 | MIT | oui | oui |
| clsx | 2.1.1 | MIT | oui | oui |
| framer-motion | 11.18.2 | MIT | oui | oui |
| highlight.js | 11.12.0 | BSD-3-Clause | oui | oui |
| lucide-react | 0.460.0 | ISC | oui | oui |
| next | 15.5.31 | MIT | oui | oui |
| react | 19.3.0 | MIT | oui | oui |
| react-dom | 19.3.0 | MIT | oui | oui |
| react-markdown | 9.1.0 | MIT | oui | oui |
| rehype-highlight | 7.0.2 | MIT | oui | oui |
| remark-gfm | 4.0.1 | MIT | oui | oui |
| tailwind-merge | 2.6.1 | MIT | oui | oui |
| three | 0.186.1 | MIT | oui | oui |
| zod | 4.6.7 | MIT | oui | oui |
| zustand | 5.0.15 | MIT | oui | oui |
| @eslint/eslintrc | 3.3.7 | MIT | oui | développement |
| @testing-library/jest-dom | 6.9.1 | MIT | oui | développement |
| @testing-library/react | 16.3.3 | MIT | oui | développement |
| @types/node | 22.20.3 | MIT | oui | développement |
| @types/react | 19.3.0 | MIT | oui | développement |
| @types/react-dom | 19.3.0 | MIT | oui | développement |
| @types/three | 0.186.0 | MIT | oui | développement |
| @vitejs/plugin-react | 4.7.0 | MIT | oui | développement |
| autoprefixer | 10.6.1 | MIT | oui | développement |
| eslint | 9.39.5 | MIT | oui | développement |
| eslint-config-next | 15.5.31 | MIT | oui | développement |
| jsdom | 25.0.1 | MIT | oui | développement |
| postcss | 8.5.35 | MIT | oui | développement |
| tailwindcss | 3.4.19 | MIT | oui | développement |
| typescript | 5.9.3 | Apache-2.0 | oui | développement |
| vitest | 2.1.9 | MIT | oui | développement |

## Dépendances indirectes à surveiller

72 paquets Python et 155 paquets Node arrivent par les précédents. Seuls figurent ici ceux
dont la licence n'est pas simplement permissive, ou n'est pas déclarée.

| Côté | Paquet | Version | Licence | Commercial |
|---|---|---|---|---|
| Python | tqdm | 4.70.1 | MPL-2.0 AND MIT | oui, fichiers modifiés à publier |
| Node | @img/sharp-libvips-* | 1.3.5 | LGPL-3.0-or-later | conditions |
| Node | @img/sharp-wasm32 | 0.35.6 | Apache-2.0 AND LGPL-3.0-or-later AND MIT | conditions |
| Node | @img/sharp-* | 0.35.6 | Apache-2.0 AND LGPL-3.0-or-later | conditions |
