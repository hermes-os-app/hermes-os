"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Bouton } from "@/components/braise";
import { studioClient } from "@/services/api/studio";
import { Erreur } from "./champs";

/** Le cadre du mannequin suit le format du plan, le grand côté à 1024 : la pose est floutée ensuite, plus grand ne sert à rien. */
export function cadrePose(largeur: number, hauteur: number): { largeur: number; hauteur: number } {
  const k = 1024 / Math.max(largeur || 1024, hauteur || 1024);
  const a = (n: number) => Math.max(64, Math.round(((n || 1024) * k) / 8) * 8);
  return { largeur: a(largeur), hauteur: a(hauteur) };
}

/** Poser un mannequin (Pose Studio, le nœud de ComfyUI) sans quitter le Studio : son image devient celle du réglage. */
export function PoserMannequin({ libelle, largeur, hauteur, onChoisir }: {
  libelle: string; largeur: number; hauteur: number; onChoisir: (nom: string) => void;
}) {
  const [ouvert, setOuvert] = useState(false);
  return (
    <>
      <Bouton petit aria-label={`Poser un mannequin : ${libelle}`} onClick={() => setOuvert(true)}>Poser un mannequin</Bouton>
      {ouvert && createPortal(<Atelier {...cadrePose(largeur, hauteur)} onChoisir={onChoisir} onFermer={() => setOuvert(false)} />, document.body)}
    </>
  );
}

function Atelier({ largeur, hauteur, onChoisir, onFermer }: { largeur: number; hauteur: number; onChoisir: (nom: string) => void; onFermer: () => void }) {
  const cadre = useRef<HTMLIFrameElement>(null);
  const [pret, setPret] = useState(false);
  const [envoi, setEnvoi] = useState(false);
  const [erreur, setErreur] = useState("");
  const [essai, setEssai] = useState(0);
  const suite = useRef({ onChoisir, onFermer });
  suite.current = { onChoisir, onFermer };
  const dire = (m: object) => cadre.current?.contentWindow?.postMessage({ source: "hermes-studio", ...m }, window.location.origin);

  useEffect(() => {
    const recevoir = async (e: MessageEvent) => {
      if (e.origin !== window.location.origin || e.source !== cadre.current?.contentWindow || e.data?.source !== "pose-studio") return;
      if (e.data.type === "pret") { setPret(true); dire({ type: "format", largeur, hauteur }); return; }
      if (e.data.type === "erreur") { setEnvoi(false); setErreur(e.data.message); return; }
      if (e.data.type !== "image") return;
      try {
        const image = await (await fetch(e.data.image)).blob();
        const r = await studioClient.upload(new File([image], `pose_${Date.now()}.png`, { type: "image/png" }));
        if (!r.success || !r.nom) throw new Error(r.error || "l'image n'a pas été déposée");
        suite.current.onChoisir(r.nom);
        suite.current.onFermer();
      } catch (x) { setErreur((x as Error).message); setEnvoi(false); }
    };
    window.addEventListener("message", recevoir);
    return () => window.removeEventListener("message", recevoir);
  }, [largeur, hauteur]);

  // Le mannequin est servi par ComfyUI : ouvert pendant un redémarrage (« Tout arrêter »), il restait vide sans fin. L'attente
  // s'allonge à chaque essai, pour ne pas couper un chargement lent (téléphone).
  useEffect(() => {
    if (pret) return;
    const t = setTimeout(() => setEssai((n) => n + 1), 20000 * (essai + 1));
    return () => clearTimeout(t);
  }, [pret, essai]);

  return (
    <div role="dialog" aria-modal="true" aria-label="Poser un mannequin" className="fixed inset-0 z-[200] flex flex-col bg-hermes-bg-deep">
      <div className="flex flex-wrap items-center gap-3 border-b border-hermes-border px-4 py-2.5">
        <span className="min-w-0 flex-1 text-corps text-hermes-text">Le cadre orange est l&apos;image envoyée<span className="hidden sm:inline"> ({largeur}×{hauteur}). La pose est gardée pour la prochaine fois</span>.</span>
        <Bouton onClick={onFermer}>Fermer</Bouton>
        <Bouton variante="p" disabled={!pret || envoi} onClick={() => { setErreur(""); setEnvoi(true); dire({ type: "capturer" }); }}>
          {envoi ? "Envoi…" : pret ? "Utiliser cette pose" : essai ? "ComfyUI démarre…" : "Chargement…"}
        </Bouton>
      </div>
      {erreur && <div className="px-4 py-2"><Erreur texte={erreur} /></div>}
      <iframe key={essai} ref={cadre} src="/pose-studio.html" title="Pose Studio" className="min-h-0 w-full flex-1 border-0" />
    </div>
  );
}
