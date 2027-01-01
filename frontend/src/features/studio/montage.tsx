"use client";

import { useEffect, useMemo, useRef, useState, type PointerEvent as PE } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { useToile } from "@/components/braise/use-toile";
import scene from "@/components/braise/scene.module.css";
import { studioClient, type MontageDTO, type TableauDTO, type VersionMontageDTO } from "@/services/api/studio";
import { Bruitage } from "./bruitage";
import { champ, Erreur, Nombre, nomCourt } from "./champs";
import { Dialogue } from "./dialogue";
import { Ecran, useLecture } from "./lecteur";
import {
  appliquer, couper, deplacer, formatDe, gardee, instantDe, MONTAGE_VIDE, PLAN_MINI_S, positions, poserNarration, pourAnalyse, pourAssembler, retirer, sonsDeLaConsigne, SORTIES, suivreCanevas, tirer,
} from "./montage-logique";
import { Narration } from "./narration";
import { AvantApres } from "./rush-detail";
import { filmDe } from "./tableau";
import type { Changer } from "./use-tableau";

const s1 = (x: number) => `${x.toFixed(1).replace(".", ",")} s`;
const SON = /\.(wav|mp3|flac)$/i;

function Propositions({ m, onAppliquer, idees, ouvrirBruitages }: { m: MontageDTO; onAppliquer: (f: (m: MontageDTO) => MontageDTO) => void; idees: number; ouvrirBruitages: () => void }) {
  const demande = useMemo(() => pourAnalyse(m), [m]);
  const [posee, setPosee] = useState(demande);
  // Une mesure par geste fini, pas une par pixel tiré.
  useEffect(() => { const t = setTimeout(() => setPosee(demande), 700); return () => clearTimeout(t); }, [demande]);
  const { data, error, isFetching } = useQuery({
    queryKey: ["studio", "propositions", posee], enabled: posee.plans.length > 0, staleTime: Infinity, retry: false, placeholderData: (x) => x,
    queryFn: () => studioClient.proposerMontage(posee),
  });
  const perimees = posee !== demande || isFetching;
  return (
    <section aria-label="Propositions" aria-busy={perimees}>
      <h3>Propositions</h3>
      <p className="st-note">Rien ne change sans ton clic, et tout s&apos;annule.</p>
      <Erreur texte={(error as Error | null)?.message ?? (data && !data.success ? data.error : null)} />
      <ul className="st-propositions">
        {data?.propositions?.map((p) => (
          <li key={p.id}>
            <b>{p.titre}</b><p>{p.texte}{Math.abs(p.duree_s - p.avant_s) > 0.05 ? ` ${s1(p.avant_s)} → ${s1(p.duree_s)}.` : ""}</p>
            <Bouton petit disabled={perimees} onClick={() => onAppliquer((x) => appliquer(x, p))}>Appliquer</Bouton>
          </li>
        ))}
        {idees > 0 && !m.bruitages.length && (
          <li><b>Poser les bruitages</b><p>Tes consignes décrivent {idees} son{idees > 1 ? "s" : ""} ; tu les écoutes avant de les poser.</p><Bouton petit onClick={ouvrirBruitages}>Chercher</Bouton></li>
        )}
      </ul>
      {!data && !error && <p className="st-note">Mesure des plans…</p>}
      {data?.success && !data.propositions?.length && !perimees && <p className="st-note">Rien à reprendre sur les coupes, la lumière et le rythme.</p>}
    </section>
  );
}

