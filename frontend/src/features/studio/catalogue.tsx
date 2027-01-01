"use client";

import { createContext, useCallback, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Segment } from "@/components/braise";
import { catalogueStudioClient, RefusDuCatalogue, type FamilleDTO, type FichierDTO, type GenreDuCatalogue, type SourceDuCatalogue, type TrouveDTO, type VueDTO } from "@/services/api/studio-catalogue";
import { champ, Erreur } from "./champs";

/** Ouvrir le catalogue depuis le réglage qui en a besoin, sur la bonne famille. */
export const OuvrirCatalogue = createContext<((workflow: string, genre: GenreDuCatalogue) => void) | null>(null);

/** L'étape du Studio → la famille de modèles qu'elle charge. */
export const familleDe = (workflow: string) => workflow.startsWith("krea2") ? "krea2" : workflow === "ltx_video" ? "ltx" : workflow === "h3_image_cle" ? "h3_image" : workflow.startsWith("h3") ? "h3" : null;

export const taille = (o: number) => o >= 1e9 ? `${(o / 1e9).toFixed(1).replace(".", ",")} Go` : `${Math.max(1, Math.round(o / 1e6))} Mo`;
const milliers = (n: number) => n >= 1000 ? `${Math.round(n / 1000)} k` : String(n);
const CLE = ["studio", "catalogue"];

function FichiersDuModele({ m, famille, genre, accord, occupe, onRecevoir, refus }: {
  m: TrouveDTO; famille: string; genre: GenreDuCatalogue; accord: boolean; occupe: boolean; onRecevoir: (f: FichierDTO, deja: boolean) => void; refus: { nom: string; texte: string; compte: boolean } | null;
}) {
  const { data, error, isLoading } = useQuery({ queryKey: [...CLE, "fichiers", famille, genre, m.source, m.id], queryFn: () => catalogueStudioClient.fichiers(famille, genre, m.source, m.id), staleTime: 600_000, retry: false });
  if (isLoading) return <p role="status" className="st-note">Lecture de sa page…</p>;
  if (error) return <Erreur texte={(error as Error).message} />;
  if (!data?.fichiers.length) return <p className="st-note">Aucun fichier de cette page n&apos;a un format que le Studio sait charger.</p>;
  return (
    <ul className="st-cat-fichiers">
      {data.fichiers.map((f) => {
        const mien = refus?.nom === f.nom ? refus : null;
        const compte = m.ferme || mien?.compte;
        return (
          <li key={`${f.version}-${f.nom}`}>
            <span translate="no">{f.nom.split("/").pop()}<small>{taille(f.octets)}{f.version ? `, ${f.version}` : ""}</small></span>
            {compte
              ? <span className="st-rang"><a className="b-bouton s" href={m.adresse} target="_blank" rel="noreferrer">Ouvrir sa page</a><Bouton petit disabled={!accord || occupe} onClick={() => onRecevoir(f, true)}>Ranger mon téléchargement</Bouton></span>
              : <Bouton petit disabled={!accord || occupe} aria-label={`Recevoir ${f.nom}`} onClick={() => onRecevoir(f, false)}>Recevoir</Bouton>}
            {compte && <small className="large">Sa page demande un compte. Télécharge le fichier depuis ton navigateur, puis « Ranger mon téléchargement » le vérifie et le déplace dans le Studio.</small>}
            {mien && !(mien.compte && !m.ferme) && <small className="large mal" role="alert">{mien.texte}</small>}
          </li>
        );
      })}
    </ul>
  );
}

function Famille({ f, choisie, onChoisir }: { f: FamilleDTO; choisie: boolean; onChoisir: () => void }) {
  return (
    <button type="button" role="radio" aria-checked={choisie} onClick={onChoisir}>
      <b translate="no">{f.nom}</b><span>{f.sert}</span>
      <small className={f.pret ? "bien" : ""}>{f.pret ? "Installé" : f.manque_octets ? `${taille(f.manque_octets)} à recevoir` : "Pas installé"}</small>
    </button>
  );
}

