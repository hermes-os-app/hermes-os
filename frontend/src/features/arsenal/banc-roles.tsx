"use client";

import { useState, type ReactNode } from "react";
import { Bouton, Pt } from "@/components/braise";
import { nomRole } from "@/features/atelier/noms";
import { Jauge, Repli, Tableau } from "@/features/atelier/pieces";
import { useBanc, useBancAppliquer, useBancArreter, useBancDemander } from "@/hooks/use-banc";
import { nomModele, pluriel } from "@/lib/noms";
import type { BancFicheDTO, BancPasseDTO, BancProfilDTO, BancRoleDTO, BancVueDTO } from "@/services/client";
import { BancCas } from "./banc-cas";
import { aAppliquer, avisVersion, details, etatDeFiche, nombre, qualites, verdict } from "./banc-logique";
import { NoteEnGrains } from "./nuee-modeles";
import nuees from "./nuee-modeles.module.css";
import { BancReponses } from "./banc-reponses";

/** Arsenal › Bancs : quel modèle tient chaque rôle, à quel niveau, et de quoi l'opposer à un autre (2026-12-24).
 *
 *  Une note va de 0 à 8 : à la note 3, le modèle réussit une épreuve de niveau 3 sur deux. Une mesure ne change jamais un rôle :
 *  « Mettre à ce rôle » le fait, sur un clic confirmé. */

const message = (e: unknown) => (e instanceof Error ? e.message : "erreur inconnue");

/** `entre` : ce que la page glisse entre les notes et les rôles. */
export function BancRoles({ entre }: { entre?: (v: BancVueDTO) => ReactNode }) {
  const banc = useBanc();
  if (banc.isError) return <p className="text-corps">Le banc ne répond pas pour le moment. Tes rôles, eux, continuent de fonctionner.</p>;
  if (!banc.data) return <p className="text-corps">Lecture des mesures…</p>;
  const v = banc.data;
  return (
    <div className="space-y-6">
      <EnCours v={v} />
      {v.profils?.length ? <Profils v={v} profils={v.profils} /> : null}
      {entre?.(v)}
      <section aria-label="Rôles" className={`${nuees.carte} space-y-2`}>
        <h3 className="text-titre font-semibold text-hermes-text-bright">Mesurer pour un rôle, ou opposer deux modèles</h3>
        {v.roles.map((r) => <CarteRole key={r.role} r={r} v={v} />)}
      </section>
      <Repli titre="Mesures passées" note={pluriel(v.passes.filter((p) => p.fini_le).length, "mesure")}><Passees v={v} /></Repli>
      <Repli titre="Tes propres épreuves" note={v.cas.length ? pluriel(v.cas.length, "cas", "cas") : "aucune"}><BancCas cas={v.cas} /></Repli>
    </div>
  );
}

/** Ce que chaque modèle mesuré sait faire, sans passer par les rôles : la première question avant d'en confier un. */
function Profils({ v, profils }: { v: BancVueDTO; profils: BancProfilDTO[] }) {
  const comps = Object.keys(v.competences).filter((c) => profils.some((p) => p.competences[c]?.note != null));
  const dire = (l: string[]) => l.map((c) => v.competences[c].toLowerCase()).join(", ");
  return (
    <section aria-label="Qualités et défauts" className={`${nuees.carte} space-y-3`}>
      <h3 className="text-titre font-semibold text-hermes-text-bright">Qualités et défauts</h3>
      <Tableau nom="Notes de chaque modèle par compétence">
        <thead><tr><th scope="col">Modèle</th>{comps.map((c) => <th key={c} scope="col">{v.competences[c]}</th>)}<th scope="col">Vitesse</th><th scope="col">Se distingue</th></tr></thead>
        <tbody>
          {profils.map((p) => {
            const q = qualites(p, profils);
            return (
              <tr key={p.modele}>
                <th scope="row" title={p.modele} className="min-w-32">{nomModele(p.modele)}{p.a_remesurer ? " (à remesurer)" : ""}{avisVersion(p) ? <small className="block text-petit font-normal text-hermes-muted">{avisVersion(p)}</small> : null}</th>
                {comps.map((c) => {
                  const n = p.competences[c]?.note;
                  return <td key={c} className={q.forts.includes(c) ? "font-semibold" : undefined}>{n == null ? "—" : <span className={p.a_remesurer ? "opacity-60" : undefined}><NoteEnGrains note={n} />{nombre(n)}</span>}</td>;
                })}
                <td>{p.vitesse ? `${nombre(p.vitesse, 0)}/s` : "—"}</td>
                <td>{[q.forts.length ? `Fort : ${dire(q.forts)}` : "", q.faibles.length ? `Faible : ${dire(q.faibles)}` : ""].filter(Boolean).join(". ") || "—"}</td>
              </tr>
            );
          })}
        </tbody>
      </Tableau>
      <p className="text-corps">Notes de 0 à 8 ; en pâle, à remesurer. Fort et faible : comparé aux autres modèles mesurés.</p>
    </section>
  );
}

