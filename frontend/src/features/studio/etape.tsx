"use client";

import { useContext, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Etiquette, Pt, Segment } from "@/components/braise";
import { studioClient, type EntreeBibliothequeDTO, type LoraDTO, type ParametreWorkflowDTO, type WorkflowDTO } from "@/services/api/studio";
import { CameraBlender, poserConsigneCamera } from "./camera";
import { champ, ChampReglage, Erreur, nomCourt, Vignette } from "./champs";
import { familleDe, OuvrirCatalogue } from "./catalogue";
import { Dialogue } from "./dialogue";
import { Methode } from "./methode";
import { PoserMannequin } from "./pose";
import {
  aSoumettre, changee, changes, choisirVariante, imagesCitees, manque, minutesHabituelles, minutesMax, MODELE_H3, nommer, reglagesDe, useCarnet, valeurDe, varianteDe, vide,
  type Fiche, type PlanPrepare,
} from "./formulaire";

type Prereglages = Record<string, Record<string, Record<string, unknown>>>;

/** Les étapes dont un fichier choisi peut condamner le rendu d'avance, et les réglages qui en décident (2026-12-16). */
const A_VERIFIER: Record<string, string[]> = {
  h3_brouillon: ["reference_video", "secondes", "caler_reference_video", "video_pleine_taille"],
  h3_visages: ["video", "confiance", "tous_les_visages", "aucune_au_dessus", "debut_image", "images_max"],
};

function Avis({ workflow, parametres }: { workflow: string; parametres: Record<string, unknown> }) {
  const { data, isFetching } = useQuery({
    queryKey: ["studio", "avis", workflow, parametres], staleTime: Infinity, retry: false,
    queryFn: () => studioClient.avis(workflow, parametres),
  });
  if (isFetching && workflow === "h3_visages") return <p className="text-corps text-hermes-dim">Recherche des visages dans la vidéo…</p>;
  return <>{data?.avis.map((a) => <p key={a.texte} role="note" className={`text-corps ${a.niveau === "attention" ? "text-hermes-gold" : "text-hermes-muted"}`}>{a.texte}</p>)}</>;
}

function Prereglage({ workflow, w, fiche, setFiche }: { workflow: string; w: WorkflowDTO; fiche: Fiche; setFiche: (f: Fiche) => void }) {
  const { valeur, pret, erreur, ecrire } = useCarnet<Prereglages>("prereglages", {});
  const [nom, setNom] = useState("");
  const [choisi, setChoisi] = useState("");
  const miens = valeur[workflow] ?? {};
  const medias = Object.fromEntries(Object.entries(fiche.parametres).filter(([k]) => !(k in changes(w, fiche, false)) && k in changes(w, fiche)));
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Préréglage" value={choisi} className={`${champ} min-w-0 flex-1`}
          onChange={(e) => {
            const n = e.target.value; setChoisi(n);
            // Un préréglage ne touche ni aux images ni à la consigne : seulement aux réglages.
            setFiche({ ...fiche, parametres: { ...medias, ...(n ? miens[n] : {}) } });
          }}>
          <option value="">Réglages validés</option>
          {Object.keys(miens).map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
        {choisi && miens[choisi] && (
          <Bouton petit onClick={() => { ecrire((v) => { const m = { ...v[workflow] }; delete m[choisi]; return { ...v, [workflow]: m }; }); setChoisi(""); }}>Supprimer</Bouton>
        )}
      </div>
      <div className="flex items-center gap-2">
        <input aria-label="Nom du préréglage" placeholder="nom du préréglage" value={nom} onChange={(e) => setNom(e.target.value)} className={`${champ} min-w-0 flex-1`} />
        <Bouton petit disabled={!nom.trim() || !pret} onClick={() => {
          const n = nom.trim();
          ecrire((v) => ({ ...v, [workflow]: { ...v[workflow], [n]: changes(w, fiche, false) } })); setChoisi(n); setNom("");
        }}>Enregistrer</Bouton>
      </div>
      <Erreur texte={erreur?.message} />
    </div>
  );
}

