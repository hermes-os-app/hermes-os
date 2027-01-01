"use client";

import { useMemo, useState } from "react";
import { Bouton, Etiquette } from "@/components/braise";
import { useDireAuTravail, useSuiteTravail, useValiderPlan } from "@/hooks/use-factory";
import { nomModele, pluriel } from "@/lib/noms";
import { factoryClient, type CommentaireFactory, type DetailTravailFactory, type TravailFactory } from "@/services/client";
import { estTerminal } from "@/features/factory/modele";
import { QuestionAChoix } from "@/features/conversation/question-a-choix";
import { attendLePlan } from "./blocage";
import { lireDiff } from "./diff";
import { nomRole } from "./noms";

/** Ce que l'opérateur décide d'un travail : son plan avant le code, une consigne pendant, une remarque ou une suite après. */

const erreur = (e: unknown) => (e instanceof Error ? e.message : String(e ?? ""));
const enLignes = (s: string) => s.split("\n").map((l) => l.trim()).filter(Boolean);

/** « Quelle couleur ? (choix : bleu / vert) » : la question, et les réponses que le rédacteur propose. */
export function questionLue(q: string): { question: string; choix: string[] } {
  const m = /^(.*?)\s*\(choix\s*:\s*(.+)\)\s*\.?$/i.exec(q);
  return m ? { question: m[1], choix: m[2].split(" / ").map((c) => c.trim()).filter(Boolean) } : { question: q, choix: [] };
}

/** Le plan, corrigeable, avant la première ligne de code. Une réponse aux questions le fait réécrire avec elle. */
export function PlanAValider({ t }: { t: DetailTravailFactory }) {
  const valider = useValiderPlan();
  const questions = t.questions ?? [];
  const [reponses, setReponses] = useState("");
  const [taches, setTaches] = useState(() => (t.plan ?? []).map((p) => ({ id: p.id, titre: p.titre, objectif: p.objectif })));
  const [criteres, setCriteres] = useState(() => (t.criteres ?? []).join("\n"));
  const [dependances, setDependances] = useState(false);
  const [remontrer, setRemontrer] = useState(true);
  if (!attendLePlan(t)) return null;
  const repond = !!reponses.trim();
  const partir = () => valider.mutate({
    id: t.id, accords: dependances ? ["dependance"] : [], criteres: enLignes(criteres),
    ...(repond ? { reponses: reponses.trim(), remontrer } : { taches }),
  });
  const bouge = (i: number, pas: number) => setTaches((l) => {
    const n = [...l];
    [n[i], n[i + pas]] = [n[i + pas], n[i]];
    return n;
  });
  return (
    <section className="space-y-4 rounded-lg border border-hermes-gold/60 p-4" aria-label="Plan à valider">
      <h3 className="text-lu font-medium text-hermes-text-bright">{questions.length ? "Une réponse, puis il code" : "Son plan te va ?"}</h3>
      {questions.length > 0 && (
        <div className="space-y-2">
          {questions.map((q) => {
            const { question, choix } = questionLue(q);
            const ligne = reponses.split("\n").find((l) => l.startsWith(`${question} `));
            if (!choix.length) return <p key={q} className="text-corps text-hermes-text">{question}</p>;
            if (ligne) return <p key={q} className="border-l-2 border-hermes-gold/50 pl-3 text-corps text-hermes-text">{ligne}</p>;
            return <QuestionAChoix key={q} question={question} choix={choix} recommande={choix[0]}
              onRepondre={(r) => setReponses((x) => `${x.trimEnd()}${x.trim() ? "\n" : ""}${question} ${Array.isArray(r) ? r.join(", ") : r}`)} />;
          })}
          <textarea aria-label="Ta réponse à ses questions" value={reponses} onChange={(e) => setReponses(e.target.value)} rows={3} maxLength={4000}
            placeholder="Ta réponse. Sans réponse, il suit ce que dit le plan." className="b-champ w-full" />
          {repond && (
            <label className="flex items-center gap-2 text-corps text-hermes-text">
              <input type="checkbox" checked={remontrer} onChange={(e) => setRemontrer(e.target.checked)} />Me remontrer le plan corrigé avant de coder
            </label>
          )}
        </div>
      )}
      {!repond && (
        <ol className="space-y-2">
          {taches.map((x, i) => (
            <li key={x.id} className="flex items-center gap-1.5">
              <span className="b-mono w-5 flex-none text-petit text-hermes-muted">{i + 1}</span>
              <input aria-label={`Tâche ${i + 1}`} value={x.titre} maxLength={200} title={x.objectif}
                onChange={(e) => setTaches((l) => l.map((y, j) => (j === i ? { ...y, titre: e.target.value, objectif: `${e.target.value}\n${t.plan?.find((p) => p.id === y.id)?.objectif ?? ""}` } : y)))}
                className="b-champ min-w-0 flex-1" />
              <Bouton petit variante="f" disabled={i === 0} aria-label={`Monter la tâche ${i + 1}`} onClick={() => bouge(i, -1)}>↑</Bouton>
              <Bouton petit variante="f" disabled={taches.length < 2} aria-label={`Retirer la tâche ${i + 1}`} onClick={() => setTaches((l) => l.filter((_, j) => j !== i))}>Retirer</Bouton>
            </li>
          ))}
        </ol>
      )}
      <label className="block space-y-1.5">
        <span className="block text-corps font-medium text-hermes-text">Ce qui prouvera que c&apos;est réussi, un par ligne</span>
        <textarea value={criteres} onChange={(e) => setCriteres(e.target.value)} rows={Math.min(8, Math.max(3, enLignes(criteres).length))} className="b-champ w-full" />
      </label>
      <label className="flex items-start gap-3 text-corps text-hermes-text">
        <input type="checkbox" className="mt-0.5" checked={dependances} onChange={(e) => setDependances(e.target.checked)} />
        <span>D&apos;accord d&apos;avance pour de nouvelles bibliothèques
          <span className="block text-petit text-hermes-muted">Sinon il te le demande à la fin. Accès, mise en ligne et base de données se demandent toujours à part.</span></span>
      </label>
      <Bouton variante="p" disabled={valider.isPending || !enLignes(criteres).length || (!repond && taches.length === 0 && !!t.plan?.length)} onClick={partir}>
        {valider.isPending ? "Envoi…" : repond ? "Envoyer ma réponse" : questions.length ? "Continuer sans répondre" : "Valider et coder"}
      </Bouton>
      {valider.isError && <p role="alert" className="text-petit text-hermes-alarm">{erreur(valider.error)}</p>}
    </section>
  );
}

