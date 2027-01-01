import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("@/services/client", () => ({
  systemClient: {
    specializedCapabilities: () => Promise.resolve([
      { category: "classification", provider: "Laya multilingual (System 1)", status: "real",
        detail: "Service hermes-os-laya prêt", compensated_by: null },
      { category: "vad", provider: "VAD/silero_vad.onnx", status: "on_disk_not_wired",
        detail: "Silero VAD en ONNX présent", compensated_by: null },
      { category: "ocr", provider: "GGUF/LightOnOCR-2-1B-Q8_0.gguf", status: "compensated",
        detail: "…", compensated_by: "vision" },
    ]),
  },
}));

import { SpecializedCapabilitiesPanel } from "./specialized-capabilities-panel";

function rendu() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <SpecializedCapabilitiesPanel />
    </QueryClientProvider>,
  );
}

describe("SpecializedCapabilitiesPanel", () => {
  it("renders each measured capability with its real status", async () => {
    rendu();
    expect(await screen.findByText("Classification (routage)")).toBeInTheDocument();
    expect(screen.getByText("opérationnel")).toBeInTheDocument();
    expect(screen.getByText(/compensé par vision/)).toBeInTheDocument();
  });

  it("says a downloaded, unwired model is on disk — never absent", async () => {
    rendu();
    expect(await screen.findByText("sur le disque, non câblé")).toBeInTheDocument();
    expect(screen.queryByText("absent")).toBeNull();
  });
});
