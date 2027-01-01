"use client";

import { useEffect, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { Fenetre } from "@/features/arsenal/choisir-role";
import { quotidienClient as client, type ArticleDTO, type QuotidienDTO, type TicketDTO } from "@/services/client";
import { pluriel } from "@/lib/noms";
import { lisible, type Faire } from "./gestes";
import { ArretsMagasin, useMagasin } from "./magasin";
import { Braises, NueeBudget } from "./nuees";
import { enBase64 } from "./relies";
import { estReleve, euros, nombreDArticles, source } from "./semaine-logique";
import st from "./onglets.module.css";

/** Les courses : le vrai prix dans chaque enseigne, avec d'où il vient, et chaque article qui se change d'un geste. */

export function Vignette({ a, taille = 46 }: { a: Pick<ArticleDTO, "texte" | "photo" | "rayon">; taille?: number }) {
  const [ratee, setRatee] = useState("");
  return (
    <span className={st.vignette}>
      {a.photo && ratee !== a.photo
        // eslint-disable-next-line @next/next/no-img-element -- servie par ce PC, déjà réduite à 200 px
        ? <img src={client.photo(a.photo)} alt="" loading="lazy" onError={() => setRatee(a.photo)} />
        : <Braises texte={a.texte} rayon={a.rayon} taille={taille} />}
    </span>
  );
}

function Remplacer({ a, enseigne, faire, fermer }: { a: ArticleDTO; enseigne: string; faire: Faire; fermer: () => void }) {
  const [texte, setTexte] = useState("");
  const p = useQuery({ queryKey: ["quotidien-produits", a.id, a.texte], queryFn: () => client.produits(a.id), staleTime: 300_000 });
  return (
    <Fenetre titre={`Remplacer ${a.texte.toLowerCase()}`} onFermer={fermer}>
      <form className={`${st.ajout} mb-3`} onSubmit={(e) => { e.preventDefault(); if (texte.trim()) void faire(() => client.article(a.id, { texte })).then((ok) => { if (ok) fermer(); }); }}>
        <input aria-label="Ce que tu prends à la place" placeholder="Un autre article : lait d'avoine" value={texte} onChange={(e) => setTexte(e.target.value)} />
        <button type="submit" disabled={!texte.trim()}>Remplacer</button>
      </form>
      {p.isPending ? <p className={st.note}>Lecture des produits relevés…</p> : p.error ? <p role="alert" className="text-[var(--alarm)]">{lisible(p.error)}</p>
        : p.data?.produits.length ? <p className={st.note}>Ou choisis le produit exact : sa photo et son prix suivront.</p>
          : <p className={st.note}>Aucun produit relevé pour cet article.</p>}
      <div className={st.produits}>
        {p.data?.produits.map((x) => (
          <button key={x.code} onClick={() => void faire(() => client.article(a.id, { produit: x })).then((ok) => { if (ok) fermer(); })}>
            <Vignette a={{ texte: a.texte, rayon: a.rayon, photo: x.photo }} />
            <span className={st.nom}><b translate="no">{x.nom}</b><small translate="no">{[x.marque, x.taille].filter(Boolean).join(", ")}</small></span>
            <span className={st.prix}>{x.prix[enseigne] ? euros(x.prix[enseigne]) : Object.values(x.prix)[0] ? <>{euros(Object.values(x.prix)[0])}<small translate="no">{Object.keys(x.prix)[0]}</small></> : null}</span>
          </button>
        ))}
      </div>
    </Fenetre>
  );
}

function Detail({ a, enseigne, enseignes, faire }: { a: ArticleDTO; enseigne: string; enseignes: string[]; faire: Faire }) {
  const [remplace, setRemplace] = useState(false);
  const [prix, setPrix] = useState<string | null>(null);
  const p = a.prix[enseigne];
  const plats = [...new Set(a.pour.map((x) => x.plat))];
  return (
    <div className={st.detail}>
      <div className={st.quantite}>
        <button className={st.cran} aria-label={`Moins de ${a.texte}`} onClick={() => void faire(() => client.article(a.id, { cran: -1 }), true)}>−</button>
        <b>{a.quantite || "1"}</b>
        <button className={st.cran} aria-label={`Plus de ${a.texte}`} onClick={() => void faire(() => client.article(a.id, { cran: 1 }), true)}>+</button>
        <Bouton onClick={() => setRemplace(true)}>Remplacer</Bouton>
        <Bouton onClick={() => void faire(() => client.auPlacardDepuis(a.id))}>J&apos;en ai déjà</Bouton>
        <button className={st.lien} onClick={() => void faire(() => client.retirer(a.id))}>Retirer</button>
      </div>
      <div className={st.comparer}>
        {enseignes.map((e) => <div key={e}><span translate="no">{e}</span><span>{a.prix[e] ? euros(a.prix[e]!.prix) : "?"} <small className={st.note}>{source(a.prix[e])}</small></span></div>)}
      </div>
      {a.produit ? <p className={st.note} translate="no">{[a.produit.nom, a.produit.marque, a.produit.taille].filter(Boolean).join(", ")}</p> : null}
      {plats.length ? <p className={st.note}>Pour : <span translate="no">{plats.join(", ")}</span>.</p> : null}
      {prix === null ? <p><button className={st.lien} onClick={() => setPrix(p ? p.prix.toFixed(2).replace(".", ",") : "")}>Corriger le prix</button></p> : (
        <form className={st.quantite} onSubmit={(e) => { e.preventDefault(); void faire(async () => { await client.article(a.id, { prix, enseigne }); return { dit: `${a.texte} : ton prix passe devant les autres.` }; }).then((ok) => { if (ok) setPrix(null); }); }}>
          <label className={st.note} htmlFor={`prix-${a.id}`}>Prix vu chez <span translate="no">{enseigne}</span> pour {a.quantite || "un"}</label>
          <input id={`prix-${a.id}`} className="b-champ" inputMode="decimal" autoFocus value={prix} onChange={(e) => setPrix(e.target.value)} style={{ width: 90 }} />
          <Bouton type="submit" disabled={!prix.trim()}>Enregistrer</Bouton>
        </form>
      )}
      {remplace ? <Remplacer a={a} enseigne={enseigne} faire={faire} fermer={() => setRemplace(false)} /> : null}
    </div>
  );
}

function Article({ a, ouvert, ouvrir, enseigne, enseignes, faire }: { a: ArticleDTO; ouvert: boolean; ouvrir: () => void; enseigne: string; enseignes: string[]; faire: Faire }) {
  const p = a.prix[enseigne];
  return (
    <div className={st.article} data-fait={a.fait}>
      <button role="checkbox" aria-checked={a.fait} aria-label={a.texte} className={st.coche} onClick={() => void faire(() => client.article(a.id, { fait: !a.fait }), true)}>{a.fait ? "✓" : ""}</button>
      <Vignette a={a} />
      <button className={st.nom} aria-expanded={ouvert} onClick={ouvrir}><b translate="no">{a.texte}</b><small>{a.quantite || "Changer la quantité"}</small></button>
      <div className={st.prix}>{p ? euros(p.prix) : ""}<small data-estime={!estReleve(p)}>{source(p)}</small></div>
      {ouvert ? <Detail a={a} enseigne={enseigne} enseignes={enseignes} faire={faire} /> : null}
    </div>
  );
}

/** Le ticket est lu sur ce PC, puis relu par l'utilisateur : une photo floue ne fausse pas les prix en silence. */
function Ticket({ t, faire, fermer }: { t: TicketDTO; faire: Faire; fermer: () => void }) {
  const [enseigne, setEnseigne] = useState(t.enseigne);
  const [lignes, setLignes] = useState(() => t.lignes.map((l) => ({ ...l, garde: true })));
  const poser = (i: number, v: Partial<(typeof lignes)[number]>) => setLignes((x) => x.map((l, n) => (n === i ? { ...l, ...v } : l)));
  const gardees = lignes.filter((l) => l.garde && l.nom.trim() && l.prix > 0);
  return (
    <Fenetre titre="Vérifie le ticket" onFermer={fermer}>
      <label className={st.quantite}><span className={st.note}>Magasin</span><input className="b-champ" value={enseigne} onChange={(e) => setEnseigne(e.target.value)} /></label>
      <p className={`${st.note} my-3`}>Corrige ce qui est mal lu, décoche ce qui n&apos;est pas un article. Ce qui est sur ta liste sera coché.</p>
      <div className={st.ticket}>
        {lignes.map((l, i) => (
          <label key={i}>
            <input type="checkbox" checked={l.garde} aria-label={`Garder ${l.nom}`} onChange={(e) => poser(i, { garde: e.target.checked })} />
            <input className="b-champ" aria-label={`Article ${i + 1}`} value={l.nom} onChange={(e) => poser(i, { nom: e.target.value })} />
            <input className="b-champ" aria-label={`Prix de ${l.nom}`} type="number" step="0.01" min="0" value={l.prix} onChange={(e) => poser(i, { prix: e.target.valueAsNumber || 0 })} />
          </label>
        ))}
      </div>
      <div className={st.gestes}>
        <Bouton variante="p" disabled={!gardees.length || !enseigne.trim()} onClick={() => void faire(async () => {
          const r = await client.retenirTicket({ enseigne, le: t.le, lignes: gardees });
          return { dit: `${pluriel(r.prix, "prix retenu", "prix retenus")}${r.coches ? `, ${pluriel(r.coches, "article coché", "articles cochés")}` : ""}.` };
        }).then((ok) => { if (ok) fermer(); })}>Retenir {pluriel(gardees.length, "prix", "prix")}</Bouton>
        <Bouton onClick={fermer}>Laisser tomber</Bouton>
      </div>
    </Fenetre>
  );
}

function LireTicket({ faire, nom = "Lire un ticket" }: { faire: Faire; nom?: string }) {
  const [lit, setLit] = useState(false);
  const [lu, setLu] = useState<TicketDTO | null>(null);
  const lire = (f?: File) => {
    if (!f) return;
    setLit(true);
    void faire(async () => { setLu(await client.lireTicket(f.name, await enBase64(f))); }, true).finally(() => setLit(false));
  };
  return (
    <>
      <label className="b-bouton" style={{ cursor: "pointer" }}>{lit ? "Lecture du ticket…" : nom}
        <input type="file" className="sr-only" accept="image/*,.pdf" disabled={lit} onChange={(e) => { lire(e.target.files?.[0]); e.target.value = ""; }} />
      </label>
      {lu ? <Ticket t={lu} faire={faire} fermer={() => setLu(null)} /> : null}
    </>
  );
}

function AuMagasin({ d, enseigne, faire, fermer }: { d: QuotidienDTO; enseigne: string; faire: Faire; fermer: () => void }) {
  const m = useMagasin(d.courses.rayons);
  const reste = m.articles.filter((a) => !a.fait).length;
  useEffect(() => {
    const touche = (e: KeyboardEvent) => { if (e.key === "Escape") fermer(); };
    window.addEventListener("keydown", touche);
    // L'écran d'un téléphone s'éteint entre deux rayons.
    let veille: { release: () => Promise<void> } | null = null;
    void (navigator as Navigator & { wakeLock?: { request: (t: "screen") => Promise<{ release: () => Promise<void> }> } }).wakeLock?.request("screen").then((v) => { veille = v; }).catch(() => undefined);
    return () => { window.removeEventListener("keydown", touche); void veille?.release(); };
  }, [fermer]);
  const rayons = [...new Set(m.articles.map((a) => a.rayon))];
  return createPortal(
    <div className={st.magasin} role="dialog" aria-modal="true" aria-label="Au magasin"><div>
      <div className={st.gestes}><h2 className="mr-auto">{reste ? `Encore ${pluriel(reste, "article")}` : "Tout est pris"}</h2><Bouton onClick={fermer}>Fermer</Bouton></div>
      {m.enAttente ? <p role="status" className={st.note}>Pas de réseau : {pluriel(m.enAttente, "article coché", "articles cochés")} ici, le PC le saura au retour.</p> : null}
      {rayons.map((r) => (
        <section key={r}><h3>{r}</h3>
          {m.articles.filter((a) => a.rayon === r).map((a) => (
            <div key={a.id} className={st.article} data-fait={a.fait}>
              <button role="checkbox" aria-checked={a.fait} aria-label={a.texte} className={st.coche} onClick={() => m.cocher(a.id, !a.fait)}>{a.fait ? "✓" : ""}</button>
              <Vignette a={a} taille={58} />
              <button className={st.nom} tabIndex={-1} onClick={() => m.cocher(a.id, !a.fait)}><b translate="no">{a.texte}</b><small>{a.quantite}</small></button>
              <div className={st.prix}>{a.prix[enseigne] ? euros(a.prix[enseigne]!.prix) : ""}</div>
            </div>
          ))}
        </section>
      ))}
      <div className={st.gestes}>
        <Bouton variante="p" disabled={m.enAttente > 0 || !m.articles.some((a) => a.fait)} onClick={() => void faire(async () => {
          const { retires } = await client.ranger();
          return { dit: `Courses finies : ${pluriel(retires, "article rangé", "articles rangés")}.` };
        }).then((ok) => { if (ok) fermer(); })}>Courses finies</Bouton>
        <LireTicket faire={faire} nom="Photographier le ticket" />
      </div>
    </div></div>, document.body);
}

export function Courses({ d, faire }: { d: QuotidienDTO; faire: Faire }) {
  const [saisie, setSaisie] = useState("");
  const [ouvert, setOuvert] = useState("");
  const [choisie, setChoisie] = useState("");
  const [magasin, setMagasin] = useState(false);
  const { rayons, enseignes, habituels, prix_en_cours: enCours } = d.courses;
  const e = enseignes.find((x) => x.nom === choisie) ?? enseignes[0];
  const max = d.reglages.budget_max, noms = enseignes.map((x) => x.nom);
  const coches = rayons.flatMap((r) => r.articles).filter((a) => a.fait).length;
  const ajouter = (ev: FormEvent) => {
    ev.preventDefault();
    const textes = saisie.split(/[,\n]| et /).map((t) => t.trim()).filter(Boolean);
    if (textes.length) void faire(() => client.articles(textes)).then((ok) => { if (ok) setSaisie(""); });
  };
  return (
    <section className={`${st.cadre} ${st.zoneCourses}`} aria-label="Courses">
      <ArretsMagasin />
      <div className={st.barre}><h2>Courses</h2><LireTicket faire={faire} /><Bouton variante="p" disabled={!rayons.length} onClick={() => setMagasin(true)}>Je suis au magasin</Bouton></div>
      {e && rayons.length ? (
        <>
          <div className={st.budget}>
            <p><b>{euros(e.total)}</b><small className={e.total > max ? "text-[var(--alarm)]" : st.note}>{e.total > max ? `${euros(e.total - max)} de trop, plafond ${max} €` : `plafond ${max} € par semaine`}</small></p>
            <div className={st.budgetBande}><NueeBudget part={max ? e.total / max : 0} /></div>
            {enCours ? <p className={st.note} role="status">Relevé des prix en cours…</p> : null}
          </div>
          <div className={st.enseignes} role="group" aria-label="Magasin">
            {enseignes.map((x) => (
              <button key={x.nom} aria-pressed={x.nom === e.nom} onClick={() => setChoisie(x.nom)}>
                <b translate="no">{x.nom}</b>{euros(x.total)}<small>{x.releves} prix relevés sur {nombreDArticles(x)}{x.sans_prix ? `, ${x.sans_prix} sans prix` : ""}</small>
              </button>
            ))}
          </div>
        </>
      ) : null}
      <form className={st.ajout} onSubmit={ajouter}>
        <input aria-label="Articles à ajouter" placeholder="Il manque quelque chose ? beurre, 2 citrons" value={saisie} onChange={(ev) => setSaisie(ev.target.value)} />
        <button type="submit" disabled={!saisie.trim()}>Ajouter</button>
      </form>
      <div className={st.liste}>
        {rayons.length ? null : <p className={`${st.note} pt-4`}>La liste est vide. Les ingrédients des repas s&apos;y ajoutent seuls ; écris ici ce qui manque.</p>}
        {rayons.map((r) => (
          <div key={r.nom}><h3>{r.nom}</h3>
            {r.articles.map((a) => <Article key={a.id} a={a} ouvert={ouvert === a.id} ouvrir={() => setOuvert((o) => (o === a.id ? "" : a.id))} enseigne={e?.nom ?? ""} enseignes={noms} faire={faire} />)}
          </div>
        ))}
        {coches ? <Bouton className="mt-4" onClick={() => void faire(client.ranger)}>Ranger {pluriel(coches, "article coché", "articles cochés")}</Bouton> : null}
      </div>
      {habituels.length ? (
        <div className={st.habitudes}><small>D&apos;habitude tu prends aussi</small>
          {habituels.map((x) => <button key={x} className={st.puce} onClick={() => void faire(() => client.articles([x]))}>+ <span translate="no">{x}</span></button>)}
        </div>
      ) : null}
      {magasin ? <AuMagasin d={d} enseigne={e?.nom ?? ""} faire={faire} fermer={() => setMagasin(false)} /> : null}
    </section>
  );
}