/** Parler au travail sans l'arrêter. */
export function ParlerAuTravail({ t }: { t: TravailFactory }) {
  const dire = useDireAuTravail();
  const [texte, setTexte] = useState("");
  if (estTerminal(t.statut) || attendLePlan(t) || t.statut === "BLOCKED" || t.statut === "WAITING_APPROVAL") return null;
  return (
    <form className="space-y-1.5" aria-label="Parler au travail" onSubmit={(e) => {
      e.preventDefault();
      if (texte.trim()) dire.mutate({ id: t.id, texte: texte.trim() }, { onSuccess: () => setTexte("") });
    }}>
      <div className="flex gap-2">
        <input aria-label="Consigne en cours de travail" value={texte} onChange={(e) => setTexte(e.target.value)} maxLength={4000}
          placeholder="Lui dire quelque chose, sans l'arrêter" className="b-champ min-w-0 flex-1" />
        <Bouton type="submit" petit disabled={!texte.trim() || dire.isPending}>Envoyer</Bouton>
      </div>
      {dire.data && <p role="status" className="text-petit text-hermes-muted">{dire.data.recue ? "Reçu, il en tient compte tout de suite." : "Noté, il en tiendra compte à la prochaine étape."}</p>}
      {dire.isError && <p role="alert" className="text-petit text-hermes-alarm">{erreur(dire.error)}</p>}
    </form>
  );
}

const TON = { haute: "text-hermes-arc", moyenne: "text-hermes-gold", basse: "text-hermes-alarm", "non jugé": "text-hermes-muted" } as const;

