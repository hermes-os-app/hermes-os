"use client";

import { useState } from "react";
import { Bouton } from "@/components/braise";
import { nomEpreuve, nomRole } from "@/features/atelier/noms";
import { Repli, Tableau, styles } from "@/features/atelier/pieces";
import { useWebSocket } from "@/hooks/use-websocket";
import {
  useQualifCampagne, useQualifCatalogue, useQualifComparer, useQualifExecution, useQualifLicence,
  useQualifPreparer, useQualifRoles, useQualifSeuil,
} from "@/hooks/use-qualification";
import { nomModele, pluriel } from "@/lib/noms";
import type { QualifBenchmarkDTO, QualifExecutionDTO, QualifMode, QualifVerdictRoleDTO } from "@/services/client";
import { fmtDuree, metriquesLues, MODE_LIBELLE, nomMetrique, statut } from "./bancs-logique";

/** Ce qu'on ouvre depuis les résultats : un modèle (ses rôles et leurs épreuves), une mesure passée (ses épreuves, leurs
 *  essais, la comparaison), et le catalogue des épreuves (licences, préparation). */

export function Statut({ cle }: { cle: string }) {
  const s = statut(cle);
  const couleur = s.ton === "defaut" ? "text-hermes-alarm" : s.ton === "vif" ? "text-hermes-sodium" : s.ton === "ok" ? "text-hermes-text-bright" : "text-hermes-muted";
  return <span className={couleur} title={cle}>{s.libelle}</span>;
}

const message = (e: unknown) => (e instanceof Error ? e.message : String(e ?? "erreur inconnue"));

/* ── Un modèle : ce qu'il a prouvé, rôle par rôle ──────────────────── */

export function DetailModele({ modele, role, onMesurer }: { modele: string; role?: string; onMesurer: () => void }) {
  const q = useQualifRoles(modele);
  const [ouvert, setOuvert] = useState<string | null>(role ?? null);
  const [vides, setVides] = useState(false);
  const verdicts = (q.data?.verdicts ?? []).filter((v) => v.etat !== "non_applicable");
  const parle = (v: QualifVerdictRoleDTO) => v.etat !== "jamais_evalue" && v.etat !== "bloque";
  const lus = verdicts.filter((v) => parle(v) || v.role === role);
  const muets = verdicts.length - lus.length;
  return (
    <section className="space-y-4" aria-label={`Résultats de ${nomModele(modele)}`}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h3 className="text-titre font-medium text-hermes-text-bright" title={modele}>{nomModele(modele)}</h3>
        <Bouton petit variante="p" onClick={onMesurer}>Mesurer ce modèle</Bouton>
      </div>
      {q.isLoading && <p className="text-corps text-hermes-muted">Lecture des preuves…</p>}
      {q.isError && <p role="alert" className="border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text">Résultats illisibles : {message(q.error)}</p>}
      {q.data && lus.length === 0 && <p className="text-corps text-hermes-text">Aucune épreuve passée pour le moment.</p>}
      {(lus.length > 0 || vides) && (
        <Tableau nom={`Rôles mesurés pour ${nomModele(modele)}`}>
          <thead><tr><th scope="col">Rôle</th><th scope="col">Verdict</th><th scope="col" className={styles.n}>Épreuves réussies</th></tr></thead>
          <tbody>
            {(vides ? verdicts : lus).map((v) => {
              const passees = v.exigences.filter((e) => e.valeur !== null);
              const on = ouvert === v.role;
              return [
                <tr key={v.role} data-choisi={on}>
                  <th scope="row"><button type="button" aria-expanded={on} className={styles.ligneBouton} title={v.role} onClick={() => setOuvert(on ? null : v.role)}>{nomRole(v.role)}</button></th>
                  <td><Statut cle={v.etat} /></td>
                  <td className={styles.n}>{passees.length ? `${passees.filter((e) => e.statut === "satisfaite").length} sur ${passees.length}` : "non mesuré"}</td>
                </tr>,
                on ? <tr key={`${v.role}-detail`}><td colSpan={3}><Exigences v={v} /></td></tr> : null,
              ];
            })}
          </tbody>
        </Tableau>
      )}
      {muets > 0 && (
        <Bouton petit variante="f" aria-expanded={vides} onClick={() => setVides(!vides)}>{vides ? "Cacher les rôles sans mesure" : `Voir ${pluriel(muets, "rôle sans mesure", "rôles sans mesure")}`}</Bouton>
      )}
    </section>
  );
}

