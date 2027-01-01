"use client";

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Etiquette, Pt, Segment } from "@/components/braise";
import { useStudioNight } from "@/hooks/use-api";
import { studioClient, type PlanNuitDTO, type PlanSoumisDTO, type WorkflowDTO } from "@/services/api/studio";
import { plansDuProjet } from "./assistant";
import { champ, Erreur, Vignette } from "./champs";
import { aSoumettre, minutesHabituelles, useCarnet, type PlanPrepare } from "./formulaire";
import { ChoixProjet, GestionProjets, useProjetCourant } from "./projets";

const ETAT: Record<string, { l: string; c: string }> = {
  en_attente: { l: "en attente", c: "text-hermes-dim" }, en_cours: { l: "en cours", c: "text-hermes-sodium" },
  retenu: { l: "rendu, relu", c: "text-hermes-arc" }, rejete: { l: "rendu, écarté par le relecteur", c: "text-hermes-gold" },
  // La relecture automatique est coupée depuis le 2026-12-06 : c'est l'opérateur qui juge.
  indetermine: { l: "rendu", c: "text-hermes-arc" }, rendu: { l: "rendu", c: "text-hermes-arc" },
  echoue: { l: "échoué", c: "text-hermes-alarm" }, abandonne: { l: "pas lancé", c: "text-hermes-muted" },
};

/** Coupé par « Tout arrêter » : « pas lancé » mentait, il avait commencé. Le début de phrase vient de `file_de_nuit.py`. */
const coupe = (p: PlanNuitDTO) => p.etat === "abandonne" && p.raison.startsWith("rendu arrêté");

function Ecoule({ depuis, habituel }: { depuis: number; habituel?: number }) {
  const [maintenant, setMaintenant] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setMaintenant(Date.now()), 10000); return () => clearInterval(t); }, []);
  return <span className="b-mono text-hermes-dim"> · {Math.max(0, Math.round((maintenant / 1000 - depuis) / 60))} min{habituel ? ` sur ≈ ${Math.round(habituel)}` : ""}</span>;
}

/** Part attendue d'après le temps écoulé sur la durée habituelle, plafonnée à 97 % : un rendu plus long que d'habitude
 *  ne doit pas afficher « fini ». Les pas et nœuds viennent de ComfyUI et disent où il en est vraiment. */
export function partAttendue(depuis: number, maintenant: number, habituelMin: number): number {
  return Math.min(0.97, Math.max(0, (maintenant - depuis) / 60 / Math.max(habituelMin, 0.5)));
}

function Progression({ depuis, habituel }: { depuis: number; habituel: number }) {
  const [maintenant, setMaintenant] = useState(() => Date.now() / 1000);
  useEffect(() => { const t = setInterval(() => setMaintenant(Date.now() / 1000), 2000); return () => clearInterval(t); }, []);
  const { data: c } = useQuery({ queryKey: ["studio", "progression"], queryFn: () => studioClient.progression(), refetchInterval: 2000 });
  const part = partAttendue(depuis, maintenant, habituel);
  const vivant = c && c.depuis && c.depuis >= depuis - 30 && !c.fini;
  const details = vivant ? [
    c.classe ? `${c.classe}` : null,
    c.pas_total ? `pas ${c.pas}/${c.pas_total}` : null,
    c.noeuds_total ? `nœuds ${c.noeuds_faits}/${c.noeuds_total}` : null,
  ].filter(Boolean).join(" · ") : "";
  return (
    <div className="mt-1 space-y-0.5">
      <div role="progressbar" aria-label="Avancement du rendu" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(part * 100)}
        className="h-1.5 w-full bg-hermes-elevated">
        <div className="h-full bg-hermes-sodium transition-[width] duration-1000" style={{ width: `${part * 100}%` }} />
      </div>
      {vivant && c.pas_total ? (
        <div className="h-1 w-full bg-hermes-elevated" aria-label="Pas de l'étape en cours">
          <div className="h-full bg-hermes-cyan" style={{ width: `${(100 * (c.pas ?? 0)) / c.pas_total}%` }} />
        </div>) : null}
      <span className="block b-mono text-corps text-hermes-dim">≈ {Math.round(part * 100)} % du temps habituel{details ? ` · ${details}` : ""}</span>
    </div>
  );
}

