// @ts-nocheck
// GÉNÉRÉ depuis frontend/src/lib/langue.ts par `npm run build:mobile-partage`.
// Ne pas éditer ici : modifier la source, puis régénérer.
/** L'interface dans une autre langue (proposition 50, 2026-12-26).
 *
 *  Le français reste écrit dans les composants : c'est la clé. Un dictionnaire, tiré du code par
 *  `frontend/scripts/extraire-textes.cjs`, traduit ce qui s'affiche, textes et étiquettes des lecteurs d'écran compris.
 *  Pourquoi pas une fonction `t("…")` partout : 6 700 textes à réécrire dans 400 fichiers, et chaque écran neuf resterait
 *  à moitié traduit. Un texte sans traduction reste en français, jamais vide.
 *
 *  Ce que l'opérateur a écrit et ce que Hermes répond ne se traduisent pas : `translate="no"` les protège. */
const dates = { "lundi": "Monday", "mardi": "Tuesday", "mercredi": "Wednesday", "jeudi": "Thursday", "vendredi": "Friday", "samedi": "Saturday", "dimanche": "Sunday", "lun": "Mon", "mar": "Tue", "mer": "Wed", "jeu": "Thu", "ven": "Fri", "sam": "Sat", "dim": "Sun", "janvier": "January", "février": "February", "mars": "March", "avril": "April", "mai": "May", "juin": "June", "juillet": "July", "août": "August", "septembre": "September", "octobre": "October", "novembre": "November", "décembre": "December", "janv": "Jan", "févr": "Feb", "avr": "Apr", "juil": "Jul", "sept": "Sep", "oct": "Oct", "nov": "Nov", "déc": "Dec", "à": "at", "1er": "1" };
const ATTRIBUTS = ["title", "aria-label", "placeholder", "alt"];
const HORS = "[translate=no], script, style, code, pre, textarea, [contenteditable=true]";
const plat = (s) => s.replace(/\s+/g, " ").trim();
const mots = (s) => s.match(/[\p{L}\d]+/gu)?.length ?? 0;
const noms = (s) => s.split(/\s+/).filter((m) => /\p{L}{2}/u.test(m)).length;
/** Un trou collé à un mot est une marque du pluriel : vide au singulier, et l'anglais ne l'ajoute pas pareil. */
const MARQUE = /^(s|es|x|e|nt|ent)?$/;
const pluriel = (nom) => /[^aeiou]y$/.test(nom) ? `${nom.slice(0, -1)}ies` : nom + (/(s|x|ch|sh)$/.test(nom) ? "es" : "s");
const accorder = (avant, marque) => {
    const mot = /[\p{L}]+$/u.exec(avant)?.[0] ?? "";
    return !marque || /^(e|nt|ent)$/.test(marque) || /(ed|en|ive|ing|ent|ble|ost|busy|ready|ate)$/.test(mot) ? avant : pluriel(avant);
};
/** Ce qui peut suivre un mot sans en faire partie : « (12 o) », « … ». */
const INVARIABLE = /(rendez-vous|repas|prix|fois|mois|avis|choix)$/;
const HORS_MOT = /(?:[^A-Za-zÀ-ÿ0-9].*?)?/;
const echappe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
/** Les dates viennent de `Intl` en français : aucun dictionnaire de phrases ne peut les tenir toutes. Seul l'anglais existe. */
const DATES = new Map(Object.entries(dates));
const DATE = /^(?=.*\p{L}{3})(?:\p{L}+\.?|1er|\d{1,4}|\d{1,2}:\d{2}|[\s,·])+$/u;
function dateAnglaise(t) {
    if (t.length > 40 || !DATE.test(t))
        return t;
    const lus = t.toLowerCase().match(/1er|\p{L}+/gu) ?? [];
    // « Mars » ou « mai » seuls, au milieu d'autre chose, sont des mots : tous doivent être des mots de date.
    if (!lus.every((m) => DATES.has(m)) || lus.every((m) => m === "à" || m === "1er"))
        return t;
    return t.replace(/(1er|\p{L}+)\.?/giu, (_, m) => DATES.get(m.toLowerCase()) ?? m);
}
/** Les textes à trou (« {} plans sur {} ») deviennent des motifs, rangés par premier mot : en essayer mille par nœud figeait l'écran. */
export function creerTraducteur(d) {
    const motifs = new Map();
    for (const [de, vers] of Object.entries(d)) {
        if (!de.includes("{}") || !plat(de.replace(/\{\}/g, "")))
            continue;
        // Un trou dans le premier mot (« ({} cachés) », « d'{} ») : ce mot n'est pas connu d'avance, le motif s'essaie partout.
        const premier = de.split(/\s/)[0], tete = premier.includes("{}") ? "" : premier;
        const liste = motifs.get(tete) ?? [];
        const bouts = de.split("{}");
        const motif = bouts.map((b, i) => echappe(b) + (i === bouts.length - 1 ? "" : /\p{L}$/u.test(b) ? "(.*?)"
            // Deux trous qui se touchent (« Ouvrir {}{} ») coupaient « Évolution » après son É : le second ne commence jamais au milieu d'un mot.
            : i && !b ? `(${HORS_MOT.source})` : "(.+?)")).join("");
        liste.push({ re: new RegExp(`^${motif}$`, "s"), vers, fixes: mots(de), poids: de.replace(/\{\}/g, "").length * 100 - bouts.length });
        motifs.set(tete, liste);
    }
    // Le motif qui dit le plus de mots d'abord : « {} sur {} » avalerait « {} plans tournés sur {} ».
    // À mots égaux, le moins de trous : « Ouvrir {}{} » séparait « Essayer » de « un nouveau modèle ».
    for (const l of motifs.values())
        l.sort((a, b) => b.poids - a.poids);
    const connus = new Map();
    const chercher = (t) => {
        const exact = d[t];
        if (exact && !t.includes("{}"))
            return exact;
        const numero = /^(\d+\.) (\p{L}.*)$/u.exec(t);
        if (numero)
            return `${numero[1]} ${chercher(numero[2])}`;
        // « lire un fichier… » au milieu d'une phrase : le même libellé, sans sa majuscule.
        const grand = /^\p{Ll}/u.test(t) ? d[t[0].toUpperCase() + t.slice(1)] : undefined;
        if (grand)
            return grand[0].toLowerCase() + grand.slice(1);
        // « 3 tâches terminées », « Code, Relecture » : le nombre reste, chaque nom se traduit s'ils sont tous connus.
        const compte = /^([\d\s.,]*\d) (\D+)$/.exec(t);
        // « 2 rendez-vous » : le français ne marque pas le pluriel, l'anglais oui.
        if (compte && d[compte[2]])
            return `${compte[1]} ${INVARIABLE.test(compte[2]) && !/^[01]$/.test(compte[1]) && !d[compte[2]].endsWith("s") ? pluriel(d[compte[2]]) : d[compte[2]]}`;
        const singulier = compte && /s$/.test(compte[2]) ? d[compte[2].slice(0, -1)] : undefined;
        if (compte && singulier)
            return `${compte[1]} ${pluriel(singulier)}`;
        const note = /^(\D+) ([\d.,]+)$/.exec(t);
        if (note && d[note[1]])
            return `${d[note[1]]} ${note[2]}`;
        const liste = t.split(", ");
        if (liste.length > 1) {
            const dits = liste.map((x) => d[x] ?? (/^\d/.test(x) ? chercher(x) : x));
            // « Code » s'écrit pareil dans les deux langues : sa présence laissait en français toute la liste des rôles (2026-12-31).
            if (dits.every((x, i) => x !== liste[i] || d[x] === x))
                return dits.join(", ");
        }
        const date = dateAnglaise(t);
        if (date !== t)
            return date;
        // Deux phrases de l'écran à la suite (« Fenêtre inconnue : … Occupation : … ») : la première doit être connue telle quelle, ou un compte.
        for (const m of t.matchAll(/[.!?…]\s+/g)) {
            const tete = t.slice(0, m.index + 1), reste = t.slice(m.index + m[0].length);
            const nu = tete.slice(0, -1);
            const dit = d[tete] ?? (mots(nu) > 2 && d[nu] ? d[nu] + tete.at(-1) : undefined) ?? (/^\d/.test(tete) ? chercher(tete.slice(0, -1)) + "." : tete);
            if (dit !== tete)
                return `${dit} ${chercher(reste)}`;
        }
        for (const { re, vers, fixes } of [...(motifs.get(t.split(/\s/)[0]) ?? []), ...(motifs.get("") ?? [])]) {
            const m = re.exec(t);
            if (!m)
                continue;
            // Un trou que la traduction n'a pas ne peut porter qu'une marque de pluriel : « 18 vérifiées, 13 que rien ne mesure » perdait son 13.
            if (m.slice(vers.split("{}").length).some((x) => !/^\p{L}{0,3}$/u.test(x)))
                continue;
            const trous = m.slice(1).map((x) => (/\p{L}{2}/u.test(x) ? chercher(x) : x));
            // Un trou reçoit un nom ou un nombre. Une phrase entière sous un gabarit court, c'est le texte de quelqu'un :
            // « {} sur {} » donnait « Cherche on le web » dans un briefing (2026-12-26).
            // Un nom de modèle, un chemin ou « il y a 5 h » restent des noms ; ce qui a su se traduire n'est pas une phrase d'opérateur.
            if (m.slice(1).some((x, j) => !d[x] && trous[j] === x && noms(x) > Math.max(4, 2 * fixes)))
                continue;
            // Un gabarit fait de seuls petits mots (« {} le {} ») prend n'importe quelle phrase : « Annule the rappel du linge » (2026-12-28).
            if (!/\p{L}{4}/u.test(re.source.replace(/\(\.[+*]\?\)|\(\(\?:.*?\)\?\)/g, "")) && m.slice(1).some((x, j) => /\p{L}{2}/u.test(x) && !d[x] && trous[j] === x))
                continue;
            let i = 0;
            return vers.split("{}").reduce((dit, bout) => {
                const x = trous[i++] ?? "";
                return (/\p{L}$/u.test(dit) && MARQUE.test(x) ? accorder(dit, x) : dit + x) + bout;
            });
        }
        return composer(t);
    };
    /** « Machine · 18 sains », « Ouvrir : Garde », « Ta sécurité. (2 mises à jour) » : des morceaux connus, assemblés par l'écran. */
    const composer = (t) => {
        const entre = /^\(([^()]+)\)$/.exec(t);
        if (entre)
            return `(${chercher(entre[1])})`;
        const debut = /^([·:(] ?)([\s\S]+)$/.exec(t);
        if (debut) {
            const v = chercher(debut[2]);
            return v === debut[2] ? t : debut[1] + v;
        }
        if (t.includes(" · "))
            return t.split(" · ").map(chercher).join(" · ");
        const fin = /^([\s\S]+?) \(([^()]+)\)$/.exec(t);
        if (fin) {
            const [x, y] = [chercher(fin[1]), chercher(fin[2])];
            if (x !== fin[1])
                return `${x} (${y})`;
        }
        // La tête doit être un libellé de l'écran : « Le chat : … » dans une phrase de quelqu'un reste entier.
        for (let i = t.indexOf(" : "); i > 0; i = t.indexOf(" : ", i + 3)) {
            const tete = d[t.slice(0, i)];
            if (tete)
                return `${tete}: ${chercher(t.slice(i + 3))}`;
        }
        const suite = t.split(", ");
        if (suite.length > 1 && suite.length < 12) {
            const v = suite.map(chercher);
            if (v.every((x, i) => x !== suite[i] || !/\p{L}{3}/u.test(x) || d[x.replace(/ [\d.,]+$/, "")]))
                return v.join(", ");
        }
        return t;
    };
    return (texte) => {
        const t = plat(texte);
        // « S A V O I R » : une légende espacée lettre à lettre se lit recollée.
        if (/^\S(?: {1,3}\S){2,}$/.test(texte)) {
            const mot = texte.split("   ").map((x) => x.replaceAll(" ", "")).join(" ").toLowerCase(), vers = chercher(mot[0].toUpperCase() + mot.slice(1));
            return vers.toLowerCase() === mot ? texte : vers.toUpperCase().split("").join(" ");
        }
        if (/^[\d.,]+ j$/.test(t))
            return texte.replace(/j(\s*)$/, "d$1");
        if (!t || !/\p{L}{2}/u.test(t) || t.length > 600)
            return texte;
        let r = connus.get(t);
        if (r === undefined) {
            if (connus.size > 5000)
                connus.clear();
            r = chercher(t);
            // Une infobulle de plusieurs lignes : chacune est une phrase à elle seule.
            if (texte.includes("\n") && r === composer(t)) {
                const lignes = texte.split("\n").map((l) => { const x = plat(l); return x ? chercher(x) : ""; });
                if (lignes.join(" ") !== t)
                    r = lignes.join("\n");
            }
            // « Qwen 35 Md », la taille d'un modèle dans son nom (`noms.ts`), restait en français en anglais (2027-01-01).
            r = r.replace(/(\d+)(?:,(\d+))? Md(?!\p{L})/gu, (_, n, x) => `${n}${x ? `.${x}` : ""}B`);
            connus.set(t, r);
        }
        return r === t ? texte : `${/^\s/.test(texte) ? " " : ""}${r}${/\s$/.test(texte) ? " " : ""}`;
    };
}
/** Traduit la page et suit ce qui change. Rend de quoi revenir au français. */
export function traduirePage(racine, d, langue) {
    const traduire = creerTraducteur(d);
    const textes = new Map();
    const attributs = new Map();
    const texte = (n) => {
        if (textes.get(n)?.vers === n.data || n.parentElement?.closest(HORS))
            return;
        const de = n.data, vers = traduire(de);
        if (vers !== de) {
            textes.set(n, { de, vers });
            n.data = vers;
        }
        else
            textes.delete(n);
    };
    const attribut = (e, nom) => {
        const de = e.getAttribute(nom);
        // La saisie elle-même est protégée, pas son étiquette.
        if (!de || attributs.get(e)?.get(nom)?.vers === de || e.closest("[translate=no]"))
            return;
        const vers = traduire(de);
        if (vers === de)
            return;
        if (!attributs.has(e))
            attributs.set(e, new Map());
        attributs.get(e).set(nom, { de, vers });
        e.setAttribute(nom, vers);
    };
    const parcourir = (n) => {
        if (n.nodeType === Node.TEXT_NODE) {
            texte(n);
            return;
        }
        if (!(n instanceof Element))
            return;
        for (const e of [n, ...n.querySelectorAll("[title],[aria-label],[placeholder],[alt]")])
            for (const a of ATTRIBUTS)
                attribut(e, a);
        const w = document.createTreeWalker(n, NodeFilter.SHOW_TEXT);
        while (w.nextNode())
            texte(w.currentNode);
    };
    const observateur = new MutationObserver((ms) => {
        for (const m of ms) {
            if (m.type === "characterData")
                texte(m.target);
            else if (m.type === "attributes")
                attribut(m.target, m.attributeName);
            else
                m.addedNodes.forEach(parcourir);
        }
        if (textes.size > 4000)
            for (const n of textes.keys())
                if (!n.isConnected)
                    textes.delete(n);
        if (attributs.size > 4000)
            for (const e of attributs.keys())
                if (!e.isConnected)
                    attributs.delete(e);
    });
    // Les légendes dessinées (galaxie, nuées, frises) ne sont pas dans la page : elles se traduisent au moment de les tracer et de les mesurer.
    const pinceau = globalThis.CanvasRenderingContext2D?.prototype;
    const dessins = pinceau ? ["fillText", "strokeText", "measureText"].map((nom) => {
        const origine = pinceau[nom];
        pinceau[nom] = function (t, ...r) { return origine.call(this, this.canvas?.closest?.("[translate=no]") ? t : traduire(String(t)), ...r); };
        return () => { pinceau[nom] = origine; };
    }) : [];
    const avant = document.documentElement.lang;
    document.documentElement.lang = langue;
    parcourir(racine);
    observateur.observe(racine, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: [...ATTRIBUTS] });
    return () => {
        observateur.disconnect();
        dessins.forEach((f) => f());
        document.documentElement.lang = avant;
        for (const [n, x] of textes)
            if (n.data === x.vers)
                n.data = x.de;
        for (const [e, m] of attributs)
            for (const [nom, x] of m)
                if (e.getAttribute(nom) === x.vers)
                    e.setAttribute(nom, x.de);
    };
}
