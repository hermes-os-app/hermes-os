// @ts-check
/**
 * Le téléphone d'un proche (2026-12-26) : la semaine, les repas et les courses du foyer, sur une seule page.
 *
 * Rien d'autre ne lui est ouvert (`matrice.py`, portée « foyer ») : ni conversation, ni rappel personnel, ni machine. Il ajoute et il
 * coche ; retirer un rendez-vous reste au Cockpit.
 */
import { V1 } from "./noyau.js";
import { h } from "./rendu.js";

/** @typedef {{ id: string, titre: string, debut: number, entier: boolean }} Evenement
 *  @typedef {{ date: string, nom: string, anniversaires: string[], repas: { plat: string } | null, evenements: Evenement[] }} Jour
 *  @typedef {{ id: string, texte: string, quantite: string, fait: boolean }} Article
 *  @typedef {{ semaine: string, precedente: string, suivante: string, jours: Jour[], rayons: { nom: string, articles: Article[] }[] }} Semaine */

/** Le jour d'ici, pas celui de Londres : `toISOString` changeait de jour à 23 h ou à 1 h. @param {Date} [d] */
export const jourLocal = (d = new Date()) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

const heure = (/** @type {Evenement} */ e) =>
  e.entier ? "Journée" : new Date(e.debut * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });

/**
 * @param {HTMLElement} racine
 * @param {{ api: { json(chemin: string, init?: any): Promise<any> }, nom: string, signaler(t: string): void }} ctx
 */
export async function montrerFoyer(racine, ctx) {
  let semaine = "";
  let affichee = "";
  const corps = h("main", { "aria-live": "off" }, h("p", { class: "doux attente", role: "status" }, "Lecture de la semaine…"));
  racine.replaceChildren(h("header", { class: "barre" }, h("span", { class: "marque" }, "Le foyer"), h("span", { class: "doux" }, ctx.nom)), corps);

  /** Un geste, puis la semaine relue : ce qu'un autre a changé entre-temps apparaît aussi. @param {string} chemin @param {string} method @param {unknown} json */
  async function faire(chemin, method, json) {
    try {
      await ctx.api.json(`${V1}/quotidien${chemin}`, { method, json });
    } catch (e) {
      ctx.signaler(e instanceof Error ? e.message : "Ça n'a pas marché.");
      return false;
    }
    await lire(true);
    return true;
  }

  async function lire(force = false) {
    // Une relecture automatique n'efface pas ce qu'on est en train d'écrire.
    const actif = document.activeElement;
    if (!force && actif instanceof HTMLInputElement && corps.contains(actif) && actif.type !== "checkbox") return;
    /** @type {Semaine} */
    let d;
    try {
      d = await ctx.api.json(`${V1}/quotidien/foyer${semaine ? `?semaine=${semaine}` : ""}`);
    } catch (e) {
      if (!affichee) corps.replaceChildren(h("p", { class: "erreur", role: "alert" }, "La semaine ne se lit pas : l'ordinateur est peut-être éteint."),
        h("button", { onclick: () => void lire(true) }, "Réessayer"));
      return;
    }
    const neuve = JSON.stringify(d);
    if (!force && neuve === affichee) return;
    affichee = neuve;
    corps.replaceChildren(...page(d));
  }

  /** @param {Semaine} d */
  function page(d) {
    const aujourdhui = jourLocal();
    const presente = d.jours.some((j) => j.date === aujourdhui);
    const aller = (/** @type {string} */ s) => { semaine = s; void lire(true); };
    const titre = h("input", { "aria-label": "Ce qui est prévu", placeholder: "Dentiste", maxlength: "120" });
    const jour = h("select", { "aria-label": "Jour" }, ...d.jours.map((j) =>
      h("option", { value: j.date, selected: j.date === aujourdhui ? "" : false }, `${j.nom} ${Number(j.date.slice(8))}`)));
    const quand = h("input", { type: "time", "aria-label": "Heure", value: "09:00" });
    const article = h("input", { "aria-label": "À acheter", placeholder: "lait, pommes", enterkeyhint: "done" });
    const val = (/** @type {HTMLElement} */ e) => /** @type {HTMLInputElement} */ (e).value.trim();
    return [
      h("div", { class: "rang" },
        h("button", { "aria-label": "Semaine précédente", onclick: () => aller(d.precedente) }, "←"),
        h("h1", { style: "flex:1;margin:0" }, presente ? "Cette semaine" : `Semaine du ${new Date(`${d.jours[0].date}T12:00`).toLocaleDateString("fr-FR", { day: "numeric", month: "long" })}`),
        h("button", { "aria-label": "Semaine suivante", onclick: () => aller(d.suivante) }, "→")),
      presente ? null : h("button", { class: "discret", onclick: () => aller("") }, "Revenir à cette semaine"),
      ...d.jours.filter((j) => !presente || j.date >= aujourdhui).map((j) => {
        const pose = j.repas?.plat ?? "";
        const plat = h("input", { "aria-label": `Dîner de ${j.nom.toLowerCase()}`, placeholder: "Dîner à choisir", value: pose, onchange: () => void faire(`/repas/${j.date}`, "PUT", { plat: val(plat) }) });
        return h("section", { class: "carte", "aria-label": j.nom },
          h("b", {}, j.date === aujourdhui ? "Aujourd'hui" : `${j.nom} ${Number(j.date.slice(8))}`),
          ...j.anniversaires.map((n) => h("p", {}, `Anniversaire de ${n}`)),
          ...j.evenements.map((e) => h("p", {}, `${heure(e)} · ${e.titre}`)),
          plat);
      }),
      h("h2", {}, "Ajouter un rendez-vous"),
      h("form", { class: "rang", onsubmit: (/** @type {Event} */ e) => {
        e.preventDefault();
        if (val(titre)) void faire("/evenements", "POST", { titre: val(titre), debut: `${val(jour)}T${val(quand) || "09:00"}` });
      } }, titre, jour, quand, h("button", { class: "principal", type: "submit" }, "Ajouter")),
      h("h2", {}, "Courses"),
      h("form", { class: "rang", onsubmit: (/** @type {Event} */ e) => {
        e.preventDefault();
        const textes = val(article).split(",").map((t) => t.trim()).filter(Boolean);
        if (textes.length) void faire("/articles", "POST", { textes });
      } }, article, h("button", { class: "principal", type: "submit" }, "Ajouter")),
      ...(d.rayons.some((r) => r.articles.length) ? d.rayons.filter((r) => r.articles.length).map((r) => h("section", { class: "carte", "aria-label": r.nom },
        h("b", {}, r.nom), ...r.articles.map((a) => h("label", { class: "ligne", style: `flex-direction:row;flex-wrap:nowrap;text-align:left${a.fait ? ";opacity:.55" : ""}` },
          h("span", {}, a.texte + (a.quantite ? ` · ${a.quantite}` : "")),
          h("input", { type: "checkbox", style: "width:24px;height:24px;flex:none", checked: a.fait ? "" : false,
            onchange: () => void faire(`/articles/${encodeURIComponent(a.id)}`, "PUT", { fait: !a.fait }) }))))) : [h("p", { class: "doux" }, "La liste est vide.")]),
    ].filter((x) => x !== null);
  }

  await lire(true);
  setInterval(() => { if (document.visibilityState === "visible") void lire(); }, 30_000);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") void lire(); });
}
