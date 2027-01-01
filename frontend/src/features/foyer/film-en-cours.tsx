"use client";

import { useQuery } from "@tanstack/react-query";
import { GrainsPart } from "@/components/braise/grains-part";
import { useStudioNight } from "@/hooks/use-api";
import { useCockpitStore } from "@/hooks/use-store";
import { studioClient } from "@/services/client";
import { ilYA } from "@/lib/temps";
import s from "@/components/braise/scene.module.css";

/** Le film sur lequel tu travailles, en tête de ce qui se reprend (B5, 2026-12-23). En décembre : aucune mission, sept
 *  tours de chat, et le Studio tous les jours, dont le Foyer ne disait rien.
 *
 *  Le film en cours est celui du dernier rendu rangé dans un projet : aucune case à cocher à tenir à jour. */
export function FilmEnCours() {
  const setActiveView = useCockpitStore((x) => x.setActiveView);
  const { data: file } = useStudioNight();
  const rushes = useQuery({
    queryKey: ["studio", "derniers-rendus"], queryFn: () => studioClient.outputs("", "", 24), staleTime: 60_000, retry: false,
  });
  // Même clé que l'écran du Studio : une seule lecture pour les deux.
  const nuit = useQuery({ queryKey: ["studio", "nuit-resumee"], queryFn: () => studioClient.nuitResumee(), staleTime: 300_000, retry: false });
  const dernier = rushes.data?.fichiers.find((f) => f.projet && (f.genre === "video" || f.genre === "image"));
  const projet = (dernier?.projet ?? "").replace(/-/g, " ");
  const plans = file?.rapport?.plans ?? [];
  const finis = plans.filter((p) => !["en_attente", "en_cours"].includes(p.etat)).length;
  const enCours = plans.find((p) => p.etat === "en_cours");
  const rendu = file?.en_cours && plans.length ? `Rendu ${Math.min(finis + 1, plans.length)} sur ${plans.length}${enCours ? ` : ${enCours.identifiant.replace(/_/g, " ")}` : ""}` : null;

  return (
    <div data-ligne="Film en cours">
      <div className={`${s.li} ${s.film}`} data-ton={rendu ? "vif" : undefined}>
        {dernier ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={studioClient.vignetteUrl(dernier.absolu)} alt="" loading="lazy" decoding="async" />
        ) : <span data-vide />}
        <div className="min-w-0">
          <p>{projet || "Aucun film commencé"}</p>
          <small>{rendu ?? (dernier ? `Studio, dernier rendu ${ilYA(dernier.modifie)}` : rushes.isLoading ? "Lecture…" : rushes.isError || rushes.data?.error ? "Studio illisible" : "Ton dernier projet s'affichera ici.")}</small>
          {rendu ? <GrainsPart part={finis / plans.length} nom="Avancement de la file" texte={rendu} /> : null}
        </div>
        <button className={s.lien} aria-label={projet ? `Reprendre ${projet} dans le Studio` : "Ouvrir le Studio"} onClick={() => setActiveView("studio")}>{projet ? "Reprendre" : "Ouvrir"}</button>
      </div>
      {nuit.data?.texte ? <p className={`${s.note} mt-2`} data-nuit>Depuis hier soir. {nuit.data.texte}</p> : null}
    </div>
  );
}
