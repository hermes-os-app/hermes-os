"use client";

import { useEffect, useRef, useState } from "react";
import { useLoadedModels, usePuissance, useResourcePouls, useSystemHealth } from "@/hooks/use-api";
import { usePreferences } from "@/hooks/use-preferences";
import { useCockpitStore } from "@/hooks/use-store";
import { navGroupForView, RACCOURCIS } from "@/components/nav-model";
import { Points } from "@/components/braise/points";
import { prechargerVue } from "@/components/vues";
import { usePouls } from "@/hooks/use-pouls";
import { libelleCouverture, recenserSante } from "@/lib/cockpit/etats";
import { nomModele } from "@/lib/noms";
import { ExpliqueMoi } from "@/features/aide/explique-moi";
import type { PuissanceDTO } from "@/services/client";

const GIO = 1024 ** 3;
const PUISSANCE_MAX_W = 250;
/** Au-delà de 230 W la carte est dans sa zone rouge (les deux derniers segments). */
const SEGMENTS = 25;

/** Barre du haut, en terminal : où l'on est, la recherche, l'état de la machine, sur une seule ligne de 40 px.
 *
 *  2026-12-25 : titre et onglets tenaient deux lignes, 104 px sur les lieux à onglets. Les onglets disent déjà où l'on
 *  est : ils remplacent le titre, qui ne reste écrit que là où il n'y a pas d'onglet.
 *
 *  Les onglets sont ici et seulement ici : la barre de gauche ne porte que les lieux. Chaque onglet est une vraie vue,
 *  il passe par l'URL, et « Précédent » y revient. */
export function InstrumentBar({ onOpenPalette }: { onOpenPalette: () => void }) {
  const { activeView, setActiveView } = useCockpitStore();
  const mode = usePreferences((p) => p.mode);
  const lieu = navGroupForView(activeView);
  const avecOnglets = !!lieu && lieu.items.length > 1;
  const detail = RACCOURCIS.find((r) => r.vue === activeView && r.onglet === null)?.label;

  return (
    <header className="b-haut">
      <h1 className={avecOnglets && !detail ? "sr-only" : "b-titre"}>
        {detail && lieu ? (
          <button className="b-fil" onClick={() => setActiveView(lieu.defaultView)}>{lieu.label}</button>
        ) : detail ? null : (lieu?.label ?? "Hermes OS")}
        {detail ? <span className="b-fil-detail">{detail}</span> : null}
      </h1>
      {avecOnglets && (
        <nav className="b-l2" aria-label={`Onglets de ${lieu.label}`}>
          {lieu.items.map((item) => (
            <button key={item.id} onClick={() => setActiveView(item.id)} onPointerEnter={() => prechargerVue(item.id)}
              aria-current={item.id === activeView ? "page" : undefined} className={item.id === activeView ? "on" : ""}>
              {item.label}
            </button>
          ))}
        </nav>
      )}
      <button className="b-rech" onClick={onOpenPalette} aria-label="Chercher ou lancer une action (Ctrl K)" title="Ctrl K ou /">
        <b aria-hidden="true">/</b> <span>Chercher</span>
      </button>
      {mode === "complet" ? <EtatMachine /> : null}
      <ExpliqueMoi />
    </header>
  );
}

