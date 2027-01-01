"use client";

import { useState } from "react";
import { Repli, Tableau, styles } from "@/features/atelier/pieces";
import { useIntelligenceEvolution, useModelIntelligence } from "@/hooks/use-api";
import { DecisionsRoutage } from "./evolution-decisions";
import { Derives, JugementRoutage, MesuresConfiguration, ReglagesAppris, RoutageShadow } from "./evolution-lateral";
import { constat, ecluses } from "./evolution-logique";
import { Progres } from "./progres";
import { EvolutionPropositions, NomOperateur } from "./evolution-propositions";

const CLE_NOM = "arsenal-operateur";

/** Arsenal › Évolution — ce que Hermes remarque et propose. D'abord les constats, regroupés ; les écarts des modèles servis,
 *  seulement s'il y en a ; le reste (choix des modèles, réglages appris, mesures) se déplie.
 *  Rien ne s'applique sans validation ; un gain annoncé est une estimation du moteur, jamais une mesure. */
export function EvolutionView() {
  const evo = useIntelligenceEvolution();
  const modeles = useModelIntelligence();
  const [operateur, setOperateur] = useState(() => { try { return window.localStorage.getItem(CLE_NOM) ?? ""; } catch { return ""; } });
  const nommer = (nom: string) => { setOperateur(nom); try { window.localStorage.setItem(CLE_NOM, nom); } catch { /* stockage interdit */ } };
  const propositions = evo.data?.proposals ?? [];

  return (
    <div className="space-y-6">
      <Progres />
      <h3 className="border-t border-hermes-border pt-6 text-lu font-medium text-hermes-text-bright">Le choix des modèles</h3>
      <div>
        <p className="text-lu text-hermes-text">{evo.isSuccess ? constat(propositions) : "Lecture de ce que Hermes a remarqué…"}</p>
        <p className="mt-1 text-corps text-hermes-muted">Rien ne s&apos;applique sans ton accord. Un réglage appliqué est vérifié ensuite, et retiré s&apos;il fait pire.</p>
      </div>
      <NomOperateur valeur={operateur} onChange={nommer} />
      <Derives operateur={operateur} />
      <EvolutionPropositions operateur={operateur} />
      <div>
        <Repli titre="Pourquoi Hermes a choisi tel modèle"><DecisionsRoutage /></Repli>
        <Repli titre="Réglages appris"><ReglagesAppris /></Repli>
        <Repli titre="Ses choix de modèle sont-ils bons ?"><JugementRoutage /></Repli>
        <Repli titre="Essais en parallèle"><RoutageShadow /></Repli>
        <Repli titre="Vitesse et réussite par réglage"><MesuresConfiguration /></Repli>
        <Repli titre="Le parcours d'une proposition">
          <Tableau nom="Étapes d'une proposition">
            <thead><tr><th scope="col">Étape</th><th scope="col">Ce qui est compté</th><th scope="col" className={styles.n}>Nombre</th></tr></thead>
            <tbody>
              {ecluses(propositions, modeles.data?.data?.total_runs ?? null).map((e) => (
                <tr key={e.cle}><th scope="row">{e.etiquette}</th><td>{e.sous}</td><td className={styles.n}>{e.n === null ? "non mesuré" : e.n.toLocaleString("fr-FR")}</td></tr>
              ))}
            </tbody>
          </Tableau>
        </Repli>
      </div>
    </div>
  );
}
