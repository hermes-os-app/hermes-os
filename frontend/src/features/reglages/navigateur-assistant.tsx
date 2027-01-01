"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Segment } from "@/components/braise";
import { applicationsClient, type NavigateurDTO } from "@/services/api/applications";

const CLE = ["navigateur-assistant"];
type Mode = "garde" | "neuf" | "cache";

/** Le navigateur de l'assistant (2026-12-24). Se connecter à un site se fait ici, par l'opérateur, dans la fenêtre de l'assistant :
 *  aucun mot de passe ne passe par la conversation. */
export function NavigateurAssistant() {
  const cache = useQueryClient();
  const { data, isError } = useQuery({ queryKey: CLE, queryFn: applicationsClient.navigateur, refetchInterval: false });
  const regler = useMutation({
    mutationFn: (m: Mode) => applicationsClient.reglerNavigateur({ visible: m !== "cache", garder: m === "garde" }),
    onSuccess: (d: NavigateurDTO) => cache.setQueryData(CLE, d),
  });
  const ouvrir = useMutation({ mutationFn: applicationsClient.ouvrirNavigateur });
  if (isError) return <p className="text-petit text-hermes-muted">Hermes OS ne répond pas.</p>;
  const mode: Mode = !data?.visible ? "cache" : data.garder ? "garde" : "neuf";
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <Segment<Mode> label="Navigateur de l'assistant" valeur={mode} onChange={(m) => regler.mutate(m)}
          options={[{ id: "garde", label: "Visible, connexions gardées" }, { id: "neuf", label: "Visible, neuf à chaque fois" }, { id: "cache", label: "Caché" }]} />
        {mode === "garde" && <Bouton petit disabled={ouvrir.isPending} onClick={() => ouvrir.mutate()}>Ouvrir pour me connecter</Bouton>}
      </div>
      {(regler.isError || ouvrir.isError) && <p role="alert" className="text-petit text-hermes-red">{((regler.error ?? ouvrir.error) as Error).message}</p>}
      {ouvrir.isSuccess && <p className="text-petit text-hermes-muted">Fenêtre ouverte. L&apos;assistant pourra agir sur les comptes où tu te connectes là.</p>}
    </div>
  );
}
