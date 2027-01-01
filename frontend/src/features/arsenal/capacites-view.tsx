"use client";

/** Arsenal › Capacités — ce que l'agent sait faire (compétences, outils, serveurs) dans une seule liste cherchable, avec ce que
 *  ça lui coûte. Installer, évaluer et suivre se déplient ; « non mesuré » s'écrit quand personne ne l'a mesuré. */
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bouton, Segment } from "@/components/braise";
import { Jauge, Repli, styles, Tableau } from "@/features/atelier/pieces";
import { useAgentTools, useIntelligenceCapabilities, useMCPServers } from "@/hooks/use-api";
import { useCockpitStore } from "@/hooks/use-store";
import { pluriel } from "@/lib/noms";
import { skillsClient } from "@/services/client";
import { BancImpact, Candidates } from "./capacites-apprentissage";
import { Brouillons } from "./capacites-brouillons";
import { Installer } from "./capacites-installer";
import {
  budget, construireLignes, CONFIANCE, enAlerte, filtrer, filtreDemande, formatJetons, groupes, nomLigne, nomRisque, PROVENANCE, signables,
  type Filtre, type Genre, type Ligne, type ServeurMcp,
} from "./capacites-logique";
import { Etat, messageErreur } from "./capacites-pieces";
import { CoteTechnique } from "./capacites-pieds";
import { BoutonSigner } from "./capacites-signer";
import { LigneDetail } from "./capacites-skill-detail";
import { OngletGouvernance, OngletRuns, OngletVersions } from "./capacites-suivi";

/** Une liste de 86 compétences ne se lit pas : vingt lignes, la recherche, puis la suite à la demande. */
const PAS = 20;
const GENRES: Record<Genre, string> = { skill: "Compétence", outil: "Outil", mcp: "Serveur" };

