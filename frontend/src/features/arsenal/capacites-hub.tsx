"use client";

/** Le détail d'une compétence du catalogue et la demande d'installation, sous l'autorité d'Aegis. */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { useSkillDetail } from "@/hooks/use-api";
import { skillsClient, type ResultatInstallation, type StatutInstallation } from "@/services/client";
import { Etat, messageErreur, type Ton } from "./capacites-pieces";

/** `connu: false` n'est pas une panne : le catalogue ignore ce nom. */
export function DetailDuHub({ nom }: { nom: string }) {
  const { data, isLoading, isError } = useSkillDetail(nom);
  if (isLoading) return <p className="text-petit text-hermes-muted">Lecture…</p>;
  if (isError || !data) return <p className="text-petit text-hermes-muted">Le détail n&apos;a pas pu être lu.</p>;
  if (!data.disponible) return <p className="text-petit text-hermes-gold">{data.erreur ?? "L'agent n'a pas répondu."}</p>;
  if (!data.connu) return <p className="text-petit text-hermes-muted">Le catalogue ne connaît pas ce nom.</p>;
  const apercu = data.info["skill_md_preview"];
  const tags = data.info["tags"];
  return (
    <div className="space-y-2">
      {Array.isArray(tags) && tags.length > 0 ? <p className="text-petit text-hermes-muted">{tags.map(String).join(" · ")}</p> : null}
      {typeof apercu === "string" && apercu.trim() ? (
        <pre tabIndex={0} aria-label={`Aperçu de ${nom}`} className="max-h-60 max-w-prose overflow-y-auto whitespace-pre-wrap text-petit text-hermes-text">{apercu}</pre>
      ) : null}
    </div>
  );
}

/** Ce bouton n'installe rien : il soumet la demande à Aegis, qui attend un accord humain quel que soit le niveau d'autonomie.
 *  Le second appel, après accord, consomme l'accord une fois. Le statut affiché vient du DISQUE : l'agent répond « installé »
 *  même après un blocage de son contrôle (G-36, HOS-285). */
export function DemandeDInstallation({ identifiant, onChange }: { identifiant: string; onChange: (v: string) => void }) {
  const qc = useQueryClient();
  const demande = useMutation({
    mutationFn: (id: string) => skillsClient.installer(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["skills", "gouvernance"] });
      qc.invalidateQueries({ queryKey: ["approbations-aegis"] });
    },
  });
  const pret = identifiant.trim().length > 0;
  return (
    <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (pret) demande.mutate(identifiant.trim()); }}>
      <div className="flex flex-wrap items-end gap-3">
        <label className="block w-full max-w-md text-petit text-hermes-muted">Compétence à installer
          <input value={identifiant} onChange={(e) => onChange(e.target.value)} placeholder="official/devops/actual-setup" className="b-champ mt-1 w-full !text-corps" />
        </label>
        <Bouton type="submit" variante="p" disabled={!pret || demande.isPending}>{demande.isPending ? "Envoi…" : "Demander l'installation"}</Bouton>
      </div>
      {demande.isError ? <p role="alert" className="text-corps text-hermes-alarm">{messageErreur(demande.error)}</p> : null}
      {demande.data ? <ResultatDeDemande r={demande.data} /> : null}
    </form>
  );
}

const ISSUES: Record<StatutInstallation, { texte: string; ton: Ton; aide: string }> = {
  posee: { texte: "Installée et vérifiée", ton: "ok", aide: "Le fichier sur le disque est bien celui qui a été contrôlé." },
  approbation_requise: { texte: "Ton accord est nécessaire", ton: "vif", aide: "Rien n'a été écrit. Donne ton accord dans la Garde, puis refais la même demande." },
  bloquee_par_le_scanner: { texte: "Bloquée par le contrôle de sécurité", ton: "alarme", aide: "Ton accord autorise la demande, pas l'installation." },
  sans_effet: { texte: "Sans effet", ton: "vif", aide: "Rien n'a été écrit : nom introuvable, ou déjà installée." },
  refusee: { texte: "Refusée", ton: "alarme", aide: "Aegis a refusé." },
  indisponible: { texte: "Indisponible", ton: "alarme", aide: "L'agent ou Aegis n'a pas répondu." },
};

/** Les six issues possibles, traduites et jamais complétées. */
export function ResultatDeDemande({ r }: { r: ResultatInstallation }) {
  const l = ISSUES[r.statut] ?? { texte: r.statut, ton: "vif" as const, aide: "" };
  return (
    <p role="status" className="text-corps">
      <Etat ton={l.ton} titre={r.raison}>{l.texte}{r.skill ? ` : ${r.skill}` : ""}</Etat>
      {l.aide ? <span className="ml-2 text-hermes-muted">{l.aide}</span> : null}
    </p>
  );
}
