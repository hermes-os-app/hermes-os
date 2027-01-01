import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { motsCondenses } from "./condensation";
import { Essaim } from "./essaim";
import { animer } from "./horloge-points";

describe("l'horloge commune des nuées", () => {
  let images: FrameRequestCallback[] = [];
  const image = (t: number) => { const lot = images; images = []; lot.forEach((f) => f(t)); };
  beforeEach(() => {
    images = [];
    vi.stubGlobal("requestAnimationFrame", (f: FrameRequestCallback) => images.push(f));
    vi.stubGlobal("cancelAnimationFrame", () => { images = []; });
  });
  afterEach(() => { vi.unstubAllGlobals(); document.documentElement.removeAttribute("data-calme"); });

  it("sert toutes les nuées avec une seule image, et s'arrête avec la dernière", () => {
    const vus: string[] = [];
    const a = animer(() => { vus.push("a"); }), b = animer(() => { vus.push("b"); });
    expect(images).toHaveLength(1);
    image(1000);
    expect(vus).toEqual(["a", "b"]);
    a(); b();
    expect(images).toHaveLength(0);
  });

  it("dort jusqu'à la prochaine image utile au lieu de tourner à vide", () => {
    vi.useFakeTimers();
    const arreter = animer(() => 5000);
    image(1000);
    expect(images).toHaveLength(0);
    act(() => { vi.advanceTimersByTime(5000); });
    expect(images).toHaveLength(1);
    arreter();
    vi.useRealTimers();
  });

  it("fige le temps quand les animations sont réduites", () => {
    document.documentElement.setAttribute("data-calme", "");
    const instants: number[] = [];
    const arreter = animer((t) => { instants.push(t); });
    image(4200);
    expect(instants).toEqual([0]);
    arreter();
  });
});

describe("l'essaim", () => {
  afterEach(cleanup);
  it("n'anime que ce qui a lieu : au repos, aucune toile", () => {
    const { container, rerender } = render(<Essaim forme="lit" />);
    expect(container.querySelector("canvas")).toBeNull();
    rerender(<Essaim forme="lit" vif />);
    expect(container.querySelector("canvas[data-vif]")).toBeTruthy();
  });
  it("laisse le curseur ordinaire là où le navigateur ne sait pas voiler un mot", () => {
    expect(motsCondenses()).toBe(false);
  });
});
