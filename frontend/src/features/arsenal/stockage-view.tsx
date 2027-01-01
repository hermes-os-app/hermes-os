"use client";

/** Arsenal › Stockage (audit C8) : ce qui prend la place, à quoi ça sert, quand ça a servi. Déplacer et jeter demandent le
 *  nom recopié ici, puis l'accord dans la Garde. Une date d'utilisation inconnue se dit inconnue, jamais « inutilisé ». */
import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { nomRole } from "@/features/atelier/noms";
import { Deux, Jauge, Repli, Tableau, styles } from "@/features/atelier/pieces";
import { messageErreur, quand } from "@/features/garde/garde-ui";
import { pluriel } from "@/lib/noms";
import { stockageClient, type ElementStockage, type GesteStockage, type StockageDTO } from "@/services/api/stockage";

const CLE = ["arsenal", "stockage"];
const VISIBLES = 15;
const taille = (o: number) => (o >= 1024 ** 3 ? `${(o / 1024 ** 3).toFixed(1).replace(".", ",")} Gio` : `${Math.round(o / 1024 ** 2)} Mio`);
const jour = (t: number) => new Date(t * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
const role = (r: string) => (r === "studio_reecriture" ? "Réécriture du Studio" : nomRole(r));
const SOURCES: Record<string, string> = {
  executions: "d'après le registre des exécutions", chat: "d'après les tours du chat", rendus: "d'après les rendus du Studio",
  acces: "d'après la date d'accès du fichier",
};
const VERBES: Record<GesteStockage, string> = { deplacer: "Déplacer sur un autre disque", jeter: "Mettre à la corbeille" };

/** À quoi l'élément sert, en une phrase courte pour la liste. */
export function usage(e: ElementStockage): string {
  if (e.roles.length) return e.roles.length > 2 ? `${pluriel(e.roles.length, "rôle")}` : e.roles.map(role).join(", ");
  if (e.traitements.length) return `Studio, ${pluriel(e.traitements.length, "traitement")}`;
  if (e.etiquettes.length) return "Au catalogue, sans rôle";
  return e.genre === "dossier" ? "Dossier" : "Sans rôle";
}

export function StockageView() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: CLE, queryFn: stockageClient.lire, retry: false,
    refetchInterval: (x) => (x.state.data?.travail || x.state.data?.releve_en_cours ? 2_000 : 60_000) });
  const relever = useMutation({ mutationFn: stockageClient.relever, onSuccess: (d) => qc.setQueryData(CLE, d) });
  const [choix, setChoix] = useState<string | null>(null);
  const [tout, setTout] = useState(false);
  const [libres, setLibres] = useState(false);
  const d = q.data;
  const retenus = useMemo(() => (d?.elements ?? []).filter((e) => !libres || (!e.roles.length && !e.traitements.length)), [d, libres]);
  if (q.isError) return <p role="alert" className="border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text">Le stockage est illisible ({messageErreur(q.error)}).</p>;
  if (!d) return <p className="text-corps text-hermes-muted">Lecture du stockage…</p>;
  const selection = d.elements.find((e) => e.chemin === choix) ?? null;
  const montres = tout ? retenus : retenus.slice(0, VISIBLES);
  return (
    <div className="space-y-5">
      {d.disque ? <Jauge nom="Disque principal" part={1 - d.disque.libre / d.disque.total} texte={`${taille(d.disque.libre)} libres sur ${taille(d.disque.total)}`} /> : null}
      <Travail d={d} />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Bouton petit aria-pressed={libres} variante={libres ? "a" : undefined} onClick={() => setLibres((v) => !v)}>Sans rôle ni traitement</Bouton>
        <Bouton petit disabled={d.releve_en_cours || relever.isPending} onClick={() => relever.mutate()}>{d.releve_en_cours ? "Relevé en cours…" : "Refaire le relevé"}</Bouton>
        <p className="text-corps text-hermes-muted">{d.releve_le ? `Relevé du ${quand(d.releve_le)}.` : "Premier relevé en cours. La liste arrive dans un instant."}</p>
      </div>
      {d.elements.length ? (
        <Deux>
          <div>
            <Tableau nom="Modèles et gros dossiers">
              <thead><tr><th scope="col">Nom</th><th scope="col" className={styles.n}>Taille</th><th scope="col" className={styles.secondaire}>Sert à</th><th scope="col" className={styles.secondaire}>Dernière utilisation</th></tr></thead>
              <tbody>{montres.map((e) => (
                <tr key={e.chemin} data-choisi={e.chemin === choix}>
                  <th scope="row"><button type="button" className={styles.ligneBouton} aria-pressed={e.chemin === choix} title={e.chemin} onClick={() => setChoix(e.chemin)}><span className="break-all">{e.nom}</span></button></th>
                  <td className={styles.n}>{taille(e.octets)}</td>
                  <td className={styles.secondaire}>{e.ailleurs ? "Sur un autre disque" : usage(e)}</td>
                  <td className={styles.secondaire}>{e.utilise_le ? jour(e.utilise_le) : "inconnue"}</td>
                </tr>))}</tbody>
            </Tableau>
            {retenus.length > VISIBLES ? <Bouton petit className="mt-3" onClick={() => setTout((v) => !v)}>{tout ? "Voir moins" : `Voir les ${retenus.length - VISIBLES} autres`}</Bouton> : null}
          </div>
          {selection ? <Fiche key={selection.chemin} e={selection} d={d} /> : <p className="text-corps text-hermes-muted">Choisis un élément pour voir à quoi il sert et ce que tu peux en faire.</p>}
        </Deux>
      ) : null}
    </div>
  );
}

