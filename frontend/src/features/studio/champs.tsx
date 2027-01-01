"use client";

import { useState, type ReactNode } from "react";
import { aideLora } from "./aides-loras";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Bouton, Segment } from "@/components/braise";
import { studioClient, type GenreMedia, type LoraDTO, type ParametreWorkflowDTO } from "@/services/api/studio";
import { imagesH3 } from "./formulaire";

/** Les champs d'un réglage, dessinés d'après ce que le serveur en dit : un réglage ajouté là-bas apparaît ici seul. */

export const champ = "border border-hermes-border-bright bg-hermes-bg-deep px-2.5 py-1.5 text-corps text-hermes-text outline-none placeholder:text-hermes-dim focus:border-hermes-sodium disabled:opacity-50";

export function Erreur({ texte }: { texte?: string | null }) {
  return texte ? <p role="alert" className="text-corps leading-relaxed text-hermes-alarm">{texte}</p> : null;
}

export const nomCourt = (v: string) => v.split(/[\\/]/).pop() ?? v;

export function Vignette({ valeur, genre, grande }: { valeur: string; genre: GenreMedia; grande?: boolean }) {
  const [absente, setAbsente] = useState(false);
  const boite = grande ? "h-28 w-full" : "h-12 w-12 shrink-0";
  if (genre === "audio" || absente) {
    return <span aria-hidden className={`${boite} grid place-items-center bg-hermes-bg-deep text-petit text-hermes-muted`}>{genre === "audio" ? "son" : genre === "video" ? "vidéo" : "image"}</span>;
  }
  return <img src={studioClient.vignetteUrl(valeur)} alt="" loading="lazy" onError={() => setAbsente(true)} className={`${boite} bg-hermes-bg-deep object-contain`} />;
}

const ACCEPTE: Record<GenreMedia, string> = {
  image: "image/png,image/jpeg,image/webp", audio: ".wav,.mp3,.flac,audio/*", video: "video/mp4,video/webm,video/quicktime",
};

/** Les rendus montrés par page dans le choix d'un fichier. */
const PAR_PAGE = 120;

/** Choisir un fichier : déjà déposé, déjà rendu, ou venu de l'appareil. Tous les rendus sont accessibles (2026-12-13) :
 *  le choix s'arrêtait aux 60 derniers, sur près d'un millier de vidéos. */
