import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AUTONOMIE } from "./garde.fixtures";
import { HermesAgentView } from "./hermes-agent-view";
import { OmarchyView } from "./omarchy-view";
import { RegistreGardeView } from "./registre-garde-view";
import { SecuriteView } from "./securite-view";
import { ServicesView } from "./services-view";
import { ValidationView } from "./validation-view";

/** Un backend de test : chaque route répond par une fonction ; une route non
 *  prévue échoue bruyamment (jamais un 200 vide qui cacherait un appel). */
type Reponse = unknown;
type Fn = (init?: RequestInit) => unknown;
let routes: [RegExp, Reponse | Fn][] = [];
const appels: { url: string; methode: string; corps?: string }[] = [];

function monter(ui: ReactElement) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>{ui}</QueryClientProvider>);
}
const repondre = (re: RegExp, r: Reponse | Fn) => { routes = [[re, r], ...routes]; };

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  routes = []; appels.length = 0;
  vi.stubGlobal("WebSocket", class { close() {} send() {} });
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    appels.push({ url, methode: init?.method ?? "GET", corps: init?.body as string | undefined });
    for (const [re, r] of routes) {
      if (re.test(url)) {
        const v = typeof r === "function" ? (r as (i?: RequestInit) => unknown)(init) : r;
        if (v instanceof Error) throw v;
        const statut = (v as { __statut?: number } | null)?.__statut;
        return { ok: !statut, status: statut ?? 200, statusText: statut ? "Erreur" : "OK", json: async () => v, text: async () => JSON.stringify(v) };
      }
    }
    return { ok: false, status: 404, statusText: "Not Found", json: async () => ({ detail: "non prévu" }), text: async () => "route non prévue par le test" };
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const SERVICE = (id: string, actif: boolean, extra = {}) => ({
  id, label: `Service ${id}`, unit: `hermes-os-${id}.service`, load_state: "loaded", active_state: actif ? "active" : "inactive",
  sub_state: actif ? "running" : "dead", main_pid: actif ? 100 : null, active: actif, controllable: true, optional: false, error: null, ...extra,
});
const NEUF = ["backend", "frontend", "embedding", "resume", "decide", "laya", "hermes_agent", "hermes_agent_desktop", "comfyui"];

