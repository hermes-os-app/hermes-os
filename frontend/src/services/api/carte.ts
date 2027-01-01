import { fetchJSON } from "./base";

export interface SegmentCarteDTO { genre: "en_cours" | "prevu" | "reserve"; debut: number; fin: number | null; texte: string; modele: string }
export interface PlanningCarteDTO {
  maintenant: number; debut: number; fin: number; phrase: string; attente: string[];
  reservation: { debut: number; fin: number; active: boolean } | null;
  lignes: { usage: string; nom: string; phrase: string; segments: SegmentCarteDTO[] }[];
}

export const carteClient = {
  lire: () => fetchJSON<PlanningCarteDTO>("/resources/carte"),
  reserver: (r: { debut: string; fin: string }) => fetchJSON<PlanningCarteDTO>("/resources/carte/reservation", { method: "POST", body: JSON.stringify(r) }),
  liberer: () => fetchJSON<PlanningCarteDTO>("/resources/carte/reservation", { method: "DELETE" }),
};