function Exporter({ m, projet, t, onFermer, onFini }: { m: MontageDTO; projet: string; t: number; onFermer: () => void; onFini: () => void }) {
  const [nom, setNom] = useState(projet || "film");
  const [legende, setLegende] = useState("");
  const [taille, setTaille] = useState(m.reglages.sortie === "source" ? "v1080" : m.reglages.sortie);
  const [couverture, setCouverture] = useState<number>(Math.round(t * 10) / 10);
  const exporter = useMutation({
    mutationFn: async () => {
      const base = `${nom.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^\w-]+/g, "_") || "film"}_${new Date().toISOString().slice(0, 10)}_${Date.now() % 100000}`;
      const r = await studioClient.assemble(m.plans.map((p) => p.chemin), `Studio-sans-projet/exports/${base}.mp4`, pourAssembler(m, projet, SORTIES.find((s) => s.id === taille)?.e));
      if (!r.success || !r.chemin) throw new Error(r.error || "l'export a échoué");
      const p = await studioClient.publierMontage(r.chemin, legende, Math.min(couverture, Math.max(0, (r.duree_s ?? 1) - 0.1)));
      return { ...r, chemin: r.chemin, couverture: p.couverture, avis: p.success ? "" : p.error };
    },
    onSettled: onFini,
  });
  const telegram = useMutation({ mutationFn: () => studioClient.telegram(exporter.data!.chemin) });
  const { total } = positions(m.plans);
  const e = exporter.data;
  return (
    <Dialogue titre="Exporter" onFermer={onFermer} pied={e ? <>
      <a className="b-bouton" href={studioClient.fichierUrl(e.chemin)} download={nomCourt(e.chemin)}>Télécharger la vidéo</a>
      {e.couverture && <a className="b-bouton" href={studioClient.fichierUrl(e.couverture)} download={nomCourt(e.couverture)}>Télécharger la couverture</a>}
      <Bouton variante="p" disabled={telegram.isPending} onClick={() => telegram.mutate()}>{telegram.isPending ? "Envoi…" : "Envoyer sur Telegram"}</Bouton>
    </> : <Bouton variante="p" disabled={exporter.isPending || !nom.trim()} onClick={() => exporter.mutate()}>{exporter.isPending ? "Export en cours…" : "Exporter"}</Bouton>}>
      {e ? (
        <div className="space-y-2">
          <video src={studioClient.apercuUrl(e.chemin)} controls className="st-grand" />
          <p className="text-hermes-text">{nomCourt(e.chemin)}, {s1(e.duree_s ?? 0)}{e.lufs != null ? `, ${e.lufs.toFixed(1)} LUFS` : ""}. Rangé dans les exports{projet ? ` de ${projet}` : ""}{legende.trim() ? ", avec sa légende" : ""}.</p>
          {legende.trim() && <Bouton petit onClick={() => void navigator.clipboard?.writeText(legende)}>Copier la légende</Bouton>}
          {telegram.data && <p className="text-hermes-muted">{telegram.data.envoye ? "Parti sur Telegram." : `Pas envoyé : ${telegram.data.raison}`}</p>}
          <Erreur texte={e.avis || telegram.error?.message} />
          {e.avertissements?.map((a) => <p key={a} className="text-corps text-hermes-muted">{a}</p>)}
        </div>
      ) : (
        <div className="st-champs">
          <label>Format
            <select aria-label="Format d'export" value={taille} onChange={(x) => setTaille(x.target.value)} className={`${champ} w-full`}>
              <option value="v1080">TikTok, Shorts, Reels : 1080×1920</option>
              {SORTIES.filter((s) => s.id !== "v1080").map((s) => <option key={s.id} value={s.id}>{s.l}</option>)}
            </select>
            <small>{s1(total)}, {formatDe(total, taille.startsWith("v") || taille === "source")}. Un seul fichier sert aux trois réseaux.</small>
          </label>
          <label>Nom<input aria-label="Nom de l'export" value={nom} onChange={(x) => setNom(x.target.value)} className={`${champ} w-full`} /></label>
          <label>Légende<textarea aria-label="Légende" rows={4} value={legende} onChange={(x) => setLegende(x.target.value)} placeholder="Le texte à coller sous la vidéo, avec ses mots-dièse" className={`${champ} w-full`} /></label>
          <div>Couverture : l&apos;image à <Nombre libelle="Instant de la couverture" valeur={couverture} p={{ mini: 0, maxi: Math.max(0, total), genre: "decimal" }} className="w-20" onChange={(x) => x !== "" && setCouverture(x)} /> s <small>(là où était le curseur)</small></div>
          <Erreur texte={exporter.error?.message} />
        </div>
      )}
    </Dialogue>
  );
}

