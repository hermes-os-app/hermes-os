# Le serveur ACP interne de Hermes Agent, gardé ici

Copie de `acp_adapter/` de Hermes Agent (Nous Research, licence MIT, `LICENSE` à côté) au commit parent de `0c43b13594`, du
2026-12-22, sans ses fichiers `gateway_*.py`. Aucune ligne n'est modifiée.

**Pourquoi.** Depuis la 1.1.0, l'agent ne sert plus une session ACP que par un gateway permanent, un autre processus. Hermes OS
pose sur le processus de la session ses gardes, le relais d'inférence et le bail de la carte : dans un gateway partagé, rien de
cela ne tiendrait. Le cœur (`run_agent.AIAgent`) reste celui de la version installée, avec ses corrections.

**Quand il sert.** `lanceur_agent.py` ne le prend que si l'agent installé n'a plus son propre serveur interne.

**À une mise à jour de l'agent.** `backend/maj/agent.py` ouvre une vraie session contre un faux modèle et revient à la version
d'avant si elle ne répond pas. Un cœur qui change de forme se voit là.
