"use client";

/** Idées tirées de l'usage, import d'une compétence tierce et banc d'impact (§9.3 Lot D, items 22, 23 et 24).
 *
 *  Rien n'est écrit chez l'agent sans l'accord d'Aegis : la première demande attend l'accord, on la refait ensuite.
 *  Une idée n'est pas une compétence : c'est une suite d'outils que l'agent a rejouée sur plusieurs tours. Retenue, elle
 *  devient un brouillon pour l'opérateur, jamais un fichier posé chez l'agent. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { Jauge, Repli } from "@/features/atelier/pieces";
import { nomModele, pluriel } from "@/lib/noms";
import {
  skillsClient, type BilanBanc, type CandidateSkill, type EpreuveBanc, type EssaiBanc, type ExamenImport, type ResumeBanc, type SourceImport,
} from "@/services/client";
import { ResultatDeDemande } from "./capacites-hub";
import { nomOutil } from "./capacites-logique";
import { Discret, Etat, Grille, messageErreur, Volet, type Ton } from "./capacites-pieces";

const ETIQUETTE = "block text-petit text-hermes-muted";
const CHAMP = "b-champ mt-1 w-full !text-corps";
const PAS = 10;
const Panne = ({ e }: { e: unknown }) => <p role="alert" className="text-corps text-hermes-alarm">{messageErreur(e)}</p>;

/* ── idées tirées de l'usage ─────────────────────────────────────────── */

export function Candidates() {
  const requete = useQuery({ queryKey: ["skills", "candidates"], queryFn: () => skillsClient.candidates(), staleTime: 30_000 });
  const [limite, setLimite] = useState(PAS);
  const base = requete.data?.base;
  const liste = requete.data?.candidates ?? [];
  const retenues = new Set(requete.data?.retenues ?? []);
  return (
    <Volet requete={requete} vide={liste.length ? null : base && base.tours_consignes === 0
      ? "L'agent n'a encore rien fait d'observable : il n'y a rien à compter." : "Aucune suite d'outils n'est assez répétée pour en faire une compétence."}>
      <div className="space-y-3">
        <p className="max-w-prose text-corps text-hermes-muted">
          Des suites d&apos;outils que l&apos;agent refait souvent. En garder une crée un brouillon pour toi, jamais un fichier chez l&apos;agent.
        </p>
        <ul className="divide-y divide-hermes-border">
          {liste.slice(0, limite).map((c) => <LigneCandidate key={c.cle} c={c} retenue={retenues.has(c.cle)} />)}
        </ul>
        {liste.length > limite ? <Bouton onClick={() => setLimite((n) => n + PAS)}>Voir {Math.min(PAS, liste.length - limite)} de plus</Bouton> : null}
        {base ? <p className="text-petit text-hermes-muted">{pluriel(liste.length, "idée")}, sur {pluriel(base.tours_consignes, "tour observé", "tours observés")}.</p> : null}
      </div>
    </Volet>
  );
}

function LigneCandidate({ c, retenue }: { c: CandidateSkill; retenue: boolean }) {
  const qc = useQueryClient();
  const proposer = useMutation({
    mutationFn: () => skillsClient.proposerCandidate(c.cle),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["skills", "candidates"] });
      qc.invalidateQueries({ queryKey: ["approbations-aegis"] });
    },
  });
  const r = proposer.data;
  const suite = c.sequence.map(nomOutil).join(", puis ");
  return (
    <li className="space-y-1 py-2">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span title={c.sequence.join(" → ")}>
          <span className="text-corps text-hermes-text-bright">{suite}</span>
          <span className="block text-petit text-hermes-muted">refait dans {pluriel(c.tours, "tour")}, {pluriel(c.occurrences, "fois", "fois")} en tout</span>
        </span>
        {retenue ? <Etat ton="ok">gardée en brouillon</Etat> : (
          <Bouton disabled={proposer.isPending} aria-label={`Garder l'idée : ${suite}`} onClick={() => proposer.mutate()}>{proposer.isPending ? "Envoi…" : "Garder l'idée"}</Bouton>
        )}
      </div>
      {proposer.isError ? <Panne e={proposer.error} /> : null}
      {r ? (
        <p role="status" className="text-corps text-hermes-muted">
          {r.statut === "approbation_requise" ? "Ton accord est nécessaire : rien n'a été écrit. Donne-le dans la Garde, puis refais la demande."
            : r.statut === "retenue" ? "Gardée en brouillon." : `${r.statut.replace(/_/g, " ")}${r.raison ? ` : ${r.raison}` : ""}`}
        </p>
      ) : null}
      {r?.brouillon ? <pre tabIndex={0} aria-label="Brouillon" className="max-h-48 overflow-auto whitespace-pre-wrap text-petit text-hermes-text">{r.brouillon}</pre> : null}
    </li>
  );
}