function Comparer({ versions, onFermer }: { versions: VersionMontageDTO[]; onFermer: () => void }) {
  const [a, setA] = useState(versions[versions.length - 2]?.id ?? versions[0].id);
  const [b, setB] = useState(versions[versions.length - 1].id);
  const de = (id: string) => versions.find((v) => v.id === id)!;
  const choix = (valeur: string, poser: (v: string) => void, l: string) => (
    <select aria-label={l} value={valeur} onChange={(e) => poser(e.target.value)} className={champ}>{versions.map((v) => <option key={v.id} value={v.id}>{v.nom}, {s1(v.duree_s)}</option>)}</select>
  );
  return (
    <Dialogue titre="Comparer deux versions" large onFermer={onFermer}>
      <div className="mb-3 flex flex-wrap gap-3">{choix(a, setA, "Version de gauche")}{choix(b, setB, "Version de droite")}</div>
      <AvantApres key={`${a}-${b}`} avant={studioClient.apercuUrl(de(a).chemin)} apres={studioClient.apercuUrl(de(b).chemin)} legendes={[de(a).nom, de(b).nom]} />
    </Dialogue>
  );
}

/** Tous les réglages du montage, ceux qu'on ne touche pas à chaque fois. */
function Reglages({ m, changer, sons }: { m: MontageDTO; changer: (f: (m: MontageDTO) => MontageDTO, muet?: boolean) => void; sons: string[] }) {
  const r = m.reglages, parle = m.repliques.length > 0 || Boolean(m.voix);
  const regler = (x: Partial<MontageDTO["reglages"]>) => changer((y) => ({ ...y, reglages: { ...y.reglages, ...x } }));
  const liste = (l: string, v: string, poser: (v: string) => void) => (
    <label>{l}<select aria-label={l} value={v} onChange={(e) => poser(e.target.value)} className={`${champ} w-full`}><option value="">aucune</option>{[...new Set([...(v ? [v] : []), ...sons])].map((x) => <option key={x} value={x}>{nomCourt(x)}</option>)}</select></label>
  );
  return (
    <details className="st-tous">
      <summary>Tous les réglages du montage</summary>
      <div className="st-champs pt-3">
        {!m.repliques.length && liste("Voix d'un seul tenant", m.voix, (v) => changer((y) => ({ ...y, voix: v })))}
        {liste("Ambiance ou musique", m.ambiance, (v) => changer((y) => ({ ...y, ambiance: v })))}
        {m.ambiance && <div>Volume de l&apos;ambiance <Nombre libelle="Volume de l'ambiance" valeur={r.volume_ambiance} p={{ mini: 0, maxi: 1, genre: "decimal" }} className="w-20" onChange={(v) => v !== "" && regler({ volume_ambiance: v })} /></div>}
        <label className="ligne"><input type="checkbox" checked={r.son_des_plans} onChange={(e) => regler({ son_des_plans: e.target.checked })} />Garder le son des plans</label>
        {parle && r.son_des_plans && <div>Plans sous la voix <Nombre libelle="Volume des plans sous la voix" valeur={r.volume_plans} p={{ mini: 0, maxi: 1, genre: "decimal" }} className="w-20" onChange={(v) => v !== "" && regler({ volume_plans: v })} /></div>}
        {(parle || r.son_des_plans) && <label>Sous-titres incrustés<select aria-label="Sous-titres" value={r.sous_titres} onChange={(e) => regler({ sous_titres: e.target.value })} className={`${champ} w-full`}><option value="non">non</option><option value="fr">français</option><option value="en">anglais</option></select></label>}
        <label>Taille<select aria-label="Taille du montage" value={r.sortie} onChange={(e) => regler({ sortie: e.target.value })} className={`${champ} w-full`}>{SORTIES.map((s) => <option key={s.id} value={s.id}>{s.l}</option>)}</select></label>
        <label>Images par seconde<select aria-label="Cadence du montage" value={r.fps} onChange={(e) => regler({ fps: e.target.value })} className={champ}>{["24", "25", "30", "48", "60"].map((x) => <option key={x}>{x}</option>)}</select></label>
        <label className="ligne" title="Voix à −16 LUFS, musique baissée sous la voix, fichier final à −14 LUFS et crête −1,5 dBTP."><input type="checkbox" checked={r.normaliser} onChange={(e) => regler({ normaliser: e.target.checked })} />Son aux normes de la chaîne (−14 LUFS)</label>
      </div>
    </details>
  );
}

