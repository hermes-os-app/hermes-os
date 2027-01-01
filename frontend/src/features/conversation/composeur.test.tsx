/** La zone de saisie suit les gestes de Claude Code (2026-12-23) ; chacun d'eux remplace un bouton que rien ne montrait. */
import { useRef, useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { conversationClient } from "@/services/client";
import { Composeur, mentionEnCours } from "./composeur";
import { FileAttente, type EnFile } from "./file-attente";
import { fichiersDuFil } from "./fichiers-conversation";
import { suiteProbable } from "./suggestion";
import { AppelsOutils } from "./rendu-outils";

afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); });

function Banc(p: Partial<React.ComponentProps<typeof Composeur>>) {
  const [valeur, setValeur] = useState(p.valeur ?? "");
  const champ = useRef<HTMLTextAreaElement>(null);
  return <Composeur sessionId="s" enCours={false} pret={!!valeur} modePlan={false} onModePlan={vi.fn()} suggestion="" dernierMessage="" commandes={[]}
    onCommande={vi.fn()} onEnvoyer={vi.fn()} onFile={vi.fn()} onStop={vi.fn()} onFichiers={vi.fn()} outils={null} droite={null} {...p}
    champ={champ} valeur={valeur} onChange={setValeur} />;
}
const zone = () => screen.getByLabelText("Message pour Hermes") as HTMLTextAreaElement;

describe("Composeur", () => {
  it("met à la suite pendant une réponse, envoie sinon", () => {
    const onFile = vi.fn(); const onEnvoyer = vi.fn();
    const { unmount } = render(<Banc valeur="la suite" enCours onFile={onFile} onEnvoyer={onEnvoyer} />);
    fireEvent.keyDown(zone(), { key: "Enter" });
    expect(onFile).toHaveBeenCalledWith("la suite");
    unmount();
    render(<Banc valeur="bonjour" onEnvoyer={onEnvoyer} />);
    fireEvent.keyDown(zone(), { key: "Enter" });
    expect(onEnvoyer).toHaveBeenCalledWith("bonjour");
  });

  it("prend une capture collée ou un PDF déposé, et laisse passer un texte copié d'un traitement de texte", () => {
    const onFichiers = vi.fn();
    render(<Banc onFichiers={onFichiers} />);
    const image = new File(["x"], "capture.png", { type: "image/png" });
    fireEvent.paste(zone(), { clipboardData: { files: [image], getData: () => "" } });
    expect(onFichiers).toHaveBeenLastCalledWith([image]);
    fireEvent.paste(zone(), { clipboardData: { files: [image], getData: () => "un texte" } });
    expect(onFichiers).toHaveBeenCalledTimes(1);
    const pdf = new File(["x"], "devis.pdf", { type: "application/pdf" });
    fireEvent.drop(zone(), { dataTransfer: { files: [pdf], types: ["Files"] } });
    expect(onFichiers).toHaveBeenLastCalledWith([pdf]);
  });

  it("Tab accepte la suite proposée, flèche haut reprend le dernier message, Maj+Tab change de mode", () => {
    const onModePlan = vi.fn();
    const { unmount } = render(<Banc suggestion="Oui, fais-le." dernierMessage="avant" onModePlan={onModePlan} />);
    fireEvent.keyDown(zone(), { key: "Tab" });
    expect(zone().value).toBe("Oui, fais-le.");
    fireEvent.keyDown(zone(), { key: "Tab", shiftKey: true });
    expect(onModePlan).toHaveBeenCalledWith(true);
    unmount();
    render(<Banc dernierMessage="avant" />);
    fireEvent.keyDown(zone(), { key: "ArrowUp" });
    expect(zone().value).toBe("avant");
  });

  it("cite un fichier choisi au clavier, entre guillemets quand son chemin a des espaces", async () => {
    vi.useFakeTimers();
    vi.spyOn(conversationClient, "mentions").mockResolvedValue({ fichiers: [
      { nom: "Hermes OS.md", chemin: "Projets/Hermes OS.md", lieu: "Coffre", insertion: "/coffre/Projets/Hermes OS.md" }] });
    render(<Banc />);
    fireEvent.change(zone(), { target: { value: "lis @herm", selectionStart: 9 } });
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    fireEvent.keyDown(zone(), { key: "Enter" });
    expect(zone().value).toBe('lis "/coffre/Projets/Hermes OS.md" ');
  });

  it("une adresse n'est pas une mention", () => {
    expect(mentionEnCours("moi@exemple", 11)).toBeNull();
    expect(mentionEnCours("lis @src/ma", 11)).toEqual({ debut: 4, cherche: "src/ma" });
  });
});