function LigneRendu({ p, w, enCours, situation, montrerProjet }: { p: PlanNuitDTO; w?: WorkflowDTO; enCours: boolean; situation?: { projet: string; plan: string }; montrerProjet: boolean }) {
  const qc = useQueryClient();
  const retirer = useMutation({
    mutationFn: () => studioClient.retirerDeLaFile(p.identifiant),
    onSettled: () => void qc.invalidateQueries({ queryKey: ["studio", "night"] }),
  });
  const relancer = useMutation({
    mutationFn: () => studioClient.relancerPlan(p.identifiant),
    onSettled: () => void qc.invalidateQueries({ queryKey: ["studio", "night"] }),
  });
  const fichier = p.fichiers[p.fichiers.length - 1];
  const e = ETAT[p.etat];
  return (
    <li className="flex items-start gap-2.5 text-corps">
      {fichier ? <a href={studioClient.fichierUrl(fichier)} target="_blank" rel="noreferrer" aria-label={`Ouvrir ${p.identifiant}`}><Vignette valeur={fichier} genre={w?.sortie ?? (/\.(png|jpe?g|webp)$/i.test(fichier) ? "image" : "video")} /></a>
        : <span className="mt-1.5"><Pt etat={p.etat === "en_cours" ? "v" : p.etat === "echoue" ? "a" : undefined} /></span>}
      <div className="min-w-0 flex-1">
        <b className="font-semibold text-hermes-text">{situation?.plan || p.identifiant}</b>{" "}
        <span className={e?.c}>{coupe(p) ? "arrêté" : e?.l ?? p.etat}</span>
        {p.etat === "en_cours" && p.debut ? <Ecoule depuis={p.debut} habituel={w && minutesHabituelles(w)} /> : null}
        {p.duree_s > 0 && <span className="b-mono text-hermes-dim"> · {(p.duree_s / 60).toFixed(p.duree_s < 600 ? 1 : 0)} min</span>}
        {p.etat === "en_cours" && p.debut ? <Progression depuis={p.debut} habituel={w ? minutesHabituelles(w) : 10} /> : null}
        <span className="block text-corps text-hermes-muted">{w?.titre ?? p.gabarit}{p.depend_de ? ` · depuis « ${p.depend_de} »` : ""}{montrerProjet ? ` · ${situation?.projet || "sans projet"}` : ""}</span>
        {situation?.plan && <span className="block text-corps text-hermes-muted">{p.identifiant}</span>}
        {p.raison && p.raison !== "aucun relecteur fourni" && <span className="block text-corps text-hermes-muted">{p.raison}</span>}
        <Erreur texte={retirer.data && !retirer.data.success ? retirer.data.error : retirer.error?.message} />
        <Erreur texte={relancer.data && !relancer.data.success ? relancer.data.error : relancer.error?.message} />
        {relancer.data?.success && <span className="block text-corps text-hermes-arc">Relancé : {relancer.data.identifiants?.join(", ")}</span>}
      </div>
      {enCours && p.etat === "en_attente" && <Bouton petit disabled={retirer.isPending} onClick={() => retirer.mutate()}>Retirer</Bouton>}
      {(p.etat === "echoue" || p.etat === "abandonne") && !relancer.data?.success && (
        <Bouton petit aria-label={`Relancer ${p.identifiant}`} title="Mêmes réglages, avec les plans qui attendaient celui-ci" disabled={relancer.isPending} onClick={() => relancer.mutate()}>
          {relancer.isPending ? "Envoi…" : "Relancer"}</Bouton>)}
    </li>
  );
}

export const QUAND = [{ id: "chaque", l: "à chaque rendu" }, { id: "fin", l: "quand toute la file est finie" }, { id: "echec", l: "seulement en cas d'échec" }, { id: "jamais", l: "jamais" }];

/** Quand le téléphone sonne ; gardé par le serveur, donc le même choix partout. Un échec prévient aussi à « la file finie ». */
function Prevenir() {
  const { valeur, pret, ecrire, erreur } = useCarnet<{ quand?: string }>("notifications", {});
  return (
    <label className="flex flex-wrap items-center gap-2 text-corps text-hermes-text">Prévenir le téléphone
      <select aria-label="Prévenir le téléphone" disabled={!pret} value={valeur.quand ?? "chaque"} onChange={(e) => ecrire(() => ({ quand: e.target.value }))} className={champ}>
        {QUAND.map((q) => <option key={q.id} value={q.id}>{q.l}</option>)}
      </select>
      <Erreur texte={erreur?.message} />
    </label>
  );
}

