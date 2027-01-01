"use client";

import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Segment } from "@/components/braise";
import { studioClient, type FormatFilm, type MontageDTO, type TableauDTO } from "@/services/api/studio";
import { champ, Erreur, nomCourt } from "./champs";
import { Dialogue } from "./dialogue";
import { gardee, MONTAGE_VIDE, pourAssembler, suivreCanevas } from "./montage-logique";
import { filmDe } from "./tableau";
import type { Changer } from "./use-tableau";

const FORMATS: { id: FormatFilm; label: string }[] = [{ id: "9:16", label: "9:16, vertical" }, { id: "16:9", label: "16:9, horizontal" }, { id: "1:1", label: "Carré" }];
const LANGUES = [{ id: "en", l: "Anglais" }, { id: "fr", l: "Français" }, { id: "es", l: "Espagnol" }, { id: "de", l: "Allemand" }, { id: "it", l: "Italien" }, { id: "pt", l: "Portugais" }];
const propre = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^\w-]+/g, "_") || "film";
const s1 = (x: number) => `${x.toFixed(1).replace(".", ",")} s`;

/** Assembler la déclinaison : un film de plus dans les exports, et une version de plus au montage. */
function useVersion(projet: string, changer: Changer) {
  const qc = useQueryClient();
  return async (m: MontageDTO, suffixe: string, nom: string) => {
    const r = await studioClient.assemble(m.plans.map((p) => p.chemin), `Studio-sans-projet/exports/${propre(projet || "film")}_${suffixe}_${Date.now() % 1000000}.mp4`, pourAssembler(m, projet));
    if (!r.success || !r.chemin) throw new Error(r.error || "l'assemblage a échoué");
    const chemin = r.chemin;
    changer((t) => ({ ...t, versions: [...t.versions, { id: `v${Date.now()}`, nom, le: Date.now() / 1000, chemin, duree_s: r.duree_s ?? 0, lufs: r.lufs, crete_dbtp: r.crete_dbtp, avertissements: r.avertissements, montage: m }].slice(-20) }), true);
    void qc.invalidateQueries({ queryKey: ["studio", "outputs"] });
    return { ...r, chemin };
  };
}

function Fini({ r }: { r: { chemin: string; duree_s?: number; avertissements?: string[] } }) {
  return (
    <div className="space-y-2" role="status">
      <p>Prêt : {nomCourt(r.chemin)}, {s1(r.duree_s ?? 0)}. Il est dans les exports et parmi les versions du montage.</p>
      <video src={studioClient.apercuUrl(r.chemin)} controls preload="metadata" className="st-grand" aria-label="Film décliné" />
      {r.avertissements?.map((a) => <p key={a} className="st-note">{a}</p>)}
    </div>
  );
}