describe("Registre : le guichet d'Aegis", () => {
  it("vide, le guichet le dit et n'offre aucun bouton sans effet ; l'historique classe les décisions", async () => {
    repondre(/\/security\/approvals$/, [
      { id: "1", action_type: "routine_agent", description: "Routine Briefing", target_path: null, requesting_agent: "hermes-os.cockpit", reason: "", status: "used", task_id: null, project_id: null, created_at: "2026-10-23T07:52:00Z", decided_at: "2026-10-23T07:52:10Z", expires_at: null, portee: "action", portee_racine: null, usages_restants: 0, discriminants: null, expired: true },
      { id: "2", action_type: "envoi_cloud", description: "openrouter.ai", target_path: null, requesting_agent: "agent", reason: "", status: "refused", task_id: null, project_id: null, created_at: "2026-10-22T19:00:00Z", decided_at: "2026-10-22T19:58:00Z", expires_at: null, portee: "action", portee_racine: null, usages_restants: null, discriminants: null, expired: false },
    ]);
    repondre(/\/security\/autonomy$/, AUTONOMIE);
    repondre(/\/logs/, []);
    monter(<RegistreGardeView />);
    expect(await screen.findByText("Rien n'attend ta décision.")).toBeInTheDocument();
    const guichet = screen.getByTestId("guichet");
    expect(within(guichet).queryByRole("button", { name: /Accorder|Refuser/ })).toBeNull();
    expect(within(guichet).getByText(/Un accord vaut pour une seule tentative/)).toBeInTheDocument();
    const hist = await screen.findByTestId("historique");
    expect(within(hist).getByText("accordé")).toBeInTheDocument();
    expect(within(hist).getByText("refusé")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Refusées" }));
    expect(within(screen.getByTestId("historique")).queryByText("accordé")).toBeNull();
  });

  it("une demande en attente s'accorde une fois : l'appel est POST sur la file d'Aegis", async () => {
    repondre(/\/security\/approvals$/, [{ id: "abc", action_type: "file_delete", description: "supprimer dist/", target_path: "/tmp/p/dist", requesting_agent: "atlas", reason: "", status: "pending", task_id: null, project_id: null, created_at: "2026-10-23T09:00:00Z", decided_at: null, expires_at: null, portee: "action", portee_racine: null, usages_restants: null, discriminants: null, expired: false }]);
    repondre(/\/security\/approvals\/abc$/, {});
    repondre(/\/security\/autonomy$/, AUTONOMIE);
    repondre(/\/logs/, []);
    monter(<RegistreGardeView />);
    const guichet = await screen.findByTestId("guichet");
    expect(await within(guichet).findByText("/tmp/p/dist")).toBeInTheDocument();
    fireEvent.click(within(guichet).getByRole("button", { name: "Accorder une fois" }));
    await waitFor(() => expect(appels.some((a) => a.methode === "POST" && /approvals\/abc$/.test(a.url) && /true/.test(a.corps ?? ""))).toBe(true));
  });

  it("une file illisible est une alarme, pas « rien n'attend »", async () => {
    repondre(/\/security\/approvals$/, { __statut: 500 });
    repondre(/\/security\/autonomy$/, AUTONOMIE);
    repondre(/\/logs/, []);
    monter(<RegistreGardeView />);
    expect(await screen.findByText(/File Aegis illisible/)).toBeInTheDocument();
    expect(screen.queryByText("Rien n'attend ta décision.")).toBeNull();
  });
});

describe("Validation : les cadrans", () => {
  const brancher = () => {
    repondre(/\/security\/autonomy$/, (init?: RequestInit) => (init?.method === "PUT" ? { ...AUTONOMIE, level: JSON.parse(String(init.body)).level } : AUTONOMIE));
    repondre(/\/verification\/runners/, [{ name: "pytest", kind: "test", description: "Suite Python" }, { name: "ruff", kind: "lint", description: "Lint" }]);
    repondre(/\/system\/statistics/, { services: {} });
    repondre(/\/projects/, []);
  };
  it("dit le niveau en vigueur par dérogation, et choisir un autre cadran passe par Aegis", async () => {
    brancher();
    monter(<ValidationView />);
    expect(await screen.findByText(/par ta dérogation/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Niveau Autonome, en vigueur" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Niveau Modéré" }));
    await waitFor(() => expect(appels.some((a) => a.methode === "PUT" && /security\/autonomy/.test(a.url) && /medium/.test(a.corps ?? ""))).toBe(true));
  });
  it("filtre les runners par famille", async () => {
    brancher();
    monter(<ValidationView />);
    const liste = await screen.findByTestId("runners");
    expect(within(liste).getByText("Tests Python")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Style" }));
    expect(within(screen.getByTestId("runners")).queryByText("Tests Python")).toBeNull();
    expect(within(screen.getByTestId("runners")).getByText("Erreurs Python (ruff)")).toBeInTheDocument();
  });
});

describe("Services : les disjoncteurs", () => {
  const brancher = () => {
    repondre(/\/system\/runtime-services$/, { services: NEUF.map((id) => SERVICE(id, ["backend", "frontend", "embedding"].includes(id))) });
    repondre(/\/system\/health$/, { status: "healthy", services: 2, by_status: { healthy: 1, unknown: 1 }, unhealthy: [], silent: ["event_hub"], detail: { event_hub: { status: "unknown", detail: "no statistics accessor exposed" }, resource_manager: { status: "healthy" } } });
    repondre(/\/runtime\/recovery\/status/, { policies: 6, total_incidents: 0, total_attempts: 0 });
    repondre(/\/runtime\/recovery\/history/, { attempts: [], total: 0 });
    repondre(/\/system\/model-runtime$/, { ollama_url: "x", reachable: false, parallelism: 1, max_loaded_models: null, keep_alive: "10m", loaded_models: [], loaded_count: 0, llamacpp: { version: "version: 0.7.0-dev (build 11669)\nbuilt with Clang", gpu_backend: "hip" } });
    repondre(/\/system\/execution-leases/, { actifs: [], recents: [], refus: [], implicites: {}, evictions: 0 });
    repondre(/\/system\/models$/, { models: [], roles: [], loaded_count: 0, roles_sans_modele: [] });
    repondre(/\/runtime\/resources\/loaded-models|\/runtime\/loaded-models|\/runtime\/models\/loaded/, { success: true, models: [] });
    repondre(/\/operations\/installation/, { disponible: true, source: "backend.maj", donnees: { version_du_code: "1.0.0", version_installee: null, racine_d_etat: "/home/x/.local/share/hermes-os", sante: { sain: true, controles: [{ nom: "configuration", etat: "ok", detail: "16 rôle(s)", critique: true }] } } });
  };

  it("montre les neuf unités, dont « decide » (nouvelle), actives en braise et arrêtées en cendre", async () => {
    brancher();
    monter(<ServicesView />);
    const tab = await screen.findByTestId("disjoncteurs");
    for (const id of NEUF) expect(tab.querySelector(`[data-service="${id}"]`), id).not.toBeNull();
    expect(within(tab).getAllByText("actif")).toHaveLength(3);
    expect(screen.getByText(/3 sur 9 actifs/)).toBeInTheDocument();
  });

  it("redémarrer le backend répond « planifié » : dit honnêtement, sans alarme (incident des redémarrages)", async () => {
    brancher();
    repondre(/\/runtime-services\/backend\/restart/, { ok: true, service: { ...SERVICE("backend", true), action: "restart", planned: true } });
    monter(<ServicesView />);
    fireEvent.click(await screen.findByRole("button", { name: "Redémarrer Service backend" }));
    const m = await screen.findByTestId("resultat-service");
    expect(m.textContent).toMatch(/redémarrage planifié dans 2 s/);
    expect(m.getAttribute("role")).toBe("status");
  });

  it("une coupure de connexion pendant le redémarrage du backend n'est pas affichée comme une erreur", async () => {
    brancher();
    repondre(/\/runtime-services\/backend\/restart/, new TypeError("Failed to fetch"));
    monter(<ServicesView />);
    fireEvent.click(await screen.findByRole("button", { name: "Redémarrer Service backend" }));
    const m = await screen.findByTestId("resultat-service");
    expect(m.textContent).toMatch(/redémarre probablement/);
    expect(m.getAttribute("role")).toBe("status");
  });

  it("« Redémarrer tout » nomme le backend planifié et compte les services acceptés", async () => {
    brancher();
    repondre(/\/runtime-services\/all\/restart/, { ok: true, action: "restart", services: [
      { ...SERVICE("frontend", true), action: "restart", ok: true }, { ...SERVICE("backend", true), action: "restart", ok: true, planned: true } ] });
    monter(<ServicesView />);
    await screen.findByTestId("disjoncteurs");
    await waitFor(() => expect(screen.getByRole("button", { name: "Redémarrer tout" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Redémarrer tout" }));
    const m = await screen.findByTestId("resultat-service");
    expect(m.textContent).toMatch(/2 sur 2 services acceptés/);
    expect(m.textContent).toMatch(/Redémarrage du moteur planifié/);
  });

  it("un échec réel d'un service est une alarme avec sa cause", async () => {
    brancher();
    repondre(/\/runtime-services\/laya\/start/, { ok: false, service: { ...SERVICE("laya", false, { error: "Unit not found" }), action: "start" } });
    monter(<ServicesView />);
    fireEvent.click(await screen.findByRole("button", { name: "Démarrer Service laya" }));
    const m = await screen.findByTestId("resultat-service");
    expect(m.getAttribute("role")).toBe("alert");
    expect(m.textContent).toMatch(/Unit not found/);
  });

  it("le bornier sépare « sans télémétrie » d'une panne ; le runtime modèle dit « non mesuré », pas 0", async () => {
    brancher();
    monter(<ServicesView />);
    const bornier = await screen.findByTestId("bornier");
    expect(bornier.querySelector('[data-statut="unknown"]')?.textContent).toBe("Diffusion des événements");
    expect(bornier.querySelector('[data-statut="healthy"]')?.textContent).toBe("Places sur la carte");
    expect(screen.getByTestId("phrase-sante").textContent).toMatch(/Aucune en panne/);
    const rt = await screen.findByTestId("runtime-modele");
    await waitFor(() => expect(rt.textContent).toMatch(/0\.7\.0-dev \(build 11669\) · HIP/));
    expect(rt.textContent).toMatch(/Un modèle inutilisé reste10m/);
    expect(rt.textContent).toMatch(/Refusés faute de placeaucun/);
    expect((await screen.findByTestId("installation")).textContent).toMatch(/installation antérieure au versionnement/);
  });

  it("un refus de bail récent apparaît dans le runtime modèle", async () => {
    brancher();
    repondre(/\/system\/execution-leases/, { actifs: [], recents: [], refus: [{ source: "factory", model: "qwen3.6-35b", raison: "VRAM insuffisante", a: 1 }], implicites: {}, evictions: 0 });
    monter(<ServicesView />);
    await waitFor(() => expect(screen.getByTestId("runtime-modele").textContent).toMatch(/factory, Qwen 3\.6 35 Md : VRAM insuffisante/));
  });

  it("le param de navigation « routes » ouvre les diagnostics sur Routes & économies", async () => {
    brancher();
    const vide = { disponible: false, source: "x", donnees: null, raison: "test" };
    repondre(/\/operations\/routes/, { missions: vide, conversation: vide });
    repondre(/\/operations\/economies/, vide);
    const { useCockpitStore } = await import("@/hooks/use-store");
    useCockpitStore.getState().setActiveView("system", "routes");
    monter(<ServicesView />);
    expect(await screen.findByRole("button", { name: "Routes & économies" })).toHaveAttribute("aria-pressed", "true");
    useCockpitStore.getState().setActiveView("system", null);
  });
});

describe("Sécurité : la frontière", () => {
  const brancher = (extra: Record<string, unknown> = {}) => {
    repondre(/\/cles$/, { services: [
      { service: "openrouter", nom: "OpenRouter", payant: false, configuree: true, verdict: "valide", detail: "HTTP 200", verifiee_le: "2026-10-10T23:01:00", empreinte: "eb821bf04e4c" },
      { service: "anthropic", nom: "Anthropic (API)", payant: true, configuree: false, verdict: "absente", detail: "", verifiee_le: "", empreinte: "" } ], fichier: "~/.hermes/.env" });
    repondre(/\/cles\/modeles-cloud/, { services: [{ service: "claude-subscription-directsdk-experimental", nom: "Claude Pro", payant: false, configuree: true, ouvert: true, raison: "", modeles: [{ id: "a", nom: "Sonnet", contexte: 200000 }] }] });
    repondre(/\/mobile\/devices/, { devices: [{ id: "d1", nom: "Android", portees: ["chat"], cree_a: 1790000000, vu_a: null, revoque_a: null, actif: true }], remote_url: "https://x.ts.net", scopes: ["chat", "missions"] });
    repondre(/\/securite\/sortie-reseau$/, { etat: { docker: true, reseau: true, reseau_interne: true, proxy: false, reseaux_du_proxy: [], pret: false }, livres: ["pypi.org"], ajoutes: ["docs.exemple.org"], ports: [443] });
    repondre(/\/sortie-reseau\/journal/, { requetes: [{ t: "2026-10-21T05:30:07+0000", hote: "example.com", port: 443, decision: "refus", raison: "domaine absent de la liste blanche" }] });
    repondre(/\/sortie-reseau\/terminaux/, { demon: false, terminaux: [{ id: "a", nom: "hermes-a", session: "s", age_s: 9, memoire_utilisee_octets: 300 * 2 ** 20, vivant: false }], memoire_utilisee_totale_octets: 300 * 2 ** 20 });
    repondre(/\/sortie-reseau\/caches/, { caches: [{ nom: "hermes-os-cache-pip", existe: true, taille: "12MB" }] });
    repondre(/\/sortie-reseau\/ports/, { ports: [{ nom: "n", session: "s", port: 5173, url: "http://127.0.0.1:5173" }] });
    repondre(/\/security\/approvals$/, []);
    repondre(/\/security\/status/, { permissions: { total_permissions: 0, total_policies: 0 }, trust: { total_agents: 11, average_score: 50, by_level: { unknown: 11 } } });
    for (const [re, v] of Object.entries(extra)) repondre(new RegExp(re), v);
  };

  it("chaque porte dit son régime ; une clé payante ou absente est fermée, une clé n'est jamais réaffichée", async () => {
    brancher();
    monter(<SecuriteView />);
    expect(await screen.findByText("Clé acceptée")).toBeInTheDocument();
    expect(screen.getByText(/fermé · payant sans plafond/)).toBeInTheDocument();
    expect(screen.getByText(/empreinte eb821bf04e4c/)).toBeInTheDocument();
    expect(screen.getByText("Compte connecté")).toBeInTheDocument();
    expect(screen.getByText(/filtré · liste blanche/)).toBeInTheDocument();
    expect(screen.getByText("1 téléphone apparié")).toBeInTheDocument();
  });

  it("enregistrer une clé : PUT sur le service, le champ se vide", async () => {
    brancher();
    repondre(/\/cles\/openrouter$/, { service: "openrouter", nom: "OpenRouter", payant: false, configuree: true, verdict: "valide", detail: "", verifiee_le: "", empreinte: "x" });
    monter(<SecuriteView />);
    const champ = (await screen.findByLabelText("Clé OpenRouter")) as HTMLInputElement;
    fireEvent.change(champ, { target: { value: "sk-test" } });
    fireEvent.click(within(champ.closest("form")!).getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(appels.some((a) => a.methode === "PUT" && /cles\/openrouter/.test(a.url) && /sk-test/.test(a.corps ?? ""))).toBe(true));
    await waitFor(() => expect(champ.value).toBe(""));
  });

  it("le terminal isolé dit qu'il reste sans réseau quand le proxy ne tourne pas, et le démon Docker absent", async () => {
    brancher();
    monter(<SecuriteView />);
    expect(await screen.findByText("Proxy indisponible")).toBeInTheDocument();
    expect(screen.getByText(/reste sans réseau/)).toBeInTheDocument();
    expect(await screen.findByTestId("demon-docker")).toBeInTheDocument();
    expect(screen.getByTestId("sortie-domaines").textContent).toMatch(/docs\.exemple\.org/);
    fireEvent.click(screen.getByRole("button", { name: /Terminaux, ports ouverts/ }));
    expect(await screen.findByText(/example\.com:443/)).toBeInTheDocument();
    expect(screen.getByText("http://127.0.0.1:5173")).toBeInTheDocument();
    expect((await screen.findByTestId("sortie-terminaux")).textContent).toMatch(/300 Mo utilisés, 1 sans session/);
  });

  it("révoquer un téléphone demande confirmation puis POST /mobile/revoke", async () => {
    brancher();
    repondre(/\/mobile\/revoke/, { revoked: true });
    vi.stubGlobal("confirm", vi.fn(() => true));
    monter(<SecuriteView />);
    fireEvent.click(await screen.findByRole("button", { name: "Révoquer" }));
    await waitFor(() => expect(appels.some((a) => a.methode === "POST" && /mobile\/revoke/.test(a.url) && /d1/.test(a.corps ?? ""))).toBe(true));
  });

  it("une portée d'arborescence vivante est listée à part (ex-Audit & runs) ; la posture dit « non notée »", async () => {
    brancher({ "\\/security\\/approvals$": [{ id: "p", action_type: "file_write", description: "", target_path: null, requesting_agent: "a", reason: "", status: "approved", task_id: null, project_id: null, created_at: "2026-10-23T09:00:00Z", decided_at: "2026-10-23T09:00:01Z", expires_at: null, portee: "arborescence", portee_racine: "/tmp/essai", usages_restants: 3, discriminants: null, expired: false }] });
    monter(<SecuriteView />);
    expect((await screen.findByTestId("portees-vivantes")).textContent).toMatch(/\/tmp\/essai.*3 utilisations restantes/);
    expect(await screen.findByText(/non notée · 0 sur 11/)).toBeInTheDocument();
  });
});

describe("Omarchy : le nuancier", () => {
  const brancher = () => {
    repondre(/\/omarchy\/health/, { status: "ready", detected: true, cli_available: true, cli_path: "/usr/bin/omarchy", skill_available: true, skill_file: "/s/SKILL.md", skill_source: "global", hermes_home: "/h", config_roots: [], protected_roots: [], detail: "ready", runtime: { status: "ready", ready: true, available: true, status_detail: "", skill_registered: true, cli_available: true, shell_available: true, skill_available: true } });
    repondre(/\/omarchy\/capabilities/, { capabilities: [{ id: "omarchy.theme.set", kind: "mutation", description: "d", argv: [], requires_human_validation: true, frontend_surface: "x" }, { id: "omarchy.theme.list", kind: "read", description: "d", argv: [], requires_human_validation: false, frontend_surface: "x" }] });
    repondre(/\/omarchy\/themes$/, { themes: ["Matte Black", "Nord", "Thème maison"], executed: true, exit_code: 0, verdict: "allow", reason: "" });
    repondre(/\/omarchy\/theme\/current/, { theme: "Matte Black", executed: true, exit_code: 0, verdict: "allow", reason: "" });
    repondre(/\/omarchy\/config$/, { root: "/c", entries: [], existing_count: 0, known_count: 0 });
    repondre(/\/omarchy\/plugins/, { root: "/p", plugins: [], available: true });
  };
  it("marque le thème actif, accepte un thème sans palette relevée, et applique via Aegis", async () => {
    brancher();
    repondre(/\/omarchy\/theme\/set/, { name: "Nord", executed: false, verified: false, reason: "Aegis", mutation: { exit_code: null, verdict: "require_human_validation", reason: "Aegis" }, verification: null });
    monter(<OmarchyView />);
    expect(await screen.findByRole("button", { name: "Thème Matte Black (actif)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Thème Thème maison" }).textContent).toMatch(/palette non relevée/);
    expect(screen.getByRole("button", { name: "Appliquer la sélection" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Thème Nord" }));
    fireEvent.click(screen.getByRole("button", { name: "Appliquer la sélection" }));
    expect(await screen.findByText(/Aegis attend ton accord/)).toBeInTheDocument();
    expect(appels.find((a) => /theme\/set/.test(a.url))?.corps).toContain("Nord");
    fireEvent.click(screen.getByRole("button", { name: /Ce que Hermes OS peut faire sur le bureau/ }));
    expect(screen.getByTestId("capacites").textContent).toMatch(/theme\.setdécrit, avec ton accord/);
  });
});

describe("Hermes Agent", () => {
  const ROUTINE = { id: "r1", nom: "Briefing quotidien", horaire: "0 5 * * *", consigne: "c", active: true, etat: "scheduled", suspendue_pour: null, prochain: "2099-01-01T05:00:00+01:00", dernier: "2026-10-23T05:27:00+01:00", dernier_statut: "ok", derniere_erreur: null, approbation: "approuvee", ecart: "", genre: "briefing" };
  const brancher = (routine = ROUTINE) => {
    repondre(/\/bridge\/agent\/routines$/, { disponible: true, erreur: null, elements: [routine], ticker: { actif: true, en_cours: false, dernier_passage: 1792000000, erreur: null, passages: [] } });
    repondre(/\/bridge\/capabilities/, { empreinte: "e", version: "0.22.5", commit: "bf0203a794a0", mesure_le: 1, negociee: true, erreur: null, capacites: [], sans_rpc: [] });
    repondre(/\/security\/approvals$/, []);
    repondre(/\/system\/agent\/sauvegarde$/, { derniere: { ok: true, a: 1792754246, rapide: false, fichier: "/b.zip", octets: 412 * 2 ** 20, code: 0, erreurs: "" }, due: false });
    repondre(/\/system\/agent\/arret-urgence$/, { engage: false, jalon: null, detail: "" });
    repondre(/\/maj$/, { verification: { composants: { hermes_agent: { id: "hermes_agent", nom: "Hermes Agent", installee: "0.22.5", disponible: "0.23.0", a_jour: false, details: [], bloque: "", erreur: "", verifie_le: 1 } }, le: 1 }, operation: null, historique: [], bloquants: [], llamacpp_precedent: false, intervalle_s: 86400 });
    repondre(/\/bridge\/agent$/, { sessions: { disponible: true, erreur: null, total: 693, tronque: true, elements: [] }, toolsets: { disponible: true, erreur: null, total: 26, tronque: false, elements: [{ name: "web", description: "", tool_count: 3, enabled: true }] }, profils: { disponible: true, erreur: null, total: 3, tronque: false, elements: [] }, delegation: { disponible: true, erreur: null, actifs: [], en_pause: false, profondeur_max: 1, enfants_max: 3 }, routines: { disponible: true, erreur: null, total: 0, tronque: false, elements: [] } });
    repondre(/\/bridge\/agent\/permissions/, { disponible: true, erreur: null, total: 4, tronque: false, borne: 200, refus: 2, elements: [] });
    repondre(/\/bridge\/agent\/sessions\/live/, { disponible: true, erreur: null, sessions: [] });
    repondre(/\/system\/runtime-services$/, { services: [SERVICE("hermes_agent", false), SERVICE("hermes_agent_desktop", false)] });
    repondre(/\/projects$/, [{ id: "p", name: "Hermes_OS-Omarchy-main", root_path: "/home/x/Projects/Hermes_OS-Omarchy-main" }]);
  };

  it("Lancer maintenant passe par la route du ticker, jamais par `hermes cron run`", async () => {
    brancher();
    repondre(/\/routines\/r1\/lancer/, { statut: "declenchee", id: "r1" });
    monter(<HermesAgentView />);
    fireEvent.click(await screen.findByRole("button", { name: "Lancer maintenant" }));
    await waitFor(() => expect(appels.some((a) => a.methode === "POST" && /bridge\/agent\/routines\/r1\/lancer$/.test(a.url))).toBe(true));
    expect(await screen.findByText(/la routine part dans la minute/)).toBeInTheDocument();
    expect(appels.some((a) => /cron/.test(a.url))).toBe(false);
  });

  it("une routine modifiée depuis l'accord ne se lance pas : il faut d'abord l'approuver", async () => {
    brancher({ ...ROUTINE, approbation: "modifiee", active: false, ecart: "consigne modifiée" } as typeof ROUTINE);
    monter(<HermesAgentView />);
    expect(await screen.findByRole("button", { name: "Lancer maintenant" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Approuver" })).toBeEnabled();
    expect(screen.getByText("consigne modifiée")).toBeInTheDocument();
  });

  it("un refus de lancement (422) se lit tel quel", async () => {
    brancher();
    repondre(/\/routines\/r1\/lancer/, { __statut: 422, statut: "refusee", raison: "routine non approuvée telle quelle" });
    monter(<HermesAgentView />);
    fireEvent.click(await screen.findByRole("button", { name: "Lancer maintenant" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/non approuvée telle quelle/);
  });

  it("la version propose la mise à jour ; la sauvegarde, l'arrêt d'urgence et la recette ont enfin un écran", async () => {
    brancher();
    repondre(/\/system\/agent\/sauvegarde\?|\/system\/agent\/sauvegarde$/, (init?: RequestInit) => (init?.method === "POST" ? { ok: true, a: 1, rapide: false, fichier: "/b2.zip", octets: 5, code: 0, erreurs: "" } : { derniere: null, due: true }));
    repondre(/\/system\/agent\/recette-projet/, { ok: true, recette: { build: "npm run build" } });
    monter(<HermesAgentView />);
    expect(await screen.findByText("0.23.0")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mettre à jour" })).toBeEnabled();
    fireEvent.click(await screen.findByRole("button", { name: "Sauvegarder maintenant" }));
    expect(await screen.findByText(/Archive vérifiée sur le disque : \/b2\.zip/)).toBeInTheDocument();
    const projet = await screen.findByLabelText("Projet");
    await screen.findByRole("option", { name: "Hermes_OS-Omarchy-main" });
    fireEvent.change(projet, { target: { value: "/home/x/Projects/Hermes_OS-Omarchy-main" } });
    fireEvent.click(screen.getByRole("button", { name: "Lancer" }));
    await waitFor(() => expect(appels.some((a) => /recette-projet\?chemin=%2Fhome%2Fx%2FProjects/.test(a.url))).toBe(true));
    expect(screen.getByRole("button", { name: "Engager l'arrêt" })).toBeInTheDocument();
  });

  it("l'arrêt d'urgence engagé se lit sur le disque et se désengage par « Reprendre »", async () => {
    brancher();
    repondre(/\/system\/agent\/arret-urgence$/, (init?: RequestInit) => (init?.method === "POST" ? { ok: true, engage: false } : { engage: true, jalon: "/h/ESTOP", detail: "demandé" }));
    monter(<HermesAgentView />);
    fireEvent.click(await screen.findByRole("button", { name: "Reprendre" }));
    await waitFor(() => expect(appels.some((a) => a.methode === "POST" && /arret-urgence/.test(a.url) && /false/.test(a.corps ?? ""))).toBe(true));
  });

  it("ce que l'agent porte vient du pont, « non mesuré » quand le pont ne répond pas", async () => {
    brancher();
    monter(<HermesAgentView />);
    const bloc = await screen.findByTestId("porte-agent");
    await waitFor(() => expect(bloc.textContent).toMatch(/Conversations693 et plus.*Outils actifs1 sur 1.*Profils3.*Sous-agents en cours0.*Écritures refusées2/));
  });
});