const heure = (t: number) => new Date(t * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });

/** Les minutes qu'il reste à la file qui tourne : le rendu en cours pour ce qui lui manque, les autres en entier. */
export function minutesRestantes(plans: PlanNuitDTO[], habituel: (w: string) => number, maintenant: number): number {
  return plans.reduce((s, p) => {
    const m = habituel(p.gabarit ?? "");
    if (p.etat === "en_cours") return s + Math.max(1, m - (p.debut ? (maintenant - p.debut) / 60 : 0));
    return p.etat === "en_attente" ? s + m : s;
  }, 0);
}

/** L'instant du prochain passage à cette heure-là. */
export function prochain(hhmm: string, maintenant = new Date()): number {
  const [h, m] = hhmm.split(":").map(Number);
  const d = new Date(maintenant); d.setHours(h, m, 0, 0);
  if (d <= maintenant) d.setDate(d.getDate() + 1);
  return d.getTime() / 1000;
}

/** Un plan programmé redevient un plan préparé. */
export function enPrepare(p: PlanSoumisDTO): PlanPrepare {
  const { prefixe: _prefixe, ...parametres } = p.parametres;
  return { nom: "", identifiant: p.identifiant, workflow: p.gabarit, consigne: p.consigne, parametres, source: p.depend_de ?? "", minutes: p.minutes ? String(p.minutes) : "", ...(p.projet ? { projet: p.projet } : {}) };
}

function DepartDeNuit({ plans, workflows, envoyer, onPartis, onRepris }: {
  plans: PlanPrepare[]; workflows: Record<string, WorkflowDTO>; envoyer: boolean; onPartis: () => void; onRepris: (plans: PlanPrepare[]) => void;
}) {
  const qc = useQueryClient();
  const [a, setA] = useState("01:00");
  const { data } = useQuery({ queryKey: ["studio", "depart"], queryFn: () => studioClient.departDeNuit(), refetchInterval: 30000 });
  const relire = () => void qc.invalidateQueries({ queryKey: ["studio", "depart"] });
  const programmer = useMutation({
    mutationFn: () => studioClient.programmerNuit(plans.map((p) => ({ ...aSoumettre(p, workflows[p.workflow]), envoyer })), prochain(a)),
    onSuccess: (r) => { if (r.success) onPartis(); }, onSettled: relire,
  });
  const annuler = useMutation({ mutationFn: () => studioClient.annulerDepart(), onSuccess: (r) => onRepris(r.plans.map(enPrepare)), onSettled: relire });
  const prevu = data?.prevu;
  if (prevu) {
    return (
      <div className="flex flex-wrap items-center gap-2 text-corps text-hermes-text">
        <p className={prevu.erreur ? "text-hermes-alarm" : ""}>{prevu.erreur ? `Départ de ${heure(prevu.a)} : ${prevu.erreur}.` : `${prevu.plans.length} plan${prevu.plans.length > 1 ? "s partent" : " part"} à ${heure(prevu.a)}, écran fermé ou non.`}</p>
        <Bouton petit disabled={annuler.isPending} onClick={() => annuler.mutate()}>{prevu.erreur ? "Remettre dans les préparés" : "Annuler le départ"}</Bouton>
        <Erreur texte={annuler.error?.message} />
      </div>
    );
  }
  if (!plans.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 text-corps text-hermes-muted">
      <Bouton petit disabled={programmer.isPending} onClick={() => programmer.mutate()}>Lancer cette nuit</Bouton>à
      <input type="time" aria-label="Heure de départ" value={a} onChange={(e) => e.target.value && setA(e.target.value)} className={champ} />
      <Erreur texte={programmer.data && !programmer.data.success ? programmer.data.error : programmer.error?.message} />
    </div>
  );
}