/** L'autre format : chaque plan recadré autour de ce qui s'y passe, le cadre se déplace à la main. */
function Format({ m, projet, assembler }: { m: MontageDTO; projet: string; assembler: ReturnType<typeof useVersion> }) {
  const [format, setFormat] = useState<FormatFilm>("9:16");
  const [places, setPlaces] = useState<Record<string, number>>({});
  const chemins = m.plans.map((p) => p.chemin);
  const etude = useQuery({ queryKey: ["studio", "cadrage", format, chemins], queryFn: () => studioClient.etudierCadrage(chemins, format), staleTime: Infinity, retry: false });
  useEffect(() => setPlaces({}), [format]);
  const plans = etude.data?.plans ?? [];
  const place = (i: number) => places[`${i}`] ?? plans[i]?.position ?? 0.5;
  const fabriquer = useMutation({
    mutationFn: async () => {
      const r = await studioClient.recadrer(chemins.map((chemin, i) => ({ chemin, position: place(i) })), format, projet);
      if (!r.success || !r.chemins) throw new Error(r.error || "le recadrage a échoué");
      const neufs = r.chemins;
      return assembler({ ...m, plans: m.plans.map((p, i) => ({ ...p, chemin: neufs[i] })), reglages: { ...m.reglages, sortie: "source" } }, format.replace(":", "x"), `Version ${format}`);
    },
  });
  const deja = plans.length > 0 && plans.every((p) => p.garde > 0.99);
  return (
    <div className="space-y-3">
      <Segment label="Format voulu" valeur={format} onChange={setFormat} options={FORMATS} />
      {etude.isLoading && <p role="status" className="st-note">Je cherche où poser le cadre de chaque plan…</p>}
      <Erreur texte={(etude.error as Error | null)?.message ?? (etude.data && !etude.data.success ? etude.data.error : null)} />
      {deja && <p className="st-note">Ce montage est déjà en {format}.</p>}
      {!deja && plans.length > 0 && <>
        <p className="st-note">Le cadre suit ce qui bouge et se détache ; déplace-le si le sujet est coupé. Les sous-titres et la voix sont refaits, les plans d&apos;origine ne changent pas.</p>
        <ul className="st-cadrages">
          {plans.map((p, i) => {
            const part = `${p.garde * 100}%`, debut = `${place(i) * (1 - p.garde) * 100}%`;
            return (
              <li key={`${p.chemin}-${i}`}>
                <div className="vue"><img src={studioClient.vignetteUrl(p.chemin)} alt="" loading="lazy" />
                  <i aria-hidden style={p.sens === "horizontal" ? { left: debut, width: part, top: 0, bottom: 0 } : { top: debut, height: part, left: 0, right: 0 }} /></div>
                <label>{m.plans[i].nom}
                  <input type="range" aria-label={`Cadre de ${m.plans[i].nom}, ${p.sens === "horizontal" ? "de gauche à droite" : "de haut en bas"}`} min={0} max={1} step={0.01} value={place(i)}
                    onChange={(e) => setPlaces((x) => ({ ...x, [`${i}`]: Number(e.target.value) }))} />
                  <small>{Math.round(p.garde * 100)} % de l&apos;image gardée</small></label>
              </li>
            );
          })}
        </ul>
        <Bouton variante="p" disabled={fabriquer.isPending} onClick={() => fabriquer.mutate()}>{fabriquer.isPending ? "Recadrage et assemblage…" : `Fabriquer la version ${format}`}</Bouton>
      </>}
      <Erreur texte={fabriquer.error?.message} />
      {fabriquer.data && !fabriquer.isPending && <Fini r={fabriquer.data} />}
    </div>
  );
}

