"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { applicationsClient } from "@/services/api/applications";

/**
 * Une petite page écrite par l'agent, utilisable sous sa réponse (2026-12-26). Le dialogue suit la norme MCP Apps (`ui/initialize`,
 * `ui/message`, `ui/notifications/size-changed`).
 *
 * Le cadre n'a ni l'origine de Hermes OS (pas d'`allow-same-origin`), ni réseau (`default-src 'none'`). Son seul pouvoir est de proposer un
 * texte : il arrive dans la saisie, l'opérateur l'envoie ou l'efface.
 */
const CSP = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; form-action 'none'; base-uri 'none'";
const HAUTEUR_MAX = 900, TEXTE_MAX = 4000;

const PONT = `(function(){
  var n=0; function dire(m){ parent.postMessage(Object.assign({jsonrpc:"2.0"},m),"*"); }
  window.envoyer=function(t){ dire({id:"h"+(++n),method:"ui/message",params:{role:"user",content:[{type:"text",text:typeof t==="string"?t:JSON.stringify(t)}]}}); };
  function mesurer(){ var b=document.body; if(b) dire({method:"ui/notifications/size-changed",params:{height:Math.ceil(b.getBoundingClientRect().height)+2}}); }
  addEventListener("load",function(){ mesurer(); new ResizeObserver(mesurer).observe(document.body); });
  function rate(t){ dire({method:"hermes/erreur",params:{message:String(t||"erreur inconnue").slice(0,200)}}); }
  addEventListener("error",function(e){ rate(e.message); });
  addEventListener("unhandledrejection",function(e){ rate(e.reason&&e.reason.message||e.reason); });
  addEventListener("submit",function(e){ e.preventDefault(); });
})();`;

/** Les couleurs du thème, sous des noms qu'un modèle retient. */
function couleurs(): string {
  if (typeof document === "undefined") return "";
  const s = getComputedStyle(document.documentElement);
  const v = (n: string) => s.getPropertyValue(n).trim() || "inherit";
  return `--fond:${v("--hermes-bg")};--texte:${v("--hermes-text")};--clair:${v("--hermes-text-bright")};--accent:${v("--ember")};--trait:${v("--line")};color-scheme:${s.colorScheme && s.colorScheme !== "normal" ? s.colorScheme : "dark"}`;
}

export function pageDe(html: string, theme: string): string {
  return `<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${CSP}">
<style>:root{${theme};background:var(--fond)}body{margin:0;padding:14px;font:15px/1.5 system-ui,sans-serif;color:var(--texte);background:transparent;height:auto}
button,input,select,textarea{font:inherit;color:inherit;background:transparent;border:1px solid var(--trait);padding:7px 11px;min-height:36px}
button{cursor:pointer}button:hover{border-color:var(--accent)}table{border-collapse:collapse;width:100%}th,td{border-bottom:1px solid var(--trait);padding:6px 8px;text-align:left}</style>
<script>${PONT}</script></head><body>${html}</body></html>`;
}

export function MiniApplication({ id, titre, onTexte }: { id: string; titre: string; onTexte?: (t: string) => void }) {
  const { data, error } = useQuery({ queryKey: ["mini-application", id], queryFn: () => applicationsClient.mini(id), staleTime: Infinity, retry: 1 });
  const cadre = useRef<HTMLIFrameElement>(null);
  const [hauteur, setHauteur] = useState(160);
  const [chargements, setChargements] = useState(0);
  // Une page qui plante s'affiche quand même, et ses boutons ne font rien : personne ne savait pourquoi (2026-12-28).
  const [panne, setPanne] = useState("");
  const page = useMemo(() => (data ? pageDe(data.html, couleurs()) : ""), [data]);

  useEffect(() => {
    const entendre = (e: MessageEvent) => {
      // L'origine d'un cadre isolé est « null » : c'est la fenêtre qui l'identifie.
      if (!cadre.current || e.source !== cadre.current.contentWindow) return;
      const m = e.data as { jsonrpc?: string; id?: string | number; method?: string; params?: Record<string, unknown> } | null;
      if (m?.jsonrpc !== "2.0" || !m.method) return;
      const repondre = (result: unknown) => { if (m.id !== undefined) (e.source as Window).postMessage({ jsonrpc: "2.0", id: m.id, result }, "*"); };
      if (m.method === "ui/initialize") {
        repondre({ protocolVersion: (m.params?.protocolVersion as string) ?? "2026-01-26", hostInfo: { name: "Hermes OS", version: "1" }, hostCapabilities: {},
          hostContext: { displayMode: "inline", locale: "fr-FR" } });
      } else if (m.method === "ui/notifications/size-changed") {
        const h = Number(m.params?.height);
        if (Number.isFinite(h)) setHauteur(Math.min(HAUTEUR_MAX, Math.max(60, h)));
      } else if (m.method === "hermes/erreur") {
        setPanne(String(m.params?.message ?? "").replace(/^Uncaught /, "").slice(0, 200) || "erreur inconnue");
      } else if (m.method === "ui/message") {
        const c = m.params?.content;
        const texte = (Array.isArray(c) ? c : [c]).map((x) => (x as { text?: unknown } | null)?.text).filter((t): t is string => typeof t === "string").join("\n").trim();
        if (texte) onTexte?.(texte.slice(0, TEXTE_MAX));
        repondre({});
      }
    };
    window.addEventListener("message", entendre);
    return () => window.removeEventListener("message", entendre);
  }, [onTexte]);

  if (error) return <p className="mb-2 text-petit text-hermes-muted">La mini-application « {titre} » ne s&apos;ouvre pas : {error.message}</p>;
  return (
    <figure className="mb-2 border border-hermes-border" aria-label={titre}>
      <figcaption className="border-b border-hermes-border px-3 py-2 text-petit text-hermes-text-bright">{titre}</figcaption>
      {/* Un second chargement veut dire que la page a voulu partir ailleurs : on la ferme. */}
      {chargements > 1 ? <p className="p-3 text-petit text-hermes-muted">Cette page a voulu en ouvrir une autre : elle est fermée.</p>
        : page ? <iframe ref={cadre} title={titre} srcDoc={page} sandbox="allow-scripts allow-forms" referrerPolicy="no-referrer" className="block w-full"
            style={{ height: hauteur, border: 0 }} onLoad={() => setChargements((n) => n + 1)} />
        : <p className="p-3 text-petit text-hermes-muted" role="status">Ouverture…</p>}
      {panne && (
        <div role="alert" className="flex flex-wrap items-center gap-x-3 border-t border-hermes-border px-3 py-2 text-petit text-hermes-red">
          <span className="min-w-0 break-words">Cette page a une erreur : {panne}</span>
          {onTexte && <button type="button" className="min-h-10 text-hermes-text underline underline-offset-4"
            onClick={() => onTexte(`La mini-application « ${titre} » a une erreur : ${panne}. Corrige-la et refais-la.`)}>Demander la correction</button>}
        </div>
      )}
    </figure>
  );
}
