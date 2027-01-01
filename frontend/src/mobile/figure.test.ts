/**
 * Hermes Mobile — ce que la figure de Jarvis montre (`mobile/js/figure.js`).
 *
 * Les incidents empêchés :
 * - une mission affichée par-dessus la voix : la conversation ne doit jamais attendre le travail de fond ;
 * - une mission dite bloquée sans mesure : une charge inconnue laisse `calme` à zéro, et rien ici ne doit l'inventer ;
 * - une panne recouverte par la mission encore listée.
 */
import { describe, expect, it } from "vitest";
import { etatVoulu, formeDe } from "../../../mobile/js/figure.js";

const repos = { activite: "repos", mission: null, calme: 0, panne: false };

describe("etatVoulu", () => {
  it("la conversation passe devant la mission", () => {
    expect(etatVoulu({ ...repos, activite: "parole", mission: .4 })).toBe("parle");
    expect(etatVoulu({ ...repos, activite: "raisonnement", mission: .4 })).toBe("pense");
    expect(etatVoulu({ ...repos, activite: "recherche", mission: .4 })).toBe("web");
    expect(etatVoulu({ ...repos, activite: "accord", mission: .4 })).toBe("accord");
  });

  it("au repos ou à l'écoute, le travail de fond se montre", () => {
    expect(etatVoulu({ ...repos, mission: 0 })).toBe("mission");
    expect(etatVoulu({ ...repos, activite: "ecoute", mission: .4 })).toBe("mission");
    expect(etatVoulu(repos)).toBe("repos");
    expect(etatVoulu({ ...repos, activite: "ecoute" })).toBe("ecoute");
  });

  it("une mission n'est bloquée qu'après 90 s de calme mesuré", () => {
    expect(etatVoulu({ ...repos, mission: .4, calme: 89 })).toBe("mission");
    expect(etatVoulu({ ...repos, mission: .4, calme: 91 })).toBe("bloquee");
  });

  it("une panne se voit, même si la mission est encore listée", () => {
    expect(etatVoulu({ ...repos, mission: .4, panne: true })).toBe("echec");
    expect(etatVoulu({ ...repos, activite: "erreur" })).toBe("echec");
    expect(etatVoulu({ ...repos, activite: "refuse" })).toBe("echec");
  });

  it("une activité inconnue reste une réflexion, jamais un repos", () => {
    expect(etatVoulu({ ...repos, activite: "compactage" })).toBe("pense");
  });
});

describe("formeDe", () => {
  it("l'activité précise la réflexion, jamais une panne ni une mission", () => {
    expect(formeDe("pense", "lecture")).toBe("lit");
    expect(formeDe("pense", "execution")).toBe("forge");
    expect(formeDe("pense", "compactage")).toBe("reflechit");
    expect(formeDe("echec", "lecture")).toBe("alerte");
    expect(formeDe("mission", "repos")).toBe("forge");
  });

  it("aucun état ne mène au bronze : il ne se montre que sur une vérification annoncée", () => {
    for (const e of ["repos", "ecoute", "accord", "parle", "pense", "web", "mission", "bloquee", "echec"]) expect(formeDe(e, "repos")).not.toBe("verifie");
  });
});