const alea = (n: number) => { const v = Math.sin(n * 127.1) * 43758.5453; return v - Math.floor(v); };
/** Les grains d'une piste : là où il y a du son, et nulle part ailleurs. Ils disent la place d'un son, pas sa forme d'onde. */
function Grains({ morceaux, secondes }: { morceaux: { de: number; duree: number }[]; secondes: number }) {
  const toile = useToile(({ grain, l, h, t, k }) => {
    morceaux.forEach((m, j) => {
      const x0 = (m.de / secondes) * l, w = Math.max(3, (m.duree / secondes) * l);
      for (let i = 0, n = Math.min(1400, Math.round(w * 2.4)); i < n; i++) {
        const u = alea(i + j * 997), bord = Math.min(1, Math.min(u, 1 - u) * 8), y = alea(i + j * 997 + 5e3) + alea(i + 9e3) - 1;
        grain(x0 + u * w, h / 2 + y * h * 0.46 * bord * (0.55 + 0.45 * Math.sin(u * w * 0.07 + t)), 1.4, i % 4 ? k.vive : k.chaude, 0.5);
      }
    });
  });
  return <canvas ref={toile} className={scene.toile} aria-hidden="true" />;
}

/** L'écran de montage : l'aperçu, la frise, ce qu'on pourrait améliorer, et les versions (validé le 2026-12-16). */
export function Montage({ tableau, changer, annuler, annulable, projet, gardes, setGardes, depart = "" }: {
  tableau: TableauDTO; changer: Changer; annuler: () => void; annulable: boolean; projet: string; gardes: string[]; setGardes: (f: (c: string[]) => string[]) => void;
  /** La fenêtre à ouvrir en arrivant : l'établi envoie ici chercher des bruitages. */
  depart?: "" | "bruitage";
}) {
  const qc = useQueryClient();
  const enregistre = tableau.montage ?? MONTAGE_VIDE;
  const modifier = (f: (m: MontageDTO) => MontageDTO, muet = false) => changer((t) => { const a = t.montage ?? MONTAGE_VIDE, b = f(a); return a === b ? t : { ...t, montage: b }; }, muet);
  const [tire, setTire] = useState<MontageDTO | null>(null);
  const m = tire ?? enregistre;
  const [choisi, setChoisi] = useState<string | null>(null);
  const [fenetre, setFenetre] = useState<"" | "exporter" | "comparer" | "voix" | "bruitage">(depart);
  const l = useLecture(m);
  const frise = useRef<HTMLDivElement>(null);

  // Ce que les plans ont rendu depuis la dernière ouverture rejoint la frise ; ce qu'on en a retiré ici n'y revient pas.
  const chemins = [...new Set([...filmDe(tableau).map((x) => x.chemin), ...gardes.filter((g) => !SON.test(g))])];
  const { data: durees } = useQuery({ queryKey: ["studio", "durees", chemins], enabled: chemins.length > 0, staleTime: Infinity, queryFn: () => studioClient.dureesMontage(chemins).then((r) => r.durees) });
  const signature = `${chemins.join("|")}#${durees ? 1 : 0}`;
  useEffect(() => {
    if (!durees) return;
    modifier((x) => {
      const suivi = suivreCanevas(x, tableau, gardes, durees);
      return JSON.stringify(suivi) === JSON.stringify(x) ? x : suivi;
    }, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signature]);

  const sons = useQuery({ queryKey: ["studio", "outputs", "audio", "", 60, projet || "-"], queryFn: () => studioClient.outputs("audio", "", 60, projet || "-") });
  const listeSons = [...new Set([...gardes.filter((g) => SON.test(g)), ...(sons.data?.fichiers.map((f) => f.absolu) ?? [])])];
  const { departs, total } = positions(m.plans);
  const echelle = Math.max(total, 1);
  const pct = (x: number) => `${(x / echelle) * 100}%`;
  const idees = useMemo(() => m.plans.flatMap((p, i) => {
    const b = [...tableau.blocs].reverse().find((x) => x.plan === p.cle && (x.workflow === "h3_brouillon" || x.workflow === "ltx_video"));
    return b ? sonsDeLaConsigne(b.fiche.consigne).map((texte) => ({ nom: p.nom, texte, debut: departs[i] })) : [];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }), [m.plans, tableau.blocs]);

  const controler = useMutation({
    mutationFn: async () => {
      const r = await studioClient.assemble(m.plans.map((p) => p.chemin), `Studio-sans-projet/montage/${(projet || "montage").replace(/[^\w-]+/g, "_")}_v${tableau.versions.length + 1}_${Date.now()}.mp4`, pourAssembler(m, projet));
      if (!r.success || !r.chemin) throw new Error(r.error || "le montage a échoué");
      return r;
    },
    onSuccess: (r) => {
      const montage = m;
      changer((t) => ({ ...t, versions: [...t.versions, {
        id: `v${Date.now()}`, nom: `Version ${t.versions.length + 1}`, le: Date.now() / 1000, chemin: r.chemin!, duree_s: r.duree_s ?? 0, lufs: r.lufs, crete_dbtp: r.crete_dbtp, avertissements: r.avertissements, montage,
      }].slice(-20) }), true);
      void qc.invalidateQueries({ queryKey: ["studio", "outputs"] });
    },
  });

  /** Tirer un bord ou déplacer un plan, une réplique ou un bruitage : rien n'est écrit avant de lâcher. */
  const manier = (e: PE, pendant: (delta: number, m0: MontageDTO) => MontageDTO) => {
    if (e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    const largeur = frise.current!.getBoundingClientRect().width, x0 = e.clientX, m0 = enregistre;
    let dernier: MontageDTO | null = null;
    const bouger = (ev: PointerEvent) => { const d = ((ev.clientX - x0) / largeur) * echelle; if (dernier || Math.abs(ev.clientX - x0) > 3) { dernier = pendant(d, m0); setTire(dernier); } };
    const lacher = () => {
      window.removeEventListener("pointermove", bouger); window.removeEventListener("pointerup", lacher); window.removeEventListener("pointercancel", lacher);
      setTire(null);
      if (dernier) { const fin = dernier; modifier(() => fin); }
    };
    window.addEventListener("pointermove", bouger); window.addEventListener("pointerup", lacher); window.addEventListener("pointercancel", lacher);
  };
  const surPlan = (cle: string, f: (p: MontageDTO["plans"][number]) => MontageDTO["plans"][number]) => (d: number, m0: MontageDTO) => ({ ...m0, plans: m0.plans.map((p) => (p.cle === cle ? f(p) : p)) });
  const ordonner = (cle: string) => (d: number, m0: MontageDTO) => {
    const pos = positions(m0.plans), i = m0.plans.findIndex((p) => p.cle === cle), milieu = pos.departs[i] + gardee(m0.plans[i]) / 2 + d;
    const vers = m0.plans.filter((p) => p.cle !== cle).filter((p) => { const k = m0.plans.indexOf(p); return pos.departs[k] + gardee(p) / 2 < milieu; }).length;
    return deplacer(m0, cle, vers);
  };
  const viser = (e: PE) => {
    const r = frise.current!.getBoundingClientRect();
    const aller = (x: number) => l.aller(((x - r.left) / r.width) * echelle);
    aller(e.clientX);
    const bouger = (ev: PointerEvent) => aller(ev.clientX);
    const lacher = () => { window.removeEventListener("pointermove", bouger); window.removeEventListener("pointerup", lacher); window.removeEventListener("pointercancel", lacher); };
    window.addEventListener("pointermove", bouger); window.addEventListener("pointerup", lacher); window.addEventListener("pointercancel", lacher);
  };
  const oter = (p: MontageDTO["plans"][number]) => { setGardes((c) => c.filter((x) => x !== p.chemin)); modifier((x) => retirer(x, p.cle)); setChoisi(null); };
  useEffect(() => {
    const touche = (e: KeyboardEvent) => {
      if (fenetre || (e.target as HTMLElement).closest("input,textarea,select,button,summary,video")) return;
      if (e.key === " ") { e.preventDefault(); l.basculer(); }
      else if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); l.aller(l.t + (e.key === "ArrowRight" ? 1 : -1) * (e.shiftKey ? 1 : 1 / 24)); }
      else if ((e.ctrlKey || e.metaKey) && e.key === "z" && annulable) { e.preventDefault(); annuler(); }
    };
    window.addEventListener("keydown", touche);
    return () => window.removeEventListener("keydown", touche);
  });

  const replique = m.repliques.find((r) => { const d = instantDe(r, m.plans, departs); return l.t >= d && l.t < d + r.duree_s; });
  const plan = m.plans.find((p) => p.cle === choisi);
  const version = controler.data ?? null;
  const pas = total > 60 ? 10 : total > 20 ? 5 : 1;
  const vide = !m.plans.length;

  return (
    <section className="st-montage-ecran" aria-label="Montage">
      <header>
        {tableau.versions.length > 0 && (
          <select aria-label="Versions" value="" className={champ} onChange={(e) => { const v = tableau.versions.find((x) => x.id === e.target.value); if (v) modifier(() => v.montage); }}>
            <option value="">Reprendre une version…</option>
            {[...tableau.versions].reverse().map((v) => <option key={v.id} value={v.id}>{v.nom}, {new Date(v.le * 1000).toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}, {s1(v.duree_s)}</option>)}
          </select>
        )}
        {tableau.versions.length > 1 && <Bouton onClick={() => setFenetre("comparer")}>Comparer</Bouton>}
        <span className="flex-1" />
        <Bouton disabled={!annulable} onClick={annuler}>Annuler</Bouton>
        <Bouton disabled={vide || controler.isPending} title="Assemble une version, la mesure et la garde" onClick={() => { l.aller(l.t); controler.mutate(); }}>{controler.isPending ? "Assemblage…" : "Contrôler"}</Bouton>
        <Bouton variante="p" disabled={vide} onClick={() => setFenetre("exporter")}>Exporter</Bouton>
      </header>
      <div className="st-milieu">
        <div className="st-scene">
          <div className="st-duree"><b>{s1(total)}</b><span>{formatDe(total, !m.reglages.sortie.startsWith("h"))}</span></div>
          {vide ? <p className="st-note">Aucune vidéo prête. Rends une vidéo depuis « Plans », ou garde un rush pour le montage.</p>
            : <Ecran l={l} sousTitre={m.reglages.sous_titres !== "non" ? replique?.texte : undefined} />}
          <div className="st-commandes"><Bouton disabled={vide} onClick={l.basculer}>{l.joue ? "Pause" : "Lire"}</Bouton><Bouton disabled={vide} title="Coupe le plan sous le curseur en deux" onClick={() => modifier((x) => couper(x, l.t))}>Couper ici</Bouton></div>
        </div>
        <div className="st-cote">
          {plan && (
            <section aria-label="Plan choisi" className="st-plan-choisi">
              <h3>{plan.nom}</h3>
              <p className="st-note">De {s1(plan.debut_s)} à {s1(plan.fin_s || plan.duree_s)}, sur {s1(plan.duree_s)}.</p>
              <div className="flex flex-wrap items-center gap-2">
                <Bouton petit aria-label="Avancer le plan" disabled={m.plans[0].cle === plan.cle} onClick={() => modifier((x) => deplacer(x, plan.cle, x.plans.findIndex((p) => p.cle === plan.cle) - 1))}>← Plus tôt</Bouton>
                <Bouton petit aria-label="Reculer le plan" disabled={m.plans[m.plans.length - 1].cle === plan.cle} onClick={() => modifier((x) => deplacer(x, plan.cle, x.plans.findIndex((p) => p.cle === plan.cle) + 1))}>Plus tard →</Bouton>
                <Bouton petit onClick={() => modifier((x) => ({ ...x, plans: x.plans.map((p) => (p.cle === plan.cle ? { ...p, debut_s: 0, fin_s: p.duree_s } : p)) }))}>Plan entier</Bouton>
                <Bouton petit onClick={() => oter(plan)}>Retirer du montage</Bouton>
              </div>
              {m.plans[m.plans.length - 1].cle !== plan.cle && <div className="text-corps text-hermes-muted">Fondu vers le suivant <Nombre libelle="Fondu vers le plan suivant" valeur={plan.fondu_s} p={{ mini: 0, maxi: 2, genre: "decimal" }} className="w-16" onChange={(v) => v !== "" && modifier((x) => ({ ...x, plans: x.plans.map((p) => (p.cle === plan.cle ? { ...p, fondu_s: Math.max(0, Math.min(2, v)) } : p)) }))} /> s</div>}
            </section>
          )}
          {(version || controler.error) && (
            <section aria-label="Contrôle" role="status">
              <h3>Contrôle</h3>
              <Erreur texte={controler.error?.message} />
              {version && <>
                <p className="text-hermes-text">{s1(version.duree_s ?? 0)}{version.lufs != null ? `, son à ${version.lufs.toFixed(1)} LUFS, crête ${version.crete_dbtp?.toFixed(1)} dBTP` : ", sans son"}. {version.avertissements?.length ? "" : "Rien à signaler."}</p>
                {version.avertissements?.map((a) => <p key={a} className="text-corps text-hermes-muted">{a}</p>)}
                <video src={studioClient.apercuUrl(version.chemin!)} controls preload="metadata" className="max-h-72 w-full bg-black" />
              </>}
            </section>
          )}
          {!vide && <Propositions m={enregistre} onAppliquer={modifier} idees={idees.length} ouvrirBruitages={() => setFenetre("bruitage")} />}
          <Reglages m={m} changer={modifier} sons={listeSons} />
        </div>
      </div>

      <div className="st-frise">
        <div className="st-ligne graduations"><span /><div ref={frise} onPointerDown={viser}>{Array.from({ length: Math.floor(echelle / pas) + 1 }, (_, i) => <i key={i} style={{ left: pct(i * pas) }}>{i * pas} s</i>)}</div></div>
        <div className="st-ligne plans"><span>Plans</span><div onPointerDown={(e) => { if (e.target === e.currentTarget) viser(e); }}>
          {m.plans.map((p, i) => (
            <div key={p.cle} className={`st-clip ${choisi === p.cle ? "choisi" : ""}`} style={{ left: pct(departs[i]), width: pct(gardee(p)) }}
              onPointerDown={(e) => { setChoisi(p.cle); l.aller(Math.max(departs[i], Math.min(departs[i] + gardee(p) - 0.05, l.t))); manier(e, ordonner(p.cle)); }}>
              <span className="images" aria-hidden>{Array.from({ length: Math.max(1, Math.min(8, Math.round((gardee(p) / echelle) * 18))) }, (_, k) => <img key={k} src={studioClient.vignetteUrl(p.chemin)} alt="" draggable={false} loading="lazy" />)}</span>
              <button type="button" aria-pressed={choisi === p.cle} onClick={() => setChoisi(p.cle)}>{p.nom}, {s1(gardee(p))}</button>
              <u className="debut" aria-hidden onPointerDown={(e) => { setChoisi(p.cle); manier(e, (d, m0) => surPlan(p.cle, (x) => tirer(x, "debut", d))(d, m0)); }} />
              <u className="fin" aria-hidden onPointerDown={(e) => { setChoisi(p.cle); manier(e, (d, m0) => surPlan(p.cle, (x) => tirer(x, "fin", d))(d, m0)); }} />
              {p.fondu_s > 0 && i < m.plans.length - 1 && <em title={`Fondu de ${s1(p.fondu_s)}`} style={{ width: `${(p.fondu_s / Math.max(gardee(p), PLAN_MINI_S)) * 100}%` }} />}
            </div>
          ))}
        </div></div>
        <div className="st-ligne"><span>Voix</span><div>
          <Grains secondes={echelle} morceaux={m.voix && !m.repliques.length ? [{ de: 0, duree: total }] : m.repliques.map((r) => ({ de: instantDe(r, m.plans, departs), duree: r.duree_s }))} />
          {m.repliques.map((r) => (
            <div key={r.id} className="st-son voix" title={r.texte || nomCourt(r.chemin)} style={{ left: pct(instantDe(r, m.plans, departs)), width: pct(Math.max(0.6, r.duree_s)) }}
              onPointerDown={(e) => manier(e, (d, m0) => ({ ...m0, repliques: m0.repliques.map((x) => (x.id === r.id ? { ...x, debut_s: Math.max(0, Math.round((x.debut_s + d) * 100) / 100) } : x)) }))}>
              {r.texte || nomCourt(r.chemin)}<button type="button" aria-label={`Retirer la réplique ${r.texte || nomCourt(r.chemin)}`} onPointerDown={(e) => e.stopPropagation()} onClick={() => modifier((x) => ({ ...x, repliques: x.repliques.filter((y) => y.id !== r.id) }))}>×</button>
            </div>
          ))}
          {m.voix && !m.repliques.length && <div className="st-son voix fixe" style={{ left: 0, right: 0 }}>{nomCourt(m.voix)}</div>}
          {!m.repliques.length && !m.voix && <Bouton petit onClick={() => setFenetre("voix")}>Faire la voix off</Bouton>}
        </div></div>
        <div className="st-ligne"><span>Bruitages</span><div>
          <Grains secondes={echelle} morceaux={m.bruitages.map((b) => ({ de: b.debut_s, duree: b.duree_s ?? 1.2 }))} />
          {m.bruitages.map((b, i) => (
            <div key={`${b.chemin}-${i}`} className="st-son" title={nomCourt(b.chemin)} style={{ left: pct(b.debut_s), width: pct(Math.max(1, b.duree_s ?? 1.2)) }}
              onPointerDown={(e) => manier(e, (d, m0) => ({ ...m0, bruitages: m0.bruitages.map((x, k) => (k === i ? { ...x, debut_s: Math.max(0, Math.round((x.debut_s + d) * 100) / 100) } : x)) }))}>{nomCourt(b.chemin)}</div>
          ))}
          {!m.bruitages.length && <Bouton petit onClick={() => setFenetre("bruitage")}>Ajouter un bruitage</Bouton>}
        </div></div>
        <div className="st-ligne"><span>Musique</span><div>{m.ambiance ? <><Grains secondes={echelle} morceaux={[{ de: 0, duree: total }]} /><div className="st-son musique" style={{ left: 0, right: 0 }}>{nomCourt(m.ambiance)}</div></> : <small className="st-note">Aucune. Elle se choisit dans « Tous les réglages du montage ».</small>}</div></div>
        <div className="st-curseur-cadre" aria-hidden><span /><div><i style={{ left: pct(l.t) }} /></div></div>
        <p className="st-outils-frise">
          {(m.repliques.length > 0 || m.voix) && <Bouton petit onClick={() => setFenetre("voix")}>Refaire la voix</Bouton>}
          {m.bruitages.length > 0 && <Bouton petit onClick={() => setFenetre("bruitage")}>Bruitages…</Bouton>}
        </p>
      </div>

      {fenetre === "exporter" && <Exporter m={m} projet={projet} t={l.t} onFermer={() => setFenetre("")} onFini={() => void qc.invalidateQueries({ queryKey: ["studio", "outputs"] })} />}
      {fenetre === "comparer" && <Comparer versions={tableau.versions} onFermer={() => setFenetre("")} />}
      {fenetre === "voix" && (
        <Dialogue titre="Voix off" onFermer={() => setFenetre("")}>
          <Narration initiales={m.plans.map((p) => ({ id: p.cle, texte: tableau.plans.find((x) => x.id === p.cle)?.texte ?? "" })).filter((x) => x.texte)}
            onNarre={(r, lignes) => modifier((x) => poserNarration(x, r, lignes, x.plans.map((p) => p.cle)))} />
        </Dialogue>
      )}
      {fenetre === "bruitage" && (
        <Dialogue titre="Bruitages" onFermer={() => setFenetre("")}>
          <Bruitage ouvert poses={m.bruitages} setPoses={(f) => modifier((x) => ({ ...x, bruitages: f(x.bruitages) }))} instant={l.t} idees={idees} />
        </Dialogue>
      )}
    </section>
  );
}