/** Ce qui est préparé, ce qui tourne, ce qui est fini : la file sert de jour comme de nuit. */
export function FileNoeud({ plans, setPlans, workflows, onModifier }: {
  plans: PlanPrepare[];
  setPlans: (f: (p: PlanPrepare[]) => PlanPrepare[]) => void;
  workflows: Record<string, WorkflowDTO>;
  onModifier: (p: PlanPrepare) => void;
}) {
  const qc = useQueryClient();
  const { data } = useStudioNight();
  const [confirme, setConfirme] = useState(false);
  const [envoyer, setEnvoyer] = useState(false);
  const [projet, setProjet] = useProjetCourant();
  // La file est commune à tous les projets : dans Prométhée, elle montrait les rendus de Bleach (audit du 2026-12-23).
  // Ce qui part, l'heure de fin et « Tout arrêter » portent toujours sur la file entière.
  const [portee, setPortee] = useState<"projet" | "tous">("projet");
  const connus = plans.filter((p) => workflows[p.workflow]);
  const lancer = useMutation({
    mutationFn: () => studioClient.soumettre(connus.map((p) => ({ ...aSoumettre(p, workflows[p.workflow]), envoyer }))),
    onSuccess: (r) => { if (r.success) { const partis = new Set(connus.map((p) => p.identifiant)); setPlans((x) => x.filter((p) => !partis.has(p.identifiant))); } },
    onSettled: () => void qc.invalidateQueries({ queryKey: ["studio", "night"] }),
  });
  const arreter = useMutation({
    mutationFn: () => studioClient.arreterNuit(),
    onSettled: () => { setConfirme(false); void qc.invalidateQueries({ queryKey: ["studio"] }); },
  });
  const deplacer = (i: number, d: -1 | 1) => setPlans((p) => {
    const n = [...p]; const j = i + d;
    if (j < 0 || j >= n.length) return p;
    [n[i], n[j]] = [n[j], n[i]]; return n;
  });
  const total = connus.reduce((s, p) => s + minutesHabituelles(workflows[p.workflow]), 0);
  const r = data?.rapport;
  const maintenant = Date.now() / 1000;
  const situations = data?.situations ?? {};
  // Un serveur qui ne dit pas les projets (ou une file vide de ce projet pendant qu'un autre rend) ne cache rien.
  const miens = r ? (data?.situations ? plansDuProjet(r.plans, situations, projet) : r.plans) : [];
  const montres = portee === "projet" ? miens : r?.plans ?? [];
  const ailleurs = (r?.plans.length ?? 0) - miens.length;
  const restantes = data?.en_cours && r ? minutesRestantes(r.plans, (w) => (workflows[w] ? minutesHabituelles(workflows[w]) : 10), maintenant) : 0;
  return (
    <div className="st-file">
      <section className="space-y-2">
        <Etiquette>Préparés</Etiquette>
        <div className="flex flex-wrap items-center gap-2 text-corps text-hermes-muted">
          Nouveaux plans rangés dans
          <ChoixProjet label="Projet des nouveaux plans" valeur={projet} onChange={setProjet} />
          <GestionProjets choisi={projet} onChoisir={setProjet} />
        </div>
        {plans.length === 0 && <p className="text-corps text-hermes-muted">Rien de préparé. « Préparer pour cette nuit » depuis une étape, ou « Fabriquer » pour partir tout de suite.</p>}
        <ol className="space-y-1.5">
          {plans.map((p, i) => (
            <li key={p.identifiant} className="border border-hermes-border px-3 py-2">
              <p className="text-corps"><span className="b-mono text-hermes-text">{i + 1}. {p.identifiant}</span>{" "}
                <span className="text-hermes-muted">{workflows[p.workflow]?.titre ?? `${p.workflow} (retiré)`}{p.source ? ` · depuis « ${p.source} »` : ""}</span></p>
              {p.consigne && <p className="mt-0.5 line-clamp-2 text-corps text-hermes-muted">{p.consigne}</p>}
              <div className="mt-1 flex items-center gap-1.5 text-corps text-hermes-muted">Projet
                <ChoixProjet label={`Projet de ${p.identifiant}`} valeur={p.projet ?? ""}
                  onChange={(v) => setPlans((x) => x.map((y) => (y.identifiant === p.identifiant ? { ...y, projet: v || undefined } : y)))} /></div>
              <div className="mt-1.5 flex flex-wrap gap-1">
                <Bouton petit aria-label={`Monter ${p.identifiant}`} disabled={i === 0} onClick={() => deplacer(i, -1)}>↑</Bouton>
                <Bouton petit aria-label={`Descendre ${p.identifiant}`} disabled={i === plans.length - 1} onClick={() => deplacer(i, 1)}>↓</Bouton>
                <Bouton petit disabled={!workflows[p.workflow]} onClick={() => onModifier(p)}>Modifier</Bouton>
                <Bouton petit aria-label={`Retirer ${p.identifiant}`} onClick={() => setPlans((x) => x.filter((y) => y.identifiant !== p.identifiant))}>Retirer</Bouton>
              </div>
            </li>
          ))}
        </ol>
        {connus.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <Bouton variante="p" disabled={lancer.isPending} onClick={() => lancer.mutate()}>{lancer.isPending ? "Envoi…" : `Lancer ${connus.length} plan${connus.length > 1 ? "s" : ""}`}</Bouton>
            <label className="flex items-center gap-1.5 text-corps text-hermes-text">
              <input type="checkbox" checked={envoyer} onChange={(e) => setEnvoyer(e.target.checked)} />Envoyer sur Telegram à la fin</label>
            <span className="text-corps text-hermes-muted">{total < 90 ? `${Math.round(total)} min` : `${(total / 60).toFixed(1).replace(".", ",")} h`}, fini vers {heure(maintenant + (restantes + total) * 60)}</span>
          </div>
        )}
        <DepartDeNuit plans={connus} workflows={workflows} envoyer={envoyer}
          onPartis={() => { const partis = new Set(connus.map((p) => p.identifiant)); setPlans((x) => x.filter((p) => !partis.has(p.identifiant))); }}
          onRepris={(rendus) => setPlans((x) => [...x, ...rendus.filter((p) => !x.some((y) => y.identifiant === p.identifiant))])} />
        <Erreur texte={lancer.data && !lancer.data.success ? lancer.data.error : lancer.error?.message} />
      </section>

      <section className="space-y-2">
        <Etiquette>{data?.en_cours ? "En cours" : "Dernière file"}</Etiquette>
        {restantes > 0 && <p className="text-corps text-hermes-text">Tout sera fini vers {heure(maintenant + restantes * 60)}.</p>}
        {!data && <p className="b-mono text-corps text-hermes-dim">Lecture du journal…</p>}
        {data && !r && <p className="text-corps text-hermes-muted">Aucun rendu consigné.</p>}
        {r && (
          <>
            {!data?.en_cours && <p className="b-mono text-corps text-hermes-dim">{new Date(r.debut * 1000).toLocaleString("fr-FR")} · {Math.round(r.duree_s / 60)} min</p>}
            {r.arret_anticipe && <p className="text-corps text-hermes-gold">{r.arret_anticipe}</p>}
            {ailleurs > 0 && (
              <Segment label="Rendus affichés" valeur={portee} onChange={setPortee}
                options={[{ id: "projet", label: `${projet || "Sans projet"} · ${miens.length}` }, { id: "tous", label: `Tous les projets · ${r.plans.length}` }]} />
            )}
            {!montres.length && <p className="text-corps text-hermes-muted">Aucun rendu de {projet || "« Sans projet »"} dans cette file{ailleurs ? `, ${ailleurs} pour d'autres projets` : ""}.</p>}
            <ul className="max-h-[520px] space-y-2 overflow-y-auto">
              {montres.map((p) => <LigneRendu key={p.identifiant} p={p} w={workflows[p.gabarit ?? ""]} enCours={Boolean(data?.en_cours)} situation={situations[p.identifiant]} montrerProjet={portee === "tous" && ailleurs > 0} />)}
            </ul>
          </>
        )}
        {data?.en_cours && (confirme ? (
          <p className="flex flex-wrap items-center gap-2 text-corps text-hermes-alarm">Le rendu en cours sera perdu.
            <Bouton petit variante="a" disabled={arreter.isPending} onClick={() => arreter.mutate()}>{arreter.isPending ? "Arrêt…" : "Arrêter quand même"}</Bouton>
            <Bouton petit onClick={() => setConfirme(false)}>Continuer</Bouton></p>
        ) : <Bouton petit onClick={() => setConfirme(true)}>Tout arrêter</Bouton>)}
        <Erreur texte={arreter.data && !arreter.data.success ? arreter.data.error : arreter.error?.message} />
      </section>
      <section className="space-y-2"><Prevenir />
      <p className="text-corps text-hermes-muted">Un plan qui finirait moins de 30 min avant le briefing n&apos;est pas lancé : la carte doit être libre.</p></section>
    </div>
  );
}
