#!/bin/bash
# Refait `mobile/js/nuee.js` après un changement de `nuee.js`, `cadence.js` ou `tete.b64`.
# L'application mobile n'a pas d'étape de construction : le paquet est versionné.
set -euo pipefail
cd "$(dirname "$0")"
../../../node_modules/.bin/esbuild entree.js --bundle --minify --format=esm --loader:.b64=text --legal-comments=none \
  --banner:js="// Paquet produit par frontend/src/components/nuee3d/construire.sh : ne pas modifier a la main. Contient three.js (MIT, Copyright three.js authors, voir THIRD_PARTY_NOTICES.txt)." \
  --outfile=../../../../mobile/js/nuee.js --log-level=warning
