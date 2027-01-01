import { API_BASE, fetchJSON } from "./base";

/** Le navigateur de l'assistant : une fenêtre visible ou non, des connexions gardées ou non (`backend/applications/navigateur.py`). */
export interface NavigateurDTO { visible: boolean; garder: boolean }

export const applicationsClient = {
  sortieUrl: (id: string, fichier: string) => `${API_BASE}/applications/sorties/${encodeURIComponent(id)}/${encodeURIComponent(fichier)}`,
  mini: (id: string) => fetchJSON<{ id: string; titre: string; html: string }>(`/applications/mini/${encodeURIComponent(id)}`),
  minis: () => fetchJSON<{ pages: { id: string; titre: string; quand: number; octets: number }[] }>("/applications/mini"),
  retirerMini: (id: string) => fetchJSON<{ retiree: boolean }>(`/applications/mini/${encodeURIComponent(id)}`, { method: "DELETE" }),
  navigateur: () => fetchJSON<NavigateurDTO>("/applications/navigateur"),
  reglerNavigateur: (r: Partial<NavigateurDTO>) => fetchJSON<NavigateurDTO>("/applications/navigateur", { method: "PUT", body: JSON.stringify(r) }),
  ouvrirNavigateur: () => fetchJSON<{ ouvert: boolean }>("/applications/navigateur/ouvrir", { method: "POST" }),
};