function Exigences({ v }: { v: QualifVerdictRoleDTO }) {
  return (
    <div className="space-y-3 py-2">
      <Tableau nom={`Épreuves du rôle ${nomRole(v.role)}`}>
        <thead><tr><th scope="col">Épreuve</th><th scope="col">Ce qui est mesuré</th><th scope="col">Résultat</th><th scope="col" className={styles.n}>Obtenu</th><th scope="col" className={styles.n}>Demandé</th></tr></thead>
        <tbody>
          {v.exigences.map((e) => (
            <tr key={e.cle}>
              <th scope="row" title={e.cle}>{nomEpreuve(e.preuve)}{e.optionnelle ? <small className="text-petit text-hermes-muted"> (facultative)</small> : null}</th>
              <td>{nomMetrique(e.metrique)}{e.mode ? <small className="block text-petit text-hermes-muted">{MODE_LIBELLE[e.mode] ?? e.mode}</small> : null}</td>
              <td title={e.raisons.join(" ; ") || undefined}><Statut cle={e.statut} /></td>
              <td className={styles.n}>{e.valeur === null ? "non mesuré" : e.valeur.toLocaleString("fr-FR", { maximumFractionDigits: 3 })}</td>
              <td className={styles.n}>{[e.seuil.min !== null ? `au moins ${e.seuil.min.toLocaleString("fr-FR")}` : "", e.seuil.max !== null ? `au plus ${e.seuil.max.toLocaleString("fr-FR")}` : ""].filter(Boolean).join(", ") || "—"}</td>
            </tr>
          ))}
        </tbody>
      </Tableau>
      <Repli titre="Détails et notes de passage">
        <div className="space-y-3 text-corps text-hermes-muted">
          {[...v.raisons, ...v.avertissements].map((a) => <p key={a}>{a}</p>)}
          <ul className="space-y-3">
            {v.exigences.map((e) => (
              <li key={e.cle}>
                <span className="text-hermes-text">{nomEpreuve(e.preuve)}, {nomMetrique(e.metrique)}</span>
                {e.n_items !== null ? ` · ${pluriel(e.n_items, "essai")}` : ""}{e.niveau_preuve ? ` · preuve ${statut(e.niveau_preuve).libelle.replace(/_/g, " ")}` : ""} · seuil : {e.seuil.source}
                {e.raisons.map((r) => <span key={r} className="block">{r}</span>)}
                {e.justification ? <span className="block">{e.justification}</span> : null}
                <SurchargeSeuil role={v.role} cle={e.cle} nom={`${nomEpreuve(e.preuve)}, ${nomMetrique(e.metrique)}`} />
              </li>
            ))}
          </ul>
        </div>
      </Repli>
    </div>
  );
}

function SurchargeSeuil({ role, cle, nom }: { role: string; cle: string; nom: string }) {
  const seuil = useQualifSeuil();
  const [ouvert, setOuvert] = useState(false);
  const [valeur, setValeur] = useState("");
  const [raison, setRaison] = useState("");
  if (!ouvert) return <Bouton petit variante="f" className="mt-1" aria-label={`Changer la note demandée : ${nom}`} onClick={() => setOuvert(true)}>Changer la note demandée</Bouton>;
  return (
    <div className="mt-2 flex flex-wrap items-end gap-3">
      <label className="space-y-1 text-petit"><span className="block">Note demandée</span><input type="number" step="any" value={valeur} onChange={(x) => setValeur(x.target.value)} className="b-champ w-28" /></label>
      <label className="min-w-40 flex-1 space-y-1 text-petit"><span className="block">Pourquoi</span><input value={raison} onChange={(x) => setRaison(x.target.value)} className="b-champ w-full" /></label>
      <Bouton petit disabled={valeur === "" || !raison.trim() || seuil.isPending}
        onClick={() => seuil.mutate({ role, cle, valeur: Number(valeur), raison }, { onSuccess: () => setOuvert(false) })}>Enregistrer</Bouton>
      <Bouton petit variante="f" onClick={() => setOuvert(false)}>Annuler</Bouton>
      {seuil.isError && <span role="alert" className="text-hermes-alarm">{message(seuil.error)}</span>}
    </div>
  );
}

/* ── Une mesure passée et la comparaison de ses épreuves ───────────── */

