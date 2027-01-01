"use client";

/** La porte « terminal isolé » de la frontière : le terminal de l'agent n'a
 *  aucune route directe vers Internet, il passe par un proxy qui ne laisse
 *  sortir que les domaines de la liste blanche. Courte exprès : un domaine
 *  autorisé reste un canal de sortie. Chaque requête, autorisée ou refusée,
 *  est journalisée. Mutations reprises à l'identique de l'ancien
 *  `SortieReseau` (ajout/retrait de domaine, ports, purge des caches). */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { sortieReseauClient } from "@/services/sortie-reseau-client";
import { pluriel } from "@/lib/noms";
import { CLASSE_CHAMP, Replie, messageErreur } from "./garde-ui";

export function PorteTerminal() {
  const qc = useQueryClient();
  const [saisie, setSaisie] = useState("");
  const [sessionPort, setSessionPort] = useState("");
  const [portSaisi, setPortSaisi] = useState("");
  const etat = useQuery({ queryKey: ["sortie-reseau"], queryFn: sortieReseauClient.lire, refetchInterval: 15_000 });
  const journal = useQuery({ queryKey: ["sortie-reseau", "journal"], queryFn: () => sortieReseauClient.journal(30), refetchInterval: 10_000 });
  const terminaux = useQuery({ queryKey: ["sortie-reseau", "terminaux"], queryFn: sortieReseauClient.terminaux, refetchInterval: 20_000 });
  const caches = useQuery({ queryKey: ["sortie-reseau", "caches"], queryFn: sortieReseauClient.caches });
  const ports = useQuery({ queryKey: ["sortie-reseau", "ports"], queryFn: sortieReseauClient.ports, refetchInterval: 20_000 });
  const relire = () => { void qc.invalidateQueries({ queryKey: ["sortie-reseau"] }); };
  const ajouter = useMutation({ mutationFn: () => sortieReseauClient.ajouter(saisie.trim()), onSuccess: () => { setSaisie(""); relire(); } });
  const retirer = useMutation({ mutationFn: sortieReseauClient.retirer, onSuccess: relire });
  const exposer = useMutation({
    mutationFn: () => sortieReseauClient.exposerPort(sessionPort || (terminaux.data?.terminaux[0]?.session ?? ""), Number(portSaisi)),
    onSuccess: () => { setPortSaisi(""); relire(); },
  });
  const retirerPort = useMutation({ mutationFn: sortieReseauClient.retirerPort, onSuccess: relire });
  const purger = useMutation({ mutationFn: sortieReseauClient.purgerCaches, onSuccess: relire });

  const d = etat.data;
  const requetes = journal.data?.requetes ?? [];
  const vivants = terminaux.data?.terminaux ?? [];
  const sansSession = vivants.filter((t) => !t.vivant).length;

  return (
    <div data-testid="sortie-etat-bloc">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <b className="text-lu font-medium text-hermes-text-bright" data-testid="sortie-etat">
          {etat.isError ? "État illisible" : !d ? "Vérification…" : d.etat.pret ? "Proxy prêt" : "Proxy indisponible"}
        </b>
        <span className="text-corps text-hermes-muted">
          {etat.isError ? messageErreur(etat.error)
            : d && !d.etat.pret ? "le terminal reste sans réseau tant que le proxy ne tourne pas"
            : requetes.length === 0 ? "aucune requête récente" : pluriel(requetes.length, "requête récente", "requêtes récentes")}
        </span>
      </div>
      {terminaux.data && !terminaux.data.demon ? (
        <p role="alert" className="mt-1.5 text-corps text-[var(--alarm)]" data-testid="demon-docker">
          Docker ne répond pas : le terminal isolé de l&apos;agent est fermé.
        </p>
      ) : null}

      <h4 className="mt-3 text-corps font-medium text-hermes-text-bright">Sites autorisés</h4>
      <ul className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-corps text-hermes-text" data-testid="sortie-domaines">
        {(d?.ajoutes ?? []).map((dom) => (
          <li key={dom} className="flex items-center gap-1 text-hermes-text-bright">
            {dom}
            <button type="button" onClick={() => retirer.mutate(dom)} aria-label={`Retirer ${dom}`} title={`Retirer ${dom}`} className="w-8 text-lu text-hermes-muted hover:text-[var(--alarm)] max-[899px]:w-11">×</button>
          </li>
        ))}
        {(d?.livres ?? []).map((dom) => <li key={dom} className="text-hermes-muted">{dom}</li>)}
      </ul>

      <form className="mt-2 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (saisie.trim()) ajouter.mutate(); }}>
        <input value={saisie} onChange={(e) => setSaisie(e.target.value)} placeholder="docs.exemple.org ou *.exemple.org"
          aria-label="Site à autoriser" className={`${CLASSE_CHAMP} min-w-[180px] flex-1`} />
        <Bouton type="submit" disabled={!saisie.trim() || ajouter.isPending}>Autoriser</Bouton>
      </form>
      {ajouter.error ? <p role="alert" className="mt-1 text-corps text-[var(--alarm)]">{messageErreur(ajouter.error)}</p> : null}

      <Replie titre="Terminaux, ports ouverts et dernières requêtes"
        resume={`${pluriel(vivants.length, "terminal", "terminaux")}, ${pluriel((ports.data?.ports ?? []).length, "port")}`}>
        <div data-testid="sortie-terminaux" className="text-corps text-hermes-text">
          {terminaux.data ? pluriel(vivants.length, "terminal ouvert", "terminaux ouverts") : "Terminaux non lus"}
          {vivants.length > 0 ? (
            <span>
              {" : "}{Math.round(terminaux.data!.memoire_utilisee_totale_octets / 2 ** 20)} Mo utilisés
              {sansSession > 0 ? `, ${sansSession} sans session (fermés bientôt)` : ""}
            </span>
          ) : null}
        </div>

        <div className="mt-3" data-testid="sortie-ports">
          <p className="text-corps text-hermes-muted">
            Ouvre ici un serveur lancé dans le terminal isolé. Il doit écouter sur 0.0.0.0 ; seule cette machine y accède.
          </p>
          <div className="mt-1.5 flex flex-wrap gap-2">
            <select value={sessionPort} onChange={(e) => setSessionPort(e.target.value)} aria-label="Terminal" className={`${CLASSE_CHAMP} min-w-[180px] flex-1`}>
              {vivants.map((t) => <option key={t.id} value={t.session}>{t.nom}</option>)}
            </select>
            <input value={portSaisi} onChange={(e) => setPortSaisi(e.target.value.replace(/\D/g, ""))} placeholder="5173" inputMode="numeric"
              aria-label="Port" className={`${CLASSE_CHAMP} w-24`} />
            <Bouton disabled={!portSaisi || vivants.length === 0 || exposer.isPending} onClick={() => exposer.mutate()}>Ouvrir</Bouton>
          </div>
          {exposer.error ? <p role="alert" className="mt-1 text-corps text-[var(--alarm)]">{messageErreur(exposer.error)}</p> : null}
          <div className="mt-1.5 flex flex-wrap gap-3 text-corps">
            {(ports.data?.ports ?? []).map((p) => (
              <span key={`${p.session}-${p.port}`} className="flex items-center gap-1 text-hermes-text">
                <a href={p.url} target="_blank" rel="noreferrer" className="hover:text-[var(--ember)]">{p.url}</a>
                <button type="button" onClick={() => retirerPort.mutate(p)} aria-label={`Fermer ${p.port}`} className="w-8 text-lu text-hermes-muted max-[899px]:w-11 hover:text-[var(--alarm)]">×</button>
              </span>
            ))}
          </div>
        </div>

        <h4 className="mb-1 mt-4 text-corps font-medium text-hermes-text-bright">Dernières requêtes</h4>
        <div className="max-h-56 overflow-y-auto text-corps" data-testid="sortie-journal">
          {[...requetes].reverse().map((r, i) => (
            <div key={`${r.t}-${i}`} className={r.decision === "refus" ? "text-[var(--alarm)]" : "text-hermes-muted"}>
              {r.t.slice(11, 16)} {r.decision === "refus" ? "refusé" : "passé"} : {r.hote}:{r.port}{r.raison ? `, ${r.raison}` : ""}
            </div>
          ))}
          {requetes.length === 0 ? <p className="text-hermes-muted">Aucune requête.</p> : null}
        </div>
        <h4 className="mb-1 mt-4 text-corps font-medium text-hermes-text-bright">Paquets gardés en réserve</h4>
        <div className="flex flex-wrap items-center gap-3 text-corps text-hermes-muted">
          {(caches.data?.caches ?? []).map((c) => `${c.nom.replace("hermes-os-cache-", "")} ${c.existe ? c.taille || "non mesuré" : "vide"}`).join(", ") || "Non lus"}
          <Bouton petit variante="f" disabled={purger.isPending} onClick={() => purger.mutate()}>Vider la réserve</Bouton>
        </div>
        {purger.data && purger.data.restants.length > 0 ? (
          <p className="mt-1 text-corps text-[var(--hot)]">Encore utilisés par un terminal ouvert : {purger.data.restants.join(", ")}</p>
        ) : null}
      </Replie>
    </div>
  );
}