export function CapacitesView() {
  // Lu une fois : la vue est remontée à chaque changement de paramètre ; `skills` et `outils` viennent d'ALIAS_VUES.
  const [filtre, setFiltre] = useState<Filtre>(() => filtreDemande(useCockpitStore.getState().activeViewParam));
  const [texte, setTexte] = useState("");
  const [groupe, setGroupe] = useState<{ genre: Genre; nom: string } | null>(null);
  const [ouverte, setOuverte] = useState<string | null>(null);
  const [limite, setLimite] = useState(PAS);

  const agent = useQuery({ queryKey: ["skills", "agent"], queryFn: () => skillsClient.agentSkills(), staleTime: 60_000 });
  const caps = useIntelligenceCapabilities();
  const outilsAgent = useAgentTools();
  const mcp = useMCPServers();

  const lignes = useMemo(
    () => construireLignes({
      agent: agent.data, caps: caps.data, outilsAgent: outilsAgent.data,
      serveurs: (Array.isArray(mcp.data) ? mcp.data : []) as unknown as ServeurMcp[],
    }),
    [agent.data, caps.data, outilsAgent.data, mcp.data],
  );
  const visibles = useMemo(() => filtrer(lignes, { filtre, texte, groupe }), [lignes, filtre, texte, groupe]);
  const n = (g: Genre) => lignes.filter((l) => l.genre === g).length;
  // Une source lente ne masque pas ce que l'autre a déjà rendu.
  const chargement = visibles.length === 0 && (agent.isLoading || caps.isLoading || outilsAgent.isLoading);
  const alertes = enAlerte(lignes);

  const changer = (suite: () => void) => { suite(); setOuverte(null); setLimite(PAS); };
  const montrer = (l: Ligne) => { changer(() => { setFiltre("skills"); setGroupe(null); setTexte(l.nom); }); setOuverte(l.cle); };

  return (
    <div className="space-y-6">
      <Cout b={budget(caps.data)} nOutils={caps.data?.totals.tools ?? 0} nSkills={caps.data?.totals.skills ?? 0} erreur={caps.isError} chargement={caps.isLoading} />

      {alertes.length ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text">
          <span>{alertes.length > 1 ? `${alertes.length} compétences ne sont plus` : "Une compétence n'est plus"} dans l&apos;état où {alertes.length > 1 ? "tu les as signées ou installées" : "tu l'as signée ou installée"}.</span>
          {alertes.slice(0, 3).map((l) => <Bouton key={l.cle} onClick={() => montrer(l)}>Voir {l.nom}</Bouton>)}
        </div>
      ) : null}

      <section aria-label="Liste des capacités" className="space-y-4">
        <Segment<Filtre>
          label="Genre de capacité" valeur={filtre} onChange={(f) => changer(() => { setFiltre(f); setGroupe(null); })}
          options={[
            { id: "skills", label: `Compétences ${n("skill")}` }, { id: "outils", label: `Outils ${n("outil")}` },
            { id: "mcp", label: `Serveurs ${n("mcp")}` }, { id: "tout", label: "Tout" },
          ]}
        />
        <div className="flex flex-wrap items-end gap-4">
          <label className="block w-full max-w-xs text-petit text-hermes-muted">Chercher
            <input type="search" value={texte} onChange={(e) => changer(() => setTexte(e.target.value))} placeholder="un nom, un sujet" className="b-champ mt-1 w-full !text-corps" />
          </label>
          <ChoixGroupe lignes={lignes} filtre={filtre} groupe={groupe} onGroupe={(g) => changer(() => setGroupe(g))} />
          {filtre === "skills" ? <BoutonSigner noms={signables(agent.data)} /> : null}
        </div>

        {agent.isError && caps.isError ? (
          <p role="alert" className="text-corps text-hermes-alarm">Les capacités sont illisibles : {messageErreur(agent.error ?? caps.error, "cause inconnue")}</p>
        ) : chargement ? <p className="text-corps text-hermes-muted">Lecture des capacités…</p> : visibles.length === 0 ? (
          <p className="text-corps text-hermes-muted">{texte.trim() || groupe ? "Aucune capacité ne correspond à cette recherche." : "Rien à montrer ici."}</p>
        ) : (
          <Liste lignes={visibles.slice(0, limite)} mele={filtre === "tout"} filtre={filtre} ouverte={ouverte} onOuvrir={(k) => setOuverte((o) => (o === k ? null : k))} />
        )}
        {visibles.length > limite ? (
          <div className="flex flex-wrap items-center gap-3">
            <Bouton onClick={() => setLimite((x) => x + PAS)}>Voir {Math.min(PAS, visibles.length - limite)} de plus</Bouton>
            <span className="text-petit text-hermes-muted">{limite} sur {visibles.length}</span>
          </div>
        ) : null}
      </section>

      <div>
        <Repli titre="Installer une compétence"><Installer /></Repli>
        <Repli titre="Tirées de tes réussites"><Brouillons /></Repli>
        <Repli titre="Idées tirées de ton usage"><Candidates /></Repli>
        <Repli titre="Une compétence aide-t-elle vraiment ?"><BancImpact /></Repli>
        <Repli titre="Installées et vérifiées"><OngletGouvernance /></Repli>
        <Repli titre="Historique des changements"><OngletVersions /></Repli>
        <Repli titre="Changements par mission"><OngletRuns /></Repli>
        <Repli titre="Côté technique"><CoteTechnique correlation={agent.data?.correlation_impossible} /></Repli>
      </div>
    </div>
  );
}

/** Ce que coûtent les outils à chaque message. Illisible se dit : une jauge à 0 se lirait « gratuit ». */
function Cout({ b, nOutils, nSkills, erreur, chargement }: { b: ReturnType<typeof budget>; nOutils: number; nSkills: number; erreur: boolean; chargement: boolean }) {
  if (chargement) return <p className="text-corps text-hermes-muted">Lecture du coût en contexte…</p>;
  if (erreur || !b) return <p role="alert" className="text-corps text-hermes-alarm" title="/intelligence/capabilities">Le coût en contexte est illisible : la liste s&apos;affiche sans lui.</p>;
  const fenetres = b.fenetresSkills.toLocaleString("fr-FR", { maximumFractionDigits: 1 });
  return (
    <div className="max-w-xl space-y-2">
      <p className="text-lu text-hermes-text">Décrire {nOutils > 1 ? `ses ${nOutils} outils` : "son outil"} à l&apos;agent prend <b className="font-medium text-hermes-text-bright">{Math.round(b.partOutils)} %</b> d&apos;un contexte de {Math.round(b.fenetre / 1024)} k.</p>
      <Jauge nom="Place prise par les outils" part={b.outils / b.fenetre} texte={`${formatJetons(b.outils)} jetons`} />
      <p className="text-petit text-hermes-muted">{nSkills ? `Ouvertes toutes ensemble, les ${pluriel(nSkills, "compétence")} rempliraient ${fenetres} contextes. ` : ""}Estimation, un jeton pour quatre caractères.</p>
    </div>
  );
}

