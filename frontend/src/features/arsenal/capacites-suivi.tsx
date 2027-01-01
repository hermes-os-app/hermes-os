"use client";

/** Ce que l'agent a réellement fait de ses compétences : celles venues du catalogue, vérifiées sur le disque ; leur historique ;
 *  et la mission qui a demandé chaque changement.
 *
 *  Règle commune : ne rien compléter. Un changement sans mission reste sans mission, avec sa cause ; une valeur inconnue
 *  s'affiche telle quelle ; un refus sans trace est annoncé comme invisible (G-34, G-35, G-42). */
import { useMemo, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Segment } from "@/components/braise";
import { styles, Tableau } from "@/features/atelier/pieces";
import { pluriel } from "@/lib/noms";
import {
  skillsClient, type EntreeVersion, type EtatFichierVersion, type EtatPosee, type MutationObservee, type OperationSkill,
  type RaisonSansRun, type SkillPosee,
} from "@/services/client";
import { dateClaire, Discret, Etat, Grille, Volet, type Ton } from "./capacites-pieces";

const Titre = ({ children, titre }: { children: ReactNode; titre?: string }) => <h4 title={titre} className="text-corps font-medium text-hermes-text-bright">{children}</h4>;

const ACTIONS: Record<string, { texte: string; ton: Ton }> = {
  install: { texte: "installée", ton: "ok" }, blocked: { texte: "bloquée", ton: "alarme" }, uninstall: { texte: "retirée", ton: "neutre" },
  update: { texte: "mise à jour", ton: "ok" }, created: { texte: "créée", ton: "ok" }, create: { texte: "créée", ton: "ok" },
  patch: { texte: "modifiée", ton: "neutre" }, edit: { texte: "modifiée", ton: "neutre" }, updated: { texte: "modifiée", ton: "neutre" },
  delete: { texte: "supprimée", ton: "vif" }, deleted: { texte: "supprimée", ton: "vif" }, rollback: { texte: "remise comme avant", ton: "vif" },
};
/** Une action inattendue garde son nom brut : la ranger parmi les connues serait une affirmation. */
function Action({ action }: { action: string }) {
  if (!action) return <Discret>ligne illisible</Discret>;
  const a = ACTIONS[action.toLowerCase()];
  return <Etat ton={a?.ton ?? "neutre"} titre={action}>{a?.texte ?? action}</Etat>;
}

/* ── installées depuis le catalogue ─────────────────────────────────── */

const SOURCES: Record<string, string> = { builtin: "officielle", trusted: "de confiance", community: "communauté" };
const VERDICTS: Record<string, { texte: string; ton: Ton }> = {
  safe: { texte: "sans danger", ton: "ok" }, caution: { texte: "à surveiller", ton: "vif" }, dangerous: { texte: "dangereuse", ton: "alarme" },
  backfilled: { texte: "jamais contrôlée", ton: "vif" },
};
const GRAVITES: Record<string, string> = { critical: "critique", high: "grave", medium: "moyenne", low: "légère" };

/** Le contrôle et la confiance se lisent ensemble : « dangereuse » est passée sur une source officielle et a bloqué sur une
 *  source de la communauté (mesuré le 2026-09-10). */
function Controle({ p }: { p: SkillPosee }) {
  const total = Object.values(p.findings).reduce((a, b) => a + b, 0);
  const critiques = p.findings.critical ?? 0;
  const v = VERDICTS[p.verdict];
  const detail = Object.entries(p.findings).map(([g, n]) => `${n} ${GRAVITES[g] ?? g}`).join(", ");
  return (
    <span>
      <Etat ton={v?.ton ?? "vif"} titre={p.verdict}>{v?.texte ?? (p.verdict || "aucun verdict")}</Etat>
      {total ? <span className="ml-2 text-petit text-hermes-muted" title={detail}>{pluriel(total, "alerte")}{critiques ? `, dont ${pluriel(critiques, "critique")}` : ""}</span> : null}
    </span>
  );
}

