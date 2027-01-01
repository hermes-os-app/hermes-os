import { fetchJSON } from "./base";

export interface EnvoiDTO { texte: string; source: string; pieces: { nom: string; donnees_b64: string }[] }

export const envoisClient = {
  /** Lu une seule fois : le contenu n'est plus gardé ensuite. */
  reprendre: (id: string) => fetchJSON<EnvoiDTO>(`/envois/${encodeURIComponent(id)}`),
};

/** Un message dont Hermes OS a été coupé en plein envoi : personne ne sait s'il est arrivé. */
export interface EnvoiCoupeDTO { id: string; le: number; titre: string }

export const envoisCoupesClient = {
  lister: () => fetchJSON<{ envois: EnvoiCoupeDTO[] }>("/envois-coupes"),
  renvoyer: (id: string) => fetchJSON(`/envois-coupes/${encodeURIComponent(id)}/renvoyer`, { method: "POST", body: "{}" }),
  oublier: (id: string) => fetchJSON(`/envois-coupes/${encodeURIComponent(id)}/oublier`, { method: "POST", body: "{}" }),
};