/** Les modèles et les LoRA que les étapes du Studio savent charger (demande de l'opérateur, 2026-12-31). */
export function CatalogueStudio({ depart }: { depart?: { workflow: string; genre: GenreDuCatalogue } }) {
  const qc = useQueryClient();
  const vue = useQuery({ queryKey: CLE, queryFn: catalogueStudioClient.vue, retry: false, refetchInterval: (q) => (q.state.data?.arrivees.some((a) => a.etat === "cours") ? 1500 : false) });
  const [choix, setChoix] = useState<string | null>(depart ? familleDe(depart.workflow) : null);
  const [genre, setGenre] = useState<GenreDuCatalogue>(depart?.genre ?? "lora");
  const [source, setSource] = useState<SourceDuCatalogue>("hub");
  const [texte, setTexte] = useState("");
  const [cherche, setCherche] = useState("");
  const [accords, setAccords] = useState<Record<string, boolean>>({});
  const [ouvert, setOuvert] = useState<string | null>(null);
  const [aRetirer, setARetirer] = useState<string | null>(null);
  useEffect(() => { const t = setTimeout(() => setCherche(texte.trim()), 350); return () => clearTimeout(t); }, [texte]);
  const familles = vue.data?.familles ?? [];
  const f = familles.find((x) => x.id === choix) ?? familles[0];
  const accord = !!f && !!accords[f.id];
  const trouves = useQuery({ queryKey: [...CLE, "chercher", f?.id, genre, source, cherche], enabled: !!f && !!vue.data?.installe, staleTime: 600_000, retry: false,
    queryFn: () => catalogueStudioClient.chercher(f!.id, genre, source, cherche), placeholderData: (avant, q) => (q?.queryKey[3] === f?.id && q?.queryKey[4] === genre ? avant : undefined) });
  // Ce que le catalogue a reçu ou retiré change les choix des étapes, pas le catalogue lui-même.
  const etapes = useCallback(() => void qc.invalidateQueries({ predicate: (q) => q.queryKey[0] === "studio" && q.queryKey[1] !== "catalogue" }), [qc]);
  const poser = (d: VueDTO) => { qc.setQueryData(CLE, d); };
  const recevoir = useMutation({ mutationFn: catalogueStudioClient.recevoir, onSuccess: poser });
  const retirer = useMutation({ mutationFn: catalogueStudioClient.retirer, onSuccess: (d) => { poser(d); setARetirer(null); etapes(); } });
  const finis = (vue.data?.arrivees ?? []).filter((a) => a.etat === "fini").length;
  useEffect(() => { if (finis) etapes(); }, [finis, etapes]);

  if (vue.isLoading) return <p role="status">Lecture du catalogue…</p>;
  if (vue.error) return <Erreur texte={(vue.error as Error).message} />;
  if (!vue.data?.installe) return <p>Le Studio n&apos;est pas installé sur ce PC. Installe-le depuis la Garde, onglet Installation ; ce catalogue s&apos;ouvrira ensuite.</p>;
  const demande = recevoir.variables;
  const refusDe = (id: string) => recevoir.error && demande?.id === id && demande.nom ? { nom: demande.nom, texte: (recevoir.error as Error).message, compte: recevoir.error instanceof RefusDuCatalogue && recevoir.error.compte } : null;
  const enCours = vue.data.arrivees.filter((a) => a.etat !== "fini");
  return (
    <div className="st-catalogue">
      <div role="radiogroup" aria-label="Pour quel modèle ?" className="st-cat-familles">{familles.map((x) => <Famille key={x.id} f={x} choisie={x === f} onChoisir={() => { setChoix(x.id); setOuvert(null); recevoir.reset(); }} />)}</div>
      {enCours.length > 0 && (
        <ul className="st-cat-arrivees" aria-label="Réceptions">
          {enCours.map((a) => (
            <li key={a.cle}><span translate="no">{a.nom}</span>
              {a.etat === "echec" ? <small className="mal" role="alert">{a.erreur}</small> : <small>{taille(a.recu)} sur {taille(a.octets)}</small>}
              {a.etat === "cours" && <i aria-hidden><b style={{ width: `${Math.min(100, (100 * a.recu) / Math.max(1, a.octets))}%` }} /></i>}
            </li>
          ))}
        </ul>
      )}
      {f && (
        <section aria-label={f.nom}>
          <div className="st-cat-licence">
            <p>{f.condition} <a href={f.licence.lien} target="_blank" rel="noreferrer">Lire la licence</a></p>
            <label className="ligne"><input type="checkbox" checked={accord} onChange={(e) => setAccords((x) => ({ ...x, [f.id]: e.target.checked }))} /> <span>J&apos;ai lu la licence de <span translate="no">{f.nom}</span> et je la respecte</span></label>
            {f.manque_octets > 0 && <Bouton variante="p" disabled={!accord || recevoir.isPending} onClick={() => recevoir.mutate({ famille: f.id, accord })}><span>Installer <span translate="no">{f.nom}</span> ({taille(f.manque_octets)})</span></Bouton>}
            {!demande?.nom && recevoir.error && <Erreur texte={(recevoir.error as Error).message} />}
          </div>
          <div className="st-cat-filtres">
            <Segment label="Quoi" valeur={genre} onChange={(g) => { setGenre(g); setOuvert(null); }} options={[{ id: "lora", label: "LoRA" }, { id: "modele", label: "Modèles" }]} />
            <Segment label="Où" valeur={source} onChange={(s) => { setSource(s); setOuvert(null); }} options={[{ id: "hub", label: "Hugging Face" }, { id: "civitai", label: "Civitai" }]} />
            <input aria-label="Chercher dans le catalogue" type="search" value={texte} onChange={(e) => setTexte(e.target.value)} placeholder="Un style, un mouvement, un nom" className={champ} />
          </div>
          <p className="st-note">{genre === "lora" ? "Une LoRA ajoute un style, un personnage ou un mouvement au modèle déjà installé." : "Une autre version du modèle : plus légère, plus fine, ou refaite par la communauté."} Chaque fichier est contrôlé avant d&apos;être reçu : ce que l&apos;étape ne saurait pas charger est refusé.</p>
          {trouves.error ? <Erreur texte={(trouves.error as Error).message} /> : trouves.isLoading ? <p role="status">Recherche…</p> : !trouves.data?.trouves.length ? <p>Rien pour cette recherche. Essaie un mot en anglais, ou l&apos;autre source.</p> : (
            <ul className="st-cat-liste" aria-busy={trouves.isFetching}>
              {trouves.data.trouves.map((m) => {
                const la = ouvert === m.id;
                return (
                  <li key={m.id}>
                    <div><span><b translate="no">{m.nom}</b>
                      <small><span translate="no">{m.auteur}</span>, {milliers(m.telechargements)} téléchargements{m.commercial === false ? ", pas d'usage commercial" : m.source === "hub" && m.licence !== "other" ? `, licence ${m.licence}` : ""}{m.ferme ? ", compte demandé" : ""}</small>
                      {m.mots.length > 0 && <small>Mots à écrire dans la consigne : <span translate="no">{m.mots.join(", ")}</span></small>}</span>
                    <Bouton petit aria-expanded={la} aria-label={`Fichiers de ${m.nom}`} onClick={() => { setOuvert(la ? null : m.id); recevoir.reset(); }}>{la ? "Fermer" : "Fichiers"}</Bouton></div>
                    {la && !accord && <p className="st-note">Coche d&apos;abord la licence, plus haut.</p>}
                    {la && <FichiersDuModele m={m} famille={f.id} genre={genre} accord={accord} occupe={recevoir.isPending} refus={refusDe(m.id)} onRecevoir={(x, deja) => recevoir.mutate({ famille: f.id, genre, source: m.source, id: m.id, nom: x.nom, accord, deja })} />}
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      )}
      {vue.data.recus.length > 0 && (
        <section aria-label="Reçus par le catalogue">
          <h4>Reçus par le catalogue</h4>
          <ul className="st-cat-fichiers">
            {vue.data.recus.map((r) => (
              <li key={r.rel}><span translate="no">{r.rel.split("/").pop()}<small>{familles.find((x) => x.id === r.famille)?.nom}, {taille(r.octets)}</small></span>
                {aRetirer === r.rel
                  ? <span className="st-rang"><Bouton petit onClick={() => setARetirer(null)}>Garder</Bouton><Bouton petit variante="a" disabled={retirer.isPending} onClick={() => retirer.mutate(r.rel)}>Effacer du disque</Bouton></span>
                  : <Bouton petit aria-label={`Retirer ${r.rel.split("/").pop()}`} onClick={() => setARetirer(r.rel)}>Retirer</Bouton>}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
