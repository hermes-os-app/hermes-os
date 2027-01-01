"use client";
/** Relier un téléphone sans compte (`backend/mobile/liaison.py`) : un bouton ici, un QR à scanner dans l'application. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Bouton } from "@/components/braise";
import { pluriel } from "@/lib/noms";
import { mobileClient, type AppariementDTO, type EnvoiDTO, type LiaisonDTO } from "@/services/client";

import { messageErreur } from "./garde-ui";

const PRETE = new Set(["pret", "hors_ligne"]);

/** Ouvre la liaison au premier téléphone, attend qu'elle réponde, puis demande le code. */
export async function preparer(scopes: string[], attendre = (ms: number) => new Promise((r) => setTimeout(r, ms))): Promise<AppariementDTO> {
  let l = await mobileClient.liaison();
  if (!l.active || l.etat === "arret") l = await mobileClient.reglerLiaison(true);
  for (let i = 0; i < 40 && !PRETE.has(l.etat); i++) {
    if (l.etat === "erreur") throw new Error(`La liaison ne s'ouvre pas : ${l.erreur}.`);
    await attendre(1000);
    l = await mobileClient.liaison();
  }
  if (!PRETE.has(l.etat)) throw new Error("La liaison met trop de temps à s'ouvrir. Vérifie la connexion à Internet du PC, puis réessaie.");
  return mobileClient.pairing(scopes, true);
}

function phrase(l: LiaisonDTO | undefined): string {
  if (!l?.active) return "Sans compte ni réglage : le téléphone et ce PC se parlent directement, en chiffré. Quand le réseau l'empêche, un relais public d'iroh transmet sans pouvoir lire. Rien n'est ouvert avant ce premier clic.";
  if (l.etat === "erreur") return `La liaison ne s'ouvre pas : ${l.erreur}. Elle réessaie seule.`;
  if (l.etat === "hors_ligne") return "Liaison ouverte sur ton réseau seulement : ce PC n'a pas Internet.";
  if (l.etat !== "pret") return "La liaison s'ouvre…";
  return l.relies ? `Liaison ouverte, ${pluriel(l.relies, "téléphone connecté", "téléphones connectés")} en ce moment.` : "Liaison ouverte, aucun téléphone connecté en ce moment.";
}

export function RelierTelephone({ scopes, onCode }: { scopes: string[]; onCode: (c: AppariementDTO) => void }) {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["mobile-liaison"], queryFn: mobileClient.liaison, refetchInterval: 10_000 });
  const relire = () => void qc.invalidateQueries({ queryKey: ["mobile-liaison"] });
  const relier = useMutation({ mutationFn: (s: string[]) => preparer(s), onSuccess: onCode, onSettled: relire });
  const couper = useMutation({ mutationFn: () => mobileClient.reglerLiaison(false), onSettled: relire });
  return (
    <div data-testid="relier-telephone">
      <div className="mt-3 flex flex-wrap gap-2">
        <Bouton variante="p" disabled={!scopes.length || relier.isPending} onClick={() => relier.mutate(scopes)}>
          {relier.isPending ? "Ouverture de la liaison…" : "Relier mon téléphone"}
        </Bouton>
        <Bouton disabled={relier.isPending} onClick={() => relier.mutate(["foyer"])}>Inviter un proche</Bouton>
        {data?.active ? (
          <Bouton disabled={couper.isPending} onClick={() => {
            if (window.confirm("Couper la liaison ? Les téléphones reliés par QR ne joindront plus ce PC, jusqu'au prochain « Relier mon téléphone ».")) couper.mutate();
          }}>Couper la liaison</Bouton>
        ) : null}
      </div>
      <p className="mt-1 text-corps text-hermes-muted">{phrase(data)}</p>
      {relier.error || couper.error ? <p role="alert" className="mt-1 text-corps text-[var(--alarm)]">{messageErreur(relier.error ?? couper.error)}</p> : null}
    </div>
  );
}

/** Où en est le téléphone, et quoi faire s'il ne voit rien. Un seul QR : il installe l'application, ou la relie si elle est déjà là. */
export function EtapesDuQr({ envoi: depart }: { envoi?: EnvoiDTO }) {
  const { data: envoi = depart } = useQuery({ queryKey: ["mobile-envoi"], queryFn: mobileClient.envoi, refetchInterval: 2_000, enabled: !!depart?.ouvert });
  return (
    <div className="mt-2 text-corps text-hermes-text" data-testid="etapes-du-qr">
      {envoi?.ouvert ? (
        <ol className="list-decimal pl-5">
          <li>Vise ce QR avec l&apos;appareil photo du téléphone, connecté au même Wi-Fi que ce PC.</li>
          <li>La page qui s&apos;ouvre installe Hermes OS, puis le relie.</li>
        </ol>
      ) : (
        <p>Ouvre l&apos;application Hermes OS sur le téléphone et touche « Scanner le QR ».{" "}
          {envoi && !envoi.disponible ? "Son fichier d'installation n'est pas encore livré avec Hermes OS." : null}</p>
      )}
      <p className="mt-1 text-hermes-muted">Application déjà installée ? Le même QR marche dedans. Pas d&apos;appareil photo ? Touche « Taper le code ».</p>
      {envoi?.ouvert ? <p className="mt-1" role="status">{avancement(envoi)}</p> : null}
      {envoi?.ouvert && !envoi.pages && envoi.pare_feu ? (
        <p className="mt-1 text-hermes-muted">
          La page ne s&apos;ouvre pas sur le téléphone ? Le pare-feu de ce PC la bloque. Cette commande, une seule fois, laisse passer les appareils de ton réseau :{" "}
          <code className="b-mono break-all text-hermes-text">{envoi.pare_feu}</code>
        </p>
      ) : null}
    </div>
  );
}

function avancement(e: EnvoiDTO): string {
  if (e.recus) return "Application reçue par le téléphone. Reste à l'ouvrir, puis à toucher « Relier à mon PC ».";
  if (e.envois) return "L'application part vers le téléphone…";
  return e.pages ? "Le téléphone a ouvert la page." : "J'attends le téléphone…";
}
