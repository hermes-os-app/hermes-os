"use client";

import { createContext, useContext, useId, useState } from "react";
import { Bouton } from "@/components/braise";
import { MarkdownMessage } from "./markdown-message";
import type { QuestionFinie, QuestionPosee } from "@/services/conversation-stream";

/** Un choix tient sur une ligne ; ce qui suit est son aperçu (un bout de code, une mise en page, un texte proposé). */
export const couper = (choix: string): { titre: string; apercu: string } => {
  const [titre, ...reste] = choix.split("\n");
  return { titre: titre.trim(), apercu: reste.join("\n").trim() };
};

/** Une question et ses réponses cliquables, avec « Autre » pour les mots de l'opérateur (sa demande du 2026-12-24). Un seul
 *  composant pour tout ce qui propose un choix : une question de l'agent en plein tour, un bloc `choix` dans une réponse, une
 *  question de l'Atelier. Un choix simple part d'un clic ; un choix multiple se valide. */
export function QuestionAChoix({ question, choix, recommande, multiple = false, occupe = false, erreur, onRepondre, onPasser }: {
  question: string; choix: string[]; recommande?: string; multiple?: boolean; occupe?: boolean; erreur?: string;
  onRepondre: (reponse: string | string[]) => void; onPasser?: () => void;
}) {
  const nom = useId();
  const [pris, setPris] = useState<string[]>([]);
  const [autre, setAutre] = useState(false);
  const [texte, setTexte] = useState("");
  // Des aperçus se comparent avant de choisir : le clic montre, « Choisir » répond. Sans aperçu, un clic répond, comme avant.
  const avecApercu = !multiple && choix.some((c) => couper(c).apercu);
  const [vu, setVu] = useState(() => (recommande && choix.includes(recommande) ? recommande : choix[0] ?? ""));
  const libre = autre || !choix.length;
  const basculer = (c: string) => setPris((l) => (l.includes(c) ? l.filter((x) => x !== c) : [...l, c]));
  const reponses = [...pris.map((c) => couper(c).titre), ...(libre && texte.trim() ? [texte.trim()] : [])];
  const envoyer = () => { if (reponses.length) onRepondre(multiple ? reponses : reponses[0]); };
  return (
    <div role="group" aria-labelledby={nom} className="my-2 max-w-[640px] space-y-3 rounded-lg border border-hermes-gold/50 bg-hermes-elevated/30 px-4 py-3.5">
      <p id={nom} className="whitespace-pre-line text-corps font-medium text-hermes-text-bright">{question}</p>
      {multiple && <p className="text-petit text-hermes-muted">Plusieurs réponses possibles.</p>}
      <div className="flex flex-col gap-2">
        {choix.map((c) => {
          const actif = avecApercu ? !autre && vu === c : pris.includes(c);
          return (
            <button key={c} type="button" disabled={occupe} aria-pressed={multiple || avecApercu ? actif : undefined}
              onClick={() => { if (avecApercu) { setVu(c); setAutre(false); } else if (multiple) basculer(c); else onRepondre(couper(c).titre); }}
              className={`min-h-11 rounded-lg border px-3.5 py-2 text-left text-corps transition-colors disabled:opacity-50 ${actif
                ? "border-hermes-sodium bg-hermes-elevated text-hermes-text-bright" : "border-hermes-border text-hermes-text hover:border-hermes-sodium hover:bg-hermes-elevated"}`}>
              {couper(c).titre}{c === recommande && <span className="ml-2 text-petit text-hermes-gold">conseillé</span>}
            </button>
          );
        })}
        {choix.length > 0 && (
          <button type="button" disabled={occupe} aria-expanded={autre} onClick={() => setAutre((a) => !a)}
            className="min-h-11 rounded-lg border border-dashed border-hermes-border px-3.5 py-2 text-left text-corps text-hermes-muted hover:text-hermes-text-bright disabled:opacity-50">Autre…</button>
        )}
      </div>
      {avecApercu && !autre && (
        <div aria-live="polite" className="max-h-[45vh] overflow-auto rounded-lg border border-hermes-border px-3 py-2 text-corps">
          {couper(vu).apercu ? <MarkdownMessage content={couper(vu).apercu} /> : <p className="text-hermes-muted">Pas d&apos;aperçu pour ce choix.</p>}
        </div>
      )}
      {libre && (
        <textarea autoFocus={autre} aria-label="Ta réponse" value={texte} rows={2} maxLength={4000} disabled={occupe} onChange={(e) => setTexte(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); envoyer(); } }}
          placeholder="Ta réponse, ou une remarque" className="b-champ w-full" />
      )}
      {(libre || multiple || avecApercu || onPasser) && (
        <div className="flex flex-wrap gap-2">
          {avecApercu && !autre && <Bouton petit variante="p" disabled={occupe} onClick={() => onRepondre(couper(vu).titre)}>{occupe ? "Envoi…" : `Choisir « ${couper(vu).titre} »`}</Bouton>}
          {(libre || multiple) && <Bouton petit variante="p" disabled={occupe || !reponses.length} onClick={envoyer}>{occupe ? "Envoi…" : "Répondre"}</Bouton>}
          {onPasser && <Bouton petit variante="f" disabled={occupe} onClick={onPasser}>Passer</Bouton>}
        </div>
      )}
      {erreur && <p role="alert" className="text-petit text-hermes-red">{erreur}</p>}
    </div>
  );
}