export function DetailCampagne({ id }: { id: string }) {
  const q = useQualifCampagne(id);
  const [aComparer, setAComparer] = useState<string[]>([]);
  const [execVue, setExecVue] = useState<string | null>(null);
  const comparaison = useQualifComparer(aComparer);
  const catalogue = useQualifCatalogue();
  const metriques = (b: string) => catalogue.data?.benchmarks.find((x) => x.id === b)?.metriques ?? ["score"];
  const lues = (e: QualifExecutionDTO) => metriquesLues(e.agregat, metriques(e.benchmark)).map(([k, v]) => ({ k, texte: `${nomMetrique(k)} : ${v}` }));
  const c = q.data?.campagne;
  const executions = c?.executions ?? [];
  const basculer = (eid: string) => setAComparer((p) => (p.includes(eid) ? p.filter((x) => x !== eid) : [...p, eid]));

  return (
    <section className="space-y-4" aria-label="Mesure passée">
      <div>
        <h3 className="text-titre font-medium text-hermes-text-bright" title={c?.modele}>{c ? nomModele(c.modele) : "Mesure passée"}</h3>
        {c && <p className="text-corps text-hermes-muted" title={c.id}>{new Date(c.cree_le * 1000).toLocaleString("fr-FR", { dateStyle: "long", timeStyle: "short" })} · <Statut cle={c.statut} /></p>}
      </div>
      {q.isLoading && <p className="text-corps text-hermes-muted">Lecture de la mesure…</p>}
      {q.isError && <p role="alert" className="border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text">Mesure illisible : {message(q.error)}</p>}
      {c?.erreur ? <p role="alert" className="text-corps text-hermes-alarm">{c.erreur}</p> : null}
      {c && executions.length === 0 && <p className="text-corps text-hermes-muted">Aucune épreuve enregistrée pour cette mesure.</p>}
      {executions.length > 0 && (
        <>
          <p className="text-corps text-hermes-muted">Ouvre une épreuve pour lire ses essais. Coche-en deux pour les comparer.</p>
          <Tableau nom="Épreuves de cette mesure">
            <thead><tr><th scope="col">Épreuve</th><th scope="col">Résultat</th><th scope="col">Mesures</th><th scope="col">Comparer</th></tr></thead>
            <tbody>
              {executions.map((e) => {
                const on = execVue === e.id;
                return [
                  <tr key={e.id} data-choisi={on}>
                    <th scope="row">
                      <button type="button" aria-expanded={on} title={`${e.benchmark} v${e.benchmark_version}`} className={styles.ligneBouton} onClick={() => setExecVue(on ? null : e.id)}>
                        {nomEpreuve(e.benchmark)}<small className="block text-petit text-hermes-muted">{MODE_LIBELLE[e.mode] ?? e.mode}{e.officiel ? "" : ", non officielle"}</small>
                      </button>
                    </th>
                    <td><Statut cle={e.statut} />{e.erreur || e.raison ? <small className="block text-petit text-hermes-muted">{e.erreur || e.raison}</small> : null}</td>
                    <td>
                      {lues(e).map((m) => <span key={m.k} title={m.k} className="block">{m.texte}</span>)}
                      {typeof e.agregat.items_notes === "number" ? <span className="block text-hermes-muted">{e.agregat.items_notes} essais notés sur {e.items_prevus}</span> : null}
                    </td>
                    <td><label className="flex min-h-8 min-w-8 items-center"><input type="checkbox" aria-label={`Comparer ${nomEpreuve(e.benchmark)}`} checked={aComparer.includes(e.id)} onChange={() => basculer(e.id)} /></label></td>
                  </tr>,
                  on ? <tr key={`${e.id}-essais`}><td colSpan={4}><Items eid={e.id} /></td></tr> : null,
                ];
              })}
            </tbody>
          </Tableau>
        </>
      )}
      {aComparer.length >= 2 && (
        <section className="space-y-3 rounded-lg border border-hermes-border p-4" aria-label="Comparaison">
          {comparaison.isLoading && <p className="text-corps text-hermes-muted">Comparaison…</p>}
          {comparaison.isError && <p role="alert" className="text-corps text-hermes-alarm">Comparaison impossible : {message(comparaison.error)}</p>}
          {comparaison.data && (
            <>
              <div className="flex items-center justify-between gap-3">
                <h4 className="text-lu font-medium text-hermes-text-bright">{comparaison.data.comparable ? "Ces épreuves se comparent" : "Ces épreuves ne se comparent pas directement"}</h4>
                <Bouton petit variante="f" onClick={() => setAComparer([])}>Effacer</Bouton>
              </div>
              {comparaison.data.ecarts.map((x) => <p key={x} className="text-corps text-hermes-muted">{x}</p>)}
              <Tableau nom="Comparaison">
                <thead><tr><th scope="col">Modèle</th><th scope="col">Épreuve</th><th scope="col">Mesures</th></tr></thead>
                <tbody>
                  {comparaison.data.executions.map((e) => (
                    <tr key={e.id}><th scope="row" title={e.modele}>{nomModele(e.modele)}</th><td title={e.benchmark}>{nomEpreuve(e.benchmark)}, {MODE_LIBELLE[e.mode] ?? e.mode}</td>
                      <td>{lues(e).map((m) => <span key={m.k} className="block">{m.texte}</span>)}</td></tr>
                  ))}
                </tbody>
              </Tableau>
            </>
          )}
        </section>
      )}
    </section>
  );
}