/** Le résultat de la confrontation avec le disque, pas ce que l'agent a annoncé. */
function SurLeDisque({ p }: { p: SkillPosee }) {
  const etats: Record<EtatPosee, { texte: string; ton: Ton; titre: string }> = {
    conforme: { texte: "intacte", ton: "ok", titre: `Empreinte relue : ${p.empreinte_reelle}` },
    alteree: { texte: "modifiée depuis", ton: "alarme", titre: `Annoncée ${p.empreinte_attendue}, trouvée ${p.empreinte_reelle} : le dossier a changé depuis le contrôle.` },
    annoncee_absente: { texte: "annoncée mais absente", ton: "alarme", titre: `Attendue dans ${p.chemin || "un dossier non précisé"}, elle n'y est pas.` },
  };
  const e = etats[p.etat];
  return e ? <Etat ton={e.ton} titre={e.titre}>{e.texte}</Etat> : <Discret>{p.etat}</Discret>;
}

const detailClair = (d: string) => { const m = d.match(/^(\d+)_findings$/); return m ? pluriel(Number(m[1]), "alerte") : d.startsWith("sha256:") ? "" : d; };

export function OngletGouvernance() {
  const requete = useQuery({ queryKey: ["skills", "gouvernance"], queryFn: () => skillsClient.gouvernance(), staleTime: 30_000 });
  const d = requete.data;
  const posees = d?.posees ?? [];
  const operations = d?.operations ?? [];
  // Un écart se lit en premier : la liste en compte vingt, l'alerte est la raison de l'ouvrir.
  const triees = [...posees].sort((a, b) => Number(a.etat === "conforme") - Number(b.etat === "conforme"));
  return (
    <Volet requete={requete} vide={posees.length || operations.length ? null : d && !d.dossier_lisible
      ? "Aucune compétence n'a jamais été installée depuis le catalogue : l'agent n'a pas encore de dossier pour elles."
      : "Aucune installation enregistrée."}>
      <div className="space-y-5">
        {posees.length ? (
          <Grille nom="Compétences venues du catalogue" lignes={triees} cle={(p) => p.nom} colonnes={[
            { titre: "Compétence", cellule: (p: SkillPosee) => p.nom },
            { titre: "Sur le disque", cellule: (p) => <SurLeDisque p={p} /> },
            { titre: "Contrôle de sécurité", cellule: (p) => <Controle p={p} /> },
            { titre: "Source", secondaire: true, cellule: (p) => <Discret titre={p.identifiant}>{SOURCES[p.confiance] ?? (p.confiance || "inconnue")}</Discret> },
          ]} />
        ) : null}
        {operations.length ? (
          <div className="space-y-2">
            <Titre>Journal des installations</Titre>
            <Grille nom="Journal des installations" lignes={operations} cle={(o, i) => `${o.horodatage}/${o.skill}/${i}`} colonnes={[
              { titre: "Compétence", cellule: (o: OperationSkill) => o.skill || "sans nom" },
              { titre: "Résultat", cellule: (o) => <span><Action action={o.action} />{detailClair(o.detail) ? <span className="ml-2 text-petit text-hermes-muted" title={o.detail}>{detailClair(o.detail)}</span> : null}</span> },
              { titre: "Quand", cellule: (o) => <Discret titre={o.horodatage}>{dateClaire(o.horodatage) ?? "date inconnue"}</Discret> },
              { titre: "Source", secondaire: true, cellule: (o) => <Discret titre={o.source}>{SOURCES[o.confiance] ?? (o.confiance || "inconnue")}</Discret> },
            ]} />
          </div>
        ) : null}
        {d ? <p className="max-w-prose text-petit text-hermes-muted" title={d.angle_mort}>Ce que cette liste ne peut pas montrer : une demande refusée sans trace, par exemple un nom introuvable ou une compétence déjà installée.</p> : null}
      </div>
    </Volet>
  );
}

/* ── historique des versions ─────────────────────────────────────────── */

