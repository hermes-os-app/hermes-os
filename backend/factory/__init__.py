"""Software Factory : production logicielle vérifiable au-dessus du moteur de missions.

Hermes Agent reste le cerveau. Ce paquet n'appelle jamais un modèle : il
tient l'état d'un travail, décide quel rôle intervient, prépare son contexte,
le confie au moteur de missions partagé et juge sur preuves.
Voir `ARCHITECTURE.md`.
"""
