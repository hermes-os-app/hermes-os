"use client";

import { useState } from "react";
import { useMutation, useQueries, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { studioClient, type TableauDTO } from "@/services/api/studio";
import { champ, Erreur } from "./champs";
import { Dialogue } from "./dialogue";
import { Ecarts, resumeEcarts, useComparerALaPlanche } from "./fidelite";
import { ajouterOuverture, choisirOuverture, dureeDite, etapeCourante, etapes, nouveauShort, ouvertures, renduDe, SHORT_S, texteDuShort, valider, type EtapeShort } from "./short";
import { decouper, filmDe, genreDe, phrases } from "./tableau";

type Changer = (f: (t: TableauDTO) => TableauDTO) => void;

/** Un nom, un texte : le projet se crée et chaque phrase devient un plan. Rien n'est rendu. Un Short suit en plus son parcours. */
export function NouveauShort({ onCree, onFermer, texte: depart = "", court: enCourt = true }: { texte?: string; court?: boolean; onCree: (projet: string, remplir: (t: TableauDTO) => TableauDTO) => void; onFermer: () => void }) {
  const qc = useQueryClient();
  const [nom, setNom] = useState("");
  const [texte, setTexte] = useState(depart);
  const [court, setCourt] = useState(enCourt);
  const creer = useMutation({
    mutationFn: async () => {
      const r = await studioClient.creerProjet(nom.trim());
      if (!r.success || !r.nom) throw new Error(r.error || "le projet n'a pas pu être créé");
      return r.nom;
    },
    onSuccess: (n) => { void qc.invalidateQueries({ queryKey: ["studio", "projets"] }); onCree(n, (t) => (court ? nouveauShort(t, texte) : decouper(t, texte))); },
  });
  const secondes = dureeDite(texte), n = phrases(texte).length;
  return (
    <Dialogue titre={court ? "Nouveau Short" : "Nouveau film"} onFermer={onFermer} pied={<Bouton variante="p" disabled={!nom.trim() || !n || creer.isPending} onClick={() => creer.mutate()}>Commencer</Bouton>}>
      <label className="st-label">{court ? "Nom du Short" : "Nom du film"}
        <input value={nom} onChange={(e) => setNom(e.target.value)} placeholder="Olympus Orion" className={`${champ} w-full`} /></label>
      <label className="st-label">Le texte, tel qu&apos;il sera dit
        <textarea rows={9} value={texte} onChange={(e) => setTexte(e.target.value)} className={`${champ} w-full`} /></label>
      <p className="st-note" role="status">{n ? `${n} plan${n > 1 ? "s" : ""}, environ ${secondes} s à l'oral${!court ? "" : secondes < SHORT_S.mini ? `. Il en faut plus de ${SHORT_S.mini} pour être monétisé` : secondes > SHORT_S.maxi ? `. Un Short s'arrête à ${SHORT_S.maxi} s` : ""}.` : "Chaque phrase devient un plan."}</p>
      <label className="flex items-center gap-2"><input type="checkbox" checked={court} onChange={(e) => setCourt(e.target.checked)} />C&apos;est un Short : valider étape par étape, de l&apos;accroche au montage</label>
      <Erreur texte={creer.error?.message} />
    </Dialogue>
  );
}

function Accroches({ tableau, changer }: { tableau: TableauDTO; changer: Changer }) {
  const rivales = ouvertures(tableau);
  const [phrase, setPhrase] = useState("");
  const proposer = useMutation({
    mutationFn: async () => {
      const r = await studioClient.proposerAccroches(texteDuShort(tableau), rivales[0]?.texte ?? "");
      if (!r.success) throw new Error(r.error || "pas de proposition");
      return r.accroches ?? [];
    },
  });
  const ajouter = (x: string) => { changer((t) => ajouterOuverture(t, x)); setPhrase(""); };
  return (
    <div className="space-y-3">
      <ul className="grid gap-3 sm:grid-cols-2" aria-label="Ouvertures à comparer">
        {rivales.map((p, i) => {
          const f = renduDe(tableau, p.id);
          return (
            <li key={p.id} className="space-y-2 border-t border-hermes-border pt-2">
              <p><b>{String.fromCharCode(65 + i)}</b> {p.texte || p.nom}</p>
              {f ? genreDe(f) === "video"
                ? <video src={studioClient.apercuUrl(f)} controls preload="metadata" aria-label={`Accroche ${String.fromCharCode(65 + i)}`} className="max-h-[320px] w-full" />
                // eslint-disable-next-line @next/next/no-img-element -- un rendu local, hors du bundle
                : <img src={studioClient.vignetteUrl(f)} alt={`Image clé de l'accroche ${String.fromCharCode(65 + i)}`} className="max-h-[320px]" />
                : <p className="st-note">Pas encore rendue : son plan est dans la bande.</p>}
              {rivales.length > 1 ? <Bouton petit variante={p.ecarte ? undefined : "p"} aria-pressed={!p.ecarte} onClick={() => changer((t) => choisirOuverture(t, p.id))}>{p.ecarte ? "Garder celle-ci" : "Dans le film"}</Bouton> : null}
            </li>
          );
        })}
      </ul>
      {rivales.length < 3 ? (
        <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); ajouter(phrase); }}>
          <input aria-label="Une autre accroche" value={phrase} onChange={(e) => setPhrase(e.target.value)} placeholder="Une autre première phrase" className={`${champ} min-w-0 flex-1`} />
          <Bouton petit type="submit" disabled={!phrase.trim()}>Ajouter</Bouton>
          <Bouton petit disabled={proposer.isPending} title="Le réécrivain du Studio prend la carte une minute environ" onClick={() => proposer.mutate()}>{proposer.isPending ? "Écriture…" : "M'en proposer deux"}</Bouton>
        </form>
      ) : null}
      {proposer.data?.map((a) => (
        <p key={a.texte} className="flex flex-wrap items-center gap-2"><span className="min-w-0 flex-1">« {a.texte} »</span><Bouton petit onClick={() => setPhrase(a.texte)}>Reprendre</Bouton></p>
      ))}
      <Erreur texte={proposer.error?.message} />
    </div>
  );
}