/** Les réglages qu'un mannequin posé peut remplir : la pose d'une image clé, la scène que Krea 2 habille. */
const POSABLES = new Set(["pose", "scene"]);
/** Ceux qu'un personnage ou un décor de la bibliothèque remplit d'un geste. */
const DEPUIS_BIBLIOTHEQUE = new Set(["references", "planche", "photo", "scene"]);

/** Les personnages et décors du projet, en vignettes ; le numéro est celui de `<Picture N>`. */
function DepuisLaBibliotheque({ entrees, valeur, premier, maxi, onChange }: {
  entrees: EntreeBibliothequeDTO[]; valeur: string[]; premier: number; maxi: number; onChange: (v: string[]) => void;
}) {
  const prets = entrees.filter((e) => e.choisi);
  if (!prets.length) return null;
  return (
    <div className="st-refs" role="group" aria-label="Personnages et décors du projet">
      {prets.map((e) => {
        const i = valeur.indexOf(e.choisi);
        return (
          <button key={e.id} type="button" aria-pressed={i >= 0} title={e.nom} disabled={i < 0 && maxi > 1 && valeur.length >= maxi}
            onClick={() => onChange(i >= 0 ? valeur.filter((x) => x !== e.choisi) : maxi === 1 ? [e.choisi] : [...valeur, e.choisi])}>
            <Vignette valeur={e.choisi} genre="image" grande />
            {i >= 0 && <i>{maxi === 1 ? "✓" : premier + i}</i>}<span>{e.nom}</span>
          </button>
        );
      })}
    </div>
  );
}

/** Ce qui se change d'un essai à l'autre : toujours sous les yeux, une ligne chacun (direction choisie le 2026-12-30). */
const EN_LIGNE = ["secondes", "echelle", "pas", "graine", "loras"];

/** « Autres réglages », rangés par question plutôt que par ordre du fichier. */
const GROUPES: { titre: string; cles: string[] }[] = [
  { titre: "Prolongement", cles: ["recouvrement_images", "suite_debut_s", "suite_fin_s", "consigne_continuation", "recoller", "agrandir_suite", "recoller_taille", "recoller_seulement_nouveau", "suite"] },
  { titre: "Références et guides", cles: ["derniere_image", "depart_en_reference", "taille_references", "references_ancrees", "reference_audio", "reference_video", "caler_reference_video", "video_pleine_taille", "fidelite_personnage", "fidelite_scene", "place_scene", "force_edition"] },
  { titre: "Taille et graine", cles: ["largeur", "hauteur", "graine"] },
  { titre: "Modèles et LoRA", cles: ["modele", "loras", "encodeur", "vae", "vae_decodage", "decodeur", "noyaux"] },
];

export interface SourcePossible { id: string; libelle: string }

/**
 * Les réglages d'une étape, dessinés d'après le catalogue du serveur : ce qui se passe d'abord, puis d'où elle part, ses
 * références, le format, l'outil, et le reste sous « Autres réglages » (maquette validée le 2026-12-28).
 */