function EnCours({ v }: { v: BancVueDTO }) {
  const arreter = useBancArreter();
  const file = v.passes.filter((p) => p.statut === "en_attente").reverse();
  if (!v.active && file.length === 0) return null;
  return (
    <section aria-label="Mesure en cours" className="space-y-2" aria-live="polite">
      {v.active ? (
        <div className="flex flex-wrap items-center gap-3">
          <Pt etat="v" />
          <span className="text-corps">
            {v.active.genre === "duel" ? "Duel" : "Mesure"} {v.active.role ? `« ${nomRole(v.active.role)} »` : ""} : {nomModele(v.active.modele || v.active.modeles[0])}
            {v.active.epreuve ? `, ${v.active.epreuve}` : ""} · {pluriel(v.active.faites, "épreuve faite", "épreuves faites")}
          </span>
          <Bouton petit variante="f" disabled={arreter.isPending} onClick={() => arreter.mutate(v.active!.id)}>Arrêter</Bouton>
        </div>
      ) : null}
      {file.map((p) => (
        <div key={p.id} className="flex flex-wrap items-center gap-3">
          <Pt />
          <span className="text-corps">{titre(p)} · {verdict(p)}</span>
          <Bouton petit variante="f" disabled={arreter.isPending} onClick={() => arreter.mutate(p.id)}>Retirer</Bouton>
        </div>
      ))}
    </section>
  );
}

const titre = (p: BancPasseDTO) => `${p.genre === "duel" ? p.modeles.map(nomModele).join(" contre ") : p.modeles.map(nomModele).join(", ")}${p.role ? `, « ${nomRole(p.role)} »` : p.genre === "profil" ? ", ce qui lui manque" : ", contrôle rapide"}`;

function Note({ f, nom }: { f: BancFicheDTO; nom: string }) {
  return <Jauge nom={nom} part={f.note == null ? null : f.note / 8} texte={f.note == null ? "—" : `${nombre(f.note)} ± ${nombre(f.erreur ?? 0)}`} />;
}

function CarteRole({ r, v }: { r: BancRoleDTO; v: BancVueDTO }) {
  const e = etatDeFiche(r.titulaire);
  // Le conseil du serveur, le même que dans « Rôles » : deux règles différentes nommaient deux modèles.
  const rival = r.conseil?.etat === "mieux" ? r.conseil.modele : null;
  return (
    <Repli testid={`banc-role-${r.role}`} titre={<span className="flex flex-wrap items-baseline gap-x-3"><b>{nomRole(r.role)}</b><span title={r.titulaire.modele}>{nomModele(r.titulaire.modele)}</span></span>}
      note={rival ? `${nomModele(rival)} fait mieux` : e.mesure ? `${nombre(r.titulaire.note!)} sur 8${r.titulaire.a_remesurer ? ", à remesurer" : ""}` : "jamais mesuré"}>
      <DetailRole r={r} v={v} />
    </Repli>
  );
}

