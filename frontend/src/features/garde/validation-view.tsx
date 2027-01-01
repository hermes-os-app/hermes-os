"use client";

/** Garde › Autonomie et vérification des projets.
 *
 *  Un cadran par niveau : un arc de 270° divisé en crans, un cran par action d'Aegis. Le secteur hachuré (ce qui te
 *  demande à tous les niveaux) est toujours en tête, l'arc en braise ne monte jamais dedans, et seul le niveau en vigueur
 *  prend la braise. Les nombres sont calculés par `garde-logique` avec la comparaison d'Aegis, pas inventés. */
import { useId, useState } from "react";
import { Bouton, EnTete, Segment } from "@/components/braise";
import {
  useAutonomy, useProjects, useRunVerification, useSetAutonomy, useSubsystemStatistics, useVerificationRunners,
} from "@/hooks/use-api";
import { pluriel } from "@/lib/noms";
import { arc, cadrans, type Cadran } from "./garde-logique";
import { effetNiveau, nomAction, nomControle, nomFamille, nomNiveau, nomResultat } from "./garde-noms";
import { CLASSE_CHAMP, Chargement, Erreur, Replie, Tableau, Vide, messageErreur } from "./garde-ui";

const A0 = -225;
const A1 = 45;

export function ValidationView() {
  const autonomie = useAutonomy();
  const regler = useSetAutonomy();
  const d = autonomie.data;
  const niveaux = cadrans(d);
  const idHachures = useId().replace(/:/g, "");

  return (
    <div className="grid min-w-0 gap-10 xl:grid-cols-[minmax(0,1fr)_440px]">
      <div className="min-w-0">
        <EnTete titre="Niveau d'autonomie" />
        {autonomie.isLoading ? <Chargement quoi="Lecture du niveau d'autonomie" />
          : autonomie.isError ? <Erreur quoi="Niveau indisponible" erreur={autonomie.error} />
          : d ? (
            <>
              <p className="mt-3 text-[18px] leading-snug text-hermes-text">
                Aegis est en mode <b className="font-semibold text-[var(--hot)]">{nomNiveau(d.level).toLowerCase()}</b>
                {d.overridden ? ", par ta dérogation." : ", celui de la configuration."}
              </p>
              {d.overridden ? <Bouton className="mt-3" disabled={regler.isPending} onClick={() => regler.mutate(null)}>Revenir au réglage de départ</Bouton> : null}

              <svg width="0" height="0" className="absolute" aria-hidden>
                <defs>
                  <pattern id={idHachures} width="5" height="5" patternTransform="rotate(45)" patternUnits="userSpaceOnUse">
                    <rect width="5" height="5" fill="var(--hermes-bg)" />
                    <line x1="0" y1="0" x2="0" y2="5" stroke="color-mix(in srgb, var(--alarm) 60%, var(--hermes-bg))" strokeWidth="3" />
                  </pattern>
                </defs>
              </svg>
              <div className="mt-4" role="group" aria-label="Niveaux d'autonomie">
                {niveaux.map((n) => (
                  <CadranNiveau key={n.niveau} n={n} hachures={idHachures} occupe={regler.isPending} onChoisir={() => regler.mutate(n.niveau)} />
                ))}
              </div>
              {regler.isError ? <p role="alert" className="mt-4 text-corps text-[var(--alarm)]">Changement refusé : {messageErreur(regler.error)}</p> : null}

              {d.always_validated.length > 0 ? (
                <Replie titre="Toujours à toi, à tous les niveaux" resume={pluriel(d.always_validated.length, "action")}>
                  <ul className="grid gap-x-6 gap-y-1.5 text-corps text-hermes-text [grid-template-columns:repeat(auto-fill,minmax(230px,1fr))]">
                    {d.always_validated.map((c) => <li key={c} title={c}>{nomAction(c)}</li>)}
                  </ul>
                </Replie>
              ) : null}
            </>
          ) : null}
      </div>
      <Verifier />
    </div>
  );
}

/** Une ligne par niveau, son cadran à gauche. Toute la ligne se presse ; le changement passe par Aegis. */
function CadranNiveau({ n, hachures, occupe, onChoisir }: { n: Cadran; hachures: string; occupe: boolean; onChoisir: () => void }) {
  const total = Math.max(n.total, 1);
  const aBloc = A0 + ((A1 - A0) * n.bloquees) / total;
  const aPasse = A0 + ((A1 - A0) * (n.bloquees + n.seules)) / total;
  return (
    <button type="button" onClick={onChoisir} disabled={occupe || n.enVigueur} aria-pressed={n.enVigueur} title={n.niveau}
      aria-label={`Niveau ${nomNiveau(n.niveau)}${n.enVigueur ? ", en vigueur" : ""}`}
      className={`garde-cadran ${n.enVigueur ? "cursor-default" : ""}`}>
      <svg viewBox="0 0 132 118" className={`b-cadran ${n.enVigueur ? "on" : ""}`} aria-hidden>
        <path className="fond" d={arc(A0, A1, 52)} fill="none" strokeWidth={10} />
        <path d={arc(A0, aBloc, 52)} fill="none" strokeWidth={10} stroke={`url(#${hachures})`} />
        <path className="passe" d={arc(aBloc, aPasse, 52)} fill="none" strokeWidth={10} strokeLinecap="round" />
        <text x="66" y="77" textAnchor="middle" fontSize="34" fontWeight="600" fill="currentColor">{n.seules}</text>
      </svg>
      <span className="min-w-0">
        <b className="block text-lu font-semibold text-hermes-text-bright">{nomNiveau(n.niveau)}</b>
        <span className="block text-corps text-hermes-muted">{effetNiveau(n.niveau, n.effet)}</span>
      </span>
      <span className={`flex-none text-corps ${n.enVigueur ? "font-semibold text-[var(--ember)]" : "text-hermes-text"}`}>{n.enVigueur ? "En vigueur" : "Choisir"}</span>
    </button>
  );
}

