"use client";

import { useState, type PointerEvent } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { studioClient, type BoutCameraDTO, type DemandeCameraDTO, type MouvementCameraDTO } from "@/services/api/studio";
import { champ, Erreur, Nombre } from "./champs";
import { Dialogue } from "./dialogue";

/** Où commence et finit la phrase que la caméra pose dans la consigne : la remplacer, jamais l'empiler. */
const PHRASE = /(?:Camera: [^\n]*?\. )?<Video 1> is a grey-box previsualization:[^\n]*?mannequin shapes\.\n?/g;

/** La phrase de la caméra dans la consigne : en tête de la description H3 quand elle a ses sections, à la fin sinon. */
export function poserConsigneCamera(consigne: string, phrase: string): string {
  const nue = consigne.replace(PHRASE, "");
  const section = /detailed_description:[ \t]*\n?/;
  return section.test(nue) ? nue.replace(section, (m) => `${m.trimEnd()}\n${phrase}\n`) : [nue.trim(), phrase].filter(Boolean).join("\n");
}

const BOUTS: { cle: keyof BoutCameraDTO; titre: string; aide: string; mini: number; maxi: number; pas: number; unite: string }[] = [
  { cle: "distance", titre: "Distance", aide: "au personnage", mini: 0.6, maxi: 30, pas: 0.1, unite: "m" },
  { cle: "angle", titre: "Autour de lui", aide: "0 derrière, 90 à sa droite, 180 devant", mini: 0, maxi: 360, pas: 5, unite: "°" },
  { cle: "hauteur", titre: "Hauteur", aide: "de la caméra", mini: 0.1, maxi: 20, pas: 0.1, unite: "m" },
  { cle: "vise", titre: "Vise à", aide: "1,6 m : son visage", mini: 0, maxi: 4, pas: 0.05, unite: "m" },
];

interface Scene { x: number; y: number; vers_x: number; vers_y: number }

/** Le lieu vu d'en haut : on y clique pour dire d'où part le personnage, puis où il va. */
function Dessus({ demande, scene, setScene }: { demande: DemandeCameraDTO; scene: Scene; setScene: (s: Scene) => void }) {
  const [centre, setCentre] = useState<{ x: number; y: number } | null>(null);
  const [cote, setCote] = useState(40);
  const [pose, setPose] = useState<"depart" | "arrivee">("depart");
  const d = { ...demande, vue: "dessus" as const, cote, ...(centre ? { centre_x: centre.x, centre_y: centre.y } : {}) };
  // Déplacer le personnage ne change pas la photo du lieu : seul le cadre la redemande.
  const { data, error, isFetching } = useQuery({
    queryKey: ["studio", "plateau", demande.lieu, cote, centre], queryFn: () => studioClient.apercuCamera(d), staleTime: Infinity, placeholderData: (x) => x,
  });
  const pret = data?.success && data.vues?.[0];
  const c = data?.cote ?? cote, cx = data?.centre_x ?? 0, cy = data?.centre_y ?? 0;
  const px = (x: number, y: number) => ({ left: `${50 + ((x - cx) / c) * 100}%`, top: `${50 - ((y - cy) / c) * 100}%` });
  const viser = (e: PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const x = Math.round((cx + ((e.clientX - r.left) / r.width - 0.5) * c) * 10) / 10, y = Math.round((cy - ((e.clientY - r.top) / r.height - 0.5) * c) * 10) / 10;
    setScene(pose === "depart" ? { ...scene, x, y, vers_x: x + scene.vers_x - scene.x, vers_y: y + scene.vers_y - scene.y } : { ...scene, vers_x: x, vers_y: y });
  };
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Bouton petit variante={pose === "depart" ? "p" : undefined} aria-pressed={pose === "depart"} onClick={() => setPose("depart")}>Il part d&apos;ici</Bouton>
        <Bouton petit variante={pose === "arrivee" ? "p" : undefined} aria-pressed={pose === "arrivee"} onClick={() => setPose("arrivee")}>Il va là</Bouton>
        <span className="flex-1" />
        <Bouton petit aria-label="Voir plus large" onClick={() => setCote((x) => Math.min(600, x * 1.6))}>−</Bouton>
        <Bouton petit aria-label="Voir de plus près" onClick={() => setCote((x) => Math.max(4, x / 1.6))}>+</Bouton>
        <Bouton petit onClick={() => setCentre({ x: scene.x, y: scene.y })}>Recentrer</Bouton>
      </div>
      <div className="st-dessus" onPointerDown={viser} role="application" aria-label="Le lieu vu d'en haut">
        {pret ? <img src={data.vues![0]} alt="" draggable={false} /> : <p>{isFetching ? "Blender photographie le lieu…" : "Pas d'image"}</p>}
        <i className="part" style={px(scene.x, scene.y)} title="Départ" />
        <i className="va" style={px(scene.vers_x, scene.vers_y)} title="Arrivée" />
      </div>
      <Erreur texte={data && !data.success ? data.error : (error as Error | null)?.message} />
    </div>
  );
}

