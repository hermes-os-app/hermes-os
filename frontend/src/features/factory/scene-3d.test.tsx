import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import Scene3D from "./scene-3d";

describe("Scène 3D", () => {
  it("sans WebGL, elle se replie sur la vue 2D", () => {
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    render(<Scene3D stations={[]} onChoisir={() => {}} repli={<div>REPLI 2D</div>} />);
    expect(screen.getByText("REPLI 2D")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toMatch(/WebGL indisponible/);
  });
});
