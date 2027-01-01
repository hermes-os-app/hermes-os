/** La barre des conversations (lot 5) : groupes par date, indicateur de
 *  génération lu du backend, renommage, suppression en deux clics et
 *  refusée pendant une génération. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { BarreConversations, age, grouperParDate, rangerLesBranches } from "./barre-conversations";
import { conversationClient, type ConversationSummaryDTO } from "@/services/client";

// La liste des projets vient de react-query ; ici, seul le filtre par projet s'en sert.
vi.mock("@/hooks/use-api", () => ({ useProjects: () => ({ data: [] }) }));

const base = (o: Partial<ConversationSummaryDTO>): ConversationSummaryDTO => ({
  session_id: "s", user_id: "u", status: "active", title: "t", message_count: 2,
  created_at: "", updated_at: new Date().toISOString(), ...o,
});

afterEach(() => vi.restoreAllMocks());

describe("grouperParDate", () => {
  it("met les épinglées en tête puis classe par ancienneté", () => {
    const now = new Date(2026, 9, 14, 12);
    const g = grouperParDate([
      base({ session_id: "a", updated_at: new Date(2026, 9, 14, 9).toISOString() }),
      base({ session_id: "b", updated_at: new Date(2026, 9, 13, 9).toISOString() }),
      base({ session_id: "c", updated_at: new Date(2026, 8, 1).toISOString() }),
      base({ session_id: "p", pinned: true, updated_at: new Date(2026, 0, 1).toISOString() }),
    ], now);
    expect(g.map((x) => [x.cle, x.sessions.map((s) => s.session_id)])).toEqual([
      ["epinglees", ["p"]], ["aujourdhui", ["a"]], ["hier", ["b"]], ["ancien", ["c"]],
    ]);
  });
});

describe("BarreConversations", () => {
  const props = { sessionId: "a", version: 0, onOuvrir: vi.fn(), onNouvelle: vi.fn(), onSupprimee: vi.fn() };

  it("signale la génération et interdit la suppression d'une conversation qui génère", async () => {
    vi.spyOn(conversationClient, "sessions").mockResolvedValue({ success: true, total: 1,
      sessions: [base({ session_id: "a", title: "Volcans", generating: true })] });
    render(<BarreConversations {...props} />);
    await screen.findByText("Volcans");
    expect(screen.getByLabelText("génère")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Actions · Volcans"));
    expect((screen.getByRole("menuitem", { name: "Supprimer" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("renomme, et un titre vide rend le titre dérivé", async () => {
    vi.spyOn(conversationClient, "sessions").mockResolvedValue({ success: true, total: 1,
      sessions: [base({ session_id: "a", title: "Ancien", title_auto: "Ancien" })] });
    const annoter = vi.spyOn(conversationClient, "annoter").mockResolvedValue({ success: true,
      session: base({ session_id: "a", title: "Ancien" }) });
    render(<BarreConversations {...props} />);
    await screen.findByText("Ancien");
    fireEvent.click(screen.getByLabelText("Actions · Ancien"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Renommer" }));
    const champ = screen.getByLabelText("Nouveau titre");
    fireEvent.change(champ, { target: { value: "   " } });
    await act(async () => { fireEvent.keyDown(champ, { key: "Enter" }); });
    expect(annoter).toHaveBeenCalledWith("a", { titre: null });
  });

  it("supprime en deux clics seulement", async () => {
    vi.spyOn(conversationClient, "sessions").mockResolvedValue({ success: true, total: 1,
      sessions: [base({ session_id: "a", title: "X" })] });
    const remove = vi.spyOn(conversationClient, "remove").mockResolvedValue({ success: true, deleted: true, session_id: "a" });
    render(<BarreConversations {...props} />);
    await screen.findByText("X");
    fireEvent.click(screen.getByLabelText("Actions · X"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Supprimer" }));
    expect(remove).not.toHaveBeenCalled();
    await act(async () => { fireEvent.click(screen.getByRole("menuitem", { name: "Confirmer la suppression" })); });
    await waitFor(() => expect(props.onSupprimee).toHaveBeenCalledWith("a"));
  });
});

describe("rangerLesBranches", () => {
  it("range une branche sous son origine, et la laisse seule quand l'origine n'est pas listée", () => {
    const { racines, branches } = rangerLesBranches([
      base({ session_id: "a" }), base({ session_id: "b", branche_de: "a" }), base({ session_id: "c", branche_de: "effacee" }),
    ]);
    expect(racines.map((s) => s.session_id)).toEqual(["a", "c"]);
    expect(branches.get("a")?.map((s) => s.session_id)).toEqual(["b"]);
  });

  it("dit l'âge en clair", () => {
    const t = Date.parse("2026-12-23T12:00:00Z");
    expect([age("2026-12-23T11:59:40Z", t), age("2026-12-23T11:20:00Z", t), age("2026-12-23T07:00:00Z", t), age("2026-12-20T11:00:00Z", t)])
      .toEqual(["à l'instant", "40 min", "5 h", "3 j"]);
  });
});
