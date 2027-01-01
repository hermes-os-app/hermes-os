"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bouton, Segment } from "@/components/braise";
import { usePreferences, type Mode } from "@/hooks/use-preferences";
import { useCockpitStore } from "@/hooks/use-store";
import { messageErreur } from "@/features/garde/garde-ui";
import { installationClient } from "@/services/client";
import { Avancement, CLE_INSTALLATION, go, useInstallation } from "./etat-installation";
import { Identite } from "./identite";
import { PropositionModeles } from "./proposition-modeles";

/** Le premier lancement après le `.exe` : choisir, suivre, puis trois essais. Aussi après une première installation depuis un dépôt cloné, jamais sur une copie qui a déjà servi.
 *  Il s'efface quand tout est prêt et que l'utilisateur l'a refermé ; l'état complet reste dans la Garde. */

const CHOIX = [
  ["base", "Commencer léger", "Un petit modèle pour discuter, sans carte graphique. Le reste se choisit ensuite"],
  ["essentiel", "Essentiel", "Dialogue, Atelier, mémoire, lecture de documents"],
  ["complet", "Complet", "En plus : voix, images comprises, Obsidian, Graphify"],
  ["studio", "Avec Studio", "En plus : créer des images (carte NVIDIA, ou Radeon RX 6000 et plus)"],
] as const;

const ESSAIS = [
  ["conversation", "Pose une question", "« Explique-moi ce que tu sais faire. »"],
  ["factory", "Fais construire quelque chose", "« Une page web avec un minuteur. »"],
  ["memoire", "Regarde ce qu'il retient", "Dis-lui un fait dans Dialogue, puis retrouve-le ici."],
] as const;

export function AccueilInstallation() {
  const qc = useQueryClient();
  const { data: v } = useInstallation();
  const { mode, regler } = usePreferences();
  const ouvrir = useCockpitStore((s) => s.setActiveView);
  const choisir = useMutation({ mutationFn: (lot: string) => installationClient.lot(lot), onSuccess: (d) => qc.setQueryData(CLE_INSTALLATION, d) });
  const fermer = useMutation({ mutationFn: installationClient.accueilVu, onSuccess: () => qc.invalidateQueries({ queryKey: CLE_INSTALLATION }) });
  if (!v?.accueil || (v.accueil_vu && !v.courant)) return null;
  // « Essentiel » promettait l'Atelier à un PC sans carte graphique, qui ne peut pas avoir le modèle qu'il demande (Ubuntu neuf, 2027-01-01).
  const sansAtelier = v.elements.find((e) => e.id === "agent")?.etat === "impossible";
  // Tant que la file avance, une attente se règle d'elle-même : Whisper s'affichait « à régler » pendant que la voix qui l'essaie arrivait.
  const aRegler = v.elements.filter((e) => e.etat === "echec" || (e.etat === "attente" && !v.courant));
  return (
    <section aria-label="Bienvenue dans Hermes OS" data-testid="accueil-installation" className="mb-6 rounded-2xl border border-[color-mix(in_srgb,var(--hot)_45%,transparent)] p-5">
      <h2 className="text-titre font-medium text-hermes-text-bright">{v.pret ? "Hermes OS est prêt" : v.lot === "base" && !v.courant ? "Dialogue répond déjà" : v.lot || v.courant ? "Hermes OS s'installe" : "Que veux-tu installer ?"}</h2>
      {!v.lot && !v.courant ? <p className="mt-1 text-corps text-hermes-muted">L&apos;assistant privé qui agit, et prouve ce qu&apos;il a fait.</p> : null}
      {!v.pret && <Identite v={v} />}
      {!v.pret && (
        <div className="mt-3 flex flex-wrap items-center gap-3 text-corps text-hermes-muted">
          <span>Affichage</span>
          <Segment<Mode> label="Affichage" valeur={mode} onChange={(m) => regler({ mode: m })} options={[{ id: "simple", label: "Simple" }, { id: "complet", label: "Complet" }]} />
          <span>{mode === "simple" ? "Les réglages de la machine sont repliés. Tu peux changer quand tu veux." : "Tout est montré, modèles et mesures compris."}</span>
        </div>
      )}
      {v.courant && <div className="mt-3"><Avancement v={v} /><p className="mt-1 text-corps text-hermes-muted">Tu peux déjà te servir du reste. Si tu fermes le PC, ça reprendra.</p></div>}
      {!v.lot && !v.courant && (
        <>
          <ul className="mt-3 grid gap-3 sm:grid-cols-2">
            {CHOIX.filter(([id]) => id !== "studio" || v.elements.find((e) => e.id === "studio")?.etat !== "impossible").map(([id, nom, contenu]) => (
              <li key={id} className="rounded-xl border border-[var(--line)] p-3">
                <p className="text-lu font-medium text-hermes-text-bright">{nom}</p>
                <p className="mt-1 text-corps text-hermes-muted">{id === "essentiel" && sansAtelier ? "Dialogue, mémoire, lecture de documents. L'Atelier demande une carte graphique" : contenu}. {go(v.lots[id].octets) || "Rien"} à télécharger.</p>
                <div className="mt-2"><Bouton petit variante={id === "base" ? "p" : undefined} disabled={choisir.isPending} onClick={() => choisir.mutate(id)}>{id === "base" ? "Commencer" : `Installer ${nom.toLowerCase()}`}</Bouton></div>
              </li>
            ))}
          </ul>
          <details className="mt-3 text-corps text-hermes-muted">
            <summary>Licences acceptées en installant</summary>
            <ul className="mt-1">{v.elements.filter((e) => e.licence && !e.condition && e.etat !== "impossible").map((e) => (
              <li key={e.id}>{e.nom} : {e.lien ? <a className="underline" href={e.lien} target="_blank" rel="noreferrer">{e.licence}</a> : e.licence}</li>))}
            </ul>
          </details>
        </>
      )}
      {v.lot === "base" && <PropositionModeles v={v} />}
      {aRegler.length > 0 && (
        <div className="mt-3">
          {aRegler.slice(0, 3).map((e) => <p key={e.id} className="text-corps text-[var(--hot)]">{e.nom} : {e.detail}</p>)}
          <Bouton petit onClick={() => ouvrir("system", "installation")}>Régler</Bouton>
        </div>
      )}
      {v.pret && (
        <ol className="mt-3 grid gap-3 sm:grid-cols-3">
          {ESSAIS.map(([vue, titre, exemple]) => (
            <li key={vue} className="rounded-xl border border-[var(--line)] p-3">
              <p className="text-lu text-hermes-text-bright">{titre}</p>
              <p className="mt-1 text-corps text-hermes-muted">{exemple}</p>
              <div className="mt-2"><Bouton petit onClick={() => ouvrir(vue)}>Essayer</Bouton></div>
            </li>
          ))}
        </ol>
      )}
      {(v.pret || v.lot === "base" || aRegler.length > 0) && !v.courant && <div className="mt-3"><Bouton petit variante="f" onClick={() => fermer.mutate()} disabled={fermer.isPending}>Ne plus afficher</Bouton></div>}
      {(choisir.isError || fermer.isError) && <p role="alert" className="mt-2 text-corps text-[var(--alarm)]">{messageErreur(choisir.error ?? fermer.error)}</p>}
    </section>
  );
}