function Raccords({ tableau, projet, verdicts, onOuvrir }: { tableau: TableauDTO; projet: string; verdicts: Record<string, string>; onOuvrir: (chemin: string) => void }) {
  const film = filmDe(tableau);
  const comparer = useComparerALaPlanche(projet);
  const [cours, setCours] = useState("");
  const [rates, setRates] = useState<string[]>([]);
  const vus = useQueries({ queries: film.map((f) => ({ queryKey: ["studio", "fidelite", f.chemin], queryFn: () => studioClient.fidelite(f.chemin), retry: false })) });
  const tout = async () => {
    setRates([]);
    // Un plan après l'autre : le modèle tient la carte, et une carte prise arrête la série au lieu de la refuser dix fois.
    for (const f of film) {
      setCours(f.plan.nom);
      try { await comparer.mutateAsync(f.chemin); } catch (e) {
        const m = e instanceof Error ? e.message : String(e);
        setRates((r) => [...r, `${f.plan.nom} : ${m}`]);
        if (m.startsWith("La carte est prise")) break;
      }
    }
    setCours("");
  };
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <Bouton petit disabled={!!cours || !film.length} onClick={() => void tout()}>{cours ? `Comparaison de « ${cours} »…` : "Comparer tous les plans à leur planche"}</Bouton>
        <span className="st-note">Visage, costume, accessoires. Il signale, tu décides.</span>
      </div>
      <ul className="space-y-2">
        {film.map((f, i) => {
          const d = vus[i]?.data;
          return (
            <li key={f.chemin} className="border-t border-hermes-border pt-2">
              <div className="flex flex-wrap items-center gap-2"><b className="min-w-0 flex-1">{f.plan.nom}</b>
                <span className="st-note">{d?.fait ? resumeEcarts(d.ecarts?.length ?? 0) : "pas encore comparé"} · {{ ok: "gardé", reserve: "gardé avec réserve", refaire: "à refaire" }[verdicts[f.chemin]] ?? "pas encore jugé"}</span>
                <Bouton petit onClick={() => onOuvrir(f.chemin)}>Voir et juger</Bouton></div>
              {d?.ecarts?.length ? <Ecarts f={d} /> : null}
            </li>
          );
        })}
      </ul>
      {rates.map((r) => <Erreur key={r} texte={r} />)}
    </div>
  );
}

