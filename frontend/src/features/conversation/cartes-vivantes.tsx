"use client";

import { LIBELLE_VERDICT, verdictDe } from "@/features/atelier/verdict";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Clapperboard, Gauge, Hammer, type LucideIcon } from "lucide-react";
import { Bouton } from "@/components/braise";
import { LIBELLE_BLOCAGE, LIBELLE_ETAT, tonDe, type Ton } from "@/features/factory/modele";
import { verdict } from "@/features/arsenal/banc-logique";
import { useStudioNight } from "@/hooks/use-api";
import { useCockpitStore } from "@/hooks/use-store";
import { applicationsClient } from "@/services/api/applications";
import { factoryClient } from "@/services/api/factory";
import { nomModele } from "@/lib/noms";
import { bancClient } from "@/services/api/banc";
import { qualificationClient } from "@/services/api/qualification";
import { CarteAmelioration } from "./carte-amelioration";
import { MiniApplication } from "./mini-application";
import type { AppelOutil } from "./rendu-outils";

/** Ce que l'agent vient de toucher dans Hermes OS (`cockpit.py`, `_carte`). */
export interface CarteVivante { genre: "travail" | "banc" | "studio" | "amelioration" | "application" | "mini"; id: string; titre: string; page: string; fichier?: string }
const GENRES = ["travail", "banc", "studio", "amelioration", "application", "mini"];

/**
 * Les cartes d'un tour, une par objet. Le résultat arrive en texte, parfois réemballé par l'agent dans une chaîne JSON (guillemets
 * échappés) et parfois coupé : on cherche le petit objet `carte` seul au lieu d'exiger un document entier bien formé.
 */
