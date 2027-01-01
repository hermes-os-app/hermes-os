"use client";

import { useEffect, useMemo, useState } from "react";
import { Bot, Brain, Clapperboard, FolderGit2, Hammer, MessageSquare, MessageSquarePlus, NotebookText, Power, type LucideIcon } from "lucide-react";
import { useCockpitStore } from "@/hooks/use-store";
import { conversationClient, projectsClient } from "@/services/client";
import { studioClient } from "@/services/api/studio";
import { rechercheClient, type PassageDTO } from "@/services/api/recherche";
import { runtimeServicesClient } from "@/services/runtime-services-client";
import { useBrouillons } from "@/features/conversation/brouillons";
import { choisirProjetStudio } from "@/features/studio/projet-courant";
import { estEssai } from "@/lib/projets";

/** Ce que la palette trouve en plus des écrans (audit E1) : « promethee » ou « démarrer comfyui » ne donnaient rien. */
export interface ElementPalette {
  id: string;
  label: string;
  detail?: string;
  group: string;
  icon: LucideIcon;
  agir: () => void | Promise<unknown>;
}

interface Donnees { conversations: ElementPalette[]; films: ElementPalette[]; projets: ElementPalette[]; services: ElementPalette[] }
const VIDES: Donnees = { conversations: [], films: [], projets: [], services: [] };
/** Par famille : au-delà, préciser la recherche va plus vite que lire. */
const PAR_FAMILLE = 6;

export const sansAccent = (t: string) => t.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
/** Tous les mots tapés, dans n'importe quel ordre. */
export function correspond(texte: string, recherche: string): boolean {
  const cible = sansAccent(texte);
  return sansAccent(recherche).split(/\s+/).filter(Boolean).every((mot) => cible.includes(mot));
}

const aller = (vue: string, param?: string) => useCockpitStore.getState().setActiveView(vue, param);

async function charger(): Promise<Donnees> {
  // Chaque source à part : un service éteint retire sa famille, pas la palette.
  const [conv, films, projets, services] = await Promise.allSettled([
    conversationClient.sessions({ limit: 200 }), studioClient.projets(), projectsClient.list(), runtimeServicesClient.list(),
  ]);
  return {
    conversations: conv.status !== "fulfilled" ? [] : conv.value.sessions.filter((s) => s.title).map((s) => ({
      id: `conversation:${s.session_id}`, label: s.title, group: "Conversation", icon: MessageSquare,
      agir: () => aller("conversation", s.session_id),
    })),
    films: films.status !== "fulfilled" ? [] : films.value.projets.map((p) => ({
      id: `film:${p.nom}`, label: p.nom.replaceAll("-", " "), group: "Studio", icon: Clapperboard,
      agir: () => { choisirProjetStudio(p.nom); aller("studio"); },
    })),
    projets: projets.status !== "fulfilled" ? [] : projets.value.filter((p) => !estEssai(p)).map((p) => ({
      id: `projet:${p.id}`, label: p.name, detail: "Nouvelle conversation dans ce projet", group: "Projet", icon: FolderGit2,
      agir: () => ouvrirNouvelle({ projet: p.id }),
    })),
    services: services.status !== "fulfilled" ? [] : services.value.services.filter((s) => s.controllable && !s.active).map((s) => ({
      id: `service:${s.id}`, label: `Démarrer ${s.label}`, group: "Service", icon: Power,
      agir: () => runtimeServicesClient.action(s.id, "start"),
    })),
  };
}

/** Une conversation neuve, liée au projet voulu, avec la demande déjà écrite. Rien ne part sans Entrée. */
export async function ouvrirNouvelle({ projet, texte }: { projet?: string; texte?: string } = {}): Promise<void> {
  const { session_id } = await conversationClient.start();
  if (projet) await conversationClient.bindProject(session_id, projet);
  if (texte) useBrouillons.getState().garder(session_id, texte);
  aller("conversation", session_id);
}

const FAMILLES: Record<PassageDTO["famille"], { group: string; icon: LucideIcon }> = {
  note: { group: "Note", icon: NotebookText }, message: { group: "Message", icon: MessageSquare },
  travail: { group: "Travail", icon: Hammer }, souvenir: { group: "Souvenir", icon: Brain },
};

function passage(r: PassageDTO): ElementPalette {
  const surPlace = ["localhost", "127.0.0.1"].includes(window.location.hostname);
  return {
    id: r.id, label: r.titre, detail: r.extrait, ...FAMILLES[r.famille],
    // Obsidian n'ouvre la note que sur la machine qui la porte ; ailleurs, elle se lit dans la Mémoire.
    agir: () => { if (r.lien && surPlace) window.location.href = `obsidian://open?path=${encodeURIComponent(r.lien)}`; else aller(r.vue, r.param ?? undefined); },
  };
}

/** Ce que contiennent notes, messages, travaux et souvenirs, une fois la frappe posée. */
function usePassages(ouverte: boolean, recherche: string): ElementPalette[] {
  const [trouve, setTrouve] = useState<{ q: string; passages: ElementPalette[] }>({ q: "", passages: [] });
  const q = recherche.trim();
  useEffect(() => {
    if (!ouverte || q.length < 3) return;
    let vivant = true;
    const attente = window.setTimeout(() => {
      rechercheClient.chercher(q).then((r) => { if (vivant) setTrouve({ q, passages: r.resultats.map(passage) }); })
        // Une recherche en échec laisse la palette comme avant : écrans, films et conversations par leur nom.
        .catch(() => { if (vivant) setTrouve({ q, passages: [] }); });
    }, 180);
    return () => { vivant = false; window.clearTimeout(attente); };
  }, [ouverte, q]);
  // Les passages d'une frappe précédente ne restent pas sous une autre question.
  return useMemo(() => (trouve.q === q ? trouve.passages : []), [trouve, q]);
}

export function useElementsPalette(ouverte: boolean, recherche: string): ElementPalette[] {
  const [donnees, setDonnees] = useState<Donnees>(VIDES);
  const passages = usePassages(ouverte, recherche);
  useEffect(() => {
    if (!ouverte) return;
    let vivant = true;
    void charger().then((d) => { if (vivant) setDonnees(d); });
    return () => { vivant = false; };
  }, [ouverte]);

  return useMemo(() => {
    const q = recherche.trim();
    if (!q) return [];
    const nouvelle: ElementPalette = { id: "action:nouvelle", label: "Nouvelle conversation", group: "Dialogue", icon: MessageSquarePlus, agir: () => ouvrirNouvelle() };
    const trouves = [[nouvelle], donnees.services, donnees.films, donnees.projets, donnees.conversations]
      .flatMap((famille) => famille.filter((e) => correspond(`${e.label} ${e.group}`, q)).slice(0, PAR_FAMILLE));
    // Une phrase est une demande, pas un nom d'écran.
    const demande: ElementPalette[] = /\S\s+\S/.test(q)
      ? [{ id: "action:demander", label: `Demander à Hermes : « ${q} »`, group: "Dialogue", icon: Bot, agir: () => ouvrirNouvelle({ texte: q }) }]
      : [];
    // Les passages arrivent après la frappe : en dernier, pour ne rien pousser sous un curseur déjà posé.
    const deja = new Set(trouves.map((e) => e.id));
    return [...trouves, ...demande, ...passages.filter((e) => !deja.has(e.id.replace(/^message:/, "conversation:")))];
  }, [donnees, recherche, passages]);
}
