"use client";

/** Les services de la machine : un par ligne, son état, ses gestes.
 *
 *  Les mutations sont celles de l'ancien panneau (`useRuntimeServiceAction`,
 *  `useRuntimeServicesActionAll`) ; seul le message de résultat change. Le
 *  backend ne peut pas attendre sa propre mort : redémarrer ou arrêter le
 *  backend depuis cet écran répond `planned: true`, puis une minuterie
 *  systemd agit 2 s plus tard. L'écran le dit (« redémarrage planifié ») et
 *  ne traite ni cette réponse ni la coupure qui suit comme une erreur :
 *  l'écran « Hermes OS ne répond plus » prend le relais tout seul. */
import { useState } from "react";
import { Bouton, EnTete, Pt } from "@/components/braise";
import { useRuntimeServiceAction, useRuntimeServices, useRuntimeServicesActionAll } from "@/hooks/use-runtime-services";
import type { RuntimeServiceAction, RuntimeServiceDTO } from "@/services/runtime-services-client";
import { messageAction, perteDeTransport } from "./garde-logique";
import { pluriel } from "@/lib/noms";
import { roleService } from "./garde-noms";
import { Chargement, Erreur, Tableau, messageErreur } from "./garde-ui";

export function etatService(s: RuntimeServiceDTO): { libelle: string; vivant: boolean; defaut: boolean } {
  if (s.active_state === "active") return { libelle: "actif", vivant: true, defaut: false };
  if (s.active_state === "activating") return { libelle: "démarrage…", vivant: true, defaut: false };
  if (s.active_state === "deactivating") return { libelle: "arrêt…", vivant: false, defaut: false };
  if (s.active_state === "failed") return { libelle: "en échec", vivant: false, defaut: true };
  if (s.load_state === "not-found") return { libelle: "non installé", vivant: false, defaut: false };
  if (s.active_state === "inactive") return { libelle: "arrêté", vivant: false, defaut: false };
  return { libelle: "état inconnu", vivant: false, defaut: false };
}

const VERBE_TOUT: Record<RuntimeServiceAction, string> = { start: "Démarrage", restart: "Redémarrage", stop: "Arrêt" };

export function Disjoncteurs() {
  const { data, isLoading, isError, error } = useRuntimeServices();
  const une = useRuntimeServiceAction();
  const toutes = useRuntimeServicesActionAll();
  const [message, setMessage] = useState<{ texte: string; ton: "info" | "alarme" } | null>(null);

  const services = data?.services ?? [];
  const actifs = services.filter((s) => s.active).length;
  const occupe = une.isPending || toutes.isPending;

  const erreurTransport = (e: unknown, quoi: string) =>
    perteDeTransport(e)
      ? setMessage({ texte: `${quoi} : la connexion s'est coupée. Hermes OS redémarre probablement, cet écran reviendra tout seul.`, ton: "info" })
      : setMessage({ texte: `${quoi} : ${messageErreur(e)}`, ton: "alarme" });

  const lancerTout = (action: RuntimeServiceAction) => {
    setMessage(null);
    toutes.mutate(action, {
      onSuccess: (r) => {
        const ok = r.services.filter((s) => s.ok).length;
        const planifie = r.services.some((s) => s.planned);
        const echecs = r.services.filter((s) => !s.ok);
        setMessage({
          texte: `${VERBE_TOUT[action]} groupé : ${ok} sur ${pluriel(r.services.length, "service accepté", "services acceptés")}${planifie ? `. ${action === "stop" ? "Arrêt" : "Redémarrage"} du moteur planifié dans 2 s, cet écran reviendra tout seul` : ""}${echecs.length ? `. En échec : ${echecs.map((s) => `${s.label} (${s.error ?? "échec"})`).join(", ")}` : ""}.`,
          ton: echecs.length ? "alarme" : "info",
        });
      },
      onError: (e) => erreurTransport(e, `${VERBE_TOUT[action]} groupé`),
    });
  };
  const lancerUn = (s: RuntimeServiceDTO, action: RuntimeServiceAction) => {
    setMessage(null);
    une.mutate({ serviceId: s.id, action }, {
      onSuccess: (r) => setMessage({
        texte: messageAction({ ok: r.ok, planned: r.service.planned, label: r.service.label, error: r.service.error, action }),
        ton: r.ok ? "info" : "alarme",
      }),
      onError: (e) => erreurTransport(e, s.label),
    });
  };

  const ligne = (s: RuntimeServiceDTO) => <Ligne key={s.id} s={s} occupe={occupe} onAction={(a) => lancerUn(s, a)} />;
  const colonnes = ["Service", "État", "Gestes"];

  return (
    <section>
      <EnTete titre="Services" droite={data ? <span className="text-corps text-hermes-muted">{actifs} sur {pluriel(services.length, "actif")}</span> : null} />
      <div className="mt-3 flex flex-wrap gap-2">
        <Bouton disabled={occupe || services.length === 0} onClick={() => lancerTout("start")}>Démarrer tout</Bouton>
        <Bouton disabled={occupe || services.length === 0} onClick={() => lancerTout("restart")}>Redémarrer tout</Bouton>
        <Bouton variante="a" disabled={occupe || services.length === 0} onClick={() => lancerTout("stop")}>Arrêter tout</Bouton>
      </div>

      {message ? (
        <p role={message.ton === "alarme" ? "alert" : "status"} data-testid="resultat-service"
          className={`mt-3 text-corps ${message.ton === "alarme" ? "text-[var(--alarm)]" : "text-hermes-text-bright"}`}>{message.texte}</p>
      ) : null}

      {isLoading ? <Chargement quoi="Lecture des services" />
        : isError ? <Erreur quoi="Services illisibles" erreur={error} />
        : (
          <div className="garde-memes-colonnes mt-3" data-testid="disjoncteurs">
            <Tableau legende="Services de la machine" colonnes={colonnes}>{services.map(ligne)}</Tableau>
          </div>
        )}
    </section>
  );
}

function Ligne({ s, occupe, onAction }: { s: RuntimeServiceDTO; occupe: boolean; onAction: (a: RuntimeServiceAction) => void }) {
  const e = etatService(s);
  const transition = s.active_state === "activating" || s.active_state === "deactivating";
  const actions: { id: RuntimeServiceAction; label: string }[] = s.active
    ? [{ id: "restart", label: "Redémarrer" }, { id: "stop", label: "Arrêter" }]
    : [{ id: "start", label: "Démarrer" }];
  return (
    <tr data-service={s.id} title={`${s.unit}${s.main_pid ? ` · processus ${s.main_pid}` : ""}`}>
      <th scope="row">
        {s.label}
        <span className="block font-normal text-hermes-muted">{roleService(s.id)}</span>
        {s.error ? <span className="block break-words font-normal text-[var(--alarm)]">{s.error}</span> : null}
      </th>
      <td>
        <span className={`inline-flex items-center gap-2 ${e.vivant ? "text-[var(--ember)]" : e.defaut ? "text-[var(--alarm)]" : "text-hermes-muted"}`}>
          <Pt etat={e.vivant ? "v" : e.defaut ? "a" : undefined} /><span>{e.libelle}</span>
        </span>
      </td>
      <td>
        <span className="flex flex-wrap gap-2">
          {actions.map((a) => (
            <Bouton key={a.id} petit variante={a.id === "stop" ? "f" : undefined} disabled={occupe || transition || !s.controllable} onClick={() => onAction(a.id)}
              aria-label={`${a.label} ${s.label}`}>{a.label}</Bouton>
          ))}
        </span>
      </td>
    </tr>
  );
}
