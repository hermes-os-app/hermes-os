import { describe, expect, it } from "vitest";
import type { ApprobationAegis } from "@/types/hermes";
import type { CategorieAegis } from "@/services/client";
import { bilanRonde, phraseEtat, reglesApprises, rejouer, ronde, urlTiroirFerme, urlTiroirOuvert } from "./garde-page-logique";
import { BOUCLIER, YEUX_GORGONE, etoilesMaitresses, type EtatAthena } from "./athena-moteur";

const ap = (o: Partial<ApprobationAegis>): ApprobationAegis => ({
  id: Math.random().toString(36), action_type: "system_command", description: "systemctl --version", target_path: null,
  requesting_agent: "hermes-agent:terminal", reason: "", status: "refused", task_id: null, project_id: null,
  created_at: "2026-11-05T13:00:00Z", decided_at: "2026-11-05T13:01:00Z", expires_at: null, portee: "action",
  portee_racine: null, usages_restants: null, discriminants: null, expired: false, ...o,
});
const cat = (o: Partial<CategorieAegis>): CategorieAegis => ({ nom: "x", mutating: true, path_based: false, mandatory_validation: false, min_autonomy_for_auto_allow: "medium", effet_courant: "humain", ...o });

describe("règle apprise", () => {
  it("trois refus identiques proposent une règle (incident 2026-11-05 : systemctl --version refusé trois fois)", () => {
    const r = reglesApprises([ap({}), ap({}), ap({})]);
    expect(r).toEqual([{ categorie: "system_command", cible: "systemctl --version", agent: "hermes-agent:terminal", decision: "refus", fois: 3 }]);
  });
  it("une seule décision contraire annule la suggestion", () => {
    expect(reglesApprises([ap({}), ap({}), ap({}), ap({ status: "used" })])).toEqual([]);
  });
  it("les demandes en attente ou expirées ne comptent pas", () => {
    expect(reglesApprises([ap({}), ap({}), ap({ status: "pending" }), ap({ status: "pending", expired: true })])).toEqual([]);
  });
});

describe("simulateur d'autonomie", () => {
  it("rejoue l'historique avec la comparaison d'Aegis et compte à part une catégorie inconnue", () => {
    const cats = [cat({ nom: "factory_integration", min_autonomy_for_auto_allow: "high" }), cat({ nom: "delete", mandatory_validation: true })];
    const h = [ap({ action_type: "factory_integration", status: "used" }), ap({ action_type: "delete" }), ap({ action_type: "inconnue" })];
    const r = Object.fromEntries(rejouer(h, cats).map((x) => [x.niveau, x]));
    expect(r.medium).toMatchObject({ seules: 0, demandees: 1, humaines: 1, inconnues: 1, total: 3 });
    expect(r.high).toMatchObject({ seules: 1, demandees: 0, humaines: 1 });
  });
});

describe("ronde de garde", () => {
  it("dit « non mesuré » plutôt que d'inventer un état", () => {
    const c = ronde({ maintenant: Date.now(), sauvegardeLue: false });
    expect(c.every((x) => x.ton === "g")).toBe(true);
    expect(bilanRonde(c)).toEqual({ mesures: 0, bons: 0, pire: "g" });
  });
  it("une dérogation en cours et un arrêt d'urgence engagé ressortent", () => {
    const c = ronde({ maintenant: Date.parse("2026-11-15T12:00:00Z"), sauvegardeLue: true, sauvegarde: { a: Date.parse("2026-11-13T12:00:00Z") / 1000, ok: true }, derogation: true, arretUrgence: true });
    expect(c.find((x) => x.nom.startsWith("Sauvegarde"))?.valeur).toBe("il y a 2 jours");
    expect(bilanRonde(c).pire).toBe("r");
  });
});

describe("phrase d'état", () => {
  it("ne dit pas « rien n'attend » tant que la file n'est pas lue", () => {
    expect(phraseEtat({ attente: null, niveau: null, derogation: null }).tete).toMatch(/Lecture/);
    expect(phraseEtat({ attente: 2, niveau: "full", derogation: true })).toEqual({ tete: "2 demandes attendent ta décision.", accent: "Aegis est en mode autonome", queue: ", par ta dérogation." });
  });
});

describe("constellation d'Athéna", () => {
  const e: EtatAthena = {
    portes: [{ nom: "Entrant", detail: "", regime: "fermee" }, { nom: "Sortant", detail: "", regime: "accord" }, { nom: "Terminal", detail: "", regime: "ouverte" }],
    demande: false, anneaux: { regles: 31, humaines: 17, seules: 14 }, niveau: "full",
  };
  it("les yeux rouges sont sur ceux de la Gorgone relevés sur l'image (la v1 les plaçait 37 px trop haut)", () => {
    const yeux = etoilesMaitresses(e).etoiles.filter((s) => s.oeil && s.flare);
    expect(yeux).toHaveLength(2);
    yeux.forEach((s, i) => {
      expect(s.x * 365 + 390).toBeCloseTo(YEUX_GORGONE[i][0], 1);
      expect(395 - s.y * 365).toBeCloseTo(YEUX_GORGONE[i][1], 1);
      expect(Math.hypot((s.x * 365 + 390 - BOUCLIER.cx) / BOUCLIER.rx, (395 - s.y * 365 - BOUCLIER.cy) / BOUCLIER.ry)).toBeLessThan(1);
    });
  });
  it("un anneau compte exactement ses données, et un compte nul n'allume rien", () => {
    const n = (x: EtatAthena) => etoilesMaitresses(x).etoiles.filter((s) => s.lab?.startsWith("règle")).length;
    expect(n(e)).toBe(31);
    expect(n({ ...e, anneaux: { regles: 0, humaines: 0, seules: 0 } })).toBe(0);
  });
  it("trois portes, dans l'ordre casque, chouette, lance", () => {
    expect(etoilesMaitresses(e).etoiles.filter((s) => s.porte !== undefined).map((s) => s.porte)).toEqual([0, 1, 2]);
  });
});

describe("l'URL suit le tiroir sans remonter la Garde", () => {
  // Vérification de la page livrée (2026-11-15) : fermer le tiroir du registre laissait `?vue=governance` ; un
  // rechargement, ou le lien copié ensuite, rouvrait le tiroir. Le store ne bouge pas à la fermeture (HOS-198 :
  // changer la vue remonte toute la page), donc seule l'URL est réécrite.
  it("fermer remet ?vue=garde sans nouvelle entrée d'historique", () => {
    window.history.replaceState(null, "", "/dashboard?vue=governance&onglet=regles");
    const avant = window.history.length;
    urlTiroirFerme();
    expect(window.location.search).toBe("?vue=garde");
    expect(window.history.length).toBe(avant);
  });
  it("rouvrir le même tiroir réécrit l'URL même si le store n'a pas changé", () => {
    window.history.replaceState(null, "", "/dashboard?vue=garde");
    urlTiroirOuvert("governance", "regles");
    expect(window.location.search).toBe("?vue=governance&onglet=regles");
    const avant = window.history.length;
    urlTiroirOuvert("governance", "regles");
    expect(window.history.length).toBe(avant);
  });
});
