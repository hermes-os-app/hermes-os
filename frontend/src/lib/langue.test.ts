import { expect, it, vi } from "vitest";
import { creerTraducteur, traduirePage } from "./langue";

const D = { Garde: "Guard", "{} plans sur {}": "{} shots of {}", "{} sur {}": "{} of {}", "Ouvrir {}": "Open {}", Chercher: "Search" };

it("traduit l'exact et le texte à trou, laisse le reste en français", () => {
  const t = creerTraducteur(D);
  expect(t(" Garde ")).toBe(" Guard ");
  expect(t("3 plans sur 8")).toBe("3 shots of 8");
  expect(t("Ouvrir Garde")).toBe("Open Guard");
  expect(t("Un texte inconnu")).toBe("Un texte inconnu");
});

it("ne traduit pas des morceaux d'une phrase écrite par quelqu'un", () => {
  const t = creerTraducteur({ ...D, "Le chat {}": "The chat {}", "tâches finies": "tasks done", "{} et {}": "{} and {}", "{} a un modèle, sur {}.": "{} has a model, out of {}.", rôle: "role", Code: "Code", Relecture: "Review" });
  for (const x of ["Cherche sur le web et compare plusieurs sources", "Une veille complète sur les deux derniers jours", "Le chat : créer un fichier hors du projet"]) expect(t(x)).toBe(x);
  expect(t("12 tâches finies")).toBe("12 tasks done");
  expect(t("0 rôle a un modèle, sur 16.")).toBe("0 role has a model, out of 16.");
  expect(t("Code, Relecture")).toBe("Code, Review");
  const roles = creerTraducteur({ "Il sert : {}.": "Used for: {}.", "Réponse éclair": "Quick response", "Analyse avancée": "Advanced analysis", "Longue conversation": "Long conversation", Code: "Code", "Code en autonomie": "Autonomous code" });
  expect(roles("Il sert : Réponse éclair, Analyse avancée, Longue conversation, Code, Code en autonomie.")).toBe("Used for: Quick response, Advanced analysis, Long conversation, Code, Autonomous code.");
});

it("suit ce que React réécrit, protège les mots de l'opérateur, et revient au français", async () => {
  document.body.innerHTML = `<main><b>Garde</b><p translate="no">Garde</p><input placeholder="Chercher"></main>`;
  const defaire = traduirePage(document.body, D, "en");
  const [b, p, i] = ["b", "p", "input"].map((x) => document.querySelector(x)!);
  expect([b.textContent, p.textContent, i.getAttribute("placeholder"), document.documentElement.lang]).toEqual(["Guard", "Garde", "Search", "en"]);
  (b.firstChild as Text).data = "4 sur 9";
  await new Promise((r) => setTimeout(r));
  expect(b.textContent).toBe("4 of 9");
  defaire();
  expect([b.textContent, i.getAttribute("placeholder")]).toEqual(["4 sur 9", "Chercher"]);
});

it("écrit les dates en anglais, sans toucher aux mots qui y ressemblent", () => {
  const t = creerTraducteur({ ...D, "Dîner de {}": "Dinner for {}" });
  expect(t("Lundi 28 décembre")).toBe("Monday 28 December");
  expect(t("lun. 21 déc., 12:55")).toBe("Mon 21 Dec, 12:55");
  expect(t("1er janvier 2027")).toBe("1 January 2027");
  expect(t("Dîner de samedi")).toBe("Dinner for Saturday");
  for (const x of ["Le mai de Paris", "à", "12:55", "Mer agitée"]) expect(t(x)).toBe(x);
});

it("accorde à l'anglaise, au singulier comme au pluriel", () => {
  const t = creerTraducteur({ "{} non instrumenté{}": "{} not instrumented{}", "{} souvenir{} à trancher": "{} memory{} to settle", "{} plan{} à tourner": "{} shot{} to film", "Lire un fichier": "Read a file" });
  expect(t("13 non instrumentés")).toBe("13 not instrumented");
  expect(t("1 souvenir à trancher")).toBe("1 memory to settle");
  expect(t("4 souvenirs à trancher")).toBe("4 memories to settle");
  expect(t("2 plans à tourner")).toBe("2 shots to film");
  expect(t("Le chat · lire un fichier")).toBe("Le chat · read a file");
});

it("ne coupe pas un mot entre deux trous qui se touchent", () => {
  const t = creerTraducteur({ "Ouvrir {}": "Open {}", "Ouvrir {}{}": "Open {}{}", "Évolution": "Evolution" });
  expect(t("Ouvrir Évolution")).toBe("Open Evolution");
  expect(t("Ouvrir plan.txt (12 o sur le disque)")).toBe("Open plan.txt (12 o sur le disque)");
});

it("n'efface jamais un morceau de la phrase", () => {
  const t = creerTraducteur({ "{} vérifiée{}": "{} verified", "{} que rien ne mesure.": "{} that nothing measures." });
  expect(t("18 vérifiées, 13 que rien ne mesure.")).toBe("18 verified, 13 that nothing measures.");
});

