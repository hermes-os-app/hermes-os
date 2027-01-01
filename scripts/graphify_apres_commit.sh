#!/bin/sh
# Après un commit : attendre que graphify ait reconstruit le graphe (il le fait détaché), puis réécrire la carte du
# code dans le coffre Obsidian. Lancé par .git/hooks/post-commit, détaché lui aussi : un commit n'attend jamais.
racine=$(git rev-parse --show-toplevel) || exit 0
graphe="$racine/graphify-out/graph.json"
repere=$(mktemp)
for _ in $(seq 120); do
    [ "$graphe" -nt "$repere" ] && break
    sleep 2
done
rm -f "$repere"
sleep 3  # la reconstruction écrit graph.json puis le rapport ; laisser finir
python3 "$racine/scripts/graphify_vers_obsidian.py" --graphe "$graphe" >> "$HOME/.cache/graphify-obsidian.log" 2>&1
