"""Les jeux étiquetés du banc de routage (§9.3 Lot D, item 21).

Deux familles, chacune en deux moitiés : le **réglage**, sur lequel un
seuil peut être cherché, et le **contrôle**, écrit avant toute mesure et
jamais utilisé pour régler — c'est lui qui dit si un changement tient.

- `ROUTAGE_*` : messages étiquetés de leur type de tâche. Écrits le
  2026-09-26 pour `backend/core/task_type_resolver.py`, qui les teste
  (`backend/tests/test_task_type_resolver.py` les importe d'ici : une
  seule copie, pour qu'un ajout serve aux deux).
- `EXIGEANT_*` : 1 = appelle une réponse longue et nuancée. Copie figée de
  `experiments/laya-exigeant/jeux.py` (2026-09-28), qui a fixé le seuil
  0,6 ; l'expérience garde la sienne, telle qu'elle a été mesurée.
"""

ROUTAGE_REGLAGE = [
 # conversation
 ("Bonjour, ça va ?", "conversation"), ("Salut ! Tu vas bien ?", "conversation"),
 ("Merci beaucoup pour ton aide", "conversation"), ("Qui es-tu ?", "conversation"),
 ("Quels plugins Omarchy sont installés sur ma machine ?", "conversation"),
 ("hello, how are you today?", "conversation"), ("Quelle heure est-il à Tokyo ?", "conversation"),
 # writing
 ("Rédige une lettre de motivation pour un poste de développeur", "writing"),
 ("Écris un poème sur l'automne", "writing"), ("Write a short blog post about Linux", "writing"),
 ("Rédige un email à mon propriétaire pour signaler une fuite", "writing"),
 # summary
 ("Résume ce document en trois phrases", "summary"), ("Fais-moi un résumé de cet article : ...", "summary"),
 ("Summarize this meeting transcript", "summary"), ("Donne-moi les points clés de ce texte", "summary"),
 ("TL;DR de ce rapport s'il te plaît", "summary"),
 # code generation
 ("Écris une fonction Python qui trie une liste", "code_generation"),
 ("Crée un script bash qui sauvegarde mon dossier home", "code_generation"),
 ("Implement a REST endpoint in FastAPI for user login", "code_generation"),
 ("Génère une classe TypeScript pour gérer un panier", "code_generation"),
 # code analysis
 ("Explique ce que fait ce code et trouve le bug", "code_analysis"),
 ("Pourquoi cette fonction lève une KeyError ?", "code_analysis"),
 ("Review this pull request diff for problems", "code_analysis"),
 ("Analyse ce module Python et dis-moi ce qui cloche", "code_analysis"),
 ("Ce test échoue avec AssertionError, que se passe-t-il ?", "code_analysis"),
 # reasoning
 ("Si un train part à 14h à 80 km/h, quand rattrape-t-il l'autre ?", "reasoning"),
 ("Réfléchis étape par étape : combien de carrés sur un échiquier ?", "reasoning"),
 ("Prove that the square root of 2 is irrational", "reasoning"),
 ("Quelle est la meilleure stratégie pour ce problème de logique ?", "reasoning"),
 # verification
 ("Vérifie que ce calcul est correct : 17 × 23 = 391", "verification"),
 ("Est-ce que cette affirmation est vraie ? La Tour Eiffel mesure 500 m", "verification"),
 ("Double-check my reasoning in this proof", "verification"),
 ("Contrôle si ces chiffres sont cohérents avec le rapport", "verification"),
 # research
 ("Cherche sur internet les dernières nouveautés de Hyprland", "research"),
 ("Trouve des sources récentes sur les batteries au sodium", "research"),
 ("Search the web for the latest llama.cpp release notes", "research"),
 # planning
 ("Planifie les étapes pour migrer mon serveur vers Arch", "planning"),
 ("Organise mon projet en tâches avec des dépendances", "planning"),
 ("Make a step by step plan to launch my website", "planning"),
 # extraction
 ("Extrais toutes les adresses email de ce texte", "extraction"),
 ("Récupère les dates et montants de cette facture", "extraction"),
 ("Extract the names of all people mentioned here", "extraction"),
 # rephrase
 ("Reformule cette phrase de manière plus polie", "rephrase"),
 ("Traduis ce paragraphe en anglais", "rephrase"),
 ("Rewrite this sentence to be more concise", "rephrase"),
]