/* ── import d'une compétence tierce ──────────────────────────────────── */

export function ImportTiers() {
  const [type, setType] = useState<"github" | "agentskills">("github");
  const [depot, setDepot] = useState("");
  const [chemin, setChemin] = useState("");
  const [url, setUrl] = useState("");
  const [scripts, setScripts] = useState(false);
  const [examenId, setExamenId] = useState<string | null>(null);
  const qc = useQueryClient();

  const examiner = useMutation({
    mutationFn: () => {
      const source: SourceImport = type === "github" ? { type, depot: depot.trim(), chemin: chemin.trim() || undefined } : { type, url: url.trim() };
      return skillsClient.examinerImport(source, scripts);
    },
    onSuccess: (e) => setExamenId(e.statut === "examinee" && e.id ? e.id : null),
  });
  // Relu depuis la quarantaine : c'est l'examen enregistré qu'Aegis approuvera, pas la réponse gardée en mémoire par la page.
  const examen = useQuery({ queryKey: ["skills", "import", examenId], queryFn: () => skillsClient.lireImport(examenId as string), enabled: examenId !== null });
  const installer = useMutation({
    mutationFn: (id: string) => skillsClient.installerImport(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["skills", "gouvernance"] });
      qc.invalidateQueries({ queryKey: ["approbations-aegis"] });
    },
  });
  const pret = type === "github" ? depot.includes("/") : url.trim().length > 0;

  return (
    <div className="space-y-4">
      <p className="max-w-prose text-corps text-hermes-muted">La compétence est d&apos;abord examinée à part ; elle n&apos;est installée qu&apos;avec ton accord.</p>
      <form className="grid max-w-xl gap-3" onSubmit={(e) => { e.preventDefault(); if (pret) examiner.mutate(); }}>
        <label className={ETIQUETTE}>Provenance
          <select value={type} className={CHAMP} onChange={(e) => setType(e.target.value as "github" | "agentskills")}>
            <option value="github">GitHub</option><option value="agentskills">agentskills.io</option>
          </select>
        </label>
        {type === "github" ? (
          <>
            <label className={ETIQUETTE}>Dépôt<input value={depot} onChange={(e) => setDepot(e.target.value)} placeholder="propriétaire/dépôt" className={CHAMP} /></label>
            <label className={ETIQUETTE}>Dossier de la compétence (facultatif)<input value={chemin} onChange={(e) => setChemin(e.target.value)} placeholder="chemin/dans/le/dépôt" className={CHAMP} /></label>
          </>
        ) : (
          <label className={ETIQUETTE}>Adresse du fichier<input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://…/SKILL.md" className={CHAMP} /></label>
        )}
        <label className="flex min-h-8 items-center gap-2 text-corps text-hermes-text">
          <input type="checkbox" className="h-5 w-5" checked={scripts} onChange={(e) => setScripts(e.target.checked)} />Garder aussi ses scripts
        </label>
        <div><Bouton type="submit" disabled={!pret || examiner.isPending}>{examiner.isPending ? "Examen…" : "Examiner"}</Bouton></div>
      </form>
      {examiner.isError ? <Panne e={examiner.error} /> : null}
      {examiner.data?.statut === "refuse" ? <p role="alert" className="text-corps text-hermes-alarm" title={examiner.data.motif}>Refusé : {examiner.data.raison}</p> : null}
      {examen.data && examenId ? <Examen e={examen.data} installer={() => installer.mutate(examenId)} enCours={installer.isPending} /> : null}
      {installer.isError ? <Panne e={installer.error} /> : null}
      {installer.data ? <ResultatDeDemande r={installer.data} /> : null}
    </div>
  );
}

