"use client";

/** « Ce que Hermes a appris » (2026-12-30) : ce qui échoue, ce qu'il propose d'automatiser, ce qu'il change seul la nuit.
 *  Ce qui attend une réponse vient d'abord ; ce qui est rangé se déplie. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { Essaim, type Forme } from "@/components/braise/essaim";
import { Repli } from "@/features/atelier/pieces";
import { CarteAmelioration } from "@/features/conversation/carte-amelioration";
import { pluriel } from "@/lib/noms";
import { progresClient as api, type AutomatisationDTO, type ChangementDTO, type EchecDTO, type ProgresDTO } from "@/services/api/progres";
import s from "./progres.module.css";

const CLE = ["progres"];
const JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"];
const NATURES = { defaut: "un défaut du code", ressource: "la machine était pleine ou prise", coupure: "Hermes OS s'est arrêté" };
const STATUTS = { pose: "fait, annulable", pret: "à installer", fait: "fait", ecarte: "essayé, pas gardé" };
const date = (t: number) => new Date(t * 1000).toLocaleDateString("fr-FR", { weekday: "short", day: "numeric", month: "short" });

/** Une seule mutation pour tout l'écran : chaque geste relit la page, et le refus du serveur s'affiche tel quel. */
function useGeste() {
  const cache = useQueryClient();
  return useMutation({ mutationFn: (f: () => Promise<unknown>) => f(), onSettled: () => cache.invalidateQueries({ queryKey: CLE }) });
}
type Geste = ReturnType<typeof useGeste>;

export function Progres() {
  const q = useQuery({ queryKey: CLE, queryFn: api.lire, retry: false, refetchInterval: 30_000 });
  const geste = useGeste();
  if (q.isError) return <p role="alert" className="text-corps text-[var(--alarm)]">Lecture impossible : {(q.error as Error).message}</p>;
  if (!q.data) return <p className="text-corps text-hermes-muted">Lecture de ce que Hermes a appris…</p>;
  const d = q.data;
  const accord = (geste.data as { statut?: string; etat?: string } | undefined);
  return (
    <div className={s.page}>
      {geste.isError && <p role="alert" className="text-corps text-[var(--alarm)]">{(geste.error as Error).message}</p>}
      {geste.isSuccess && (accord?.statut === "approbation_requise" || accord?.etat === "accord") && (
        <p role="status" className="text-corps text-hermes-text-bright">Il reste à donner ton accord dans la Garde. La suite se fait toute seule.</p>
      )}
      {d.pannes.length > 0 && (
        <Bloc forme="defaut" titre="Ce qui ne marche plus en silence">
          {d.pannes.map((p) => <div key={p.id} className={s.ligne}><div><p className={s.quoi}>{p.titre}</p><p className={s.sous}>{p.detail}</p></div></div>)}
        </Bloc>
      )}
      {d.correction && (
        <Bloc forme="modifie" titre={d.correction.prouvee ? "Une correction est prête" : "Une amélioration est en chantier"}>
          {d.correction.prouvee && <p className={s.sous}>Son test échoue sans la correction et passe avec. Rien n&apos;est installé sans ton clic.</p>}
          <CarteAmelioration id={d.correction.id} titre={d.correction.titre} />
        </Bloc>
      )}
      <Automatisations liste={d.automatisations} geste={geste} />
      <Echecs liste={d.echecs} geste={geste} occupe={!!d.correction} />
      <Autonomie d={d} geste={geste} />
      {d.consignes.length > 0 && (
        <Repli titre="Consignes retenues" note={pluriel(d.consignes.length, "consigne")}>
          {d.consignes.map((c) => (
            <div key={c.id} className={s.ligne}><p className={s.quoi}>{c.texte}</p>
              <div className={s.gestes}><Bouton petit disabled={geste.isPending} onClick={() => geste.mutate(() => api.oublier(c.id))}>Oublier</Bouton></div></div>
          ))}
        </Repli>
      )}
    </div>
  );
}

function Bloc({ forme, titre, children }: { forme: Forme; titre: string; children: React.ReactNode }) {
  return <section className={s.bloc} aria-label={titre}><h3 className={s.titre}><Essaim forme={forme} />{titre}</h3><div>{children}</div></section>;
}