function Bibliotheque({ genre, onChoisir, onFermer }: { genre: GenreMedia; onChoisir: (v: string) => void; onFermer: () => void }) {
  const [ou, setOu] = useState<"rushes" | "entree">(genre === "image" ? "entree" : "rushes");
  const [cherche, setCherche] = useState("");
  const [place, setPlace] = useState("");
  const [limite, setLimite] = useState(PAR_PAGE);
  const projets = useQuery({ queryKey: ["studio", "projets"], queryFn: () => studioClient.projets(), enabled: ou === "rushes" });
  const { data, error, isLoading } = useQuery({
    queryKey: ["studio", "bibliotheque", ou, genre, cherche, place, limite],
    queryFn: async () => {
      if (ou === "entree") {
        const r = await studioClient.inputs(genre, cherche, 200);
        return { chemins: r.fichiers.map((f) => f.nom), total: r.fichiers.length };
      }
      const [genreDossier, nom] = place.split(":");
      const r = await studioClient.outputs(genre, cherche, limite, genreDossier === "projet" ? nom : "", genreDossier === "dossier" ? nom : "");
      return { chemins: r.fichiers.map((f) => f.absolu), total: r.total ?? r.fichiers.length };
    },
    placeholderData: (avant) => avant,
  });
  const changer = (f: () => void) => { f(); setLimite(PAR_PAGE); };
  return (
    <div className="space-y-2 border border-hermes-border bg-hermes-bg-deep/40 p-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <Segment label="Source" valeur={ou} onChange={(v) => changer(() => setOu(v))} options={[{ id: "entree", label: "Fichiers déposés" }, { id: "rushes", label: "Rendus" }]} />
        {ou === "rushes" && (
          <select aria-label="Dossier" value={place} onChange={(e) => changer(() => setPlace(e.target.value))} className={champ}>
            <option value="">Tout le Studio</option>
            <option value="projet:-">Sans projet</option>
            {projets.data?.projets.map((p) => <option key={p.nom} value={`projet:${p.nom}`}>Projet : {p.nom}</option>)}
            <option value="dossier:Essais">Essais</option>
            <option value="dossier:Bibliotheque">Bibliothèque</option>
            <option value="dossier:Archives">Archives</option>
          </select>
        )}
        <input aria-label="Chercher un fichier" placeholder="chercher…" value={cherche} onChange={(e) => changer(() => setCherche(e.target.value))} className={`${champ} min-w-0 flex-1`} />
        <Bouton petit onClick={onFermer}>Fermer</Bouton>
      </div>
      <Erreur texte={(error as Error | null)?.message} />
      {isLoading && <p className="b-mono text-corps text-hermes-dim">Lecture…</p>}
      {data?.chemins.length === 0 && <p className="text-corps text-hermes-muted">Aucun fichier.</p>}
      <ul className={`max-h-96 gap-1.5 overflow-y-auto ${genre === "audio" ? "space-y-1" : "grid grid-cols-[repeat(auto-fill,minmax(96px,1fr))]"}`}>
        {data?.chemins.map((v) => (
          <li key={v}>
            <button type="button" title={v} onClick={() => { onChoisir(v); onFermer(); }}
              className={`w-full border border-hermes-border p-1 text-left hover:border-hermes-sodium ${genre === "audio" ? "flex items-center gap-2" : ""}`}>
              <Vignette valeur={v} genre={genre} grande={genre !== "audio"} />
              <span className="block truncate text-petit text-hermes-muted">{nomCourt(v)}</span>
            </button>
          </li>
        ))}
      </ul>
      {data && data.total > 0 && (
        <div className="flex items-center gap-2">
          <span className="b-mono text-corps text-hermes-dim">{data.chemins.length} sur {data.total}</span>
          {data.chemins.length < data.total && (
            <Bouton petit onClick={() => setLimite((l) => l + PAR_PAGE)}>Afficher plus</Bouton>
          )}
        </div>
      )}
    </div>
  );
}

function Ajout({ genre, libelle, onChoisir }: { genre: GenreMedia; libelle: string; onChoisir: (v: string) => void }) {
  const [ouvert, setOuvert] = useState(false);
  const deposer = useMutation({
    mutationFn: (f: File) => studioClient.upload(f),
    onSuccess: (r) => { if (r.success && r.nom) onChoisir(r.nom); },
  });
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <Bouton petit aria-label={`Choisir : ${libelle}`} onClick={() => setOuvert((o) => !o)}>Choisir…</Bouton>
        <label className="b-bouton s cursor-pointer">
          {deposer.isPending ? "Envoi…" : "Depuis l'appareil"}
          <input type="file" aria-label={`Déposer : ${libelle}`} accept={ACCEPTE[genre]} className="sr-only" disabled={deposer.isPending}
            onChange={(e) => { const f = e.target.files?.[0]; if (f) deposer.mutate(f); e.target.value = ""; }} />
        </label>
      </div>
      {ouvert && <Bibliotheque genre={genre} onChoisir={onChoisir} onFermer={() => setOuvert(false)} />}
      <Erreur texte={deposer.data && !deposer.data.success ? deposer.data.error : deposer.error?.message} />
    </div>
  );
}

function Media({ genre, libelle, valeur, onChange }: { genre: GenreMedia; libelle: string; valeur: string; onChange: (v: string) => void }) {
  if (!valeur) return <Ajout genre={genre} libelle={libelle} onChoisir={onChange} />;
  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-2">
        <Vignette valeur={valeur} genre={genre} />
        <span className="min-w-0 flex-1 truncate b-mono text-corps text-hermes-text" title={valeur}>{nomCourt(valeur)}</span>
        <Bouton petit aria-label={`Retirer : ${libelle}`} onClick={() => onChange("")}>Retirer</Bouton>
      </div>
      {genre === "audio" && <audio src={studioClient.fichierUrl(valeur)} controls preload="none" className="w-full" />}
    </div>
  );
}