const ACTEURS: Record<string, string> = { user: "toi", curator: "l'entretien automatique", acteur_inconnu: "acteur inconnu" };
export const nomActeur = (id: string) => ACTEURS[id] ?? id.replace(/_/g, " ");

export function fichiersClairs(fichiers: { etat: EtatFichierVersion }[]): string {
  const n = (e: EtatFichierVersion) => fichiers.filter((f) => f.etat === e).length;
  return [[n("ajoute"), "ajouté"], [n("modifie"), "modifié"], [n("supprime"), "supprimé"]]
    .filter(([k]) => k).map(([k, mot]) => pluriel(k as number, mot as string)).join(", ") || "aucun";
}

export function OngletVersions() {
  const requete = useQuery({ queryKey: ["skills", "versions"], queryFn: () => skillsClient.versions(), staleTime: 30_000 });
  const d = requete.data;
  const lignes = d?.entrees ?? [];
  return (
    <div className="space-y-3">
      <Volet requete={requete} vide={lignes.length ? null : d && !d.ledger_lisible
        ? "L'historique n'existe pas encore : l'agent n'a écrit aucun changement de compétence."
        : "L'historique existe, mais il est encore vide."}>
        <Grille nom="Changements des compétences" lignes={lignes} cle={(e) => e.id} colonnes={[
          { titre: "Compétence", cellule: (e: EntreeVersion) => e.skill || "sans nom" },
          { titre: "Changement", cellule: (e) => <span><Action action={e.action} />{e.rollback_de ? <span className="ml-2 text-petit text-hermes-muted">annule {e.rollback_de}</span> : e.absorbe_dans ? <span className="ml-2 text-petit text-hermes-muted">fondue dans {e.absorbe_dans}</span> : null}</span> },
          { titre: "Par", cellule: (e) => <Discret titre={e.acteur}>{nomActeur(e.acteur)}</Discret> },
          { titre: "Fichiers", secondaire: true, cellule: (e) => <Discret titre={e.fichiers.map((f) => f.chemin).join("\n")}>{fichiersClairs(e.fichiers)}</Discret> },
          { titre: "Quand", cellule: (e) => <Discret titre={e.horodatage}>{dateClaire(e.horodatage) ?? "date inconnue"}</Discret> },
        ]} />
      </Volet>
      {d ? <SansRetour raison={d.rollback_absent_raison} /> : null}
    </div>
  );
}

/** Revenir à une version d'avant n'a aucune route : dit en clair, jamais par un bouton grisé. */
export function SansRetour({ raison }: { raison: string }) {
  return <p data-testid="raison-rollback" title={raison} className="max-w-prose text-petit text-hermes-muted">Revenir à une version d&apos;avant ne se fait pas encore depuis cet écran, seulement depuis l&apos;agent.</p>;
}

/* ── qui a demandé quoi ──────────────────────────────────────────────── */

const RAISONS: Record<RaisonSansRun, { texte: string; titre: string }> = {
  sans_etiquette: { texte: "aucune étiquette", titre: "Le tour ne portait pas d'identifiant : une conversation hors mission, ou un agent trop ancien." },
  etiquette_non_resolue: { texte: "mission introuvable", titre: "Une étiquette existe, mais Hermes ne sait plus à quelle mission elle répond : jamais créée ici, ou effacée après sept jours." },
};