/** Cinq lignes, et la confiance : des contrôles passés sur des contrôles faits, jamais l'avis d'un modèle. */
export function BilanCourt({ t }: { t: DetailTravailFactory }) {
  const { bilan: b, confiance: c } = t;
  if (!b || !(estTerminal(t.statut) || t.statut === "WAITING_APPROVAL" || t.statut === "BLOCKED")) return null;
  const lignes: [string, string][] = [["Fait", b.fait], ["Testé", b.teste], ["Non vérifié", b.non_verifie], ["À décider", b.a_decider], ["Ensuite", b.ensuite]];
  return (
    <section className="space-y-1.5" aria-label="Bilan">
      <Etiquette>Bilan</Etiquette>
      {c && c.sur > 0 && (
        <p className="text-corps"><span className={TON[c.niveau]}>Confiance {c.niveau}</span> <span className="text-hermes-muted">: {c.passes} contrôles passés sur {c.sur}</span></p>
      )}
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-corps">
        {lignes.map(([k, v]) => <div key={k} className="contents"><dt className="text-hermes-muted">{k}</dt><dd className="break-words text-hermes-text">{v}</dd></div>)}
      </dl>
      {(t.remplacements ?? []).map((x) => (
        <p key={`${x.role}-${x.attendu}-${x.servi}`} className="text-corps text-hermes-gold" title={x.raison || undefined}>
          Modèle remplacé en route, étape {nomRole(x.role)} : {nomModele(x.servi)} au lieu de {nomModele(x.attendu)}.
        </p>
      ))}
    </section>
  );
}

/** Les photos du résultat, prises pendant la vérification. */
export function Captures({ t }: { t: DetailTravailFactory }) {
  const prises = t.changements?.rendu?.captures ?? [];
  if (!prises.length) return null;
  return (
    <section className="space-y-1.5" aria-label="Photos du résultat">
      <Etiquette>Photos du résultat</Etiquette>
      <div className="flex gap-3 overflow-x-auto pb-1">
        {prises.map((p, n) => (
          <a key={p.fichier} href={factoryClient.urlCapture(t.id, n)} target="_blank" rel="noreferrer" className="flex-none space-y-1">
            {/* eslint-disable-next-line @next/next/no-img-element -- photo servie par le backend, pas un visuel du site */}
            <img src={factoryClient.urlCapture(t.id, n)} alt={`Résultat, vue ${p.vue ?? n + 1}`} loading="lazy" className="h-48 max-w-[320px] rounded-lg border border-hermes-border object-cover object-top" />
            <span className="block text-petit text-hermes-muted">{p.vue ?? `vue ${n + 1}`}</span>
          </a>
        ))}
      </div>
    </section>
  );
}

/** Demander la suite d'un travail fini, ou le corriger avant de l'accorder, sans tout réexpliquer. */
export function ContinuerTravail({ t, commentaires = [], apres }: { t: TravailFactory; commentaires?: CommentaireFactory[]; apres?: () => void }) {
  const suite = useSuiteTravail();
  const [demande, setDemande] = useState("");
  const [complet, setComplet] = useState(false);
  if (t.statut !== "COMPLETED" && t.statut !== "WAITING_APPROVAL") return null;
  const attend = t.statut === "WAITING_APPROVAL";
  const vide = !demande.trim() && !commentaires.length;
  return (
    <form className="space-y-2" aria-label="Continuer ce travail" onSubmit={(e) => {
      e.preventDefault();
      if (!vide) suite.mutate({ id: t.id, demande: demande.trim(), commentaires, rapide: !complet }, { onSuccess: () => { setDemande(""); apres?.(); } });
    }}>
      <textarea aria-label="Ce qui doit changer" value={demande} onChange={(e) => setDemande(e.target.value)} rows={2} maxLength={20000}
        placeholder={attend ? "Ce qu'il doit corriger avant ton accord" : "La suite, ou ce qui doit changer. Il se souvient du travail."} className="b-champ w-full" />
      <div className="flex flex-wrap items-center gap-3">
        <Bouton type="submit" petit variante="p" disabled={vide || suite.isPending}>
          {suite.isPending ? "Envoi…" : `${attend ? "Faire corriger" : "Continuer ce travail"}${commentaires.length ? ` (${pluriel(commentaires.length, "remarque")})` : ""}`}
        </Bouton>
        {!attend && (
          <label className="flex items-center gap-2 text-petit text-hermes-muted">
            <input type="checkbox" checked={complet} onChange={(e) => setComplet(e.target.checked)} />Gros changement : parcours complet
          </label>
        )}
      </div>
      {suite.data && <p role="status" className="text-petit text-hermes-arc">C&apos;est parti : « {suite.data.titre} ».</p>}
      {suite.isError && <p role="alert" className="text-petit text-hermes-alarm">{erreur(suite.error)}</p>}
    </form>
  );
}