function Examen({ e, installer, enCours }: { e: ExamenImport; installer: () => void; enCours: boolean }) {
  const fichiers = Object.keys(e.fichiers ?? {});
  const inconnus = e.outils?.inconnus ?? [];
  const traduits = Object.entries(e.outils?.traduits ?? {});
  return (
    <section aria-label="Résultat de l'examen" className="max-w-xl space-y-2 border-l-2 border-hermes-border pl-4 text-corps text-hermes-muted">
      <h5 className="text-lu font-medium text-hermes-text-bright" title={e.nom_agent}>{e.nom} <span className="text-petit font-normal text-hermes-gold">non signée</span></h5>
      {e.description ? <p>{e.description}</p> : null}
      <p title={e.empreinte}>
        {pluriel(fichiers.length, "fichier gardé", "fichiers gardés")}{e.scripts_exclus?.length ? `, ${pluriel(e.scripts_exclus.length, "script écarté", "scripts écartés")}` : ""}
      </p>
      {traduits.length ? <p>Outils traduits : {traduits.map(([a, b]) => `${a} devient ${b}`).join(", ")}</p> : null}
      {inconnus.length ? <p className="text-hermes-gold">Outils que l&apos;agent n&apos;a pas : {inconnus.join(", ")}</p> : null}
      {(e.raisons ?? []).map((r) => <p key={r} className="text-hermes-alarm">{r}</p>)}
      <Bouton variante="p" disabled={!e.installable || enCours} onClick={installer}>{enCours ? "Envoi…" : "Demander l'installation"}</Bouton>
    </section>
  );
}

/* ── banc d'impact ───────────────────────────────────────────────────── */

/** La même épreuve avec puis sans la compétence, verdict lu par une commande dans un conteneur sans réseau. Le dossier réel de
 *  l'agent n'est pas touché. Le verdict dit aussi quand l'essai était trop petit pour conclure. */
const VERDICTS: Record<BilanBanc["verdict"], { texte: string; ton: Ton }> = {
  aide: { texte: "elle aide", ton: "ok" }, nuit: { texte: "elle nuit", ton: "alarme" }, sans_effet_mesurable: { texte: "aucun effet mesurable", ton: "neutre" },
  non_concluant: { texte: "non concluant", ton: "vif" }, invalide: { texte: "essai invalide", ton: "alarme" }, incomplet: { texte: "essai incomplet", ton: "vif" },
};
const STATUTS: Record<string, string> = { en_cours: "en cours", termine: "terminé", interrompu: "interrompu", echoue: "échoué", erreur: "en erreur" };
const ESSAIS: Record<string, { texte: string; ton: Ton }> = { reussi: { texte: "réussi", ton: "ok" }, echoue: { texte: "échoué", ton: "alarme" } };

function lireFichiers(texte: string): Record<string, string> | undefined {
  if (!texte.trim()) return undefined;
  const brut = JSON.parse(texte);
  if (typeof brut !== "object" || brut === null || Array.isArray(brut)) throw new Error("il faut un objet {\"chemin\": \"contenu\"}");
  return brut as Record<string, string>;
}

export function BancImpact() {
  const [competence, setCompetence] = useState("");
  const [consigne, setConsigne] = useState("");
  const [verification, setVerification] = useState("");
  const [fichiers, setFichiers] = useState("");
  const [caches, setCaches] = useState("");
  const [essais, setEssais] = useState(4);
  const [erreurSaisie, setErreurSaisie] = useState<string | null>(null);
  const qc = useQueryClient();

  const liste = useQuery({
    queryKey: ["skills", "bancs"], queryFn: () => skillsClient.bancs(),
    refetchInterval: (q) => (q.state.data?.bancs.some((b) => b.statut === "en_cours") ? 10_000 : false),
  });
  const lancer = useMutation({ mutationFn: (e: EpreuveBanc) => skillsClient.lancerBanc(e), onSuccess: () => qc.invalidateQueries({ queryKey: ["skills", "bancs"] }) });
  const bancs = liste.data?.bancs ?? [];
  const enCours = bancs.some((b) => b.statut === "en_cours");
  const pret = Boolean(competence.trim() && consigne.trim() && verification.trim());

  function soumettre() {
    try {
      setErreurSaisie(null);
      lancer.mutate({
        competence: competence.trim(), consigne: consigne.trim(), verification: verification.trim(),
        fichiers: lireFichiers(fichiers), fichiers_verification: lireFichiers(caches), essais,
      });
    } catch (e) {
      setErreurSaisie(`Fichiers illisibles : ${(e as Error).message}`);
    }
  }

  return (
    <div className="space-y-5">
      <p className="max-w-prose text-corps text-hermes-muted">Le même travail est fait avec, puis sans la compétence. Le résultat est vérifié sur le disque, sans toucher au vrai dossier de l&apos;agent.</p>
      <Volet requete={liste}>{bancs.length ? <div>{bancs.map((b) => <LigneBanc key={b.id} b={b} />)}</div> : null}</Volet>
      <form className="grid max-w-xl gap-3" onSubmit={(e) => { e.preventDefault(); if (pret && !enCours) soumettre(); }}>
        <label className={ETIQUETTE}>Compétence à évaluer<input value={competence} onChange={(e) => setCompetence(e.target.value)} placeholder="montage-video" className={CHAMP} /></label>
        <label className={ETIQUETTE}>Ce que l&apos;agent doit faire<textarea value={consigne} onChange={(e) => setConsigne(e.target.value)} rows={2} className={CHAMP} /></label>
        <label className={ETIQUETTE}>Commande qui vérifie le résultat<input value={verification} onChange={(e) => setVerification(e.target.value)} placeholder="python3 .banc/verif.py" className={CHAMP} /></label>
        <Repli titre="Tous les réglages" note={`${pluriel(essais, "essai")} avec, autant sans`}>
          <div className="grid gap-3">
            <label className={ETIQUETTE}>Essais de chaque côté
              <input type="number" min={1} max={10} value={essais} onChange={(e) => setEssais(Math.min(10, Math.max(1, Number(e.target.value) || 1)))} className="b-champ mt-1 !w-24 !text-corps" />
            </label>
            <label className={ETIQUETTE}>Fichiers donnés avant l&apos;essai (JSON)<textarea value={fichiers} onChange={(e) => setFichiers(e.target.value)} rows={2} placeholder='{"donnees.json": "…"}' className={CHAMP} /></label>
            <label className={ETIQUETTE}>Fichiers de vérification, cachés à l&apos;agent (JSON)<textarea value={caches} onChange={(e) => setCaches(e.target.value)} rows={2} placeholder='{".banc/verif.py": "…"}' className={CHAMP} /></label>
          </div>
        </Repli>
        <div className="flex flex-wrap items-center gap-3">
          <Bouton type="submit" variante="p" disabled={enCours || lancer.isPending || !pret}>{lancer.isPending ? "Envoi…" : "Lancer l'évaluation"}</Bouton>
          <span className="text-petit text-hermes-muted">{enCours ? "Une évaluation est en cours : une seule à la fois." : `${2 * essais} essais de l'agent, sur la carte graphique.`}</span>
        </div>
        {erreurSaisie ? <p role="alert" className="text-corps text-hermes-alarm">{erreurSaisie}</p> : null}
        {lancer.isError ? <Panne e={lancer.error} /> : null}
      </form>
    </div>
  );
}