/** Mémoire de la carte, mémoire vive, température, puissance : quatre valeurs, un bloc, un détail au clic. */
function EtatMachine() {
  const [ouvert, setOuvert] = useState(false);
  const bloc = useRef<HTMLDivElement>(null);
  const pouls = usePouls();
  const puissance = usePuissance();
  const { data: res } = useResourcePouls();
  const total = res?.gpu?.vram_total_bytes ? res.gpu.vram_total_bytes / GIO : null;
  const ramTotal = res?.ram?.total_bytes ? res.ram.total_bytes / GIO : null;
  const vram = pouls.vram.at(-1) ?? null;
  const ram = pouls.ram.at(-1) ?? null;
  const bord = res?.gpu?.temperature_celsius ?? null;
  const jonction = res?.gpu?.temperature_hotspot_celsius ?? null;

  useEffect(() => {
    if (!ouvert) return;
    const dehors = (e: PointerEvent) => { if (!bloc.current?.contains(e.target as Node)) setOuvert(false); };
    const echap = (e: KeyboardEvent) => { if (e.key === "Escape") setOuvert(false); };
    window.addEventListener("pointerdown", dehors);
    window.addEventListener("keydown", echap);
    return () => { window.removeEventListener("pointerdown", dehors); window.removeEventListener("keydown", echap); };
  }, [ouvert]);

  return (
    <div className="b-machine-hote" ref={bloc}>
      <button className="b-machine" onClick={() => setOuvert((o) => !o)} aria-expanded={ouvert} aria-controls="b-machine-detail"
        aria-label="État de la machine : ouvrir le détail">
        <Pouls etiquette="VRAM" valeur={vram} total={total} releves={pouls.vram} max={total ?? 16} />
        <Pouls etiquette="RAM" valeur={ram} total={ramTotal} releves={pouls.ram} max={ramTotal ?? 31} />
        <TemperatureGpu bord={bord} jonction={jonction} releves={pouls.temperature} />
        <span className="b-pouls">
          <span className="b-etiquette">Watts</span>
          <Points releves={pouls.puissance} max={PUISSANCE_MAX_W} />
          <b>{pouls.watts === null ? <span className="text-hermes-dim">––</span> : Math.round(pouls.watts)}</b>
        </span>
      </button>
      {ouvert ? (
        <DetailMachine vram={pouls.vram} ram={pouls.ram} total={total} ramTotal={ramTotal} bord={bord} jonction={jonction}
          puissance={<JaugePuissance donnees={puissance.data} erreur={puissance.isError} watts={pouls.watts} pic={pouls.pic} />}
          fermer={() => setOuvert(false)} />
      ) : null}
    </div>
  );
}

function DetailMachine({ vram, ram, total, ramTotal, bord, jonction, puissance, fermer }: {
  vram: number[]; ram: number[]; total: number | null; ramTotal: number | null; bord: number | null; jonction: number | null;
  puissance: React.ReactNode; fermer: () => void;
}) {
  const { data: charges } = useLoadedModels();
  const { data: sante } = useSystemHealth();
  const setActiveView = useCockpitStore((s) => s.setActiveView);
  const couverture = recenserSante(sante?.subsystems);
  const aller = (vue: string) => { fermer(); setActiveView(vue); };
  return (
    <div id="b-machine-detail" className="b-machine-detail" role="region" aria-label="Détail de la machine">
      <Courbe titre="Mémoire de la carte" releves={vram} total={total} />
      <Courbe titre="Mémoire vive" releves={ram} total={ramTotal} />
      <dl>
        <dt>Modèles chargés</dt>
        <dd>
          {charges?.models?.length
            ? charges.models.map((m) => <span key={m.name} title={m.name}>{nomModele(m.name)}</span>)
            : charges?.success === false ? "Lecture impossible" : "Aucun, la carte est libre"}
        </dd>
        <dt>Température</dt>
        <dd>{bord === null ? "Non mesurée" : `${Math.round(bord)} °C${jonction !== null ? `, point chaud ${Math.round(jonction)} °C` : ""}`}</dd>
        <dt>Services</dt>
        <dd>{couverture ? libelleCouverture(couverture) : "Lecture…"}</dd>
      </dl>
      {puissance}
      <div className="flex gap-2">
        <button className="b-bouton s" onClick={() => aller("system")}>Voir les services</button>
        <button className="b-bouton s" onClick={() => aller("models")}>Voir les modèles</button>
      </div>
    </div>
  );
}

function Courbe({ titre, releves, total }: { titre: string; releves: number[]; total: number | null }) {
  const v = releves.at(-1) ?? null;
  return (
    <div className="b-courbe">
      <span>{titre}</span>
      <b>{v === null ? "non mesurée" : `${v.toFixed(1).replace(".", ",")} Gio${total ? ` sur ${Math.round(total)}` : ""}`}</b>
      <Points releves={releves} max={total ?? 16} pas={4} />
    </div>
  );
}

/** La température du GPU reste en haut sur tous les onglets (demande du
 *  2026-10-23). `null` veut dire « non mesurée », jamais « froide ». Le seuil
 *  d'alerte suit le bord de la puce ; la jonction (ce qui gouverne
 *  l'étranglement) est donnée au survol, mesurée à part. */
