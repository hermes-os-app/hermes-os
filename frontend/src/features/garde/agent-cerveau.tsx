"use client";

/** Ce que Hermes Agent porte, section repliée : sessions (lire, renommer,
 *  brancher), outils (activer un toolset), bots, délégation, décisions
 *  d'écriture et boucles d'outils repérées. Ce sont les gestes de l'ancien
 *  Cerveau, conservés : Brancher et renommer demandent à l'agent d'écrire dans
 *  son propre état — Hermes OS n'y touche pas ; activer un toolset écrit la
 *  configuration de l'agent, et l'effet porte sur les missions. */
import { useState } from "react";
import { Bouton, Segment } from "@/components/braise";
import {
  useAgentBoucles, useAgentPermissions, useAgentVue, useBasculerToolset, useBrancherSession,
  useHistoriqueSession, useRenommerSession,
} from "@/hooks/use-api";
import type { AgentListeDTO } from "@/services/client";
import { nomModele, pluriel } from "@/lib/noms";
import { Chargement, Erreur, KV, Puce, Replie, Tableau, Vide, quand } from "./garde-ui";

type Vue = "sessions" | "outils" | "bots" | "delegation" | "permissions" | "boucles";

function Indisponible({ erreur }: { erreur: string | null }) {
  return <p className="py-2 text-corps text-[var(--hot)]">L&apos;agent n&apos;a pas répondu : {erreur ?? "cause inconnue"}. Rien n&apos;est mesuré tant que la panne dure.</p>;
}

export function Cerveau() {
  const vue = useAgentVue();
  const [onglet, setOnglet] = useState<Vue>("sessions");
  const d = vue.data;
  return (
      <Replie titre="Conversations et outils de l'agent">
        <div className="mb-3 overflow-x-auto">
          <Segment<Vue> label="Ce que l'agent porte" valeur={onglet} onChange={setOnglet} options={[
            { id: "sessions", label: "Conversations" }, { id: "outils", label: "Outils" }, { id: "bots", label: "Profils" },
            { id: "delegation", label: "Sous-agents" }, { id: "permissions", label: "Écritures" }, { id: "boucles", label: "Répétitions" },
          ]} />
        </div>
        {onglet === "permissions" ? <Permissions /> : onglet === "boucles" ? <Boucles />
          : vue.isPending ? <Chargement quoi="Lecture de l'agent, environ 6 secondes" />
          : d?.en_cours ? <Chargement quoi="L'agent démarre, ses données arrivent" />
          : vue.isError ? <Erreur quoi="Agent illisible" erreur={vue.error} />
          : !d ? null : onglet === "sessions" ? <Sessions liste={d.sessions} />
          : onglet === "outils" ? <Outils liste={d.toolsets} />
          : onglet === "bots" ? <Bots liste={d.profils} />
          : <Delegation etat={d.delegation} />}
      </Replie>
  );
}