function Automatisations({ liste, geste }: { liste: AutomatisationDTO[]; geste: Geste }) {
  const aVoir = liste.filter((p) => p.etat === "proposee" || p.etat === "accord");
  const actives = liste.filter((p) => p.etat === "acceptee");
  return (
    <Bloc forme="question" titre="Ce que Hermes peut faire à ta place">
      {!aVoir.length && <p className={s.sous}>Aucune demande ne se répète pour l&apos;instant. Hermes propose quand tu redemandes la même chose trois jours différents au moins.</p>}
      {aVoir.map((p) => <Proposition key={p.id} p={p} geste={geste} />)}
      {actives.length > 0 && (
        <Repli titre="Automatisations acceptées" note={String(actives.length)}>
          {actives.map((p) => (
            <div key={p.id} className={s.ligne}>
              <div>
                <p className={s.quoi}>{p.titre}</p>
                <p className={s.sous}>{p.genre === "competence" ? "Brouillon de compétence, à relire dans les compétences" : <>{p.quand}. {pluriel(p.passages ?? 0, "passage")}{p.gagne_s ? `, environ ${pluriel(Math.max(1, Math.round(p.gagne_s / 60)), "minute")} d'attente évitées` : ""}</>}</p>
                {p.inutile && <p className={s.sous}>Tu continues à le demander à la main : elle ne te sert peut-être pas.</p>}
              </div>
              {p.genre !== "competence" && <div className={s.gestes}><Bouton petit disabled={geste.isPending} onClick={() => geste.mutate(() => api.repondre(p.id, "arreter"))}>Arrêter</Bouton></div>}
            </div>
          ))}
        </Repli>
      )}
    </Bloc>
  );
}

function Proposition({ p, geste }: { p: AutomatisationDTO; geste: Geste }) {
  const [modifie, setModifie] = useState(false);
  const dire = (r: string) => geste.mutate(() => api.repondre(p.id, r));
  return (
    <div className={s.ligne}>
      <div>
        <p className={s.quoi}>« {p.titre} »</p>
        <p className={s.sous}>Demandé {p.fois} fois. {p.genre === "competence"
          ? "Hermes peut en garder la méthode, pour le refaire de la même façon."
          : p.genre === "regle" ? `Hermes peut te prévenir ${p.quand}, sans modèle.` : `Hermes peut le faire ${p.quand}.`}</p>
        {!!p.essai?.length && (
          <div className={s.jours} aria-label="Ce qu'elle aurait fait cette semaine">
            <span>Cette semaine, elle serait passée :</span>
            {p.essai.map((e) => e.demandee ? <b key={e.quand}>{date(e.quand)}, tu l&apos;avais demandé</b> : <span key={e.quand}>{date(e.quand)}</span>)}
          </div>
        )}
      </div>
      <div className={s.gestes}>
        <Bouton petit variante="p" disabled={geste.isPending} onClick={() => dire("oui")}>{p.etat === "accord" ? "J'ai donné mon accord" : "Oui"}</Bouton>
        {p.etat === "proposee" && p.genre !== "competence" && <Bouton petit aria-expanded={modifie} onClick={() => setModifie(!modifie)}>Modifier</Bouton>}
        <Bouton petit disabled={geste.isPending} onClick={() => dire("plus_tard")}>Plus tard</Bouton>
        <Bouton petit disabled={geste.isPending} onClick={() => dire("jamais")}>Jamais</Bouton>
      </div>
      {modifie && <Modifier p={p} geste={geste} fermer={() => setModifie(false)} />}
    </div>
  );
}

function Modifier({ p, geste, fermer }: { p: AutomatisationDTO; geste: Geste; fermer: () => void }) {
  const [consigne, setConsigne] = useState(p.consigne);
  const [heure, setHeure] = useState(p.heure);
  const [jours, setJours] = useState(p.jours);
  return (
    <form className={s.forme} onSubmit={(e) => { e.preventDefault(); geste.mutate(() => api.modifier(p.id, { consigne, heure, jours })); fermer(); }}>
      <textarea aria-label="Ce que Hermes doit faire" value={consigne} onChange={(e) => setConsigne(e.target.value)} />
      <div className={s.choix}>
        <input type="time" aria-label="Heure" value={heure} onChange={(e) => setHeure(e.target.value)} />
        {JOURS.map((j, i) => (
          <label key={j}><input type="checkbox" checked={jours.includes(i)} onChange={() => setJours(jours.includes(i) ? jours.filter((x) => x !== i) : [...jours, i])} /> {j}</label>
        ))}
        <span className="text-hermes-muted">Aucun jour coché : tous les jours.</span>
      </div>
      <div><Bouton petit type="submit" variante="p">Enregistrer</Bouton></div>
    </form>
  );
}