export function TemperatureGpu({ bord, jonction, releves = [] }: { bord: number | null; jonction: number | null; releves?: number[] }) {
  const teinte = bord === null ? "var(--hermes-dim)" : bord >= 90 ? "var(--alarm)" : bord >= 85 ? "var(--hot)" : "var(--hermes-text-bright)";
  const titre = bord === null
    ? "Température du GPU non mesurée"
    : jonction !== null ? `GPU ${Math.round(bord)} °C au bord, ${Math.round(jonction)} °C à la jonction` : `GPU ${Math.round(bord)} °C`;
  return (
    <span className="b-pouls" title={titre} data-testid="temperature-gpu">
      <span className="b-etiquette">GPU</span>
      <Points releves={releves} max={100} />
      <b style={{ color: teinte }}>
        {bord === null ? "––" : <>{Math.round(bord)}<small> °C</small></>}
      </b>
    </span>
  );
}

function Pouls({ etiquette, valeur, total, releves, max }: {
  etiquette: string; valeur: number | null; total: number | null; releves: number[]; max: number;
}) {
  return (
    <span className="b-pouls">
      <span className="b-etiquette">{etiquette}</span>
      <Points releves={releves} max={max} />
      <b>
        {valeur === null ? <span className="text-hermes-dim">––</span> : valeur.toFixed(1).replace(".", ",")}
        {total !== null ? <small>/{Math.round(total)}</small> : null}
      </b>
    </span>
  );
}

/** 25 segments de 10 W, 0 → 250 W. Ce que la machine mesure, jamais plus :
 *  la somme des composants lus, marquée « partielle » (pas de wattmètre à la
 *  prise ici — aucun total n'est affiché comme tel). */
export function JaugePuissance({ donnees, erreur, watts, pic }: {
  donnees: PuissanceDTO | undefined; erreur: boolean; watts: number | null; pic: number | null;
}) {
  const details = donnees
    ? [
        ...donnees.composants.map((c) =>
          c.statut === "mesure"
            ? `${c.composant.toUpperCase()} : ${c.watts} W mesurés — ${c.portee ?? ""}`
            : `${c.composant.toUpperCase()} : ${c.statut === "en_attente" ? "en attente" : "non mesuré"} — ${c.raison ?? ""}`),
        donnees.avertissement,
        pic !== null ? `Pic relevé depuis l'ouverture de cette fenêtre (1 h max) : ${Math.round(pic)} W` : "",
      ].filter(Boolean).join("\n")
    : erreur ? "Puissance illisible : Hermes OS ne répond pas" : "Lecture de la puissance…";
  const segments = Array.from({ length: SEGMENTS }, (_, i) => {
    const on = watts !== null && i * 10 < watts;
    const rouge = i >= SEGMENTS - 2;
    return <i key={i} className={`${on ? "on" : ""} ${on && i >= 15 ? "h2" : ""} ${rouge ? "zr" : ""}`} />;
  });
  return (
    <div className="b-watt" title={details} data-testid="indicateur-puissance">
      <div className="tete">
        {/* Le périmètre vient de la mesure : « GPU » tant que seule la puce graphique est lue, jamais « PC ». */}
        <span className="b-etiquette">{watts === null ? "Puissance" : `${donnees?.perimetre ?? "GPU"} mesuré`}</span>
        <b>
          {watts === null
            ? <span className="text-hermes-dim">{erreur ? "illisible" : donnees ? "non mesurée" : "lecture…"}</span>
            : <>{Math.round(watts)}<small> W{donnees && !donnees.total_pc_mesure ? " partiel" : ""}</small></>}
        </b>
      </div>
      <div className="b-seg25">
        {segments}
        {pic !== null ? <b className="pic" style={{ left: `calc(${Math.min(pic / PUISSANCE_MAX_W, 1) * 100}% - 1px)` }} /> : null}
      </div>
      <div className="reg"><span>0</span><span>50</span><span>100</span><span>150</span><span>200</span><span style={{ color: "var(--alarm)" }}>250 W</span></div>
    </div>
  );
}