function Sessions({ liste }: { liste: AgentListeDTO<import("@/services/client").AgentSessionDTO> }) {
  const brancher = useBrancherSession();
  const renommer = useRenommerSession();
  const [ouverte, setOuverte] = useState<{ cle: string; titre: string } | null>(null);
  const r = brancher.data;
  return (
    <div data-testid="cerveau-sessions">
      <p className="mb-2 text-corps text-hermes-muted">{pluriel(liste.total, "conversation")}{liste.tronque ? " affichées, et il en reste" : ""}. « Continuer à part » en fait une copie que tu peux reprendre sans toucher à l&apos;originale.</p>
      {r ? <p role="status" className={`mb-2 text-corps ${r.applique ? "text-[var(--ok)]" : "text-[var(--hot)]"}`}>
        {r.applique ? `Copie créée : ${r.titre}, ${pluriel(r.messages ?? 0, "message repris", "messages repris")}.` : `Refusé par l'agent : ${r.erreur}`}</p> : null}
      {brancher.isError ? <Erreur quoi="La demande n'a pas abouti" erreur={brancher.error} /> : null}
      {renommer.data && !renommer.data.applique ? <p className="b-mono mb-2 text-petit text-[var(--hot)]">Renommage refusé : {renommer.data.erreur}</p> : null}
      {ouverte ? <Historique cle={ouverte.cle} titre={ouverte.titre} onFermer={() => setOuverte(null)} /> : null}
      {!liste.disponible ? <Indisponible erreur={liste.erreur} /> : liste.elements.length === 0 ? <Vide>Aucune conversation.</Vide> : (
        <ul className="max-h-[480px] overflow-y-auto">
          {liste.elements.map((s) => (
            <li key={s.id} className="border-t border-[var(--line)] py-3 first:border-t-0" title={`${s.source} · ${s.id}`}>
              <p className="text-lu font-medium text-hermes-text-bright">{s.title || "Sans titre"}</p>
              <p className="line-clamp-2 text-corps text-hermes-muted">{s.preview}</p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <span className="mr-auto text-petit text-hermes-muted">{quand(s.started_at)}, {pluriel(s.message_count, "message")}</span>
                <Bouton petit variante="f" aria-label={`Lire la conversation ${s.title || s.id}`} onClick={() => setOuverte({ cle: s.id, titre: s.title })}>Lire</Bouton>
                <Bouton petit variante="f" disabled={renommer.isPending} aria-label={`Renommer la conversation ${s.title || s.id}`} onClick={() => {
                  const t = window.prompt("Nouveau titre de la conversation", s.title || "");
                  if (t && t.trim()) renommer.mutate({ cle: s.id, titre: t.trim() });
                }}>Renommer</Bouton>
                <Bouton petit variante="f" disabled={brancher.isPending} aria-label={`Continuer à part ${s.title || s.id}`}
                  onClick={() => brancher.mutate({ cle: s.id, titre: `Suite de ${s.title || s.id}` })}>Continuer à part</Bouton>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const QUI: Record<string, string> = { user: "Toi", assistant: "L'agent", tool: "Outil", system: "Consigne" };

function Historique({ cle, titre, onFermer }: { cle: string; titre: string; onFermer: () => void }) {
  const h = useHistoriqueSession(cle);
  const [deplie, setDeplie] = useState<number | null>(null);
  return (
    <div className="mb-3 border border-[var(--line-2)]">
      <div className="flex items-center justify-between gap-3 border-b border-[var(--line)] px-3 py-2">
        <b className="truncate text-lu font-medium text-hermes-text-bright">{titre || cle}</b>
        <Bouton petit variante="f" onClick={onFermer} aria-label="Fermer la conversation">Fermer</Bouton>
      </div>
      {h.isLoading ? <Chargement quoi="Lecture de la conversation" /> : h.isError ? <Erreur quoi="Conversation illisible" erreur={h.error} />
        : !h.data?.disponible ? <Indisponible erreur={h.data?.erreur ?? null} /> : !h.data.elements.length ? <Vide>Aucun message.</Vide> : (
          <div className="max-h-[360px] divide-y divide-[var(--line)] overflow-y-auto">
            {h.data.elements.map((m, i) => (
              <div key={`${m.row_id ?? "tool"}-${i}`} className="px-3 py-2">
                <div className="flex items-baseline gap-2"><b className="text-corps font-medium text-hermes-text-bright">{QUI[m.role] ?? m.role}</b>{m.name ? <span className="text-petit text-hermes-muted">{m.name}</span> : null}
                  {m.timestamp ? <span className="text-petit text-hermes-muted">{quand(m.timestamp)}</span> : null}</div>
                {m.text ? <div className="mt-1 whitespace-pre-wrap break-words text-corps text-hermes-text">{m.text}</div>
                  : m.args ? <div className="b-mono mt-1 break-all text-petit text-hermes-muted">{JSON.stringify(m.args).slice(0, 400)}</div> : null}
                {m.reasoning ? <button type="button" className="garde-lien" aria-expanded={deplie === i} onClick={() => setDeplie(deplie === i ? null : i)}>{deplie === i ? "Masquer" : "Voir"} le raisonnement</button> : null}
                {deplie === i && m.reasoning ? <div className="mt-1 whitespace-pre-wrap border-l-2 border-[var(--line-2)] pl-3 text-corps text-hermes-muted">{m.reasoning}</div> : null}
              </div>
            ))}
          </div>
        )}
    </div>
  );
}

function Outils({ liste }: { liste: AgentListeDTO<import("@/services/client").AgentToolsetDTO> }) {
  const basculer = useBasculerToolset();
  const actifs = liste.elements.filter((t) => t.enabled).length;
  return (
    <div data-testid="cerveau-outils">
      <p className="mb-2 text-corps text-hermes-muted">{actifs} sur {pluriel(liste.elements.length, "actif")}. Un changement vaut pour toutes les missions de l&apos;agent.</p>
      {basculer.data && !basculer.data.applique ? <p role="alert" className="mb-2 text-corps text-[var(--hot)]">Refusé : {basculer.data.erreur}</p> : null}
      {basculer.isError ? <Erreur quoi="Changement impossible" erreur={basculer.error} /> : null}
      {!liste.disponible ? <Indisponible erreur={liste.erreur} /> : liste.elements.length === 0 ? <Vide>Aucun outil.</Vide> : (
        <div className="garde-services max-h-[480px] overflow-y-auto">
          {liste.elements.map((t) => (
            <div key={t.name} className="garde-service !flex-nowrap">
              <p title={t.description}><b>{t.name}</b><small>{t.description || pluriel(t.tool_count, "outil")}</small></p>
              <button type="button" role="switch" aria-checked={t.enabled} disabled={basculer.isPending} onClick={() => basculer.mutate({ nom: t.name, actif: !t.enabled })}
                aria-label={`${t.name} : ${t.enabled ? "désactiver" : "activer"}`} className="garde-bascule"><i aria-hidden /></button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Bots({ liste }: { liste: AgentListeDTO<import("@/services/client").AgentProfileDTO> }) {
  if (!liste.disponible) return <Indisponible erreur={liste.erreur} />;
  if (liste.elements.length === 0) return <Vide>Aucun profil.</Vide>;
  return (
    <Tableau legende="Profils de l'agent" colonnes={["Profil", "Modèle", { t: "Compétences", n: true }]}>
      {liste.elements.map((p) => (
        <tr key={p.name}>
          <th scope="row">{p.display_name || p.name}{p.is_default ? <span className="ml-2"><Puce ton="v">par défaut</Puce></span> : null}
            <span className="block font-normal text-hermes-muted">{p.description || "Sans description"}</span></th>
          <td title={`${p.model} · ${p.provider}`}>{nomModele(p.model)}</td>
          <td className="n" data-mot="compétences">{p.skill_count}</td>
        </tr>
      ))}
    </Tableau>
  );
}

function Delegation({ etat }: { etat: import("@/services/client").AgentDelegationDTO }) {
  if (!etat.disponible) return <Indisponible erreur={etat.erreur} />;
  return (
    <div className="max-w-[460px]">
      <KV k="Sous-agents en cours" v={etat.actifs.length || "aucun"} />
      <KV k="En pause" v={etat.en_pause === null ? "non mesuré" : etat.en_pause ? "oui" : "non"} />
      <KV k="Niveaux autorisés" v={etat.profondeur_max ?? "non mesuré"} />
      <KV k="Sous-agents par niveau" v={etat.enfants_max ?? "non mesuré"} />
      <p className="mt-3 text-corps text-hermes-muted">Seul l&apos;agent lance un sous-agent.</p>
    </div>
  );
}

const ISSUES: Record<string, { texte: string; ton?: "ok" | "a" | "v" }> = {
  accordee: { texte: "accordée", ton: "ok" }, refusee_hors_workspace: { texte: "hors du projet", ton: "a" },
  refusee_protege: { texte: "fichier protégé", ton: "a" }, sans_option: { texte: "sans réponse", ton: "v" },
};

function Permissions() {
  const p = useAgentPermissions();
  if (p.isLoading) return <Chargement quoi="Lecture des décisions" />;
  if (p.isError || !p.data) return <Erreur quoi="Décisions illisibles" erreur={p.error} />;
  return (
    <div>
      {p.data.total > 0 ? <p className="mb-2 text-corps text-hermes-text">{pluriel(p.data.refus, "écriture refusée", "écritures refusées")} sur {p.data.total}.</p> : null}
      <p className="mb-2 text-corps text-hermes-muted">Un refus ne prouve pas que rien n&apos;a été écrit : l&apos;agent peut réessayer par son terminal.</p>
      {p.data.elements.length === 0 ? <Vide>Aucune décision d&apos;écriture.</Vide> : (
        <div className="max-h-[420px] overflow-y-auto">
          <Tableau legende="Décisions d'écriture" colonnes={["Fichier", "Décision", "Quand"]}>
            {p.data.elements.map((d, i) => {
              const l = ISSUES[d.issue] ?? { texte: d.issue.replace(/_/g, " "), ton: "v" as const };
              return (
                <tr key={`${d.quand}-${i}`}>
                  <th scope="row"><span className="break-all">{d.chemin}</span><span className="block font-normal text-hermes-muted">{d.detail}</span></th>
                  <td><Puce ton={l.ton}>{l.texte}</Puce></td>
                  <td className="whitespace-nowrap">{quand(d.quand)}</td>
                </tr>
              );
            })}
          </Tableau>
        </div>
      )}
    </div>
  );
}

const MOTIFS: Record<string, string> = { repetition: "même appel répété", alternance: "deux appels en alternance", echecs_identiques: "même échec répété" };

function Boucles() {
  const b = useAgentBoucles();
  if (b.isLoading) return <Chargement quoi="Lecture des répétitions" />;
  if (b.isError) return <Erreur quoi="Répétitions illisibles" erreur={b.error} />;
  const alertes = b.data?.alertes ?? [];
  return (
    <div>
      <p className="mb-2 text-corps text-hermes-muted">Quand l&apos;agent tourne en rond. Rien n&apos;a été interrompu.</p>
      {alertes.length === 0 ? <Vide>Aucune répétition repérée.</Vide> : (
        <div className="max-h-[360px] overflow-y-auto">
          <Tableau legende="Répétitions repérées" colonnes={["Outils", "Ce qui se répète", { t: "Fois", n: true }, "Quand"]}>
            {alertes.map((a, i) => (
              <tr key={`${a.a}-${i}`} title={`conversation ${a.session || "inconnue"}`}>
                <th scope="row">{a.outils.join(" puis ")}<span className="line-clamp-2 font-normal text-hermes-muted">{a.apercu}</span></th>
                <td>{MOTIFS[a.motif] ?? a.motif}</td>
                <td className="n" data-mot="fois">{a.nombre}</td>
                <td className="whitespace-nowrap">{quand(a.a)}</td>
              </tr>
            ))}
          </Tableau>
        </div>
      )}
    </div>
  );
}