describe("FileAttente", () => {
  it("se réordonne, se modifie, et envoie tout de suite", () => {
    let file: EnFile[] = [{ id: "1", texte: "un" }, { id: "2", texte: "deux" }];
    const onChange = vi.fn((f: EnFile[]) => { file = f; }); const onMaintenant = vi.fn();
    const { rerender } = render(<FileAttente file={file} onChange={onChange} onMaintenant={onMaintenant} />);
    fireEvent.click(screen.getAllByLabelText("Descendre")[0]);
    expect(file.map((m) => m.texte)).toEqual(["deux", "un"]);
    rerender(<FileAttente file={file} onChange={onChange} onMaintenant={onMaintenant} />);
    fireEvent.click(screen.getAllByLabelText("Modifier")[0]);
    fireEvent.change(screen.getByLabelText("Modifier le message en attente"), { target: { value: "deux bis" } });
    fireEvent.keyDown(screen.getByLabelText("Modifier le message en attente"), { key: "Enter" });
    expect(file[0].texte).toBe("deux bis");
    fireEvent.click(screen.getAllByText("Corriger maintenant")[0]);
    expect(onMaintenant).toHaveBeenCalledWith(expect.objectContaining({ id: "2" }));
  });
});

describe("ce que l'écran déduit d'une réponse", () => {
  const vide = { modePlan: false, fichiers: 0, verifie: false };
  it("propose une suite seulement quand la réponse en appelle une", () => {
    expect(suiteProbable({ ...vide, reponse: "C'est fait. Veux-tu que je lance les tests ?" })).toBe("Oui, fais-le.");
    expect(suiteProbable({ ...vide, reponse: "C'est écrit.", fichiers: 2 })).toMatch(/^Vérifie/);
    expect(suiteProbable({ ...vide, reponse: "Il fait beau." })).toBe("");
    expect(suiteProbable({ ...vide, reponse: "Veux-tu ?", erreur: true })).toBe("");
  });

  it("suit un fichier déplacé au lieu de le dire supprimé", () => {
    expect(fichiersDuFil([
      { point: "p", crees: ["a.txt"], modifies: [], supprimes: [] },
      { point: "q", crees: ["mois/a.txt"], modifies: [], supprimes: ["a.txt"], deplaces: [["a.txt", "mois/a.txt"]] },
    ])).toEqual([{ chemin: "mois/a.txt", etat: "deplace", fois: 1 }]);
  });

  it("compte les versions d'un fichier et garde « créé »", () => {
    const l = (crees: string[], modifies: string[]) => ({ point: "p", crees, modifies, supprimes: [] });
    expect(fichiersDuFil([l(["site/index.html"], []), undefined, l([], ["site/index.html", "notes.md"])])).toEqual([
      { chemin: "notes.md", etat: "modifie", fois: 1 }, { chemin: "site/index.html", etat: "cree", fois: 2 }]);
  });
});

describe("AppelsOutils", () => {
  const appel = (name: string, result?: string) => ({ name, arguments: {}, result });
  it("plie les étapes passées en une phrase et garde les échecs sous les yeux", () => {
    render(<AppelsOutils enCours={false} appels={[appel("read_file", "a"), appel("read_file", "b"), appel("terminal", "c"),
      appel("write_file", "Écriture refusée : hors du projet"), appel("terminal", "d"), appel("terminal", "e")]} />);
    expect(screen.getByRole("button", { name: /3 commandes, 2 lectures, 1 écriture/ })).toBeTruthy();
    expect(screen.getByText("Modifie")).toBeTruthy();
    expect(screen.getByText("échec")).toBeTruthy();
  });
});
