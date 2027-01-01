import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { IndexerChemin, QuestionDocuments } from "./question-documents";

// F4 (2026-09-28) : /research existait sans interface. L'écran doit montrer
// les passages qui fondent la réponse, et dire quand il n'y en a aucun.
function rendre(reponse: unknown, documents: number | null = 3) {
  const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => reponse });
  vi.stubGlobal("fetch", fetchMock);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <QuestionDocuments documentsIndexes={documents} />
    </QueryClientProvider>,
  );
  fireEvent.change(screen.getByLabelText("Question aux documents"), { target: { value: "migration ?" } });
  fireEvent.click(screen.getByText("Demander"));
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

describe("QuestionDocuments", () => {
  it("posts the question to /research and shows the cited passages", async () => {
    const fetchMock = rendre({
      answer: "La base migre en deux temps [1].", model: "ornith-1.5-9b-192k", tier: "standard",
      passages: [{ id: "p1", content: "Migration en deux temps.", metadata: { source: "notes/migration.md" }, distance: 0.42 }],
    });
    expect(await screen.findByText("La base migre en deux temps [1].")).toBeInTheDocument();
    expect(screen.getByText(/notes\/migration\.md · distance 0\.420/)).toBeInTheDocument();
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/\/research$/);
    expect(JSON.parse(init.body).query).toBe("migration ?");
  });

  // 2026-09-28 : le reranker classe les passages ; son repli doit se voir.
  it("shows the reranker score, and says when it fell back", async () => {
    rendre({
      answer: "r", model: "m", tier: "t",
      passages: [{ id: "p1", content: "c", metadata: { source: "a.md" }, distance: 1.2,
                   relevance: 0.97, classement: "reranker" }],
    });
    expect(await screen.findByText(/a\.md · pertinence 0\.97/)).toBeInTheDocument();
    expect(screen.queryByText(/Reranker indisponible/)).not.toBeInTheDocument();
  });

  it("warns when the passages were ranked without the reranker", async () => {
    rendre({
      answer: "r", model: "m", tier: "t",
      passages: [{ id: "p1", content: "c", metadata: { source: "a.md" }, distance: 0.5,
                   classement: "embedding" }],
    });
    expect(await screen.findByText(/Reranker indisponible/)).toBeInTheDocument();
  });

  it("warns when the answer rests on no passage at all", async () => {
    rendre({ answer: "Je ne trouve rien.", model: "m", tier: "t", passages: [] });
    await waitFor(() => expect(screen.getByText(/ne s'appuie sur aucun document/)).toBeInTheDocument());
  });

  it("says upfront that an empty index cannot answer", () => {
    vi.stubGlobal("fetch", vi.fn());
    render(
      <QueryClientProvider client={new QueryClient()}>
        <QuestionDocuments documentsIndexes={0} />
      </QueryClientProvider>,
    );
    expect(screen.getByText(/Aucun document indexé/)).toBeInTheDocument();
  });

  // 2026-09-28 : l'index était vide faute de moyen d'y mettre quoi que ce
  // soit depuis le cockpit.
  it("indexes a folder through /documents/index and reports what it did", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ indexed: true, chunks: 42, format: "dossier", units: 7,
                           warnings: ["x.pdf : lien vers l'extérieur"], characters: 900, reason: null }),
    });
    vi.stubGlobal("fetch", fetchMock);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <IndexerChemin />
      </QueryClientProvider>,
    );
    fireEvent.change(screen.getByLabelText("Chemin à indexer"), { target: { value: "/home/u/notes" } });
    fireEvent.click(screen.getByText("Indexer"));
    expect(await screen.findByText(/7 fichier\(s\) indexé\(s\), 42 passage\(s\) · 1 ignoré\(s\)/)).toBeInTheDocument();
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/\/documents\/index$/);
    expect(JSON.parse(init.body).path).toBe("/home/u/notes");
  });
});
