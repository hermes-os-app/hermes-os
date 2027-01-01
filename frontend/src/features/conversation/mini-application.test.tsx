import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

const mini = vi.hoisted(() => vi.fn());
vi.mock("@/services/api/applications", () => ({ applicationsClient: { mini } }));
import { MiniApplication, pageDe } from "./mini-application";
import { MarkdownMessage } from "./markdown-message";
import { nombreDe } from "./table-triable";

afterEach(cleanup);

test("la mini-application n'a ni l'origine de Hermes OS ni réseau, et ne fait que proposer un texte", async () => {
  mini.mockResolvedValue({ id: "mini_1", titre: "Calcul", html: "<button>ok</button>" });
  const onTexte = vi.fn();
  render(<QueryClientProvider client={new QueryClient()}><MiniApplication id="mini_1" titre="Calcul" onTexte={onTexte} /></QueryClientProvider>);
  const cadre = (await screen.findByTitle("Calcul")) as HTMLIFrameElement;
  expect(cadre.getAttribute("sandbox")).not.toContain("allow-same-origin");
  expect(cadre.getAttribute("srcdoc")).toContain("default-src 'none'");
  const message = { jsonrpc: "2.0", method: "ui/message", params: { role: "user", content: [{ type: "text", text: "Total : 12" }] } };
  act(() => { window.dispatchEvent(new MessageEvent("message", { data: message, source: window })); });
  expect(onTexte).not.toHaveBeenCalled();
  act(() => { window.dispatchEvent(new MessageEvent("message", { data: message, source: cadre.contentWindow })); });
  expect(onTexte).toHaveBeenCalledWith("Total : 12");
});

test("la politique du cadre précède la page du modèle", () => {
  const p = pageDe("<meta http-equiv='Content-Security-Policy' content='default-src *'>", "");
  expect(p.indexOf("default-src 'none'")).toBeLessThan(p.indexOf("default-src *"));
});

test("un tableau se trie par ses nombres, puis revient à l'ordre d'origine", () => {
  render(<MarkdownMessage content={"| Nom | Prix |\n|---|---|\n| B | 1 284,50 € |\n| A | 90 € |\n| C | |"} />);
  const noms = () => [...document.querySelectorAll("tbody tr")].map((l) => l.firstElementChild?.textContent);
  const prix = screen.getByRole("button", { name: "Prix" });
  fireEvent.click(prix);
  expect(noms()).toEqual(["A", "B", "C"]);
  fireEvent.click(prix);
  expect(noms()).toEqual(["B", "A", "C"]);
  fireEvent.click(prix);
  expect(noms()).toEqual(["B", "A", "C"]);
  expect([nombreDe("12 %"), nombreDe("-3,5 Go"), nombreDe("2026-12-26"), nombreDe("Paris 12")]).toEqual([12, -3.5, null, null]);
});

test("une page qui plante le dit, et la correction se demande en un geste", async () => {
  mini.mockResolvedValue({ id: "mini_2", titre: "Convertisseur", html: "<button onclick='g()'>ok</button>" });
  const onTexte = vi.fn();
  render(<QueryClientProvider client={new QueryClient()}><MiniApplication id="mini_2" titre="Convertisseur" onTexte={onTexte} /></QueryClientProvider>);
  const cadre = (await screen.findByTitle("Convertisseur")) as HTMLIFrameElement;
  const data = { jsonrpc: "2.0", method: "hermes/erreur", params: { message: "Uncaught ReferenceError: f is not defined" } };
  act(() => { window.dispatchEvent(new MessageEvent("message", { data, source: window })); });
  expect(screen.queryByRole("alert")).toBeNull();
  act(() => { window.dispatchEvent(new MessageEvent("message", { data, source: cadre.contentWindow })); });
  expect(screen.getByRole("alert").textContent).toContain("ReferenceError: f is not defined");
  fireEvent.click(screen.getByRole("button", { name: "Demander la correction" }));
  expect(onTexte.mock.calls[0][0]).toContain("« Convertisseur » a une erreur : ReferenceError");
});