function Echecs({ liste, geste, occupe }: { liste: EchecDTO[]; geste: Geste; occupe: boolean }) {
  const ouverts = liste.filter((e) => e.etat !== "ignoree" && e.etat !== "corrige");
  const ranges = liste.filter((e) => e.etat === "ignoree" || e.etat === "corrige");
  const ligne = (e: EchecDTO) => (
    <div key={e.id} className={s.ligne}>
      <div>
        <p className={s.quoi}>{e.titre}</p>
        <p className={s.sous}>{e.fois} fois, dernière le {date(e.derniere)} · {e.lieux.join(", ")} : {NATURES[e.nature]}.{e.etat === "revenue" ? " Elle est revenue après correction." : ""}</p>
        <details className={s.sous}><summary>Message exact</summary>{e.exemple}</details>
      </div>
      <div className={s.gestes}>
        {e.etat === "en_correction" ? <span className={s.sous}>Correction en préparation</span> : <>
          {e.nature === "defaut" && !ranges.includes(e) && <Bouton petit disabled={geste.isPending || occupe} title={occupe ? "Une amélioration est déjà en cours" : undefined}
            onClick={() => geste.mutate(() => api.corriger(e.id))}>Corrige ça</Bouton>}
          {ranges.includes(e) ? <Bouton petit onClick={() => geste.mutate(() => api.ranger(e.id, "ouverte"))}>Rouvrir</Bouton>
            : <Bouton petit disabled={geste.isPending} onClick={() => geste.mutate(() => api.ranger(e.id, "ignoree"))}>Ignorer</Bouton>}
        </>}
      </div>
    </div>
  );
  return (
    <Bloc forme="cherche" titre="Ce qui échoue">
      <p className={s.sous}>{ouverts.length ? `${pluriel(ouverts.length, "panne différente", "pannes différentes")} en 30 jours, la plus fréquente d'abord.` : "Aucune panne à regarder sur 30 jours."}</p>
      {ouverts.slice(0, 5).map(ligne)}
      {ouverts.length > 5 && <Repli titre="Les autres pannes" note={String(ouverts.length - 5)}>{ouverts.slice(5).map(ligne)}</Repli>}
      {ranges.length > 0 && <Repli titre="Corrigées ou ignorées" note={String(ranges.length)}>{ranges.map(ligne)}</Repli>}
    </Bloc>
  );
}

const SENS: Record<string, string> = {
  chat: "Relancer une tâche de fond plantée, retirer une consigne en double.",
  atelier: "Essayer des réglages de l'Atelier et garder les meilleurs. Fait aussi tourner des essais la nuit sur la carte.",
  modeles: "Ajuster un seuil après un essai réussi. Le modèle d'un rôle ne change jamais sans toi.",
  code: "Préparer une correction dans une copie, avec un test. Tu gardes le clic « Installer ».",
};

function Autonomie({ d, geste }: { d: ProgresDTO; geste: Geste }) {
  const a = d.autonomie;
  const ligne = (e: ChangementDTO) => (
    <div key={e.id} className={s.ligne}>
      <div><p className={s.quoi}>{e.quoi}</p><p className={s.sous}>{date(e.le)}, {e.annule ? "annulé" : STATUTS[e.statut]}.{e.detail ? ` ${e.detail}` : ""}</p></div>
      {e.statut === "pose" && !e.annule && <div className={s.gestes}><Bouton petit disabled={geste.isPending} onClick={() => geste.mutate(() => api.annuler(e.id))}>Annuler</Bouton></div>}
    </div>
  );
  return (
    <Bloc forme="memoire" titre="Ce que Hermes améliore seul, la nuit">
      <p className={s.sous}>Un seul changement par nuit, avant ton briefing. Il ne touche jamais à Aegis, n&apos;efface rien, n&apos;envoie rien et ne télécharge rien.</p>
      {a.pause && (
        <div className={s.ligne} role="alert"><p className={s.quoi}>En pause après deux essais ratés de suite.</p>
          <div className={s.gestes}><Bouton petit variante="p" onClick={() => geste.mutate(api.reprendre)}>Reprendre</Bouton></div></div>
      )}
      {a.domaines.map((x) => (
        <div key={x.id} className={s.ligne}>
          <div><p className={s.quoi}>{x.nom}</p><p className={s.sous}>{SENS[x.id]}</p></div>
          <div className={s.gestes}><Bouton petit role="switch" aria-checked={x.actif} aria-label={x.nom} disabled={geste.isPending}
            variante={x.actif ? "p" : undefined} onClick={() => geste.mutate(() => api.domaine(x.id, !x.actif))}>{x.actif ? "Allumé" : "Coupé"}</Bouton></div>
        </div>
      ))}
      {a.journal.length > 0 && <Repli titre="Ce qu'il a fait" note={String(a.journal.length)} ouvert>{a.journal.map(ligne)}</Repli>}
    </Bloc>
  );
}