/** La bande du parcours, au-dessus des plans : où on en est, ce qu'il manque, et l'accord qui ouvre la suite. */
export function ParcoursShort({ tableau, projet, changer, onAller, onOuvrir }: {
  tableau: TableauDTO; projet: string; changer: Changer;
  onAller: (ou: "texte" | "voix" | "biblio" | "montage" | "publier") => void; onOuvrir: (chemin: string) => void;
}) {
  const qc = useQueryClient();
  const [vue, setVue] = useState<EtapeShort | null>(null);
  const film = filmDe(tableau);
  const lus = useQueries({ queries: film.map((f) => ({ queryKey: ["studio", "verdict", f.chemin], queryFn: () => studioClient.verdict(f.chemin), retry: false })) });
  const verdicts = Object.fromEntries(film.map((f, i) => [f.chemin, String(lus[i]?.data?.verdict ?? "")]));
  const liste = etapes(tableau, verdicts);
  const courante = etapeCourante(liste);
  const e = liste.find((x) => x.id === vue) ?? courante;
  const aller = ({ texte: "texte", voix: "voix", personnages: "biblio", montage: "montage", publication: "publier" } as const)[e?.id as "texte"];
  const libelle = { texte: "Ajouter du texte", voix: "Faire la voix", personnages: "Ouvrir les personnages", montage: "Ouvrir le montage", publication: "Préparer la publication" }[e?.id as "texte"];
  return (
    <section className="st-parcours" aria-label="Parcours du Short">
      <ol>
        {liste.map((x, i) => (
          <li key={x.id}><button type="button" aria-current={x.id === e?.id ? "step" : undefined} data-valide={x.valide || undefined}
            onClick={() => setVue(x.id)}>{i + 1}. {x.titre}{x.valide ? <span className="sr-only">, validée</span> : null}</button></li>
        ))}
        <li className="fin"><button type="button" title="Les plans et les fichiers restent" onClick={() => changer((t) => ({ ...t, parcours: null }))}>Quitter le parcours</button></li>
      </ol>
      {e ? (
        <div className="st-parcours-corps">
          <div className="flex flex-wrap items-center gap-3">
            <p className="min-w-0 flex-1" role="status">{e.ou}</p>
            {aller ? <Bouton petit onClick={() => onAller(aller)}>{libelle}</Bouton> : null}
            {e.valide ? <Bouton petit onClick={() => changer((t) => valider(t, e.id, false))}>Rouvrir cette étape</Bouton>
              : <Bouton petit variante="p" disabled={!e.pret || e.id !== courante?.id} title={e.pret ? undefined : "Il manque encore quelque chose à cette étape"}
                  onClick={() => { changer((t) => valider(t, e.id, true)); setVue(null); void qc.invalidateQueries({ queryKey: ["studio", "verdict"] }); }}>Valider : {e.titre.toLowerCase()}</Bouton>}
          </div>
          {e.id === "accroche" ? <Accroches tableau={tableau} changer={changer} /> : null}
          {e.id === "raccords" ? <Raccords tableau={tableau} projet={projet} verdicts={verdicts} onOuvrir={onOuvrir} /> : null}
        </div>
      ) : <p className="st-parcours-corps" role="status">Les neuf étapes sont validées. Ce Short est prêt à mettre en ligne, par toi.</p>}
    </section>
  );
}
