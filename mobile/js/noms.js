// @ts-nocheck
// GÉNÉRÉ depuis frontend/src/lib/noms.ts par `npm run build:mobile-partage`.
// Ne pas éditer ici : modifier la source, puis régénérer.
/** Des noms à la place des identifiants (2026-12-23).
 *
 *  L'écran montrait « qwen4-35b-a3b-compact-1m » ou « resume_fond ». Le nom clair se lit, l'identifiant exact
 *  reste au survol (`title`) : c'est lui qu'on cherche dans une configuration ou un journal. */
const FAMILLES = {
    tiel: "Tiel", qwen: "Qwen", bonsai: "Bonsai", inkling: "Inkling", lfm: "LFM", lightonocr: "LightOnOCR",
    wevisone: "WeVisOne", gyro: "Gyro", saluki: "Saluki", mimo: "MiMo", gemma: "Gemma", mistral: "Mistral",
    llama: "Llama", phi: "Phi", heretic: "Heretic", omni: "Omni", reranker: "Reranker", embedding: "Embedding",
    coder: "Coder", mini: "Mini", nano: "Nano", muse: "Muse", glimmer: "Glimmer", comfyui: "ComfyUI", vision: "vision", compact: "compact", flash: "Flash", agent: "Agent", venus: "Venus", swift: "Swift", jarvis: "voix de Hermes",
    agents: "agents", vl: "vision",
};
/** Détails de fabrication : utiles dans un journal, du bruit dans un menu. */
const BRUIT = /^(a\d+b|mtp|strata|q\d.*|iq\d.*|sq\d+|ud|gguf|latest|instruct|s|it|xs|k|m)$/i;
export function nomModele(tag) {
    if (!tag)
        return "Aucun modèle";
    const base = tag.replace(/^(llamacpp|ollama|local|openrouter)[:/]/, "").split("/").pop() ?? tag;
    const mots = [];
    let fenetre = "";
    for (const m of base.split(/[-_:]+/)) {
        if (/^\d+k$/i.test(m)) {
            fenetre = `${m.slice(0, -1)} k`;
            continue;
        }
        if (/^\d+m$/i.test(m)) {
            fenetre = `${m.slice(0, -1)} M`;
            continue;
        }
        if (/^\d+(\.\d+)?b$/i.test(m)) {
            mots.push(`${m.slice(0, -1).replace(".", ",")} Md`);
            continue;
        }
        if (BRUIT.test(m))
            continue;
        const f = m.match(/^([a-z]+)([\d.]*)$/i);
        const nom = f && FAMILLES[f[1].toLowerCase()];
        mots.push(nom ? `${nom}${f[2] ? ` ${f[2]}` : ""}` : m);
    }
    return `${mots.join(" ") || base}${fenetre ? ` · ${fenetre}` : ""}`;
}
/** Le sujet d'une demande, pour un titre : les listes montraient la consigne brute, coupée avant d'arriver au sujet
 *  (« Confie à un sous-agent (delegate_task) cette recherche : dans /home/… »). Le texte entier reste dans l'infobulle. */
export function sujetDe(texte) {
    const t = (texte ?? "")
        .replace(/^(?:Branche|Détaché) · /, "")
        .replace(/^\[Contexte[^\]]*\]?\s*/i, "")
        .replace(/^\/[\w-]+\s+/, "")
        .replace(/^(?:confie|délègue|demande)s? à un sous-agent[^:]{0,80}:\s*/i, "")
        .replace(/^(?:dans|avec|sur) (\/\S+)\s*,\s*/i, "")
        .replace(/(?:~\/|\/)(?:[\w.@+-]+\/)+([\w.@+-]*)/g, (chemin, fin) => fin || chemin.split("/").filter(Boolean).pop() || chemin)
        .replace(/\s+/g, " ").trim();
    return t ? t[0].toUpperCase() + t.slice(1) : "";
}
/** « 1 tâche », « 3 tâches » : plus de « tâche(s) ». */
export function pluriel(n, un, plusieurs = `${un}s`) {
    return `${n.toLocaleString("fr-FR")} ${Math.abs(n) >= 2 ? plusieurs : un}`;
}