const COULEUR = { ajout: "text-hermes-arc", retrait: "text-hermes-alarm", bloc: "text-hermes-muted", ctx: "" } as const;
const SIGNE = { ajout: "+", retrait: "−", bloc: " ", ctx: " " } as const;

/** Le diff, où chaque ligne se commente d'un clic ; les remarques partent ensemble. */
export function DiffCommentable({ t, patch }: { t: TravailFactory; patch: string }) {
  const fichiers = useMemo(() => lireDiff(patch).fichiers, [patch]);
  const [notes, setNotes] = useState<(CommentaireFactory & { cle: string })[]>([]);
  const [cible, setCible] = useState<{ cle: string; fichier: string; ligne: number; extrait: string } | null>(null);
  const [texte, setTexte] = useState("");
  const poser = () => {
    if (!cible || !texte.trim()) return;
    setNotes((l) => [...l.filter((x) => x.cle !== cible.cle), { ...cible, texte: texte.trim() }]);
    setCible(null); setTexte("");
  };
  const commentable = t.statut === "COMPLETED" || t.statut === "WAITING_APPROVAL";
  return (
    <div className="space-y-3">
      <div role="region" tabIndex={0} aria-label="Changements ligne à ligne" className="max-h-[420px] overflow-auto rounded-lg border border-hermes-border b-mono text-petit leading-5">
        {fichiers.map((f) => (
          <div key={f.chemin} className="min-w-max">
            <p className="sticky left-0 border-b border-hermes-border px-3 py-1.5 text-hermes-text-bright">{f.chemin}</p>
            {f.lignes.map((l, i) => {
              const ligne = l.nouveau ?? l.ancien;
              const cle = `${f.chemin}:${i}`;
              const note = notes.find((x) => x.cle === cle);
              const corps = <><span className="inline-block w-10 select-none pr-2 text-right text-hermes-muted">{ligne ?? ""}</span><span className={`whitespace-pre ${COULEUR[l.nature]}`}>{SIGNE[l.nature]} {l.texte}</span></>;
              return (
                <div key={cle}>
                  {commentable && ligne != null
                    ? <button type="button" className="block w-full px-1 text-left hover:bg-hermes-elevated" aria-label={`Commenter la ligne ${ligne} de ${f.chemin} : ${l.texte.trim()}`}
                        onClick={() => { setCible({ cle, fichier: f.chemin, ligne, extrait: l.texte.trim().slice(0, 200) }); setTexte(note?.texte ?? ""); }}>{corps}</button>
                    : <div className="px-1">{corps}</div>}
                  {note && cible?.cle !== cle && <p className="sticky left-0 max-w-[560px] px-12 py-1 font-sans text-hermes-gold">{note.texte}</p>}
                  {cible?.cle === cle && (
                    <div className="sticky left-0 flex max-w-[560px] gap-2 px-3 py-2">
                      <input autoFocus aria-label="Ta remarque sur cette ligne" value={texte} onChange={(e) => setTexte(e.target.value)} maxLength={1000}
                        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); poser(); } if (e.key === "Escape") setCible(null); }}
                        placeholder="Ta remarque" className="b-champ min-w-0 flex-1" />
                      <Bouton petit variante="p" onClick={poser} disabled={!texte.trim()}>Noter</Bouton>
                      {note && <Bouton petit variante="f" onClick={() => { setNotes((x) => x.filter((y) => y.cle !== cle)); setCible(null); }}>Retirer</Bouton>}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        ))}
      </div>
      {commentable && <p className="text-petit text-hermes-muted">Clique une ligne pour la commenter. Tes remarques partent ensemble.</p>}
      <ContinuerTravail t={t} commentaires={notes.map(({ cle: _cle, ...n }) => n)} apres={() => setNotes([])} />
    </div>
  );
}
