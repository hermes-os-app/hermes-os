/** Conversation du 1er novembre : l'isolation ne se lève jamais d'un clic, sans avertissement. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { InterrupteurTerminal } from "./terminal-du-projet";
import { conversationClient, projectsClient, type ProjectDTO } from "@/services/client";

afterEach(() => vi.restoreAllMocks());

function monter(project: Partial<ProjectDTO>) {
  vi.spyOn(conversationClient, "context").mockResolvedValue({ context: { active_project_id: "p1" } } as never);
  vi.spyOn(projectsClient, "list").mockResolvedValue([{ id: "p1", name: "Site", kind: "code", ...project }] as never);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><InterrupteurTerminal sessionId="c1" /></QueryClientProvider>);
}

describe("InterrupteurTerminal", () => {
  it("avertit avant de désactiver Docker", async () => {
    const poser = vi.spyOn(projectsClient, "setTerminalMode").mockResolvedValue({} as never);
    monter({ terminal_mode: "isole" });
    fireEvent.click(await screen.findByTestId("interrupteur-terminal"));
    expect(poser).not.toHaveBeenCalled();
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Désactiver Docker" }));
    await waitFor(() => expect(poser).toHaveBeenCalledWith("p1", "local_aegis", "Site"));
  });

  it("réactive Docker sans avertissement", async () => {
    const poser = vi.spyOn(projectsClient, "setTerminalMode").mockResolvedValue({} as never);
    monter({ terminal_mode: "local_aegis" });
    fireEvent.click(await screen.findByTestId("interrupteur-terminal"));
    await waitFor(() => expect(poser).toHaveBeenCalledWith("p1", "isole"));
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });
});
