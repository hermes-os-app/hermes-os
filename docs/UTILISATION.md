# Utiliser Hermes OS

Ce guide est écrit pour quelqu'un qui n'a pas besoin de connaître le code. Il dit quoi cliquer et à quoi s'attendre.
Pour installer ou réparer, voir [`EXPLOITATION.md`](EXPLOITATION.md).

## 1. Ouvrir l'application

1. Ouvrir le menu des applications d'Omarchy.
2. Cliquer sur « Hermes OS ».
3. Attendre la fenêtre. Au premier démarrage de la journée, cela peut prendre quelques secondes.

Si rien ne s'ouvre, une notification dit pourquoi. La marche à suivre est dans `EXPLOITATION.md`, partie « Dépannage ».

## 2. Les lieux de l'application

Le rail à gauche compte sept lieux. Chacun répond à une intention.

| Lieu | Pour faire quoi |
|---|---|
| **Foyer** | voir l'état de la machine, ce qui attend ta décision, ce qui tourne ; la page **Quotidien** (repas, courses, agenda, papiers et mails) |
| **Dialogue** | parler à Hermes par écrit (**Conversation**) ou à voix haute (**Voix**) |
| **Atelier** | confier un travail court ou long : la Factory le découpe, le réalise et le prouve sur le disque. « Préparer pour la Factory » fait préciser ta demande par un modèle, que tu relis avant de l'utiliser |
| **Arsenal** | voir les modèles, leurs rôles, les bancs d'essai, les compétences et les agents |
| **Mémoire** | ce que Hermes retient : recherche, journal, souvenirs à trancher |
| **Studio** | fabriquer des images et des vidéos (voir [`STUDIO.md`](STUDIO.md)) |
| **Garde** | sécurité, autorisations, services, état de la machine |

Les **Réglages** ne sont pas un lieu : ils s'ouvrent par la palette de commandes (`Ctrl+K`), qui mène aussi à toutes les pages.

La palette cherche aussi **dans** ce que Hermes OS garde : un mot de tes notes, d'un message, d'un travail ou d'un souvenir. Une
phrase entière devient une demande à Hermes, écrite dans une conversation neuve et jamais envoyée sans toi.

Une note dont l'en-tête porte `confidentialite:` se trouve ici et n'est donnée à aucun agent. Tes autres notes ne partent jamais
vers un modèle en ligne.

## 3. Parler à Hermes

1. Ouvrir **Dialogue**, puis **Conversation**.
2. Écrire la demande et envoyer.
3. Choisir le modèle et le niveau de réflexion dans le menu au-dessus de la zone d'écriture (changer en cours de fil est possible).
4. Lier un projet à la conversation pour que Hermes puisse lire et écrire ses fichiers.

À savoir :

- Hermes lit par défaut le coffre de notes et le code de Hermes OS, **en lecture seule** : il n'y écrit jamais.
- `/compact` résume la conversation pour libérer de la place ; `/web` lance une recherche sur plusieurs sources, avec citations.
- Une réponse qui échoue propose « Réessayer avec un autre modèle », sans doublon.
- Une conversation vide n'est pas gardée : elle n'existe qu'à partir du premier message.

## 4. Confier un travail à l'Atelier

1. Ouvrir **Atelier**.
2. Décrire le résultat voulu, dans un projet existant ou neuf. « Préparer pour la Factory » réécrit la description avec des critères vérifiables et pose les questions qui changent le résultat ; garder la sienne reste possible.
3. Choisir le parcours : « Court », déjà sélectionné, convient à la plupart des travaux ; « Complet » découpe et relit davantage, pour un gros projet. La durée constatée s'affiche sous chacun.
4. Suivre l'avancement : les travaux en cours, ceux qui t'attendent, les résultats.
5. Quand un travail est terminé, lire la preuve : les fichiers réellement écrits sur le disque, pas seulement le texte du modèle.

Un travail « réussi » qui n'a rien écrit est signalé (`mission.unverified`).

## 5. Les demandes d'autorisation

Certaines actions demandent ton accord : écrire hors du projet, lancer une commande système, envoyer quelque chose vers un
modèle en ligne. Elles apparaissent dans le **Foyer** et dans **Garde**. Tu peux accepter une seule fois ou refuser. Hermes ne
peut pas valider sa propre demande. Le détail est dans [`SECURITE.md`](SECURITE.md).

## 6. Parler à voix haute

1. Ouvrir **Dialogue**, puis **Voix**, ou dire « Hermes » si le mot d'éveil est actif sur le téléphone.
2. Parler normalement. Hermes répond à voix haute, en phrases courtes ; le reste est à l'écran.
3. Dire « stop » pour couper la voix.

Hermes ne lance un travail qu'après ton accord, sauf s'il ne fait que lire.

Ce qu'on peut lui dire, et demander au chat de la même façon :

- « Résume-moi mes mails », « Retrouve le mail du garage », « Archive les publicités », « Réponds à Ana que mardi me va » : la réponse
  attend dans les brouillons de ta messagerie, c'est toi qui l'envoies. « Plus court » la refait et remplace le brouillon.
- « Fais le tri dans mes mails du mois », « Supprime ces deux-là », « Jette les publicités », « Supprime tout ce que m'envoie Zalando »,
  « Prépare mes réponses ». Supprimer met à la corbeille de ta messagerie, et « Remets-les » défait le dernier geste. Un lot demande ton accord.
