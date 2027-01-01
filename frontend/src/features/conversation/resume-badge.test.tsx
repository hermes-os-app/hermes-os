import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { ResumeBadge } from "./resume-badge";
import type { ResumeEtat } from "@/services/conversation-stream";

vi.mock("@/services/client", () => ({
  conversationClient: { context: vi.fn().mockResolvedValue({ success: true, session_id: "s" }) },
}));

/**
 * 2026-09-28 : le résumé des anciens tours travaillait sans que rien ne le
 * montre — une conversation résumée et une conversation coupée se
 * ressemblaient. Le cas qui doit se voir est la coupure.
 */
const base: ResumeEtat = { gardes: 20, anciens: 0, resumes: 0, en_attente: 0, tronques: 0, en_cours: false };

describe("ResumeBadge", () => {
  it("n'affiche rien tant que toute la conversation tient dans la fenêtre", () => {
    const { container } = render(<ResumeBadge sessionId="s" etat={base} />);
    expect(container.firstChild).toBeNull();
  });

  it("compte les messages résumés", () => {
    render(<ResumeBadge sessionId="s" etat={{ ...base, anciens: 12, resumes: 8, en_attente: 4 }} />);
    expect(screen.getByText("8 résumés")).toBeTruthy();
    expect(screen.getByRole("button").getAttribute("title")).toContain("4 en attente");
  });

  it("dit la coupure quand aucun résumé n'existe", () => {
    render(<ResumeBadge sessionId="s" etat={{ ...base, anciens: 8, tronques: 8 }} />);
    const bouton = screen.getByRole("button");
    expect(screen.getByText("8 coupés")).toBeTruthy();
    expect(bouton.className).toContain("text-hermes-amber");
  });

  it("montre un résumé en cours", () => {
    render(<ResumeBadge sessionId="s" etat={{ ...base, anciens: 8, tronques: 8, en_cours: true }} />);
    expect(screen.getByText("résumé en cours…")).toBeTruthy();
  });
});