function DetailRole({ r, v }: { r: BancRoleDTO; v: BancVueDTO }) {
  const autres = v.modeles.filter((m) => m !== r.titulaire.modele);
  const [rival, setRival] = useState(r.candidats[0]?.modele ?? "");
  const [nuit, setNuit] = useState(false);
  const demander = useBancDemander();
  const lancer = (genre: "role" | "duel") =>
    demander.mutate({ genre, role: r.role, nuit, modeles: genre === "duel" ? [r.titulaire.modele, rival] : [r.titulaire.modele] });
  const fiches = [r.titulaire, ...r.candidats];
  return (
    <div className="space-y-4">
      <p className="text-corps">{etatDeFiche(r.titulaire).texte}. {details(r.titulaire)}</p>
      {avisVersion(r.titulaire) ? <p role="note" className="text-corps text-hermes-muted">{avisVersion(r.titulaire)}</p> : null}
      {fiches.some((f) => f.note != null) ? (
        <Tableau nom={`Notes pour ${nomRole(r.role)}`}>
          <thead><tr><th scope="col">Modèle</th><th scope="col">Note</th>{r.competences.map((c) => <th key={c} scope="col">{v.competences[c]}</th>)}<th scope="col">Vitesse</th><th scope="col">Tes cas</th></tr></thead>
          <tbody>
            {fiches.map((f) => (
              <tr key={f.modele}>
                <th scope="row" title={f.modele}>{nomModele(f.modele)}{f === r.titulaire ? " (en place)" : ""}</th>
                <td><Note f={f} nom={`Note de ${nomModele(f.modele)}`} /></td>
                {r.competences.map((c) => <td key={c}>{f.competences?.[c]?.note == null ? "—" : nombre(f.competences[c].note!)}</td>)}
                <td>{f.vitesse ? `${nombre(f.vitesse, 0)}/s` : "—"}</td>
                <td>{f.cas?.[1] ? `${f.cas[0]} sur ${f.cas[1]}` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </Tableau>
      ) : null}
      <div className="flex flex-wrap items-end gap-3">
        <label className="space-y-1"><span className="block text-corps">L&apos;opposer à</span>
          <select value={rival} onChange={(x) => setRival(x.target.value)} className="b-champ !text-corps">
            <option value="">Choisir un modèle</option>
            {autres.map((m) => <option key={m} value={m}>{nomModele(m)}</option>)}
          </select>
        </label>
        <Bouton variante="p" disabled={!rival || demander.isPending} onClick={() => lancer("duel")}>Lancer le duel</Bouton>
        <Bouton disabled={demander.isPending} onClick={() => lancer("role")}>{r.titulaire.note == null || r.titulaire.a_remesurer ? "Mesurer" : "Compléter"} le modèle en place</Bouton>
        <label className="flex items-center gap-2 text-corps"><input type="checkbox" checked={nuit} onChange={(x) => setNuit(x.target.checked)} />Cette nuit, fini avant 4 h 30</label>
      </div>
      {demander.isError ? <p role="alert" className="text-corps">Pas lancé : {message(demander.error)}</p> : null}
      {demander.isSuccess ? <p role="status" className="text-corps">C&apos;est dans la file.</p> : null}
      <Repli titre="Voir les réponses"><BancReponses modeles={fiches.filter((f) => f.note != null || Object.values(f.competences ?? {}).some((c) => c.essais)).map((f) => f.modele)} competences={r.competences} noms={v.competences} /></Repli>
    </div>
  );
}

function Passees({ v }: { v: BancVueDTO }) {
  const finies = v.passes.filter((p) => p.fini_le);
  if (!finies.length) return <p className="text-corps">Aucune mesure finie. Ouvre un rôle et lance un duel.</p>;
  return (
    <ul className="space-y-3">
      {finies.map((p) => (
        <li key={p.id} className="space-y-1">
          <p className="text-corps"><b>{titre(p)}</b></p>
          <p className="text-corps">{verdict(p)}</p>
          <Appliquer p={p} titulaire={v.roles.find((r) => r.role === p.role)?.titulaire.modele} />
        </li>
      ))}
    </ul>
  );
}

function Appliquer({ p, titulaire }: { p: BancPasseDTO; titulaire?: string }) {
  const [confirme, setConfirme] = useState(false);
  const appliquer = useBancAppliquer();
  const modele = aAppliquer(p, titulaire);
  if (!modele) return null;
  return (
    <div className="flex flex-wrap items-center gap-3">
      {confirme ? (
        <>
          <span className="text-corps">{nomModele(modele)} remplacera {nomModele(titulaire)} pour « {nomRole(p.role)} ».</span>
          <Bouton petit variante="p" disabled={appliquer.isPending} onClick={() => appliquer.mutate({ role: p.role, modele })}>Confirmer</Bouton>
          <Bouton petit variante="f" onClick={() => setConfirme(false)}>Annuler</Bouton>
        </>
      ) : <Bouton petit onClick={() => setConfirme(true)}>Mettre à ce rôle</Bouton>}
      {appliquer.isError ? <span role="alert" className="text-corps">Refusé : {message(appliquer.error)}</span> : null}
    </div>
  );
}
