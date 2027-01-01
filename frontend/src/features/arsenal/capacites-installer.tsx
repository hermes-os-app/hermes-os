"use client";

import { useState } from "react";
import { Repli } from "@/features/atelier/pieces";
import { ImportTiers } from "./capacites-apprentissage";
import { OngletCatalogue } from "./capacites-cycle";
import { DemandeDInstallation } from "./capacites-hub";

/** Installer une compétence : la demande d'abord, le catalogue où la choisir, et l'autre provenance en repli. */
export function Installer() {
  const [identifiant, setIdentifiant] = useState("");
  return (
    <div className="space-y-6">
      <DemandeDInstallation identifiant={identifiant} onChange={setIdentifiant} />
      <OngletCatalogue onChoisir={setIdentifiant} />
      <Repli titre="Prendre une compétence sur GitHub ou agentskills.io"><ImportTiers /></Repli>
    </div>
  );
}
