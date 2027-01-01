"use client";

import { Replie } from "./garde-ui";

/** Le marque-page : il ouvre la barre rapide avec la sélection de la page. Le texte passe après le « # », donc jamais par un serveur. */
export const MARQUE_PAGE = (origine: string) => "javascript:(()=>{const t=String(getSelection())||document.title;"
  + `open('${origine}/rapide#texte='+encodeURIComponent(t)+'&source='+encodeURIComponent(location.href),'_blank','width=720,height=560')})()`;

/** Appeler Hermes sans ouvrir sa fenêtre (2026-12-26). */
export function DePartout() {
  return (
    <Replie titre="Appeler Hermes de partout" resume="raccourci, clic droit, navigateur">
      <ul className="grid gap-3 pb-3 text-corps text-hermes-muted">
        <li><b className="text-hermes-text">Au clavier.</b> Sélectionne un texte, puis Super + Alt + H. Super + Alt + C pose une question sur une zone de l’écran. Sous Windows : Ctrl + Alt + H.
          Pour les activer sous Omarchy, lance une fois <span className="b-mono text-petit">hermes-os-rapide raccourci</span>.</li>
        <li><b className="text-hermes-text">Sur un fichier.</b> Clic droit, « Ouvrir avec », « Envoyer à Hermes ». Sous Windows : « Envoyer vers », « Hermes ».</li>
        <li><b className="text-hermes-text">Dans le navigateur.</b> Glisse{" "}
          {/* React efface une adresse `javascript:` : elle est posée sur l'élément, au montage. */}
          <a ref={(e) => { e?.setAttribute("href", MARQUE_PAGE(window.location.origin)); }} onClick={(e) => e.preventDefault()}
            className="cursor-grab border border-hermes-border px-2 py-0.5 text-hermes-text">Envoyer à Hermes</a>{" "}
          dans ta barre de favoris, puis clique dessus depuis n’importe quelle page.</li>
      </ul>
    </Replie>
  );
}