it("traduit deux phrases de l'écran à la suite, pas celles de quelqu'un", () => {
  const t = creerTraducteur({ "Fenêtre inconnue.": "Unknown window.", "Occupation : pas encore mesurée.": "Usage: not measured yet.", "{} refusée{}": "{} rejected", "{} acceptée{}": "{} accepted" });
  expect(t("Fenêtre inconnue. Occupation : pas encore mesurée.")).toBe("Unknown window. Usage: not measured yet.");
  expect(t("2 refusées, 0 acceptée. Lire /tmp/a")).toBe("2 rejected, 0 accepted. Lire /tmp/a");
  expect(t("Bonjour. Combien font 17 fois 23 ?")).toBe("Bonjour. Combien font 17 fois 23 ?");
});

it("suit les étapes numérotées et les infobulles de plusieurs lignes", () => {
  const t = creerTraducteur({ "{} et {}": "{} and {}", "Contrôle et revues": "Checks and reviews", "vide": "empty", "Construction": "Build", "Ouvrir {}": "Open {}", "Ouvrir {}{}": "Open {}{}", "Essayer {}": "Try {}", "Essayer un nouveau modèle": "Try a new model" });
  expect(t("5. Contrôle et revues")).toBe("5. Checks and reviews");
  expect(t("Construction : vide\nConstruction : gyro")).toBe("Build: empty\nBuild: gyro");
  expect(t("Ouvrir Essayer un nouveau modèle")).toBe("Open Try a new model");
});

it("accorde un nom que le français ne marque pas, et dit les jours", () => {
  const t = creerTraducteur({ "rendez-vous": "appointment", repas: "meal", "données": "data" });
  expect(t("2 rendez-vous")).toBe("2 appointments");
  expect(t("1 rendez-vous")).toBe("1 appointment");
  expect(t("12 repas")).toBe("12 meals");
  expect(t("3 données")).toBe("3 data");
  expect(t("7 j")).toBe("7 d");
  expect(creerTraducteur({ Savoir: "Knowledge", Toi: "You" })("S A V O I R")).toBe("K N O W L E D G E");
  expect(creerTraducteur({ Toi: "You" })("T O I")).toBe("Y O U");
  expect(creerTraducteur({ Toi: "You" })("A B C")).toBe("A B C");
});

it("traduit aussi ce qui est dessiné, sauf un dessin protégé, et rend le pinceau au retour", () => {
  const vus: string[] = [];
  class Pinceau { canvas = document.createElement("canvas"); fillText(x: string) { vus.push(x); } strokeText(x: string) { vus.push(x); } measureText(x: string) { return { width: x.length }; } }
  vi.stubGlobal("CanvasRenderingContext2D", Pinceau);
  const origine = Pinceau.prototype.fillText, defaire = traduirePage(document.body, { maintenant: "now" }, "en");
  const g = new Pinceau(), protege = new Pinceau();
  const boite = document.createElement("div"); boite.setAttribute("translate", "no"); boite.append(protege.canvas);
  g.fillText("maintenant"); protege.fillText("maintenant");
  expect(vus).toEqual(["now", "maintenant"]);
  expect(g.measureText("maintenant").width).toBe(3);
  defaire();
  expect(Pinceau.prototype.fillText).toBe(origine);
  vi.unstubAllGlobals();
});

it("a l'anglais des textes que l'extracteur ne voit pas : les constellations et la phrase des films", async () => {
  // 2026-12-31 : « Le Scorpion » restait en français dans la galaxie, son texte vient d'un fichier de données.
  const en = (await import("@/langues/en.json")).default as Record<string, string>;
  const constellations = (await import("@/components/galaxie3d/constellations.json")).default as { nom: string; mythe: string }[];
  const t = creerTraducteur(en);
  for (const c of constellations) for (const texte of [c.nom, c.mythe]) expect(en[texte], texte).toBeTruthy();
  expect(t("1 film, le dernier travaillé à l'instant")).toBe("1 film, last worked on just now");
  expect(t("3 films, le dernier travaillé il y a 2 h")).toBe("3 films, last worked on 2 h ago");
  expect(t(": les tests passent, 8 fichiers changés sur le disque")).toBe(": the tests pass, 8 files changed on disk"); // `backend/preuves.py`
});

it("accorde le verbe, trouve un trou collé à une parenthèse, et compte un nom connu au singulier", () => {
  // 2026-12-31, relecture des écrans en anglais : « Three decisions waiting for youent. », « (8 cachés) », « 3 contrôles to watch ».
  const t = creerTraducteur({ "{} décision{} t'attend{}.": "{} decision{} waiting for you{}.", Trois: "Three", "({} cachés)": "({} hidden)", "contrôle": "check", "{} à regarder sur {}.": "{} to look at out of {}." });
  expect(t("Trois décisions t'attendent.")).toBe("Three decisions waiting for you.");
  expect(t("1 décision t'attend.")).toBe("1 decision waiting for you.");
  expect(t("(8 cachés)")).toBe("(8 hidden)");
  expect(t("3 contrôles à regarder sur 10.")).toBe("3 checks to look at out of 10.");
});

it("écrit la taille d'un modèle à l'anglaise, seule ou dans son nom", () => {
  // 2027-01-01 : « Qwen 35 Md » restait tel quel dans l'interface en anglais, vu au tournage de la vidéo.
  const t = creerTraducteur({ "Modèle : {}": "Model: {}", "{} Md": "{}B" });
  expect(t("Qwen 35 Md · 262 k")).toBe("Qwen 35B · 262 k");
  expect(t("Modèle : Qwen 7,5 Md")).toBe("Model: Qwen 7.5B");
  expect(t("35 Md")).toBe("35B");
});