/** Le domaine d'une compétence ou la famille d'un outil : un menu nommé, à la place de quarante petits boutons empilés. */
function ChoixGroupe({ lignes, filtre, groupe, onGroupe }: {
  lignes: Ligne[]; filtre: Filtre; groupe: { genre: Genre; nom: string } | null; onGroupe: (g: { genre: Genre; nom: string } | null) => void;
}) {
  const genre: Genre | null = filtre === "skills" ? "skill" : filtre === "outils" ? "outil" : null;
  const choix = genre ? groupes(lignes, genre) : [];
  if (!genre || choix.length < 2) return null;
  return (
    <label className="block text-petit text-hermes-muted">{genre === "skill" ? "Domaine" : "Famille"}
      <select value={groupe?.nom ?? ""} onChange={(e) => onGroupe(e.target.value ? { genre, nom: e.target.value } : null)} className="b-champ mt-1 !w-56 !text-corps">
        <option value="">Tous</option>
        {choix.map((g) => <option key={g.nom} value={g.nom}>{g.nom.replace(/[_-]/g, " ")} ({g.n})</option>)}
      </select>
    </label>
  );
}

function Liste({ lignes, mele, filtre, ouverte, onOuvrir }: { lignes: Ligne[]; mele: boolean; filtre: Filtre; ouverte: string | null; onOuvrir: (cle: string) => void }) {
  const etat = filtre === "skills" ? "Signature" : filtre === "outils" ? "Ce qu'il peut faire" : "État";
  const colonnes = mele ? 5 : 4;
  return (
    <Tableau nom="Capacités de l'agent">
      <thead><tr>
        <th scope="col">Nom</th>
        {mele ? <th scope="col">Genre</th> : null}
        <th scope="col" className={styles.secondaire}>Origine</th>
        <th scope="col">{etat}</th>
        <th scope="col" className={styles.n}>Coût en jetons</th>
      </tr></thead>
      <tbody>
        {lignes.map((l) => [
          <tr key={l.cle} data-choisi={ouverte === l.cle}>
            <th scope="row" className="w-1/2">
              <button type="button" className={styles.ligneBouton} title={l.nom} aria-expanded={ouverte === l.cle} onClick={() => onOuvrir(l.cle)}>
                {nomLigne(l)}
                {l.description ? <span className="line-clamp-1 text-petit text-hermes-muted">{l.description}</span> : null}
              </button>
            </th>
            {mele ? <td>{GENRES[l.genre]}</td> : null}
            <td className={styles.secondaire}><span className="text-hermes-muted" title={l.provenancePreuve}>{l.genre === "skill" ? (l.provenance ? PROVENANCE[l.provenance] ?? l.provenance : "inconnue") : l.origine}</span></td>
            <td><EtatLigne l={l} /></td>
            <td className={styles.n}>{l.jetons == null ? <span className="text-hermes-muted">non mesuré</span> : formatJetons(l.jetons)}</td>
          </tr>,
          ouverte === l.cle ? <tr key={`${l.cle}/detail`}><td colSpan={colonnes}><LigneDetail l={l} /></td></tr> : null,
        ])}
      </tbody>
    </Tableau>
  );
}

function EtatLigne({ l }: { l: Ligne }) {
  if (l.genre === "mcp") return <Etat ton={l.etat === "connecté" ? "ok" : "neutre"}>{l.etat ?? "état inconnu"}</Etat>;
  if (l.genre === "outil") return l.etat ? <Etat ton="alarme">{l.etat}</Etat> : <span className="text-hermes-muted" title={l.risque ?? undefined}>{nomRisque(l.risque)}</span>;
  if (!l.confiance) return <span className="text-hermes-muted">non lue</span>;
  const c = CONFIANCE[l.confiance] ?? { texte: l.confiance, ton: "vif" as const };
  return <Etat ton={c.ton} titre={`${l.confiancePreuve ?? ""}${l.confianceMotif ? ` (${l.confianceMotif})` : ""}`}>{c.texte}</Etat>;
}
