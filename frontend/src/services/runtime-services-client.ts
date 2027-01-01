import { refusDe } from "./erreur-api";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

export type RuntimeServiceId =
  | "backend"
  | "frontend"
  | "comfyui"
  | "laya"
  | "decide"
  | "embedding"
  | "resume"
  | "hermes_agent"
  | "hermes_agent_desktop";
export type RuntimeServiceAction = "start" | "restart" | "stop";

export interface RuntimeServiceDTO {
  id: RuntimeServiceId;
  label: string;
  unit: string;
  load_state: string;
  active_state: string;
  sub_state: string;
  main_pid: number | null;
  active: boolean;
  controllable: boolean;
  optional: boolean;
  error: string | null;
}

export interface RuntimeServicesDTO {
  services: RuntimeServiceDTO[];
}

/** `planned` : l'action visait le backend lui-même (redémarrer ou arrêter). Il
 *  ne peut pas attendre sa propre mort : la commande est confiée à une
 *  minuterie systemd qui la lance 2 s plus tard. L'action est acceptée mais
 *  son résultat n'est pas encore observable — « planifié », ni « fait » ni
 *  erreur. */
export interface RuntimeServiceActionDTO {
  ok: boolean;
  service: RuntimeServiceDTO & { action: RuntimeServiceAction; planned?: boolean };
}

export interface RuntimeServicesActionAllDTO {
  ok: boolean;
  action: RuntimeServiceAction;
  services: Array<RuntimeServiceDTO & { action: RuntimeServiceAction; ok: boolean; planned?: boolean }>;
}

async function fetchJSON<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...init?.headers },
    ...init,
  });
  if (!response.ok) throw await refusDe(response);
  return response.json() as Promise<T>;
}

export const runtimeServicesClient = {
  list: () => fetchJSON<RuntimeServicesDTO>("/system/runtime-services"),
  action: (serviceId: RuntimeServiceId, action: RuntimeServiceAction) =>
    fetchJSON<RuntimeServiceActionDTO>(`/system/runtime-services/${serviceId}/${action}`, {
      method: "POST",
    }),
  actionAll: (action: RuntimeServiceAction) =>
    fetchJSON<RuntimeServicesActionAllDTO>(`/system/runtime-services/all/${action}`, {
      method: "POST",
    }),
};