/** L'autre langue, en trois gestes : traduire, relire, faire dire. Chacun attend l'opérateur. */
function Langue({ m, projet, assembler }: { m: MontageDTO; projet: string; assembler: ReturnType<typeof useVersion> }) {
  const [langue, setLangue] = useState("en");
  const [lignes, setLignes] = useState<string[]>([]);
  const [voix, setVoix] = useState("");
  const repliques = m.repliques.filter((r) => r.texte.trim());
  const catalogue = useQuery({ queryKey: ["studio", "voix"], queryFn: () => studioClient.voix(), staleTime: 60000 });
  useEffect(() => { setLignes([]); setVoix(""); }, [langue]);
  const traduire = useMutation({
    mutationFn: async () => { const r = await studioClient.traduireRepliques(repliques.map((x) => x.texte), langue, catalogue.data?.defaut ?? ""); if (!r.success || !r.lignes) throw new Error(r.error || "pas de traduction"); return r; },
    onSuccess: (r) => { setLignes(r.lignes!); setVoix(r.voix ?? ""); },
  });
  const fabriquer = useMutation({
    mutationFn: async () => {
      const r = await studioClient.narrate(repliques.map((x, i) => ({ id: x.id, texte: lignes[i] })), `${projet ? `Projets/${projet}` : "Studio-sans-projet"}/voix/${langue}_${Date.now()}`, voix);
      const dites = new Map(r.segments?.filter((s) => s.reussi && s.chemin).map((s) => [s.id, s]) ?? []);
      const muette = repliques.find((x) => !dites.has(x.id));
      if (muette) throw new Error(r.error || r.erreur || `la voix n'a pas dit « ${muette.texte.slice(0, 60)} »`);
      const longues = repliques.filter((x) => { const p = m.plans.find((y) => y.cle === x.plan); return p && x.debut_s + dites.get(x.id)!.duree_s > gardee(p) + 0.05; });
      const film = await assembler({
        ...m, voix: "", repliques: repliques.map((x, i) => ({ ...x, texte: lignes[i], chemin: dites.get(x.id)!.chemin!, duree_s: dites.get(x.id)!.duree_s })),
        reglages: { ...m.reglages, sous_titres: m.reglages.sous_titres === "non" ? "non" : langue },
      }, langue, `Version en ${LANGUES.find((l) => l.id === langue)!.l.toLowerCase()}`);
      return { ...film, avertissements: [...longues.map((x) => `« ${x.texte.slice(0, 50)} » est plus longue que son plan dans cette langue.`), ...(film.avertissements ?? [])] };
    },
  });
  if (!repliques.length) return <p className="st-note">Ce montage n&apos;a pas de voix off plan par plan : fais-la dans « Voix off », puis reviens. Une voix que les personnages disent à l&apos;image ne se traduit pas ici.</p>;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-2">
        <label className="st-label">Langue<select aria-label="Langue" value={langue} onChange={(e) => setLangue(e.target.value)} className={champ}>{LANGUES.map((l) => <option key={l.id} value={l.id}>{l.l}</option>)}</select></label>
        <Bouton variante={lignes.length ? undefined : "p"} disabled={traduire.isPending} onClick={() => traduire.mutate()}>{traduire.isPending ? "Traduction…" : lignes.length ? "Retraduire" : `Traduire ${repliques.length} réplique${repliques.length > 1 ? "s" : ""}`}</Bouton>
      </div>
      <Erreur texte={traduire.error?.message} />
      {lignes.length > 0 && <>
        <ol className="st-traduction">
          {repliques.map((r, i) => (
            <li key={r.id}><p>{r.texte}</p>
              <textarea aria-label={`Traduction de la réplique ${i + 1}`} rows={2} value={lignes[i]} onChange={(e) => setLignes((x) => x.map((y, j) => (j === i ? e.target.value : y)))} className={`${champ} w-full`} /></li>
          ))}
        </ol>
        <label className="st-label">Voix
          <select aria-label="Voix" value={voix} onChange={(e) => setVoix(e.target.value)} className={champ}>
            <option value="">Choisis une voix</option>
            {catalogue.data?.voix.map((v) => <option key={v.id} value={v.id}>{v.nom} ({v.langue})</option>)}
          </select></label>
        <p className="st-note">Relis avant de lancer. Ce que les personnages disent à l&apos;image reste dans la langue des plans.</p>
        <Bouton variante="p" disabled={!voix || lignes.some((l) => !l.trim()) || fabriquer.isPending} onClick={() => fabriquer.mutate()}>{fabriquer.isPending ? "Voix puis assemblage…" : "Dire et assembler"}</Bouton>
      </>}
      <Erreur texte={fabriquer.error?.message} />
      {fabriquer.data && !fabriquer.isPending && <Fini r={fabriquer.data} />}
    </div>
  );
}

/** Décliner le film ouvert sans refaire un plan (audit D8, 2026-12-23). */
export function Decliner({ tableau, projet, changer, onFermer }: { tableau: TableauDTO; projet: string; changer: Changer; onFermer: () => void }) {
  const [quoi, setQuoi] = useState<"format" | "langue">("format");
  const chemins = useMemo(() => [...new Set(filmDe(tableau).map((x) => x.chemin))], [tableau]);
  const { data: durees, error } = useQuery({ queryKey: ["studio", "durees", chemins], enabled: chemins.length > 0, staleTime: Infinity, queryFn: () => studioClient.dureesMontage(chemins).then((r) => r.durees) });
  const m = useMemo(() => (durees ? suivreCanevas(tableau.montage ?? MONTAGE_VIDE, tableau, [], durees) : null), [tableau, durees]);
  const assembler = useVersion(projet, changer);
  return (
    <Dialogue titre="Décliner le film" large onFermer={onFermer}>
      <div className="mb-3"><Segment label="Ce qui change" valeur={quoi} onChange={setQuoi} options={[{ id: "format", label: "Un autre format" }, { id: "langue", label: "Une autre langue" }]} /></div>
      <Erreur texte={(error as Error | null)?.message} />
      {!chemins.length ? <p className="st-note">Aucun plan vidéo n&apos;est encore rendu.</p> : !m ? <p role="status" className="st-note">Lecture du montage…</p>
        : quoi === "format" ? <Format m={m} projet={projet} assembler={assembler} /> : <Langue m={m} projet={projet} assembler={assembler} />}
    </Dialogue>
  );
}