ROUTAGE_CONTROLE = [
 ("Coucou Hermes, quoi de neuf ?", "conversation"), ("Tu peux m'aider ?", "conversation"),
 ("C'est quoi la capitale du Canada ?", "conversation"), ("thanks a lot!", "conversation"),
 ("Quel modèle es-tu ?", "conversation"), ("Combien de RAM a mon PC ?", "conversation"),
 ("Écris-moi une chanson pour l'anniversaire de ma sœur", "writing"),
 ("Compose a cover letter for a nursing job", "writing"), ("Rédige un article de blog sur le télétravail", "writing"),
 ("Peux-tu me faire une synthèse de ce compte rendu ?", "summary"), ("Give me a brief summary of the attached PDF", "summary"),
 ("Résume-moi ce fil de discussion", "summary"),
 ("Code une fonction JavaScript qui valide un email", "code_generation"),
 ("Write a Rust program that reads a CSV file", "code_generation"),
 ("Fais-moi un script Python pour renommer des photos", "code_generation"),
 ("Pourquoi mon script bash renvoie 'command not found' ?", "code_analysis"),
 ("Can you explain what this regex does?", "code_analysis"), ("Relis ce code et propose des améliorations", "code_analysis"),
 ("J'ai une segfault dans ce programme C, aide-moi", "code_analysis"),
 ("Trois amis se partagent 100 € de façon inégale, comment ?", "reasoning"),
 ("What is the probability of getting two sixes with two dice?", "reasoning"),
 ("Démontre que la somme des angles d'un triangle vaut 180°", "reasoning"),
 ("Cette formule Excel donne-t-elle le bon résultat ? =SOMME(A1:A3)/3", "verification"),
 ("Is this statement accurate: Python was created in 1991?", "verification"),
 ("Recherche les avis récents sur la Radeon RX 9070", "research"),
 ("Look up current prices of used RX 6800 cards", "research"),
 ("Prépare un plan de révision pour mon examen en 4 semaines", "planning"),
 ("Découpe ce projet en étapes avec un calendrier", "planning"),
 ("Liste tous les numéros de téléphone présents dans ce texte", "extraction"),
 ("Pull out every URL from this page", "extraction"),
 ("Traduis ce message en espagnol", "rephrase"), ("Rends ce texte plus formel", "rephrase"),
]

# 1 = exigeante, 0 = simple.
EXIGEANT_REGLAGE = [
 # simples (0) — ce qu'Ornith sert très bien
 ("Bonjour, ça va ?",0),("Merci beaucoup !",0),("Quelle heure est-il à Tokyo ?",0),
 ("C'est quoi la capitale du Canada ?",0),("Tu peux m'aider ?",0),("Quel modèle es-tu ?",0),
 ("Combien de RAM a mon PC ?",0),("Comment on dit merci en japonais ?",0),
 ("Donne-moi une idée de repas rapide pour ce soir",0),("Quelle est la commande pour lister les fichiers cachés ?",0),
 ("what's the weather like usually in Lisbon in May?",0),("Convertis 30 degrés Celsius en Fahrenheit",0),
 ("Qui a écrit Les Misérables ?",0),("Ok parfait, on continue",0),("Rappelle-moi le raccourci pour fermer une fenêtre dans Hyprland",0),
 ("thanks, that works",0),("C'est quoi un GGUF ?",0),("Tu préfères les chats ou les chiens ?",0),
 # exigeants (1) — réponse longue, soignée, nuancée
 ("Explique-moi en détail comment fonctionne le cache KV d'un transformeur et pourquoi le quantifier change la vitesse",1),
 ("Compare de façon approfondie Arch Linux et NixOS pour un développeur : avantages, inconvénients, recommandation argumentée",1),
 ("J'hésite entre deux offres d'emploi, l'une mieux payée à Paris, l'autre en télétravail complet. Aide-moi à peser sérieusement le pour et le contre",1),
 ("Analyse les implications éthiques de l'IA générative dans l'éducation, avec les arguments des différents camps",1),
 ("Explain in depth the causes and consequences of the 2008 financial crisis",1),
 ("Construis-moi une stratégie complète et réaliste pour apprendre le japonais en un an en travaillant à plein temps",1),
 ("Quelles sont les différences fondamentales entre la mécanique quantique et la relativité générale, et pourquoi sont-elles difficiles à unifier ?",1),
 ("Give me a thorough, nuanced assessment of the pros and cons of nuclear energy for climate policy",1),
 ("Aide-moi à structurer une argumentation solide pour convaincre ma direction d'adopter Linux sur les postes de travail",1),
 ("Explique-moi précisément la différence entre un modèle dense et un MoE, et ce que ça change pour la VRAM et la vitesse",1),
 ("Fais une analyse critique détaillée de la politique monétaire de la BCE depuis 2022",1),
 ("Walk me through, step by step and in detail, how public-key cryptography secures an HTTPS connection",1),
]

EXIGEANT_CONTROLE = [
 ("Salut Hermes !",0),("Quel jour sommes-nous ?",0),("C'est quoi la différence entre mv et cp ?",0),
 ("how many ounces in a pound?",0),("Tu connais un bon film pour ce soir ?",0),("D'accord, merci pour l'info",0),
 ("Quelle version de Python est installée ?",0),("Donne-moi un synonyme de rapide",0),
 ("Explique-moi en profondeur pourquoi l'inflation a augmenté en Europe après 2021 et ce qui pourrait la faire baisser",1),
 ("Évalue sérieusement les risques et bénéfices de passer mon entreprise de 10 personnes en semaine de quatre jours",1),
 ("Give me a detailed comparison of PostgreSQL and MongoDB for an analytics workload, with trade-offs",1),
 ("Aide-moi à préparer une réponse argumentée et nuancée à une critique de mon mémoire de master",1),
 ("Décris en détail le fonctionnement d'un moteur à combustion interne, cycle par cycle",1),
 ("What are the long-term geopolitical consequences of the energy transition? Please be thorough",1),
]