export function EtapeNoeud({
  workflows, choisi, setChoisi, fiche, setFiche, sources = [], source = "", setSource, cleSource, resolue, attend, pris, nomParDefaut, dejaRendu = false, projet, bibliotheque = [], suite = false, comfy, genre, aussi, onAjouter, onRendu, onDemander,
}: {
  workflows: Record<string, WorkflowDTO>;
  choisi: string;
  setChoisi: (w: string) => void;
  fiche: Fiche;
  setFiche: (f: Fiche) => void;
  /** Les blocs dont celui-ci peut partir, et celui qu'il a. */
  sources?: SourcePossible[];
  source?: string;
  setSource?: (id: string) => void;
  /** Le réglage que la source remplit : il ne se choisit plus à la main. */
  cleSource?: string;
  /** La fiche avec sa source : ce qui part vraiment. */
  resolue: Fiche;
  /** Pourquoi la source n'est pas encore prête ; `prepare` : elle attend dans la file sans être lancée. */
  attend?: string;
  pris: string[];
  nomParDefaut: string;
  /** Cette étape a déjà un rendu : le bouton dit « Refaire ». */
  dejaRendu?: boolean;
  projet: string;
  bibliotheque?: EntreeBibliothequeDTO[];
  /** Prolonger un clip : ses réglages passent devant. */
  suite?: boolean;
  comfy: { arrete: boolean; demarrer: () => void; enCours: boolean };
  onAjouter: (p: PlanPrepare[]) => void;
  /** Personnage, décor ou accessoire : une planche n'a pas les règles d'un décor. */
  genre?: string;
  /** Les identifiants partis, à rattacher au bloc. */
  onRendu: (identifiants: string[]) => void;
  onDemander?: (demande: string) => void;
  /** Un second geste sous « Fabriquer ». */
  aussi?: ReactNode;
}) {
  const qc = useQueryClient();
  const ouvrirCatalogue = useContext(OuvrirCatalogue);
  const w = workflows[choisi];
  const [proposition, setProposition] = useState("");
  const [essais, setEssais] = useState("1");
  const [camera, setCamera] = useState(false);
  const [avec, setAvec] = useState(false);
  const citees = w ? imagesCitees(choisi, w, resolue) : [];
  const v = (cle: string) => (w ? valeurDe(w, resolue, cle) : undefined);

  const enrichir = useMutation({
    mutationFn: () => {
      const derniere = choisi === "h3_brouillon" ? String(v("derniere_image") ?? "") : "";
      return studioClient.enrich(fiche.consigne, {
        sortie: w.sortie, images: [...citees.filter(Boolean), ...(derniere ? [derniere] : [])], gabarit: choisi,
        secondes: Number(v("secondes")) || 5,
        rapport: Number(v("largeur")) > Number(v("hauteur")) ? "16:9" : "9:16",
        premiere: choisi === "h3_brouillon" && Boolean(v("premiere_image")) && Boolean(v("depart_en_reference")),
        // Les images reprises d'un clip prolongé ouvrent le rendu : 22 par défaut, à 24 im/s.
        suite_s: choisi === "h3_brouillon" && v("suite") ? (Number(v("recouvrement_images")) || 22) / 24 : 0,
        camera: choisi === "h3_brouillon" && Boolean(v("reference_video")),
        derniere: Boolean(derniere),
        pose: choisi === "h3_image_cle" && Boolean(v("pose")),
      });
    },
    onSuccess: (r) => { if (r.success) setProposition(r.consigne); },
  });
  const rendre = useMutation({
    mutationFn: (p: PlanPrepare[]) => studioClient.soumettre(p.map((x) => aSoumettre(x, w))),
    onSuccess: (r, p) => { if (r.success) onRendu(p.map((x) => x.identifiant)); },
    onSettled: () => { void qc.invalidateQueries({ queryKey: ["studio", "night"] }); void qc.invalidateQueries({ queryKey: ["studio", "state"] }); },
  });

  if (!w) return <p className="text-corps text-hermes-dim">Lecture des réglages…</p>;
  const absents = manque(w, resolue);
  const pose = (cle: string, valeur: unknown) => setFiche({ ...fiche, parametres: { ...fiche.parametres, [cle]: valeur } });
  const retablir = (cle: string) => { const p = { ...fiche.parametres }; delete p[cle]; setFiche({ ...fiche, parametres: p }); };
  const plans = (): PlanPrepare[] => {
    const occupes = [...pris];
    const depart = Number(v("graine"));
    const n = w.parametres.graine ? Number(essais) : 1;
    return Array.from({ length: n }, (_, i) => {
      const identifiant = nommer(w, { ...resolue, nom: fiche.nom || nomParDefaut }, occupes, projet);
      occupes.push(identifiant);
      // La première garde la graine affichée ; les autres la suivent, pour pouvoir la refaire ensuite.
      const parametres = i ? { ...resolue.parametres, graine: depart + i } : resolue.parametres;
      return { ...resolue, parametres, workflow: choisi, identifiant, ...(projet ? { projet } : {}) };
    });
  };
  const nModifs = reglagesDe(w, "avance").filter(([k, p]) => !EN_LIGNE.includes(k) && k in fiche.parametres && changee(p, fiche.parametres[k])).length;
  const taille = w.tailles?.find((t) => t.largeur === v("largeur") && t.hauteur === v("hauteur"));
  const variante = varianteDe(w, fiche);
  const premier = choisi === "h3_brouillon" && citees.length > ((v("references") as string[] | null) ?? []).length ? 2 : 1;

  const champReglage = ([cle, p]: [string, ParametreWorkflowDTO]) => {
    // Ce que la source apporte ne se choisit plus à la main.
    if (source && cleSource === cle) return null;
    const media = ["image", "images", "audio", "video"].includes(p.genre ?? "");
    const choisis = p.genre === "images" ? (v(cle) as string[] | null) ?? [] : v(cle) ? [String(v(cle))] : [];
    return (
      <ChampReglage key={cle} cle={cle} p={p} valeur={v(cle)} change={cle in fiche.parametres && changee(p, fiche.parametres[cle]) && !media}
        outil={<>
          {DEPUIS_BIBLIOTHEQUE.has(cle) && <DepuisLaBibliotheque entrees={bibliotheque} valeur={choisis} premier={premier} maxi={p.genre === "images" ? p.maxi ?? 9 : 1}
            onChange={(x) => pose(cle, p.genre === "images" ? x : x[0] ?? "")} />}
          {POSABLES.has(cle) && <PoserMannequin libelle={p.libelle ?? cle} largeur={Number(v("largeur"))} hauteur={Number(v("hauteur"))} onChoisir={(x) => pose(cle, x)} />}
        </>}
        premier={premier} onChange={(x) => pose(cle, x)} onDefaut={() => retablir(cle)} />
    );
  };
  const essentiels = reglagesDe(w, "essentiel").filter(([k]) => !(w.tailles?.length && (k === "largeur" || k === "hauteur")) && !((w.variantes?.length ?? 0) > 1 && k === "modele"));
  const estMedia = ([, p]: [string, ParametreWorkflowDTO]) => ["image", "images", "video", "audio"].includes(p.genre ?? "");
  const lignes = [...EN_LIGNE.flatMap((k) => (w.parametres[k] ? [[k, w.parametres[k]] as [string, ParametreWorkflowDTO]] : [])), ...essentiels.filter((x) => !estMedia(x) && !EN_LIGNE.includes(x[0]) && x[0] !== "modele")];
  const tous = [...reglagesDe(w, "avance").filter(([k]) => !EN_LIGNE.includes(k)), ...(w.tailles?.length ? reglagesDe(w, "essentiel").filter(([k]) => k === "largeur" || k === "hauteur") : [])];
  const groupes = [...GROUPES.map((g) => ({ titre: g.titre, reglages: g.cles.flatMap((k) => tous.filter(([c]) => c === k)) })),
    { titre: "Rendu", reglages: tous.filter(([k]) => !GROUPES.some((g) => g.cles.includes(k))) }].filter((g) => g.reglages.length);
  const references = (v("references") as string[] | null) ?? [];
  const loras = (v("loras") as LoraDTO[] | null) ?? [];
  const prolongement = groupes.find((g) => g.titre === "Prolongement");
  const impossible = absents.length > 0 || w.pret === false || Boolean(attend);
  const h3 = choisi === "h3_brouillon";
  const autres = (genre: "modele" | "lora") => ouvrirCatalogue && choisi && familleDe(choisi) && (
    <Bouton petit onClick={() => ouvrirCatalogue(choisi, genre)}>{genre === "lora" ? "Chercher d'autres LoRA" : "Chercher d'autres modèles"}</Bouton>);

  return (
    <div className="st-reglages">
      <div className="st-champs">
        {w.parametres.references && (
          <div className="st-avec">
            <span>{w.parametres.references.libelle ?? "Références"}</span>
            <div>
              {references.map((x, i) => <button key={x} type="button" title={bibliotheque.find((e) => e.choisi === x)?.nom ?? nomCourt(x)} aria-label={`Référence ${premier + i} : ${bibliotheque.find((e) => e.choisi === x)?.nom ?? nomCourt(x)}`} onClick={() => setAvec(true)}><Vignette valeur={x} genre="image" /><i>{premier + i}</i></button>)}
              <button type="button" className="plus" aria-label="Choisir les références" onClick={() => setAvec(true)}>+</button>
            </div>
          </div>
        )}
        {cleSource && setSource && (
          <div className="st-rangs"><label><span>{suite ? "Clip à prolonger" : "Part de"}</span>
            <select aria-label={suite ? "Clip à prolonger" : "Part de"} value={source} onChange={(e) => setSource(e.target.value)} className={champ}>
              <option value="">un fichier choisi ci-dessous</option>
              {sources.map((s) => <option key={s.id} value={s.id}>{s.libelle}</option>)}
            </select>
          </label></div>
        )}
        {suite && prolongement?.reglages.map(champReglage)}
        {essentiels.filter((x) => estMedia(x) && x[1].genre !== "audio" && x[0] !== "references").map(champReglage)}

        <div className="st-rangs">
          {w.variantes && w.variantes.length > 1 && (
            <label title={w.variantes.find((x) => x.libelle === variante)?.note ?? "Choisis un modèle pour reprendre ses réglages."}><span>Modèle</span>
              <select aria-label="Modèle" value={variante} onChange={(e) => setFiche(choisirVariante(w, fiche, e.target.value))} className={champ}>
                {!variante && <option value="">Réglages mélangés</option>}
                {w.variantes.map((x) => <option key={x.libelle}>{x.libelle}</option>)}
              </select>
            </label>
          )}
          {essentiels.filter(([k]) => k === "modele").map(champReglage)}
          {Object.keys(workflows).length > 1 && (
            <label><span>Outil</span>
              <select aria-label="Outil" value={choisi} onChange={(e) => { setProposition(""); setChoisi(e.target.value); }} className={champ}>
                {Object.entries(workflows).map(([n, x]) => <option key={n} value={n}>{x.titre}{x.pret === false ? " (modèle absent)" : ""}</option>)}
              </select>
            </label>
          )}
          {w.tailles && w.tailles.length > 0 && (
            <label><span>Format</span>
              <select aria-label="Format" value={taille?.libelle ?? ""} className={champ} onChange={(e) => {
                const t = w.tailles?.find((x) => x.libelle === e.target.value);
                if (t) setFiche({ ...fiche, parametres: { ...fiche.parametres, largeur: t.largeur, hauteur: t.hauteur } });
              }}>
                {!taille && <option value="">Personnalisé</option>}
                {w.tailles.map((t) => <option key={t.libelle} value={t.libelle}>{t.libelle} · {t.largeur}×{t.hauteur}</option>)}
              </select>
            </label>
          )}
          {lignes.map((x) => (x[0] === "loras"
            ? <details key="loras" className="st-loras"><summary><span>LoRA</span><b>{loras.length ? loras.map((l) => `${nomCourt(l.nom)} ${String(l.force).replace(".", ",")}`).join(", ") : "aucune"}</b></summary>{champReglage(x)}{autres("lora")}</details>
            : champReglage(x)))}
          {w.parametres.graine && (
            <div className="rang" title="Même consigne, une graine de plus à chaque essai ; tu gardes le meilleur."><span>Nombre d&apos;essais</span>
              <Segment label="Essais" valeur={essais} onChange={setEssais} options={["1", "2", "3"].map((x) => ({ id: x, label: x }))} />
            </div>
          )}
        </div>
        {w.parametres.prompt && (
          <div className="space-y-2">
            <label>{h3 ? "Ce qui se passe" : "Ce qu'on voit"}
              <textarea aria-label="Consigne" rows={h3 ? 9 : 5} value={fiche.consigne} onChange={(e) => setFiche({ ...fiche, consigne: e.target.value })}
                placeholder={h3 ? "Ta phrase en français, puis « Écrire avec l'assistant » ; ou la consigne H3 complète…" : "Décris l'image, en anglais de préférence…"} className={`${champ} w-full`} />
            </label>
            <div className="flex flex-wrap gap-2">
              <Bouton petit disabled={!fiche.consigne.trim() || enrichir.isPending} onClick={() => enrichir.mutate()}>
                {enrichir.isPending ? "Écriture… (~1 min)" : "Écrire avec l'assistant"}
              </Bouton>
              {h3 && !fiche.consigne.trim() && <Bouton petit onClick={() => setFiche({ ...fiche, consigne: MODELE_H3 })}>Modèle en six sections</Bouton>}
              {h3 && <Bouton petit onClick={() => setCamera(true)}>{v("reference_video") ? "Revoir la caméra" : "Guider la caméra"}</Bouton>}
            </div>
            <Erreur texte={enrichir.data && !enrichir.data.success ? enrichir.data.error : enrichir.error?.message} />
            {proposition && (
              <div className="space-y-2 border-l-2 border-hermes-gold bg-hermes-gold/5 px-3 py-2">
                <Etiquette>Proposition · {enrichir.data?.modele}</Etiquette>
                <textarea aria-label="Consigne proposée" rows={8} value={proposition} onChange={(e) => setProposition(e.target.value)} className={`${champ} w-full`} />
                <div className="flex gap-2">
                  <Bouton petit variante="p" onClick={() => { setFiche({ ...fiche, consigne: proposition }); setProposition(""); }}>Utiliser</Bouton>
                  <Bouton petit onClick={() => setProposition("")}>Garder la mienne</Bouton>
                </div>
              </div>
            )}
          </div>
        )}
        {h3 && Boolean(v("reference_video")) && reglagesDe(w, "avance").filter(([k]) => k === "reference_video").map(champReglage)}

        {essentiels.filter(([, p]) => p.genre === "audio").map(champReglage)}
        <p className="st-note">{w.note}</p>
        {w.pret === false && <><Erreur texte={`Modèle absent : ${w.manquants.join(", ")}`} />{ouvrirCatalogue && familleDe(choisi) && <Bouton onClick={() => ouvrirCatalogue(choisi, "modele")}>Installer ce qui manque</Bouton>}</>}
        <details className="st-tous">
          <summary>Autres réglages : nom, préréglages, temps maximal{nModifs ? ` · ${nModifs} modifié${nModifs > 1 ? "s" : ""}` : ""}</summary>
          <div className="space-y-3 pt-3">
            <Prereglage workflow={choisi} w={w} fiche={fiche} setFiche={setFiche} />
            {groupes.filter((g) => !(suite && g.titre === "Prolongement")).map((g) => (
              <fieldset key={g.titre}><legend>{g.titre}</legend><div className="space-y-3">{g.reglages.filter(([k]) => !(k === "reference_video" && h3 && v(k))).map(champReglage)}{g.titre === "Modèles et LoRA" && autres("modele")}</div></fieldset>
            ))}
            <label>Temps maximal (min)
              <input aria-label="Temps maximal" inputMode="numeric" value={fiche.minutes} placeholder={String(minutesMax(w, { ...fiche, minutes: "" }))}
                onChange={(e) => setFiche({ ...fiche, minutes: e.target.value.replace(/\D/g, "") })} className={`${champ} block w-28`} />
              <small>Au-delà, chaque étape du rendu est abandonnée.</small>
            </label>
            <label>Nom du fichier
              <input aria-label="Nom du plan" placeholder={nommer(w, { ...fiche, nom: nomParDefaut }, pris, projet)} value={fiche.nom} onChange={(e) => setFiche({ ...fiche, nom: e.target.value })} className={`${champ} w-full`} />
            </label>
          </div>
        </details>
      </div>

      {/* Sous une proposition, c'est elle qu'on juge : relire la phrase d'origine annonçait « jamais citée » à tort. */}
      <Methode workflow={choisi} consigne={proposition || fiche.consigne} parametres={resolue.parametres} references={citees.length} projet={projet} genre={genre} h3={w.moteur.includes("H3")}
        onDemander={onDemander} onCorriger={(f) => {
          const x = f({ ...fiche, consigne: proposition || fiche.consigne });
          if (proposition && x.consigne !== proposition) { setProposition(x.consigne); setFiche({ ...x, consigne: fiche.consigne }); }
          else setFiche({ ...x, consigne: proposition ? fiche.consigne : x.consigne });
        }} />

      <div className="st-lancer">
        <div>
          <Bouton variante="p" disabled={impossible || rendre.isPending} onClick={() => rendre.mutate(plans())}>{rendre.isPending ? "Envoi…" : dejaRendu ? "Refaire avec ces réglages" : `Fabriquer ${w.sortie === "video" ? "la vidéo" : "l'image"}`}</Bouton>
          <Bouton disabled={absents.length > 0 || Boolean(attend && attend !== "prepare")} onClick={() => { const p = plans(); onAjouter(p); onRendu(p.map((x) => x.identifiant)); }}>Préparer pour cette nuit</Bouton>
          {aussi}
        </div>
        {!vide(v(A_VERIFIER[choisi]?.[0] ?? "")) && !resolue.source && <Avis workflow={choisi} parametres={Object.fromEntries(A_VERIFIER[choisi].map((k) => [k, v(k)]))} />}
        {absents.length > 0 && <p>Il manque : {absents.join(", ")}.</p>}
        {attend && <p>{attend === "prepare" ? "Ce dont il part n'est pas encore lancé : prépare-le dans la file aussi." : `${attend[0].toUpperCase()}${attend.slice(1)}.`}</p>}
        {comfy.arrete && !comfy.enCours ? <p className="ligne attention" title="Rien ne peut être rendu tant qu'il ne tourne pas"><span>ComfyUI est arrêté.</span><Bouton petit onClick={comfy.demarrer}>Démarrer ComfyUI</Bouton></p>
          : <p>Environ {Math.round(minutesHabituelles(w) * Number(w.parametres.graine ? essais : 1))} min{w.minutes_mesurees ? ", d'après tes derniers rendus" : ""}</p>}
        <Erreur texte={rendre.data && !rendre.data.success ? rendre.data.error : rendre.error?.message} />
        {rendre.data?.success && !rendre.isPending && <p role="status"><Pt etat="o" /> Parti. Il se suit dans la file, et le téléphone prévient à la fin.</p>}
      </div>
      {avec && <Dialogue titre="Références" onFermer={() => setAvec(false)} pied={<Bouton variante="p" onClick={() => setAvec(false)}>C&apos;est bon</Bouton>}>{champReglage(["references", w.parametres.references])}</Dialogue>}
      {camera && <CameraBlender projet={projet} secondes={Number(v("secondes")) || 5} largeur={Number(v("largeur"))} hauteur={Number(v("hauteur"))} onFermer={() => setCamera(false)}
        onChoisir={(chemin, phrase) => { setFiche({ ...fiche, consigne: poserConsigneCamera(fiche.consigne, phrase), parametres: { ...fiche.parametres, reference_video: chemin } }); setCamera(false); }} />}
    </div>
  );
}
