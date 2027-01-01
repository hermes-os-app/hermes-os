"use client";

import React from "react";

/** Les deux pièces des menus de choix du chat, à part pour que le menu du modèle et celui de la réflexion s'en servent. */

export function EffortPill({ active, label, onClick }: { active: boolean; label: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={active}
      className={`min-h-[30px] rounded-md px-2.5 text-petit transition-colors ${active
        ? "bg-hermes-cyan font-medium text-hermes-bg-deep"
        : "border border-hermes-border text-hermes-text hover:border-hermes-cyan"}`}>
      {label}
    </button>
  );
}

export function SectionLabel({ children }: { children: React.ReactNode }) {
  return <div className="px-2.5 pb-1.5 pt-2.5 text-petit font-medium text-hermes-text-bright">{children}</div>;
}