function Travail({ d }: { d: StockageDTO }) {
  const t = d.travail, dernier = d.derniers[0];
  if (t) return <Jauge nom={VERBES[t.geste]} part={t.octets ? t.faits / t.octets : null} texte={`${t.geste === "deplacer" ? "Copie de" : "Mise à la corbeille de"} ${t.nom}`} />;
  if (!dernier) return null;
  return <p role="status" className={`text-corps ${dernier.fait ? "text-hermes-text" : "text-hermes-alarm"}`}>{dernier.nom} : {dernier.detail}</p>;
}

function Fiche({ e, d }: { e: ElementStockage; d: StockageDTO }) {
  const [geste, setGeste] = useState<GesteStockage | null>(null);
  return (
    <section className="space-y-4" aria-label={`Fiche de ${e.nom}`} data-testid="fiche-stockage">
      <div>
        <h3 className="break-all text-titre font-medium text-hermes-text-bright">{e.nom}</h3>
        <p className="break-all text-corps text-hermes-muted">{e.ailleurs ? `Rangé dans ${e.ailleurs}, avec un lien ici : ${e.chemin}` : e.chemin}</p>
      </div>
      <p className="text-corps text-hermes-text">
        {e.roles.length ? `Sert à : ${e.roles.map(role).join(", ")}.` : e.traitements.length ? `Chargé par ces traitements du Studio : ${e.traitements.join(", ")}.` : "Aucun rôle ne l'utilise."}{" "}
        {e.utilise_le ? `Dernière utilisation le ${jour(e.utilise_le)}, ${SOURCES[e.utilise_source]}.` : "Dernière utilisation inconnue : Hermes OS n'en a gardé aucune trace."}
      </p>
      {e.cite_par.length ? <Repli titre={`Nommé dans ${pluriel(e.cite_par.length, "fichier")} du projet`}><ul>{e.cite_par.map((f) => <li key={f} className="break-all text-corps text-hermes-muted">{f}</li>)}</ul></Repli> : null}
      {(Object.keys(VERBES) as GesteStockage[]).map((g) => e.refus[g]
        ? <p key={g} className="text-corps text-hermes-muted">{VERBES[g]} : impossible. {e.refus[g]}</p>
        : geste === g ? <Confirmer key={g} e={e} geste={g} d={d} onFermer={() => setGeste(null)} />
        : <Bouton key={g} className="mr-3" disabled={!!d.travail} onClick={() => setGeste(g)}>{VERBES[g]}</Bouton>)}
    </section>
  );
}

function Confirmer({ e, geste, d, onFermer }: { e: ElementStockage; geste: GesteStockage; d: StockageDTO; onFermer: () => void }) {
  const qc = useQueryClient();
  const [nom, setNom] = useState("");
  const [point, setPoint] = useState(d.destinations[0]?.point ?? "");
  const demander = useMutation({ mutationFn: stockageClient.demander, onSuccess: (r) => qc.setQueryData(CLE, r.vue) });
  const deplacer = geste === "deplacer";
  if (deplacer && !d.destinations.length) return <p className="text-corps text-hermes-muted">Aucun autre disque inscriptible n&apos;est branché.</p>;
  if (demander.data) return <p role="status" className="text-corps text-hermes-text-bright">{demander.data.detail}</p>;
  return (
    <form className="space-y-3 border-l-2 border-hermes-sodium pl-3" onSubmit={(x) => { x.preventDefault(); demander.mutate({ chemin: e.chemin, geste, confirmation: nom, point: deplacer ? point : undefined }); }}>
      <p className="text-corps text-hermes-text">{deplacer
        ? "Le fichier est copié, la copie est vérifiée, puis un lien prend sa place. Il reste utilisable, mais se chargera plus lentement."
        : "Le fichier part à la corbeille du système. La place n'est rendue qu'une fois la corbeille vidée."}</p>
      {e.traitements.length && !deplacer ? <p className="text-corps text-hermes-alarm">Ces traitements du Studio ne marcheront plus : {e.traitements.join(", ")}.</p> : null}
      {e.cite_par.length && !deplacer ? <p className="text-corps text-hermes-alarm">Le projet le nomme encore dans {pluriel(e.cite_par.length, "fichier")}.</p> : null}
      {deplacer ? <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Disque
        <select className="b-champ" value={point} onChange={(x) => setPoint(x.target.value)}>{d.destinations.map((p) => <option key={p.point} value={p.point}>{p.point} ({taille(p.libre)} libres)</option>)}</select></label> : null}
      <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Pour confirmer, recopie : {e.nom}
        <input className="b-champ" value={nom} autoComplete="off" spellCheck={false} onChange={(x) => setNom(x.target.value)} /></label>
      <div className="flex flex-wrap gap-3">
        <Bouton type="submit" variante="p" disabled={nom.trim() !== e.nom || demander.isPending}>{VERBES[geste]}</Bouton>
        <Bouton onClick={onFermer}>Annuler</Bouton>
      </div>
      {demander.isError ? <p role="alert" className="text-corps text-hermes-alarm">{messageErreur(demander.error)}</p> : null}
    </form>
  );
}