/**
 * La caméra d'un plan, montrée à H3 plutôt que décrite (méthode du 2026-12-11) : un mouvement, un lieu, un personnage qui
 * marche ; Blender en fait une vidéo grise à la durée exacte du plan, qui devient sa vidéo de référence.
 */
export function CameraBlender({ projet, secondes, largeur, hauteur, onChoisir, onFermer }: {
  projet: string; secondes: number; largeur: number; hauteur: number; onChoisir: (chemin: string, consigne: string) => void; onFermer: () => void;
}) {
  const { data: catalogue, error } = useQuery({ queryKey: ["studio", "camera", projet], queryFn: () => studioClient.camera(projet) });
  const [lieu, setLieu] = useState<string | null>(null);
  const [id, setId] = useState("dos");
  const [reglage, setReglage] = useState<Partial<MouvementCameraDTO>>({});
  const [focale, setFocale] = useState(28);
  const [scene, setScene] = useState<Scene>({ x: 0, y: 0, vers_x: 0, vers_y: 5 });
  const base = catalogue?.mouvements.find((m) => m.id === id);
  const m = base ? { ...base, ...reglage } : undefined;
  // Le premier lieu du projet d'abord : sur Orphée, on ne travaille pas sur un plateau nu.
  const choisi = lieu ?? catalogue?.lieux.find((l) => l.projet === projet)?.chemin ?? "";
  const demande: DemandeCameraDTO | null = m ? {
    lieu: choisi, projet, mouvement: id, depart: m.depart, arrivee: m.arrivee, suivre: m.suivre, focale, secondes, largeur, hauteur, personnages: [scene],
  } : null;
  const apercu = useMutation({ mutationFn: () => studioClient.apercuCamera(demande!) });
  const film = useMutation({ mutationFn: () => studioClient.rendreCamera(demande!) });
  const bout = (cle: "depart" | "arrivee", x: Partial<BoutCameraDTO>) => setReglage((r) => ({ ...r, [cle]: { ...m![cle], ...x } }));
  const distance = Math.hypot(scene.vers_x - scene.x, scene.vers_y - scene.y);
  const constats = film.data?.success ? film.data : apercu.data;

  return (
    <Dialogue titre="Guider la caméra" large onFermer={onFermer} pied={<>
      <Bouton disabled={!demande || apercu.isPending} onClick={() => apercu.mutate()}>{apercu.isPending ? "Un instant…" : "Voir le début, le milieu et la fin"}</Bouton>
      <Bouton variante={film.data?.chemin ? undefined : "p"} disabled={!demande || film.isPending} onClick={() => film.mutate()}>{film.isPending ? "Blender filme…" : film.data?.chemin ? "Filmer à nouveau" : "Filmer le mouvement"}</Bouton>
      {film.data?.success && film.data.chemin && <Bouton variante="p" onClick={() => onChoisir(film.data!.chemin!, film.data!.consigne ?? "")}>Utiliser pour ce plan</Bouton>}
    </>}>
      <Erreur texte={(error as Error | null)?.message} />
      {catalogue && !catalogue.disponible && <Erreur texte="Blender est introuvable sur l'ordinateur." />}
      {m && catalogue?.disponible && (
        <div className="st-camera">
          <div className="space-y-3">
            <label className="st-label">Lieu
              <select aria-label="Lieu" value={choisi} onChange={(e) => setLieu(e.target.value)} className={`${champ} w-full`}>
                <option value="">Plateau nu</option>
                {catalogue.lieux.map((l) => <option key={l.chemin} value={l.chemin}>{l.nom}{l.projet && l.projet !== projet ? ` (${l.projet})` : ""}</option>)}
              </select>
            </label>
            <Dessus demande={demande!} scene={scene} setScene={setScene} />
            <p className="text-corps text-hermes-muted">{distance < 0.1 ? "Il reste sur place." : `Il avance de ${distance.toFixed(1).replace(".", ",")} m en ${secondes.toFixed(0)} s.`}</p>
          </div>
          <div className="space-y-3">
            <div className="st-choix" role="radiogroup" aria-label="Mouvement">
              {catalogue.mouvements.map((x) => (
                <button key={x.id} type="button" role="radio" aria-checked={x.id === id} onClick={() => { setId(x.id); setReglage({}); }}>{x.titre}</button>
              ))}
            </div>
            <table className="st-bouts">
              <thead><tr><th /><th>Au début</th><th>À la fin</th></tr></thead>
              <tbody>
                {BOUTS.map((b) => (
                  <tr key={b.cle}><th scope="row">{b.titre}<small>{b.aide}</small></th>
                    {(["depart", "arrivee"] as const).map((c) => (
                      <td key={c}><input type="range" aria-label={`${b.titre} ${c === "depart" ? "au début" : "à la fin"}`} min={b.mini} max={b.maxi} step={b.pas} value={m[c][b.cle]}
                        onChange={(e) => bout(c, { [b.cle]: Number(e.target.value) })} /><output>{String(m[c][b.cle]).replace(".", ",")} {b.unite}</output></td>
                    ))}</tr>
                ))}
              </tbody>
            </table>
            <div className="flex flex-wrap items-center gap-4 text-corps text-hermes-text">
              <label className="flex items-center gap-2"><input type="checkbox" checked={m.suivre} onChange={(e) => setReglage((r) => ({ ...r, suivre: e.target.checked }))} />La caméra avance avec lui</label>
              <span className="flex items-center gap-2">Focale<Nombre libelle="Focale" valeur={focale} p={{ mini: 12, maxi: 200, genre: "entier" }} className="w-16" onChange={(x) => x !== "" && setFocale(x)} />mm</span>
            </div>
            {constats?.avis?.map((a) => <p key={a} role="note" className="text-corps text-hermes-gold">{a[0].toUpperCase() + a.slice(1)}.</p>)}
            <Erreur texte={[apercu, film].map((x) => (x.data && !x.data.success ? x.data.error : x.error?.message)).filter(Boolean)[0]} />
            {apercu.data?.vues && !film.data?.chemin && (
              <div className="st-reperes">{apercu.data.vues.map((u, i) => <figure key={u.slice(-40)}><img src={u} alt="" /><figcaption>{["Début", "Milieu", "Fin"][i]}</figcaption></figure>)}</div>
            )}
            {film.data?.success && film.data.chemin && (
              <video src={studioClient.fichierUrl(film.data.chemin)} controls autoPlay loop muted className="max-h-[380px] w-full bg-black" />
            )}
          </div>
        </div>
      )}
    </Dialogue>
  );
}