/* ── Vérifier un projet : le projet, le contrôle, lancer ────────────── */

function Verifier() {
  const runners = useVerificationRunners();
  const projets = useProjects();
  const stats = useSubsystemStatistics();
  const lancer = useRunVerification();
  const [famille, setFamille] = useState("tous");
  const [depot, setDepot] = useState("");
  const [runner, setRunner] = useState("");

  const tous = runners.data ?? [];
  const familles = Array.from(new Set(tous.map((r) => r.kind)));
  const visibles = tous.filter((r) => famille === "tous" || r.kind === famille);
  const services = (stats.data?.services ?? {}) as Record<string, Record<string, unknown>>;
  const issues = ((services.execution_engine?.validator ?? {}) as { outcomes?: Record<string, number> }).outcomes ?? {};
  const resultat = lancer.data;

  return (
    <section className="min-w-0 pb-8 xl:border-l xl:border-[var(--line)] xl:pl-8">
      <EnTete titre="Vérifier un projet" />
      <label className="mt-3 block text-corps text-hermes-text-bright">
        Dossier du projet
        <input list="garde-projets" value={depot} onChange={(e) => setDepot(e.target.value)} placeholder="Choisis un projet ou écris un chemin" className={`${CLASSE_CHAMP} mt-1.5 w-full`} />
      </label>
      <datalist id="garde-projets">{(projets.data ?? []).map((p) => <option key={p.id} value={p.root_path ?? ""}>{p.name}</option>)}</datalist>

      <fieldset className="mt-5">
        <legend className="mb-1.5 text-corps text-hermes-text-bright">Contrôle à lancer</legend>
        {familles.length > 1 ? (
          <div className="mb-2 overflow-x-auto">
            <Segment label="Famille" valeur={famille} onChange={setFamille}
              options={[{ id: "tous", label: "Tous" }, ...familles.map((f) => ({ id: f, label: nomFamille(f) }))]} />
          </div>
        ) : null}
        {runners.isLoading ? <Chargement quoi="Lecture des contrôles" />
          : runners.isError ? <Erreur quoi="Contrôles illisibles" erreur={runners.error} />
          : tous.length === 0 ? <Vide>Aucun contrôle disponible.</Vide>
          : (
            <div data-testid="runners">
              {visibles.map((r) => (
                <label key={r.name} className="garde-ligne cursor-pointer !justify-start" title={`${r.name} · ${r.description}`}>
                  <input type="radio" name="garde-controle" value={r.name} checked={runner === r.name} onChange={() => setRunner(r.name)} className="h-[18px] w-[18px] accent-[var(--ember)]" />
                  <span className="!ml-0 text-hermes-text-bright">{nomControle(r.name)}</span>
                </label>
              ))}
            </div>
          )}
      </fieldset>

      <Bouton className="mt-4" variante="p" disabled={!depot.trim() || !runner || lancer.isPending}
        onClick={() => lancer.mutate({ repo_path: depot.trim(), runner: runner })}>{lancer.isPending ? "Vérification en cours…" : "Lancer la vérification"}</Bouton>
      <div role="status">
        {resultat ? (
          <p className={`mt-3 text-lu font-medium ${resultat.ran ? (resultat.passed ? "text-[var(--ok)]" : "text-[var(--alarm)]") : "text-[var(--hot)]"}`}>
            {resultat.ran ? (resultat.passed ? "Tout passe." : "Le contrôle échoue.") : `Pas lancé : ${nomResultat(resultat.verdict)}.`}
          </p>
        ) : null}
      </div>
      {lancer.isError ? <p role="alert" className="mt-2 text-corps text-[var(--alarm)]">{messageErreur(lancer.error)}</p> : null}
      {resultat?.reason ? <p className="mt-1 text-corps text-hermes-muted">{resultat.reason}</p> : null}
      {resultat?.output ? <pre className="b-mono mt-2 max-h-72 overflow-y-auto whitespace-pre-wrap text-petit text-hermes-text">{resultat.output}</pre> : null}

      {Object.keys(issues).length ? (
        <div className="mt-6">
          <Replie titre="Résultats des missions" resume={pluriel(Object.values(issues).reduce((a, b) => a + b, 0), "tâche vérifiée", "tâches vérifiées")}>
            <Tableau legende="Résultats des tâches vérifiées" colonnes={["Résultat", { t: "Tâches", n: true }]}>
              {Object.entries(issues).map(([k, v]) => <tr key={k}><th scope="row">{nomResultat(k)}</th><td className="n">{v}</td></tr>)}
            </Tableau>
          </Replie>
        </div>
      ) : null}
    </section>
  );
}