function LigneBanc({ b }: { b: ResumeBanc }) {
  const verdict = b.bilan && b.statut !== "en_cours" ? VERDICTS[b.bilan.verdict] : null;
  return (
    <div data-testid="banc" className="border-t border-hermes-border py-1">
      <Repli titre={b.competence} note={<>{verdict ? <Etat ton={verdict.ton}>{verdict.texte}</Etat> : STATUTS[b.statut] ?? b.statut.replace(/_/g, " ")} · <span title={b.modele}>{nomModele(b.modele)}</span></>}>
        <DetailBanc id={b.id} />
      </Repli>
      {b.statut === "en_cours" ? <Jauge nom={`Avancement de l'évaluation de ${b.competence}`} part={b.essais_prevus ? b.essais_faits / b.essais_prevus : null} texte={`${b.essais_faits} essais sur ${b.essais_prevus}`} className="max-w-md" /> : null}
      {b.bilan ? <p className="max-w-prose text-corps text-hermes-muted">{b.bilan.lecture}</p> : null}
    </div>
  );
}

function DetailBanc({ id }: { id: string }) {
  const banc = useQuery({ queryKey: ["skills", "banc", id], queryFn: () => skillsClient.lireBanc(id) });
  const essais = banc.data?.essais ?? [];
  return (
    <Volet requete={banc} vide={essais.length ? null : "Aucun essai enregistré."}>
      <Grille nom="Essais" lignes={essais} cle={(e) => String(e.n)} colonnes={[
        { titre: "Essai", cellule: (e: EssaiBanc) => `${e.n}, ${e.bras} la compétence` },
        { titre: "Résultat", cellule: (e) => <Etat ton={ESSAIS[e.statut]?.ton ?? "vif"} titre={e.statut}>{ESSAIS[e.statut]?.texte ?? e.statut.replace(/_/g, " ")}{e.delai_depasse ? ", temps dépassé" : ""}</Etat> },
        { titre: "Compétence", cellule: (e) => <Discret>{e.trace?.ouverte ? "utilisée" : e.trace?.tentee ? "demandée, refusée" : e.bras === "avec" ? "jamais ouverte" : "retirée"}</Discret> },
        { titre: "Outils", n: true, cellule: (e) => e.trace?.appels_outils ?? "non mesuré" },
        { titre: "Durée", n: true, cellule: (e) => (e.duree_s != null ? `${Math.round(e.duree_s)} s` : "non mesurée") },
      ]} />
    </Volet>
  );
}
