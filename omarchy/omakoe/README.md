# Omakoe × Hermes OS — le HUD du mode vocal

[Omakoe](https://github.com/ok/omakoe) est le HUD Quickshell 8 bits de la
dictée sur Omarchy (plugin `io.github.ok.omakoe`, `keepLoaded: true`). Il
devient la couche visuelle native du mode vocal de Hermes OS sans que l'un
connaisse l'autre :

```
navigateur ──PCM 16 kHz──▶ WS /api/v1/voice/ecoute  (backend/voice/routes.py)
                              │ Silero VAD, Whisper
                              ▼
          $XDG_RUNTIME_DIR/hermes-os/voice-hud.json   (backend/voice/hud.py)
          {"state":"recording|transcribing|idle","peak","rms","vad","ts_ms"}
                              │ FileView, watchChanges
                              ▼
          Omakoe VoxtypeBridge ─ pickSource() ─▶ Hud.qml (inchangé)
```

- **visible** tant qu'une écoute Hermes est ouverte (`recording`, onde
  alimentée par la crête réelle des trames reçues) ou transcrit
  (`transcribing`, la barre qui balaie) ;
- **caché** dès que l'écoute se ferme (`idle` écrit à la fermeture), en
  attente du mot d'éveil, ou si le flux a plus de 3 s (producteur mort) ;
- voxtype garde la main quand Hermes n'écoute pas : sans flux, Omakoe se
  comporte exactement comme avant.

Le plugin n'est jamais lancé ni arrêté par Hermes : il reste chargé, seule
sa visibilité suit l'état publié.

## Installer / réappliquer

Le changement d'Omakoe tient dans `0001-read-hermes-os-voice-feed.patch`
(pont + fonctions pures `parseFeed`/`pickSource` + 11 contrôles dans ses
tests). Il vit sur une branche locale `hermes-os` du clone du plugin ; un
`omarchy plugin update` peut la remplacer. Pour la (ré)appliquer :

```bash
scripts/omakoe-hermes.sh apply    # idempotent
scripts/omakoe-hermes.sh check    # état du patch + tests du modèle
omarchy restart shell             # une fois, pour recharger le QML
```

Désactiver la publication côté Hermes : `HERMES_VOICE_HUD=0`.
