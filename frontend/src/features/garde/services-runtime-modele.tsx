"use client";

/** Les modèles : ce qui est chargé (voix de Jarvis comprise), puis, replié, le catalogue llama.cpp, le KV réglable par modèle
 *  (« Appliquer »), ce qui est résident, le binaire servi, le keep alive et
 *  les refus de bail. Même source que l'ancien `ModelRuntimePanel`
 *  (/system/model-runtime, /system/models, /system/execution-leases) et
 *  mêmes mutations (`KvOverrideControl`, `useUnloadModel`).
 *
 *  Une seule vérité par chose : pas de jauge VRAM/RAM (déjà dans la barre du
 *  haut), pas de « meilleur modèle ». « non mesuré » plutôt qu'un zéro. */
import { useQuery } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { useLoadedModels, useUnloadModel } from "@/hooks/use-api";
import { systemClient } from "@/services/client";
import { KvOverrideControl } from "@/features/runtime/model-runtime-panel";
import { nomModele, pluriel } from "@/lib/noms";
import { nomRole } from "@/features/atelier/noms";
import { Chargement, Erreur, KV, Replie, gio } from "./garde-ui";
import { etiquetteContexte, premiereLigne, refusDeBail, type EtatDesBaux, type RuntimePayload, validerBaux, validerRuntime } from "./garde-runtime";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

async function lire<T>(chemin: string, valider: (v: unknown) => v is T, nom: string): Promise<T> {
  const r = await fetch(`${API_BASE}${chemin}`);
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
  const v: unknown = await r.json();
  if (!valider(v)) throw new Error(`${nom} : réponse invalide`);
  return v;
}

export function RuntimeModele() {
  const runtime = useQuery<RuntimePayload>({
    queryKey: ["system", "model-runtime"], queryFn: () => lire("/system/model-runtime", validerRuntime, "Moteur des modèles"),
    staleTime: 5_000, refetchInterval: 10_000, retry: false,
  });
  const baux = useQuery<EtatDesBaux>({
    queryKey: ["system", "execution-leases"], queryFn: () => lire("/system/execution-leases", validerBaux, "Baux"),
    staleTime: 2_000, refetchInterval: 5_000, retry: false,
  });
  // Le réglage de raisonnement n'est pas une propriété du processus llama-server
  // (il voyage par requête) : c'est le rôle de config/models.yaml qui le porte.
  const modeles = useQuery({ queryKey: ["system", "models"], queryFn: () => systemClient.models(), staleTime: 30_000 });
  const charges = useLoadedModels();
  const decharger = useUnloadModel();

  const d = runtime.data;
  const roleDe = (tag: string) => modeles.data?.roles?.find((r) => r.model === tag);
  const refus = refusDeBail(baux.data);
  const nBauxActifs = baux.data?.actifs.length ?? 0;
  /* Une seule règle pour « chargé » (audit A20) : la route qui interroge les trois serveurs. Le détail technique du port
     principal s'y ajoute quand il existe. */
  const presents = charges.data?.success ? charges.data.models : [];
  const detailDe = (nom: string) => d?.loaded_models.find((m) => m.name === nom);

  return (
    <div className="min-w-0" data-testid="runtime-modele">
      {charges.isPending ? <Chargement quoi="Lecture des modèles chargés" />
        : charges.isError || !charges.data?.success ? <Erreur quoi="Modèles chargés illisibles" erreur={charges.error ?? "le serveur de modèles ne répond pas"} />
        : presents.length === 0 ? <p className="text-corps text-hermes-text">Aucun modèle chargé sur la carte.</p>
        : (
          <ul data-testid="residents">
            {presents.map((m) => {
              const t = detailDe(m.name), role = roleDe(m.name);
              return (
                <li key={m.name} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-[var(--line)] py-2.5 first:border-t-0">
                  <span className="min-w-0 flex-1" title={m.name}>
                    <b className="block text-lu font-medium text-hermes-text-bright">{nomModele(m.name)}</b>
                    <span className="text-corps text-hermes-muted"
                      title={t ? [t.backend, t.device, t.ctk || t.ctv ? `KV ${t.ctk ?? "?"}/${t.ctv ?? "?"}` : "", t.flash_attn ? `FA ${t.flash_attn}` : "", t.slots !== undefined ? `${t.slots} slots` : "", t.load_time_s != null ? `chargé en ${t.load_time_s.toFixed(1)} s` : "", role?.reasoning_budget_tokens != null ? `budget ${role.reasoning_budget_tokens}` : ""].filter(Boolean).join(" · ") : undefined}>
                      {m.size_vram_bytes ? `${gio(m.size_vram_bytes)} sur la carte` : "place non mesurée"}{t?.context_length ? `, fenêtre de ${etiquetteContexte(t.context_length)}` : ""}
                    </span>
                  </span>
                  <Bouton petit variante="a" disabled={decharger.isPending} onClick={() => decharger.mutate(m.name)} aria-label={`Décharger ${nomModele(m.name)}`}>Décharger</Bouton>
                </li>
              );
            })}
          </ul>
        )}
      {decharger.isError ? <p role="alert" className="py-1 text-corps text-[var(--alarm)]">Le modèle n&apos;a pas pu être déchargé.</p> : null}

      {runtime.isPending ? <Chargement quoi="Lecture du moteur" />
        : runtime.isError ? <Erreur quoi="Moteur des modèles indisponible" erreur={runtime.error} /> : d ? (
          <div className="mt-2">
            <KV k="Travaux sur la carte" v={baux.data ? (nBauxActifs ? String(nBauxActifs) : "aucun") : "non lus"} terne={nBauxActifs === 0} />
            <KV k="Refusés faute de place" v={baux.isError ? "illisible" : refus.length === 0 ? "aucun" : `${refus.length}, dont ${refus[0]}`} terne={refus.length === 0} titre={refus.join("\n")} />
            <KV k="Un modèle inutilisé reste" v={d.keep_alive} />
            <KV k="Moteur" v={d.llamacpp ? `llama.cpp ${premiereLigne(d.llamacpp.version)} · ${d.llamacpp.gpu_backend.toUpperCase()}` : "non mesuré"} titre={d.llamacpp?.version ?? undefined} />
          </div>
        ) : null}

      <Replie titre="Régler la mémoire de chaque modèle" resume={modeles.data ? pluriel(modeles.data.models.length, "modèle") : ""}>
        <div data-testid="catalogue-llamacpp">
          {modeles.isError ? <Erreur quoi="Modèles illisibles" erreur={modeles.error} /> : modeles.isPending ? <Chargement quoi="Lecture des modèles" /> : null}
          {(modeles.data?.models ?? []).map((m) => (
            <div key={m.tag} className="border-t border-[var(--line)] py-3 first:border-t-0">
              <b className="block text-corps font-medium text-hermes-text-bright" title={m.tag}>{nomModele(m.tag)}</b>
              <p className="text-corps text-hermes-muted" title={`KV ${m.kv_applied.ctk}/${m.kv_applied.ctv}, mesuré en ${m.kv_default.ctk}/${m.kv_default.ctv}`}>
                {m.roles.length ? m.roles.map(nomRole).join(", ") : "Aucun rôle"}. Fenêtre de {etiquetteContexte(m.context_max)}{m.vram_gb != null ? `, ${m.vram_gb.toFixed(1).replace(".", ",")} Gio` : ""}.
              </p>
              <KvOverrideControl tag={m.tag} />
            </div>
          ))}
        </div>
      </Replie>
    </div>
  );
}
