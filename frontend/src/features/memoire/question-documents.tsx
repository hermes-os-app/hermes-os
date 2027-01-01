"use client";

import { useState } from "react";
import { Bouton, Champ, Etiquette } from "@/components/braise";
import { useIndexerDocuments, useResearch } from "@/hooks/use-api";

/** F4 (2026-09-28) : une question posée aux documents indexés.
 *
 *  `/research` existait sans interface. Minerva ne répond qu'à partir des
 *  passages retrouvés et doit dire quand ils ne contiennent pas la
 *  réponse ; l'écran montre donc les passages à côté de la réponse, et
 *  signale une réponse produite sans aucun passage — elle ne s'appuie sur
 *  rien de ce qui est indexé. */
export function QuestionDocuments({ documentsIndexes }: { documentsIndexes: number | null }) {
  const [question, setQuestion] = useState("");
  const recherche = useResearch();
  const resultat = recherche.data;

  return (
    <section aria-label="Interrogation des documents">
      <form
        className="flex items-center gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (question.trim()) recherche.mutate(question.trim());
        }}
      >
        <div className="b-champ flex-1" style={{ height: 54, fontSize: 17 }}>
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Que disent mes documents sur…"
            aria-label="Question aux documents"
          />
        </div>
        <Bouton type="submit" variante="p" disabled={recherche.isPending || !question.trim()}>
          {recherche.isPending ? "Recherche…" : "Demander"}
        </Bouton>
      </form>
      <p className="mt-2 text-petit text-hermes-dim">
        Minerva, RAG local : la réponse ne se fonde que sur les passages retrouvés ·{" "}
        {documentsIndexes == null ? "index non lu" : `${documentsIndexes} document(s) indexé(s)`}
      </p>
      {recherche.isError && (
        <p role="alert" className="mt-2 text-petit text-[var(--alarm)]">
          {String(recherche.error?.message ?? recherche.error)}
        </p>
      )}
      {documentsIndexes === 0 && !resultat && (
        <p className="mt-2 text-corps text-hermes-muted">
          Aucun document indexé : Minerva répondra qu&apos;elle ne trouve rien. Indexe d&apos;abord un fichier ou un
          dossier avec « Indexer un chemin » en bas de l&apos;écran.
        </p>
      )}
      {resultat && (
        <div className="mt-5 space-y-4">
          {resultat.passages.length === 0 && (
            <p className="text-petit text-[var(--hot)]">
              Aucun passage retrouvé : la réponse ci-dessous ne s&apos;appuie sur aucun document indexé.
            </p>
          )}
          {resultat.passages.some((p) => p.classement === "embedding") && (
            <p className="text-petit text-[var(--hot)]">
              Reranker indisponible : passages classés par la seule distance d&apos;embedding, moins fiable.
            </p>
          )}
          <div translate="no" className="max-w-[60rem] whitespace-pre-wrap text-[15px] leading-relaxed text-hermes-text-bright">{resultat.answer}</div>
          <div className="b-mono text-petit text-hermes-dim">modèle {resultat.model} · {resultat.tier}</div>
          {resultat.passages.length > 0 && (
            <ol className="b-liste">
              {resultat.passages.map((p, i) => (
                <li key={p.id} className="flex items-start gap-3 py-2.5">
                  <span className="b-mono text-petit text-hermes-dim">[{i + 1}]</span>
                  <div className="min-w-0 flex-1">
                    <div className="b-mono text-petit text-hermes-muted">
                      {String(p.metadata?.source ?? p.metadata?.source_path ?? "source inconnue")}
                      {p.relevance != null
                        ? ` · pertinence ${p.relevance.toFixed(2)}`
                        : p.distance != null && ` · distance ${p.distance.toFixed(3)}`}
                    </div>
                    <div translate="no" className="mt-0.5 text-corps text-hermes-muted">{p.content.slice(0, 280)}</div>
                  </div>
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
    </section>
  );
}

/** Indexe un fichier ou un dossier de la machine (sous ALLOWED_PATHS).
 *  2026-09-28 : l'index était vide faute de moyen d'y mettre quoi que ce
 *  soit depuis le cockpit. */
export function IndexerChemin() {
  const [chemin, setChemin] = useState("");
  const indexation = useIndexerDocuments();
  const indexe = indexation.data;
  return (
    <div>
      <form
        className="flex items-center gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (chemin.trim()) indexation.mutate(chemin.trim());
        }}
      >
        <Etiquette>Indexer un chemin</Etiquette>
        <Champ className="flex-1">
          <input
            value={chemin}
            onChange={(e) => setChemin(e.target.value)}
            placeholder="/chemin/vers/un/fichier-ou-dossier"
            aria-label="Chemin à indexer"
          />
        </Champ>
        <Bouton type="submit" disabled={indexation.isPending || !chemin.trim()}>
          {indexation.isPending ? "Indexation…" : "Indexer"}
        </Bouton>
      </form>
      {indexation.isPending && (
        // Mesuré le 2026-09-28 : ~20 s par passage de 500 mots, l'embedding
        // tourne sur le CPU (G-46). Un dossier de trente notes prend des
        // minutes — le dire évite de croire la requête bloquée.
        <p className="mt-1.5 text-petit text-hermes-muted">
          Environ 20 s par page de 500 mots, sur le processeur : un dossier peut prendre plusieurs minutes.
        </p>
      )}
      {indexation.isError && (
        <p role="alert" className="mt-1.5 text-petit text-[var(--hot)]">
          {String(indexation.error?.message ?? indexation.error)}
        </p>
      )}
      {indexe && (
        <p className={`mt-1.5 text-petit ${indexe.indexed ? "text-hermes-muted" : "text-[var(--hot)]"}`}>
          {indexe.indexed
            ? `${indexe.format === "dossier" ? `${indexe.units} fichier(s)` : "1 fichier"} indexé(s), ${indexe.chunks} passage(s)`
            : `Rien d'indexé : ${indexe.reason ?? "raison inconnue"}`}
          {/* Synchronisation incrémentale : un dossier ré-indexé ne refait
              que ce qui a changé — le dire, sans quoi « 0 fichier indexé »
              se lirait comme un échec. */}
          {(indexe.unchanged ?? 0) > 0 && ` · ${indexe.unchanged} déjà à jour`}
          {(indexe.removed ?? 0) > 0 && ` · ${indexe.removed} retiré(s)`}
          {indexe.warnings.length > 0 && ` · ${indexe.warnings.length} ignoré(s)`}
        </p>
      )}
    </div>
  );
}