export function OngletRuns() {
  const requete = useQuery({ queryKey: ["skills", "observations"], queryFn: () => skillsClient.observations(), staleTime: 30_000 });
  const [vue, setVue] = useState<"run" | "skill">("run");
  const d = requete.data;
  const runs = useMemo(() => d?.runs ?? [], [d]);
  const orphelines = d?.non_rattachees ?? [];
  const nomRun = (id: string) => { const r = runs.find((x) => x.run === id); return r?.detail?.objectif || r?.detail?.mission || `Mission ${id.slice(0, 12)}`; };

  // Le pivot : une compétence, les missions qui l'ont changée. Dérivé de `runs`, donc incapable de nommer une mission que la
  // donnée ne porte pas.
  const parSkill = useMemo(() => {
    const table = new Map<string, { run: string; m: MutationObservee }[]>();
    for (const r of runs) for (const m of r.skills) table.set(m.skill, [...(table.get(m.skill) ?? []), { run: r.run, m }]);
    return [...table.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [runs]);

  const quand = (m: MutationObservee) => <Discret>{dateClaire(m.observe_a) ?? "date inconnue"}</Discret>;
  return (
    <Volet requete={requete} vide={runs.length || orphelines.length ? null : d && !d.etat_lisible
      ? "Aucune observation. L'observateur n'est pas installé, pas activé, ou n'a rien vu : Hermes ne sait pas dire lequel. Ce n'est pas « aucun changement »."
      : `Aucun changement de compétence observé ces ${pluriel(d?.retention_jours ?? 7, "dernier jour", "derniers jours")}.`}>
      <div className="space-y-5">
        {runs.length ? <Segment label="Ranger par" valeur={vue} onChange={setVue} options={[{ id: "run", label: "Par mission" }, { id: "skill", label: "Par compétence" }]} /> : null}
        {d && !d.registre_lisible && runs.length > 0 ? (
          <p className="text-corps text-hermes-gold">Le registre des missions n&apos;a pas pu être lu : elles ne portent que leur identifiant. Ça ne veut pas dire qu&apos;elles sont inconnues.</p>
        ) : null}
        {vue === "run" ? runs.map((r) => (
          <section key={r.run} data-testid="mission-observee" className="space-y-2">
            <Titre titre={r.run}>{nomRun(r.run)}</Titre>
            {!r.detail && d?.registre_lisible ? <p className="text-petit text-hermes-muted">absente du registre des missions</p> : null}
            <Tableau nom={`Compétences changées par ${nomRun(r.run)}`}>
              <thead><tr><th scope="col">Compétence</th><th scope="col">Changement</th><th scope="col">Quand</th></tr></thead>
              <tbody>{r.skills.map((m, i) => <tr key={`${m.turn_id}/${m.skill}/${i}`} title={m.turn_id}><th scope="row">{m.skill || "sans nom"}</th><td><Action action={m.action} /></td><td>{quand(m)}</td></tr>)}</tbody>
            </Tableau>
          </section>
        )) : parSkill.map(([skill, occurrences]) => (
          <section key={skill} data-testid="competence-observee" className="space-y-2">
            <Titre>{skill} <span className="font-normal text-hermes-muted">{pluriel(occurrences.length, "changement")}, {pluriel(new Set(occurrences.map((o) => o.run)).size, "mission")}</span></Titre>
            <Tableau nom={`Missions qui ont changé ${skill}`}>
              <thead><tr><th scope="col">Mission</th><th scope="col">Changement</th><th scope="col">Quand</th></tr></thead>
              <tbody>{occurrences.map((o, i) => <tr key={`${o.run}/${i}`}><th scope="row" title={o.run}>{nomRun(o.run)}</th><td><Action action={o.m.action} /></td><td>{quand(o.m)}</td></tr>)}</tbody>
            </Tableau>
          </section>
        ))}
        {orphelines.length ? (
          <section data-testid="sans-mission" className="space-y-2">
            <Titre>{pluriel(orphelines.length, "changement")} sans mission</Titre>
            <Tableau nom="Changements sans mission">
              <thead><tr><th scope="col">Compétence</th><th scope="col">Changement</th><th scope="col">Pourquoi aucune mission</th><th scope="col" className={styles.secondaire}>Quand</th></tr></thead>
              <tbody>{orphelines.map((m, i) => {
                const l = RAISONS[m.raison];
                return <tr key={`${m.skill}/${i}`}><th scope="row">{m.skill || "sans nom"}</th><td><Action action={m.action} /></td><td><Discret titre={l?.titre}>{l?.texte ?? m.raison}</Discret></td><td className={styles.secondaire}>{quand(m)}</td></tr>;
              })}</tbody>
            </Tableau>
          </section>
        ) : null}
      </div>
    </Volet>
  );
}
