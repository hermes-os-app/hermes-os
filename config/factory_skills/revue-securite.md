Grille de revue de sécurité de la Factory. Tu ne relis que le code modifié par ce travail, et seulement les points qui s'y appliquent. Une dizaine d'appels d'outils suffit : un `search_files` sur chaque motif, puis la lecture des lignes trouvées.

Bloquant (CHANGES) quand c'est atteignable depuis une entrée :
1. **Injection** : SQL par concaténation ou f-string, commande shell construite (`shell=True`, `os.system`), `eval`, `exec`, gabarit rendu sans échappement, `innerHTML` nourri par une entrée.
2. **Fichiers** : chemin issu d'une entrée sans résolution ni vérification de la racine, téléversement sans contrôle de nom et de taille, désérialisation non fiable (`pickle`, `yaml.load` sans `SafeLoader`).
3. **Authentification** : mot de passe en clair ou par hachage rapide, comparaison de secret non constante, jeton sans expiration, route sensible sans contrôle, accès aux données d'un autre compte (IDOR).
4. **Secrets** : clé ou mot de passe écrit dans le code, le dépôt ou un journal.
5. **Sortie réseau** : URL fournie par une entrée et appelée côté serveur (SSRF), CORS ouvert avec identifiants.

Hors périmètre : style, performance, défense en profondeur sans chemin d'attaque. Un défaut sans chemin d'attaque concret est une note, pas un CHANGES. Cite chaque constat avec fichier, ligne et le chemin d'attaque.
