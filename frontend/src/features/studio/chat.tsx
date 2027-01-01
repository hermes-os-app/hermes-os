"use client";

import { useEffect, useRef, useState } from "react";
import { useMutation, useMutationState, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { studioClient, type ActionStudioDTO, type FicheRendueDTO, type MessageStudioDTO, type TableauDTO, type WorkflowDTO } from "@/services/api/studio";
import { appliquer, blocDe, depassee, differences, estBloc, planDuBloc, type Morceau } from "./assistant";
import { champ, Erreur } from "./champs";
import { aSoumettre } from "./formulaire";
import { modifierBloc, modifierFiche, type Etat } from "./tableau";
import type { Changer } from "./use-tableau";

const ETAT_ACTION = { appliquee: "Appliqué", ecartee: "Écarté" } as const;
const EXEMPLES = ["Refais le plan 1 plus sombre", "Réécris la consigne ouverte avec une caméra plus basse", "Ajoute un plan de coupe après le plan 2"];

function Texte({ morceaux, neuf }: { morceaux: Morceau[]; neuf: boolean }) {
  // `ins` et `del` se lisent aussi sans couleur : souligné pour ce qui arrive, barré pour ce qui part.
  return <>{morceaux.map((m, i) => (m.change ? (neuf ? <ins key={i}>{m.texte}</ins> : <del key={i}>{m.texte}</del>) : <span key={i}>{m.texte}</span>))}</>;
}

/** Ce qui était, ce qui serait. Une longue consigne défile dans sa case, au clavier aussi. */
export function AvantApresTexte({ avant, apres, remplace = true }: { avant: string; apres: string; /** Faux quand l'après s'ajoute à l'avant : rien n'est barré. */ remplace?: boolean }) {
  const d = remplace ? differences(avant, apres) : { avant: [{ texte: avant, change: false }], apres: [{ texte: apres, change: false }] };
  return (
    <div className="st-diff">
      <figure><figcaption>Avant</figcaption><div tabIndex={0} role="region" aria-label="Avant">{avant ? <Texte morceaux={d.avant} neuf={false} /> : <em>vide</em>}</div></figure>
      <figure><figcaption>Après</figcaption><div tabIndex={0} role="region" aria-label="Après"><Texte morceaux={d.apres} neuf /></div></figure>
    </div>
  );
}

/** Une action proposée : rien ne change avant le clic, et un rendu ne part que de là. */
function Action({ a, tableau, comfyArrete, occupe, onAppliquer, onRendre, onEcarter, onVoir }: {
  a: ActionStudioDTO; tableau: TableauDTO; comfyArrete: boolean; occupe: boolean;
  onAppliquer: () => void; onRendre: () => void; onEcarter: () => void; onVoir: () => void;
}) {
  const avis = a.etat === "proposee" ? depassee(tableau, a) : "";
  const perdu = a.type !== "plan" && a.type !== "fiche" && (!a.bloc || !blocDe(tableau, a.bloc));
  return (
    <section className={`st-action ${a.etat}`} aria-label={a.titre}>
      <h4>{a.titre}</h4>
      {a.raison && <p>{a.raison}</p>}
      <AvantApresTexte avant={a.avant} apres={a.apres} remplace={a.type === "consigne" || a.type === "reglage"} />
      {a.ecarts?.length ? <p className="text-hermes-gold">La méthode y reprend : {a.ecarts.map((e) => `${e.titre.toLowerCase()}${e.mots ? ` (${e.mots})` : ""}`).join(" ; ")}.</p> : null}
      {avis && <p className="text-hermes-gold">{avis}</p>}
      {a.type === "rendu" && a.etat === "proposee" && comfyArrete && <p className="text-hermes-gold">ComfyUI est arrêté : démarre-le avant de lancer.</p>}
      {a.etat === "proposee" ? (
        <div className="flex flex-wrap gap-2">
          <Bouton petit variante="p" disabled={occupe || perdu || (a.type === "rendu" && comfyArrete)} aria-label={`${a.type === "rendu" ? "Mettre en file" : "Appliquer"} : ${a.titre}`}
            onClick={a.type === "rendu" ? onRendre : onAppliquer}>{a.type === "rendu" ? "Mettre en file" : "Appliquer"}</Bouton>
          <Bouton petit disabled={occupe} aria-label={`Écarter : ${a.titre}`} onClick={onEcarter}>Écarter</Bouton>
        </div>
      ) : (
        <p className="flex flex-wrap items-center gap-2"><b>{a.etat === "appliquee" && a.type === "rendu" ? "En file" : ETAT_ACTION[a.etat]}</b>
          {a.etat === "appliquee" && a.bloc && !perdu && <Bouton petit onClick={onVoir}>Ouvrir ce bloc</Bouton>}</p>
      )}
    </section>
  );
}

/**
 * La conversation du projet ouvert (audit D1, 2026-12-23). Le serveur propose, l'écran applique : chaque action passe
 * par les mêmes fonctions que les boutons de l'écran, donc « Annuler » la défait, et un rendu part comme par « Fabriquer ».
 */
export function Conversation({ projet, tableau, changer, workflows, etatDuBloc, pris, bloc, comfyArrete, brouillon, setBrouillon, onOuvrir, onFermer }: {
  projet: string; tableau: TableauDTO; changer: Changer; workflows: Record<string, WorkflowDTO>;
  etatDuBloc: (b: FicheRendueDTO) => Etat; pris: string[];
  /** Le bloc ou la fiche ouverte à l'écran : « cette consigne » le désigne. */
  bloc: string; comfyArrete: boolean;
  brouillon: string; setBrouillon: (t: string) => void;
  onOuvrir: (id: string) => void; onFermer: () => void;
}) {
  const qc = useQueryClient();
  const cle = ["studio", "conversation", projet || "-"];
  const { data, error } = useQuery({ queryKey: cle, queryFn: () => studioClient.conversation(projet), staleTime: 5000 });
  const messages = data?.messages ?? [];
  const [confirme, setConfirme] = useState(false);
  const fil = useRef<HTMLDivElement>(null), saisie = useRef<HTMLTextAreaElement>(null);

  const poser = (f: (m: MessageStudioDTO[]) => MessageStudioDTO[]) => qc.setQueryData<{ messages: MessageStudioDTO[] }>(cle, (d) => ({ messages: f(d?.messages ?? []) }));
  // La demande en cours vit dans le cache : fermer le panneau pendant que le modèle répond ne la fait pas disparaître.
  const demande = ["studio", "demander", projet || "-"];
  const enCours = useMutationState({ filters: { mutationKey: demande, status: "pending" }, select: (m) => String(m.state.variables ?? "") })[0] ?? "";
  const dernier = messages[messages.length - 1];
  const enRoute = enCours && !(dernier?.role === "moi" && dernier.texte === enCours.trim()) ? enCours : "";
  const envoyer = useMutation({
    mutationKey: demande,
    mutationFn: async (texte: string) => {
      setBrouillon("");
      const r = await studioClient.demander(projet, texte, bloc);
      if (!r.success || !r.messages) throw new Error(r.error || "pas de réponse");
      return r.messages;
    },
    onSuccess: (neufs) => poser((m) => [...m, ...neufs.filter((x) => !m.some((y) => y.id === x.id))]),
    // Le message n'est pas perdu avec la panne : il revient dans la case.
    onError: (_e, texte) => { setBrouillon(texte); void qc.invalidateQueries({ queryKey: cle }); },
  });
  const marquer = (m: MessageStudioDTO, a: ActionStudioDTO, etat: "appliquee" | "ecartee") => {
    poser((x) => x.map((y) => (y.id === m.id ? { ...y, actions: y.actions?.map((z) => (z.id === a.id ? { ...z, etat } : z)) } : y)));
    void studioClient.marquerAction(projet, m.id, a.id, etat).then((r) => { if (!r.success) void qc.invalidateQueries({ queryKey: cle }); }, () => qc.invalidateQueries({ queryKey: cle }));
  };
  const rendre = useMutation({
    mutationFn: async ({ a }: { m: MessageStudioDTO; a: ActionStudioDTO }) => {
      const b = blocDe(tableau, a.bloc ?? "");
      if (!b) throw new Error("cette étape n'est plus dans le film");
      const { plan, raison } = planDuBloc(b, tableau, workflows[b.workflow], etatDuBloc, pris, projet);
      if (!plan) throw new Error(raison);
      const r = await studioClient.soumettre([aSoumettre(plan, workflows[b.workflow])]);
      if (!r.success) throw new Error(r.error || "la file a refusé ce rendu");
      return { b, identifiant: plan.identifiant };
    },
    onSuccess: ({ b, identifiant }, { m, a }) => {
      changer((t) => { const x = { rendus: [...(blocDe(t, b.id)?.rendus ?? []), identifiant] }; return estBloc(b) ? modifierBloc(t, b.id, x) : modifierFiche(t, b.id, x); }, true);
      marquer(m, a, "appliquee");
      void qc.invalidateQueries({ queryKey: ["studio", "night"] });
    },
  });
  const effacer = useMutation({ mutationFn: () => studioClient.effacerConversation(projet), onSuccess: () => { poser(() => []); setConfirme(false); } });

  const n = messages.length;
  useEffect(() => { if (fil.current) fil.current.scrollTop = fil.current.scrollHeight; }, [n, enCours]);
  useEffect(() => { saisie.current?.focus(); }, []);
  const partir = () => { const t = brouillon.trim(); if (t && !enCours) envoyer.mutate(t); };
  const ouvert = bloc ? blocDe(tableau, bloc) : undefined;

  return (
    <aside className="st-fiche st-chat" aria-label="Assistant">
      <header>
        <div><h2>Assistant</h2><p>{projet || "Sans projet"}{ouvert ? ` · ${estBloc(ouvert) ? tableau.plans.find((p) => p.id === ouvert.plan)?.nom ?? "" : ouvert.nom} ouvert` : ""}</p></div>
        <Bouton petit onClick={onFermer}>Fermer</Bouton>
      </header>
      <div ref={fil} className="st-fil" role="log" aria-label="Conversation" aria-live="polite" tabIndex={0}>
        {data && !n && !enCours && (
          <div className="st-note">
            <p>Demande une retouche : je propose, tu appliques. Rien ne change et rien ne se rend sans ton clic. Je lis le projet et tes verdicts, je ne vois pas les images.</p>
            <ul className="mt-2 space-y-1.5">{EXEMPLES.map((e) => <li key={e}><button type="button" className="st-lien" onClick={() => { setBrouillon(e); saisie.current?.focus(); }}>{e}</button></li>)}</ul>
          </div>
        )}
        {messages.map((m) => (
          <article key={m.id} className={m.role} aria-label={m.role === "moi" ? "Toi" : "Assistant"}>
            {m.texte && <p className="whitespace-pre-wrap">{m.texte}</p>}
            {m.erreur && <p role="alert" className="text-hermes-alarm">{m.erreur}</p>}
            {m.actions?.map((a) => (
              <Action key={a.id} a={a} tableau={tableau} comfyArrete={comfyArrete} occupe={rendre.isPending} onVoir={() => a.bloc && onOuvrir(a.bloc)}
                onAppliquer={() => { changer((t) => appliquer(t, a)); marquer(m, a, "appliquee"); }} onRendre={() => rendre.mutate({ m, a })} onEcarter={() => marquer(m, a, "ecartee")} />
            ))}
            {m.refus?.length ? <p className="st-note">Laissé de côté : {m.refus.join(" ; ")}.</p> : null}
          </article>
        ))}
        {enRoute && <article className="moi" aria-label="Toi"><p className="whitespace-pre-wrap">{enRoute}</p></article>}
        {enCours && <p role="status" className="st-note">Le modèle lit le projet et répond…</p>}
        <Erreur texte={(error as Error | null)?.message ?? rendre.error?.message ?? envoyer.error?.message ?? effacer.error?.message} />
      </div>
      <form className="st-dire" onSubmit={(e) => { e.preventDefault(); partir(); }}>
        <textarea ref={saisie} aria-label="Ta demande" rows={3} maxLength={4000} value={brouillon} onChange={(e) => setBrouillon(e.target.value)}
          placeholder="Refais le plan 4 plus sombre" className={`${champ} w-full`}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); partir(); } }} />
        <div className="flex flex-wrap items-center gap-2">
          <Bouton type="submit" variante="p" disabled={!brouillon.trim() || Boolean(enCours)}>{enCours ? "Réponse…" : "Demander"}</Bouton>
          <span className="flex-1" />
          {n > 0 && (confirme ? <><Bouton petit variante="a" disabled={effacer.isPending} onClick={() => effacer.mutate()}>Effacer pour toujours</Bouton><Bouton petit onClick={() => setConfirme(false)}>Garder</Bouton></>
            : <Bouton petit onClick={() => setConfirme(true)}>Effacer l&apos;historique…</Bouton>)}
        </div>
      </form>
    </aside>
  );
}