/** Les références, dans l'ordre de la consigne. `premier` : le numéro de la première, 2 si l'image de départ prend le 1. */
function Images({ libelle, valeur, premier, maxi, onChange }: {
  libelle: string; valeur: string[]; premier: number; maxi: number; onChange: (v: string[]) => void;
}) {
  const deplacer = (i: number, d: -1 | 1) => {
    const n = [...valeur]; [n[i], n[i + d]] = [n[i + d], n[i]]; onChange(n);
  };
  return (
    <div className="space-y-1.5">
      <ol className="space-y-1">
        {valeur.map((v, i) => (
          <li key={v} className="flex items-center gap-2">
            <Vignette valeur={v} genre="image" />
            <span className="min-w-0 flex-1">
              <span className="block b-mono text-corps text-hermes-sodium">{`<Picture ${premier + i}>`}</span>
              <span className="block truncate b-mono text-corps text-hermes-text" title={v}>{nomCourt(v)}</span>
            </span>
            <Bouton petit aria-label={`Monter la référence ${i + 1}`} disabled={i === 0} onClick={() => deplacer(i, -1)}>↑</Bouton>
            <Bouton petit aria-label={`Descendre la référence ${i + 1}`} disabled={i === valeur.length - 1} onClick={() => deplacer(i, 1)}>↓</Bouton>
            <Bouton petit aria-label={`Retirer la référence ${i + 1}`} onClick={() => onChange(valeur.filter((x) => x !== v))}>×</Bouton>
          </li>
        ))}
      </ol>
      {valeur.length < maxi && <Ajout genre="image" libelle={libelle} onChoisir={(v) => { if (!valeur.includes(v)) onChange([...valeur, v]); }} />}
    </div>
  );
}

/** Un nombre qu'on tape : la saisie en cours reste libre, seule une valeur lisible remonte. */
export function Nombre({ libelle, valeur, p, onChange, className = "w-28" }: {
  libelle: string; valeur: unknown; p: Pick<ParametreWorkflowDTO, "mini" | "maxi" | "pas" | "genre">; onChange: (v: number | "") => void; className?: string;
}) {
  const [brouillon, setBrouillon] = useState<string | null>(null);
  const affiche = brouillon ?? (valeur === null || valeur === undefined ? "" : String(valeur));
  const n = Number(affiche.replace(",", "."));
  const hors = affiche !== "" && (Number.isNaN(n) || (p.mini !== undefined && n < p.mini) || (p.maxi !== undefined && n > p.maxi));
  return (
    <span className="inline-flex flex-col">
      <input aria-label={libelle} aria-invalid={hors} inputMode={p.genre === "entier" ? "numeric" : "decimal"} value={affiche}
        onChange={(e) => {
          const t = e.target.value; setBrouillon(t);
          const x = Number(t.replace(",", "."));
          if (t.trim() === "") onChange("");
          else if (!Number.isNaN(x)) onChange(x);
        }}
        onBlur={() => setBrouillon(null)} className={`${champ} ${className} ${hors ? "border-hermes-alarm" : ""}`} />
      {hors && <span className="text-corps text-hermes-alarm">de {p.mini ?? "…"} à {p.maxi ?? "…"}</span>}
    </span>
  );
}