export interface QuestionEntry extends QuestionPosee {
  etat: "attente" | "envoi" | QuestionFinie["issue"];
  reponse?: string | string[] | null;
  erreur?: string;
}

/** La question de l'agent dans son tour : à répondre, puis relisible en une ligne. */
export function CarteQuestion({ q, onRepondre }: { q: QuestionEntry; onRepondre: (id: string, reponse: string | string[] | null) => void }) {
  if (q.etat === "attente" || q.etat === "envoi") {
    return <QuestionAChoix question={q.question} choix={q.choix} recommande={q.recommande} multiple={q.multiple} occupe={q.etat === "envoi"} erreur={q.erreur}
      onRepondre={(r) => onRepondre(q.id, r)} onPasser={() => onRepondre(q.id, null)} />;
  }
  const dit = Array.isArray(q.reponse) ? q.reponse.join(", ") : q.reponse;
  return (
    <p className="my-2 border-l-2 border-hermes-gold/50 pl-3 text-corps text-hermes-muted">
      {q.question} <span className="text-hermes-text-bright">{q.etat === "repondue" ? dit : q.etat === "passee" ? "Question passée" : "Sans réponse à temps"}</span>
    </p>
  );
}

/** Où part la réponse à un bloc `choix` écrit dans un message : le message suivant. Absent, le bloc se lit sans se cliquer. */
export const ChoisirDansLeFil = createContext<((texte: string) => void) | null>(null);

/** « Question ? » puis « - option » par ligne, son aperçu en retrait dessous. Rien de reconnaissable (bloc en cours d'écriture) : `null`. */
export function lireChoix(brut: string): { question: string; choix: string[] } | null {
  const question: string[] = [], choix: string[] = [];
  let retrait = 0;
  for (const ligne of brut.split("\n")) {
    const puce = /^(\s*)[-*•]\s+(.*)$/.exec(ligne);
    if (puce && (!choix.length || puce[1].length <= retrait)) { retrait = puce[1].length; choix.push(puce[2].trim()); }
    else if (choix.length && /^\s/.test(ligne)) choix[choix.length - 1] += `\n${ligne.slice(retrait + 2)}`;
    else if (ligne.trim()) question.push(ligne.trim());
  }
  const gardes = choix.map((c) => c.trimEnd()).filter((c) => c && !/^autre\b/i.test(c));
  return question.length && gardes.length > 1 ? { question: question.join("\n"), choix: [...new Set(gardes)].slice(0, 6) } : null;
}

export function BlocChoix({ brut }: { brut: string }) {
  const envoyer = useContext(ChoisirDansLeFil);
  const [fait, setFait] = useState("");
  const lu = lireChoix(brut);
  if (!lu) return <p className="whitespace-pre-line text-corps">{brut}</p>;
  if (fait || !envoyer) {
    return <div className="my-2 border-l-2 border-hermes-gold/50 pl-3 text-corps text-hermes-muted">{lu.question}{" "}
      <span className="text-hermes-text-bright">{fait || lu.choix.map((c) => couper(c).titre).join(" · ")}</span></div>;
  }
  return <QuestionAChoix question={lu.question} choix={lu.choix} recommande={lu.choix[0]} onRepondre={(r) => {
    const texte = Array.isArray(r) ? r.join(", ") : r;
    setFait(texte);
    envoyer(texte);
  }} />;
}