- « Désabonne-moi de Zalando », « Jette toujours les mails de Zalando », « Quelles règles j'ai sur mes mails ? », « Retire celle de Zalando ». Le
  désabonnement et la règle demandent ton accord à chaque fois. Une règle ne vaut que pour ce qui arrive ensuite, et laisse factures et commandes.
- « Qui ne m'a pas répondu ? », « Relance Ana » : la relance attend dans tes brouillons. « Range les factures reçues par mail » les copie dans
  **Papiers**. Chaque matin, le briefing finit par les mails qui attendent et le nombre de publicités.
- « Trouve-moi une heure jeudi », « Décale le coiffeur à seize heures », « Mets à l'agenda le rendez-vous de ce mail ». Pour changer un
  rendez-vous pris ailleurs : **Quotidien**, **Réglages**, « Permettre d'y écrire » sur l'agenda.
- « Ajoute deux citrons », « Remplace le beurre par de la margarine », « Jeudi midi, des lasagnes », « Vendredi soir on mange dehors »,
  « Remplis le menu », « J'ai du riz au placard ». La même chose s'écrit en haut de la page **Quotidien**.
- « Lis-moi le briefing », « Fais-moi le bilan ».
- Une réponse à côté : **Historique**, « Mauvaise réponse », puis ce que tu attendais.
- PC éteint : l'application garde ce que tu écris et le donne au PC à son retour.

### La page Quotidien

Dans **Foyer**, **Quotidien** : quatre onglets.

1. **Aujourd'hui** : les rendez-vous, les repas du jour, ce qui est à faire.
2. **Repas et courses** : quatre repas par jour, la liste, le placard. « Je suis au magasin » marche sans réseau.
3. **Agenda** : la semaine, le mois, les rappels.
4. **Papiers et messages** : les réponses à donner, la boîte à trier, les factures, les papiers qui expirent.

Chaque prix dit d'où il vient : relevé dans une enseigne, moyenne nationale, vu par toi, ou estimé. Pour des prix plus justes, « Lire un ticket »
ou corriger le prix d'un article. « Réglages » coupe la recherche de prix sur internet ; seuls des noms d'aliments partent.

## 7. Sur le téléphone

**Le plus simple, sans compte ni réglage** : ouvrir **Garde**, « Relier mon téléphone », et viser le QR avec l'appareil photo d'un téléphone Android
connecté au même Wi-Fi. La page qui s'ouvre installe l'application, puis la relie. Application déjà installée : « Scanner le QR », ou « Taper le
code ». Ensuite, elle marche en Wi-Fi comme en 4G. « Couper la liaison » referme l'accès de tous les téléphones reliés ainsi.

**Par Tailscale**, pour un navigateur ou un réseau déjà en place :

1. Installer Tailscale sur la machine (une seule fois, voir [`INTEGRATIONS.md`](INTEGRATIONS.md)). L'application Android a sa propre liaison ;
   dans un navigateur, le téléphone a aussi besoin de l'application Tailscale.
   Sous Windows, ouvrir la porte du téléphone à ses propres appareils : `tailscale serve --bg --https=443 http://127.0.0.1:8020`, puis
   `tailscale serve --bg --https=8443 http://127.0.0.1:8021` pour Hermes OS en entier. Donner ensuite l'adresse à Hermes OS :
   `setx HERMES_MOBILE_URL https://<machine>.<réseau>.ts.net`, et le redémarrer.
2. Dans **Garde**, « Clés, accès et téléphones », choisir « Apparier par une adresse ».
3. Scanner le QR code avec le téléphone, puis nommer l'appareil.
4. Ajouter la page à l'écran d'accueil.

L'appairage dure 90 jours après le dernier usage, avec un avis une semaine avant la fin. Pour retirer un téléphone perdu :
« Révoquer » dans le même panneau, effet immédiat.

## 8. Les modèles

Hermes OS tourne avec des modèles locaux, sur ta carte graphique. Un seul gros modèle y tient à la fois : un changement de rôle
peut donc demander quelques secondes de chargement. Le détail des choix et des mesures est dans [`MODELES.md`](MODELES.md).

Pour en essayer un autre : **Arsenal**, onglet **Catalogue**.

1. Chercher un nom, coller un lien (Hugging Face, GitHub, fichier `.gguf`) ou prendre un fichier déjà sur le disque.
2. Lire sa fiche : sa licence, et s'il tient sur ta carte, se partage avec la mémoire du PC, ou s'il est trop gros.
3. « Essayer » : Hermes le télécharge, mesure sa vitesse et lui pose cinq questions. Une carte occupée renvoie l'essai à la nuit.
4. « Employer ce modèle » : il apparaît dans la conversation, les rôles et les bancs. Avant de lui confier l'Atelier, le passer aux bancs.

## 9. Où lire quoi

| Question | Document |
|---|---|
| Comment installer, mettre à jour, réparer | [`EXPLOITATION.md`](EXPLOITATION.md) |
| Pourquoi ce modèle, quelle mesure | [`MODELES.md`](MODELES.md) |
| Qu'est-ce qui est protégé, comment | [`SECURITE.md`](SECURITE.md) |
| Comment c'est construit | [`../ARCHITECTURE.md`](../ARCHITECTURE.md) |
| Ce qui reste à faire | [`../ROADMAP.md`](../ROADMAP.md) |