function Loras({ p, valeur, onChange }: { p: ParametreWorkflowDTO; valeur: LoraDTO[]; onChange: (v: LoraDTO[]) => void }) {
  const libres = (p.choix ?? []).filter((c) => !valeur.some((l) => l.nom === c));
  return (
    <div className="space-y-1.5">
      {valeur.map((l, i) => (
        <div key={l.nom} className="flex items-center gap-2">
          <span className="min-w-0 flex-1" title={l.nom}>
            <span className="block truncate b-mono text-corps text-hermes-text">{nomCourt(l.nom)}</span>
            {aideLora(l.nom) && <span className="block text-petit text-hermes-muted">{aideLora(l.nom)?.aide}</span>}
          </span>
          <Nombre libelle={`Force de ${nomCourt(l.nom)}`} valeur={l.force} p={{ mini: -5, maxi: 5, genre: "decimal" }} className="w-16"
            onChange={(force) => { if (force !== "") onChange(valeur.map((x, j) => (j === i ? { ...x, force } : x))); }} />
          <Bouton petit aria-label={`Retirer ${nomCourt(l.nom)}`} onClick={() => onChange(valeur.filter((_, j) => j !== i))}>×</Bouton>
        </div>
      ))}
      {libres.length > 0 && (
        <select aria-label="Ajouter une LoRA" value="" className={`${champ} w-full`}
          onChange={(e) => { if (e.target.value) onChange([...valeur, { nom: e.target.value, force: aideLora(e.target.value)?.force ?? 1 }]); }}>
          <option value="">Ajouter une LoRA…</option>
          {libres.map((c) => <option key={c} value={c} title={aideLora(c)?.aide}>{nomCourt(c)}{aideLora(c) ? ` — ${aideLora(c)?.aide}` : ""}</option>)}
        </select>
      )}
    </div>
  );
}

export function ChampReglage({ cle, p, valeur, change, premier = 1, outil, onChange, onDefaut }: {
  cle: string; p: ParametreWorkflowDTO; valeur: unknown; change: boolean; premier?: number;
  /** Un autre moyen de remplir ce réglage, sous le champ. */
  outil?: ReactNode;
  onChange: (v: unknown) => void; onDefaut: () => void;
}) {
  const libelle = p.libelle ?? cle;
  let corps: ReactNode;
  switch (p.genre) {
    case "image": case "audio": case "video":
      corps = <Media genre={p.genre} libelle={libelle} valeur={String(valeur ?? "")} onChange={onChange} />; break;
    case "images":
      corps = <Images libelle={libelle} valeur={(valeur as string[] | null) ?? []} premier={premier} maxi={p.maxi ?? 9} onChange={onChange} />; break;
    case "loras": corps = <Loras p={p} valeur={(valeur as LoraDTO[] | null) ?? []} onChange={onChange} />; break;
    case "booleen":
      return (
        <div className="st-reglage oui space-y-0.5">
          <label className="flex items-center gap-2 text-corps text-hermes-text">
            <input type="checkbox" checked={Boolean(valeur)} onChange={(e) => onChange(e.target.checked)} />{libelle}
          </label>
          {p.aide && <p className="aide text-corps text-hermes-muted">{p.aide}</p>}
        </div>
      );
    case "choix":
      corps = (
        <select aria-label={libelle} value={String(valeur ?? "")} onChange={(e) => onChange(e.target.value)} className={`${champ} w-full`}>
          {!(p.choix ?? []).includes(String(valeur ?? "")) && <option value={String(valeur ?? "")}>{String(valeur ?? "")} (absent)</option>}
          {(p.choix ?? []).map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      ); break;
    case "entier": case "decimal":
      corps = (
        <span className="flex flex-wrap items-center gap-2">
          <Nombre libelle={libelle} valeur={valeur} p={p} onChange={onChange} />
          {cle === "graine" && <Bouton petit onClick={() => onChange(Math.floor(Math.random() * 1e9))}>Au hasard</Bouton>}
          {cle === "secondes" && Number(valeur) > 0 && (
            <span className="b-mono text-corps text-hermes-dim">→ {(imagesH3(Number(valeur)) / 24).toFixed(2)} s, {imagesH3(Number(valeur))} images</span>
          )}
        </span>
      ); break;
    default:
      corps = <input aria-label={libelle} value={String(valeur ?? "")} onChange={(e) => onChange(e.target.value)} className={`${champ} w-full`} />;
  }
  return (
    <div className="st-reglage space-y-1">
      <p className="nom flex items-center gap-2 text-corps text-hermes-muted" title={p.aide}>
        {libelle}{p.requis ? " *" : ""}
        {change && <button type="button" onClick={onDefaut} title="Revenir au réglage validé" className="text-petit text-hermes-sodium underline">modifié · rétablir</button>}
      </p>
      {corps}
      {outil}
      {p.aide && <p className="aide text-corps leading-snug text-hermes-muted">{p.aide}</p>}
    </div>
  );
}