export function cartesDe(appels: AppelOutil[] = []): CarteVivante[] {
  const vues = new Map<string, CarteVivante>();
  for (const a of appels) {
    if (!a.name.endsWith("cockpit_do") || !a.result) continue;
    const m = /"carte"\s*:\s*(\{[^{}]*\})/.exec(a.result.replace(/\\"/g, '"'));
    if (!m) continue;
    try {
      const c = JSON.parse(m[1]!) as CarteVivante;
      if (c.id && GENRES.includes(c.genre)) vues.set(`${c.genre}:${c.id}`, c);
    } catch { /* un titre exotique : pas de carte plutôt qu'une carte fausse */ }
  }
  return [...vues.values()];
}

const COULEUR: Record<Ton, string> = {
  ok: "text-hermes-green", warn: "text-hermes-amber", bad: "text-hermes-red", neutre: "text-hermes-muted", actif: "text-hermes-cyan",
};
const FINIS = new Set(["COMPLETED", "FAILED", "CANCELLED"]);

function Cadre({ icone: Icone, titre, etat, ton, detail, children }: {
  icone: LucideIcon; titre: string; etat: string; ton: Ton; detail?: string; children?: React.ReactNode;
}) {
  return (
    <div role="group" aria-label={titre} className="mb-2 flex flex-wrap items-center gap-3 rounded-lg border border-hermes-border px-3 py-2.5">
      <Icone size={18} aria-hidden className="shrink-0 text-hermes-muted" />
      <div className="min-w-0 flex-1 basis-48">
        <p className="truncate text-corps text-hermes-text-bright" title={titre}>{titre}</p>
        <p className="text-petit" aria-live="polite"><span className={COULEUR[ton]}>{etat}</span>{detail && <span className="text-hermes-muted"> · {detail}</span>}</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}

function Voir({ page, nom }: { page: string; nom: string }) {
  const aller = useCockpitStore((s) => s.setActiveView);
  return <Bouton variante="f" onClick={() => aller(page)}>{nom}</Bouton>;
}

function CarteTravail({ c }: { c: CarteVivante }) {
  const file = useQueryClient();
  const cle = ["chat", "travail", c.id];
  const { data: t, isError } = useQuery({
    queryKey: cle, queryFn: () => factoryClient.detail(c.id), retry: 1,
    refetchInterval: (q) => (q.state.data && FINIS.has(q.state.data.statut) ? false : 5000),
  });
  const agir = useMutation({
    mutationFn: async (geste: "pauser" | "reprendre") => { await factoryClient[geste](c.id); },
    onSettled: () => { void file.invalidateQueries({ queryKey: cle }); },
  });
  if (isError) return <Cadre icone={Hammer} titre={c.titre || c.id} etat="Ce travail n'est plus dans l'Atelier" ton="neutre" />;
  const pauseDemandee = agir.isSuccess && agir.variables === "pauser" && t?.statut !== "PAUSED";
  return (
    <Cadre icone={Hammer} titre={t?.titre || c.titre || c.id} etat={t ? LIBELLE_ETAT[t.statut] : "Lecture…"} ton={t ? tonDe(t) : "neutre"}
      detail={agir.isError ? (agir.error as Error).message : pauseDemandee ? "pause prise à la fin de l'étape"
        : t?.raison_blocage ? LIBELLE_BLOCAGE[t.raison_blocage] ?? t.raison_blocage
          : t?.statut === "COMPLETED" ? LIBELLE_VERDICT[verdictDe(t)] : undefined}>
      {t?.statut === "PAUSED"
        ? <Bouton variante="f" disabled={agir.isPending} onClick={() => agir.mutate("reprendre")}>Reprendre</Bouton>
        : t && t.en_cours && <Bouton variante="f" disabled={agir.isPending || pauseDemandee} onClick={() => agir.mutate("pauser")}>Suspendre</Bouton>}
      <Voir page={c.page} nom="Ouvrir l'Atelier" />
    </Cadre>
  );
}

const ETAT_BANC: Record<string, [string, Ton]> = {
  en_cours: ["En cours", "actif"], terminee: ["Terminé", "ok"], incomplete: ["Incomplet", "warn"], annulee: ["Arrêté", "neutre"],
  echouee: ["En échec", "bad"], interrompue: ["Interrompu", "warn"], en_attente: ["Dans la file", "neutre"], arretee: ["Arrêté", "neutre"],
};

/** Une mesure du nouveau banc ; les anciennes conversations gardent des cartes de l'ancien (`qcamp_…`). */
function CarteMesure({ c }: { c: CarteVivante }) {
  const { data: p, isError } = useQuery({
    queryKey: ["chat", "mesure", c.id], queryFn: () => bancClient.mesure(c.id), retry: 1,
    refetchInterval: (q) => (q.state.data?.fini_le ? false : 8000),
  });
  const [etat, ton] = ETAT_BANC[p?.statut ?? ""] ?? [p?.statut ?? "", "neutre" as Ton];
  return (
    <Cadre icone={Gauge} titre={p?.modeles.map(nomModele).join(" contre ") || c.titre} etat={isError ? "Mesure introuvable" : p ? etat : "Lecture…"} ton={isError || !p ? "neutre" : ton}
      detail={p?.fini_le ? verdict(p) : p?.message || undefined}>
      <Voir page={c.page} nom="Ouvrir l'Arsenal" />
    </Cadre>
  );
}

function CarteBanc({ c }: { c: CarteVivante }) {
  const { data, isError } = useQuery({
    queryKey: ["chat", "banc", c.id], queryFn: () => qualificationClient.campagne(c.id), retry: 1,
    refetchInterval: (q) => (q.state.data?.campagne.fini_le ? false : 8000),
  });
  const k = data?.campagne;
  const [etat, ton] = ETAT_BANC[k?.statut ?? ""] ?? [k?.statut ?? "", "neutre" as Ton];
  return (
    <Cadre icone={Gauge} titre={`Essai de ${k?.modele || c.titre}`} etat={isError ? "Essai introuvable" : k ? etat : "Lecture…"} ton={isError || !k ? "neutre" : ton}
      detail={k?.erreur || undefined}>
      <Voir page={c.page} nom="Ouvrir l'Arsenal" />
    </Cadre>
  );
}

function CarteStudio({ c }: { c: CarteVivante }) {
  const { data } = useStudioNight();
  const enCours = Boolean(data?.en_cours);
  return (
    <Cadre icone={Clapperboard} titre={c.titre === "-" ? "Rendus sans projet" : `Studio, ${c.titre}`} etat={enCours ? "Un rendu tourne" : "Aucun rendu en cours"}
      ton={enCours ? "actif" : "neutre"}>
      <Voir page={c.page} nom="Ouvrir le Studio" />
    </Cadre>
  );
}

/** Ce que Blender, LibreOffice ou Kdenlive vient de rendre : l'image elle-même, pas son chemin (2026-12-24). */
function CarteApplication({ c }: { c: CarteVivante }) {
  const [absente, setAbsente] = useState(false);
  const fichier = c.fichier ?? "", url = applicationsClient.sortieUrl(c.id, fichier);
  const video = /\.mp4$/i.test(fichier), image = /\.(png|jpe?g|webp)$/i.test(fichier);
  return (
    <figure className="mb-2 overflow-hidden rounded-lg border border-hermes-border">
      {absente || (!image && !video) ? null : video
        ? <video src={url} controls preload="metadata" className="max-h-[420px] w-full" onError={() => setAbsente(true)} />
        // eslint-disable-next-line @next/next/no-img-element -- un fichier local servi par le backend, rien à optimiser
        : <a href={url} target="_blank" rel="noreferrer"><img src={url} alt={c.titre || fichier} loading="lazy" className="max-h-[420px] w-full object-contain" onError={() => setAbsente(true)} /></a>}
      <figcaption className="flex flex-wrap items-center gap-3 px-3 py-2 text-petit">
        <span className="min-w-0 flex-1 truncate text-hermes-text-bright" title={fichier}>{c.titre || fichier}</span>
        {absente ? <span className="text-hermes-muted">Ce fichier n&apos;est plus là</span>
          : <a href={url} download={fichier} className="text-hermes-cyan underline-offset-4 hover:underline">Télécharger</a>}
      </figcaption>
    </figure>
  );
}

/** Une action lancée depuis le chat se suit dans le chat (2026-12-24) : son état se relit seul jusqu'à la fin. */
export function CartesVivantes({ appels, gardees, onTexte }: { appels?: AppelOutil[]; gardees?: CarteVivante[]; onTexte?: (t: string) => void }) {
  return (
    <>
      {(appels ? cartesDe(appels) : (gardees ?? []).filter((c) => GENRES.includes(c.genre))).map((c) => (c.genre === "travail" ? <CarteTravail key={c.id} c={c} /> : c.genre === "banc" ? (c.id.startsWith("banc_") ? <CarteMesure key={c.id} c={c} /> : <CarteBanc key={c.id} c={c} />)
        : c.genre === "amelioration" ? <CarteAmelioration key={c.id} id={c.id} titre={c.titre} />
        : c.genre === "mini" ? <MiniApplication key={c.id} id={c.id} titre={c.titre} onTexte={onTexte} />
        : c.genre === "application" ? <CarteApplication key={c.id} c={c} />
        : <CarteStudio key={c.id} c={c} />))}
    </>
  );
}
