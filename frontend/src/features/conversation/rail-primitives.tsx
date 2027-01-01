"use client";

import React from "react";

/** Shared by conversation-center.tsx and project-panel.tsx — pulled out
 *  rather than one importing it from the other, which would make the two
 *  files circularly dependent. */
export function RailPanel({ title, icon, children }: {
  title: string; icon: React.ReactNode; children: React.ReactNode;
}) {
  return (
    <section className="border-b border-hermes-border pb-4">
      <div className="mb-2.5 flex items-center gap-1.5">
        <span className="text-hermes-dim">{icon}</span>
        <h3 className="b-etiquette">{title}</h3>
      </div>
      <div>{children}</div>
    </section>
  );
}

export function Placeholder({ children }: { children: React.ReactNode }) {
  return <p className="py-1 text-mini leading-relaxed text-hermes-dim">{children}</p>;
}