const PAR_PAGE = 20;

function Items({ eid }: { eid: string }) {
  const ex = useQualifExecution(eid);
  const [n, setN] = useState(PAR_PAGE);
  if (ex.isLoading) return <p className="text-corps text-hermes-muted">Lecture des essais…</p>;
  if (ex.isError) return <p role="alert" className="text-corps text-hermes-alarm">Les essais ne se lisent pas pour le moment.</p>;
  const items = ex.data?.items ?? [];
  if (items.length === 0) return <p className="text-corps text-hermes-muted">Aucun essai enregistré.</p>;
  return (
    <div className="space-y-2 py-2">
      <Tableau nom="Essais">
        <thead><tr><th scope="col">Essai</th><th scope="col">Issue</th><th scope="col" className={styles.n}>Note</th><th scope="col">Réponse du modèle</th></tr></thead>
        <tbody>
          {items.slice(0, n).map((i) => (
            <tr key={i.item_id}>
              <th scope="row" className="font-mono !text-petit">{i.item_id}</th>
              <td>{i.issue.replace(/_/g, " ")}{i.erreur ? <small className="block text-petit text-hermes-muted">{i.erreur}</small> : null}</td>
              <td className={styles.n}>{i.score === null ? "non mesuré" : i.score.toLocaleString("fr-FR", { maximumFractionDigits: 2 })}</td>
              <td className="whitespace-pre-wrap break-words font-mono !text-petit text-hermes-muted">{i.sortie.slice(0, 400)}</td>
            </tr>
          ))}
        </tbody>
      </Tableau>
      {items.length > n && <Bouton petit variante="f" onClick={() => setN(n + PAR_PAGE)}>Voir {Math.min(PAR_PAGE, items.length - n)} essais de plus sur {items.length - n}</Bouton>}
    </div>
  );
}

/* ── Catalogue des épreuves : licences et préparation ──────────────── */

export function BenchmarksCatalogue({ modele }: { modele: string }) {
  const catalogue = useQualifCatalogue(modele);
  const licence = useQualifLicence();
  const preparer = useQualifPreparer();
  const [journal, setJournal] = useState<Record<string, string[]>>({});
  useWebSocket({
    onEvent: (ev) => {
      if (ev.type === "qualification.preparation") {
        const b = String(ev.payload.benchmark);
        setJournal((j) => ({ ...j, [b]: [...(j[b] ?? []).slice(-30), String(ev.payload.ligne)] }));
        if (String(ev.payload.ligne).startsWith("préparation ")) catalogue.refetch();
      }
    },
  });
  if (catalogue.isLoading) return <p className="text-corps text-hermes-muted">Lecture des épreuves…</p>;
  if (catalogue.isError) return <p role="alert" className="border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text">La liste des épreuves ne se lit pas pour le moment.</p>;
  const epreuves = catalogue.data?.benchmarks ?? [];
  if (!epreuves.length) return <p className="text-corps text-hermes-muted">Aucune épreuve déclarée.</p>;
  return (
    <div className="space-y-3">
      <Tableau nom="Épreuves">
        <thead><tr><th scope="col">Épreuve</th><th scope="col">Pour ce modèle</th><th scope="col">Licence</th><th scope="col">Préparation</th></tr></thead>
        <tbody>
          {epreuves.map((b) => (
            <Epreuve key={b.id} b={b} journal={journal[b.id] ?? []}
              preparer={{ occupe: preparer.isPending, lancer: () => preparer.mutate(b.id) }}
              licence={{ occupe: licence.isPending, poser: (raison) => licence.mutate({ bench: b.id, raison }) }} />
          ))}
        </tbody>
      </Tableau>
      {licence.isError && <p role="alert" className="text-corps text-hermes-alarm">{message(licence.error)}</p>}
      {preparer.isError && <p role="alert" className="text-corps text-hermes-alarm">{message(preparer.error)}</p>}
    </div>
  );
}

