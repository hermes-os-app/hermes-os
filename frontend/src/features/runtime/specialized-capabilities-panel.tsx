"use client";

import { useQuery } from "@tanstack/react-query";
import { Badge, Card } from "@/components/ui/card";
import { systemClient, type SpecializedCapabilityDTO } from "@/services/client";

/**
 * Les modèles spécialisés tels que le serveur les mesure (2026-09-26,
 * GET /system/specialized-model-capabilities) — la route existait sans
 * appelant. « Sur le disque, non câblé » est un état à part entière : un
 * modèle téléchargé qu'aucun chemin n'utilise n'est ni disponible ni absent.
 */
export const STATUT_CAPACITE: Record<SpecializedCapabilityDTO["status"], { label: string; variant: "success" | "info" | "warning" | "default" }> = {
  real: { label: "opérationnel", variant: "success" },
  compensated: { label: "compensé", variant: "info" },
  on_disk_not_wired: { label: "sur le disque, non câblé", variant: "warning" },
  declared_not_wired: { label: "déclaré, non câblé", variant: "warning" },
  not_available: { label: "absent", variant: "default" },
};

export const CATEGORIE_CAPACITE: Record<string, string> = {
  classification: "Classification (routage)",
  stt: "Transcription (STT)",
  tts: "Synthèse vocale (TTS)",
  vision: "Vision",
  embedding: "Embeddings",
  ocr: "OCR",
  reranker: "Reranker",
  vad: "Détection d'activité vocale",
  wakeword: "Mot de réveil",
};

export function SpecializedCapabilitiesPanel() {
  const query = useQuery({
    queryKey: ["system", "specialized-capabilities"],
    queryFn: systemClient.specializedCapabilities,
    staleTime: 15_000,
  });

  return (
    <Card title="Capacités spécialisées" subtitle="Mesurées côté serveur — un nom dans la config ne suffit pas" className="mb-4">
      {query.isPending && <div className="py-3 font-mono text-xs text-hermes-muted">Lecture des capacités…</div>}
      {query.isError && (
        <div className="py-3 font-mono text-xs text-hermes-alarm">
          Capacités indisponibles : {query.error instanceof Error ? query.error.message : "erreur"}
        </div>
      )}
      {query.data && (
        <div className="space-y-2">
          {query.data.map((c) => {
            const s = STATUT_CAPACITE[c.status] ?? STATUT_CAPACITE.not_available;
            return (
              <div key={c.category} className="border border-hermes-border/40 p-2.5 clip-corner-sm">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-petit text-hermes-text">{CATEGORIE_CAPACITE[c.category] ?? c.category}</span>
                  <Badge variant={s.variant}>{s.label}</Badge>
                </div>
                <div className="mt-0.5 font-mono text-mini text-hermes-sodium">
                  {c.provider}{c.compensated_by && ` · compensé par ${c.compensated_by}`}
                </div>
                <div className="mt-1 text-mini leading-relaxed text-hermes-muted">{c.detail}</div>
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}