function Epreuve({ b, journal, preparer, licence }: {
  b: QualifBenchmarkDTO; journal: string[];
  preparer: { occupe: boolean; lancer: () => void }; licence: { occupe: boolean; poser: (raison: string | null) => void };
}) {
  const [raison, setRaison] = useState("");
  const prep = b.preparation_etat;
  const aAccepter = b.licence.statut === "ambigue" && !b.licence_acceptee;
  return (
    <>
      <tr>
        <th scope="row" title={`${b.id} v${b.version} · ${b.famille}`}>{nomEpreuve(b.id)}<small className="block text-petit text-hermes-muted">{b.nom}</small></th>
        <td>
          {b.adaptateur === "indisponible" ? <span className="text-hermes-muted">indisponible</span>
            : Object.entries(b.disponibilite ?? {}).map(([m, d]) => (
              <span key={m} className="block" title={[...d.raisons, ...d.avertissements].join(" ; ") || undefined}>{MODE_LIBELLE[m as QualifMode] ?? m} : <Statut cle={d.statut} /></span>
            ))}
        </td>
        <td title={`Code : ${b.licence.code ?? "inconnue"} · données : ${b.licence.donnees ?? "inconnue"}`}>
          {b.licence_acceptee ? (
            <span className="block space-y-1"><span className="block">acceptée le {b.licence_acceptee.le}</span>
              <Bouton petit variante="f" aria-label={`Retirer l'acceptation de la licence : ${nomEpreuve(b.id)}`} onClick={() => licence.poser(null)}>Retirer</Bouton></span>
          ) : aAccepter ? <span className="text-hermes-gold">à accepter</span> : (b.licence.statut ?? "inconnue").replace(/_/g, " ")}
        </td>
        <td>
          {!prep?.besoin_preparation ? <span className="text-hermes-muted">rien à faire</span> : (
            <span className="block space-y-1">
              <span className="block">{prep.pret ? "prête" : "à préparer"}{prep.docker_requis ? ", avec Docker" : ""}</span>
              <Bouton petit variante="f" disabled={preparer.occupe} onClick={preparer.lancer} aria-label={`${prep.pret ? "Reprendre la préparation" : "Préparer (télécharge)"} : ${nomEpreuve(b.id)}`}>
                {prep.pret ? "Reprendre" : "Préparer (télécharge)"}
              </Bouton>
            </span>
          )}
        </td>
      </tr>
      {(aAccepter || journal.length > 0) && (
        <tr>
          <td colSpan={4} className="!border-t-0">
            {aAccepter && (
              <div className="flex flex-wrap items-end gap-3">
                <label className="min-w-48 flex-1 space-y-1 text-petit"><span className="block">Pourquoi tu acceptes la licence de « {nomEpreuve(b.id)} »</span>
                  <input value={raison} onChange={(e) => setRaison(e.target.value)} className="b-champ w-full" /></label>
                <Bouton petit disabled={!raison.trim() || licence.occupe} onClick={() => licence.poser(raison)}>Accepter la licence</Bouton>
              </div>
            )}
            {journal.length > 0 && <pre className="mt-2 max-h-28 overflow-y-auto whitespace-pre-wrap font-mono text-petit text-hermes-muted" tabIndex={0} aria-label={`Journal de préparation : ${nomEpreuve(b.id)}`}>{journal.join("\n")}</pre>}
          </td>
        </tr>
      )}
    </>
  );
}

/* ── Le plan : ce qui sera joué ─────────────────────────────────────── */

export function Plan({ executions }: { executions: { cle: string; benchmark: string; mode: string; jouable: boolean; items: number | null; officiel: boolean; duree_estimee_s: number | null }[] }) {
  const jouables = executions.filter((e) => e.jouable);
  if (!jouables.length) return <p className="text-corps text-hermes-muted">Aucune épreuve possible avec ce choix.</p>;
  return (
    <Tableau nom="Épreuves prévues">
      <thead><tr><th scope="col">Épreuve</th><th scope="col">Façon</th><th scope="col" className={styles.n}>Durée</th></tr></thead>
      <tbody>
        {jouables.map((e) => (
          <tr key={e.cle}>
            <th scope="row" title={e.benchmark}>{nomEpreuve(e.benchmark)}{e.items ? <small className="block text-petit text-hermes-muted">{pluriel(e.items, "essai")}{e.officiel ? "" : ", non officielle"}</small> : null}</th>
            <td>{MODE_LIBELLE[e.mode] ?? e.mode}</td>
            <td className={styles.n}>{fmtDuree(e.duree_estimee_s)}</td>
          </tr>
        ))}
      </tbody>
    </Tableau>
  );
}
