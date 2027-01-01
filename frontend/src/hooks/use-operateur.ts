"use client";

import { useEffect, useMemo, useState } from "react";
import { useCockpitStore } from "@/hooks/use-store";
import { useListeExecutions } from "@/hooks/use-executions";
import { useEtatFactory } from "@/hooks/use-factory";
import { useQualifActive } from "@/hooks/use-qualification";
import { POSTURES, type EtatOperateur } from "@/lib/operateur-etats";
import {
  ETATS_PRODUITS,
  TOPICS_SUIVIS as TOPICS,
  choisirEtat,
  type Sources,
} from "@/lib/operateur-activites";

/**
 * D'où l'opérateur tient sa posture (HOS-182, refondu avec le robot 3D).
 *
 * Des topics que le backend publie réellement, et de rien d'autre : la
 * table vit dans `lib/operateur-activites.ts` et
 * `backend/tests/test_table_operateur_pointe_sur_de_vrais_topics.py` la
 * confronte à `collect_known_topics()`.
 *
 * ## Ce qui a changé, et pourquoi
 *
 * L'opérateur s'arrêtait parfois avant la fin de la tâche : une posture
 * durait une `tenue` fixe après son dernier événement, et la lecture ne
 * regardait que les 200 derniers. Il suit maintenant des **activités
 * ouvertes** — début, fin — tenues par le store à l'arrivée de chaque
 * événement. Un benchmark, une compaction, un rôle de Factory, une mission
 * autonome durent exactement ce que dure la tâche. Le détail et les
 * garde-fous (plafond, réconciliation) sont dans le module.
 *
 * ## Les sources interrogées
 *
 * Trois lectures déjà faites ailleurs servent de filet : la campagne de
 * qualification active, les exécutions vivantes, les travaux de la
 * Factory. Elles couvrent une page rechargée en cours de tâche — l'événement
 * de début est alors perdu pour de bon — et elles ferment une activité
 * dont l'événement de fin s'est perdu. Quand rien n'est actif et que rien
 * n'est signalé, la posture est `repos` : le repos est l'information.
 *
 * ## Deux postures sans topic
 *
 * `ecoute` et `parole` n'en auront jamais : la dictée et la synthèse vivent
 * dans le navigateur. Le Voice Center les déclare par `signalerOperateur()`,
 * comme le chat déclare ce que son flux fait — ce signal local prime.
 */

/** Les topics que la table couvre. Exporté pour que les tests puissent
 *  vérifier qu'ils existent bien côté backend. */
export const TOPICS_SUIVIS = TOPICS;

/** Les postures qu'un événement peut réellement produire. */
export const ETATS_DEDUITS: ReadonlySet<EtatOperateur> = ETATS_PRODUITS;

export interface LectureOperateur {
  etat: EtatOperateur;
  libelle: string;
  teinte: string;
  /** Pourquoi la figure fait ce qu'elle fait : un nom d'événement, une
   *  activité, ou la raison du repli. Affiché sous la figure. */
  signal: string;
}

export function useOperateur(): LectureOperateur {
  const registre = useCockpitStore((s) => s.activitesOperateur);
  const local = useCockpitStore((s) => s.operateurLocal);

  // La vue d'exécution, pas `/missions` : celle-ci dit `RUNNING` pour une
  // mission qu'aucune marche ne porte plus (redémarrage), et l'opérateur
  // « réfléchissait » alors indéfiniment devant un système au repos —
  // mesuré le 2026-10-08, une mission interrompue depuis six jours.
  const executions = useListeExecutions();
  const qualification = useQualifActive();
  const factory = useEtatFactory(false);

  const sources = useMemo<Sources>(() => {
    const s: Sources = {};
    if (executions.data) {
      s.executions = {
        vu: executions.dataUpdatedAt,
        actifs: executions.data.filter((x) => x.vivant && (x.phase === "en_cours" || x.phase === "planification")).length,
      };
    }
    const q = qualification.data?.active;
    if (qualification.data) {
      s.qualification = {
        vu: qualification.dataUpdatedAt,
        actifs: q ? 1 : 0,
        libelle: q ? `benchmark · ${q.faites}/${q.faites + q.a_faire}` : undefined,
      };
    }
    if (factory.data) {
      s.factory = {
        vu: factory.dataUpdatedAt,
        actifs: factory.data.actifs ?? 0,
        attente: factory.data.par_etat?.WAITING_APPROVAL ?? 0,
      };
    }
    return s;
  }, [executions.data, executions.dataUpdatedAt, qualification.data, qualification.dataUpdatedAt, factory.data, factory.dataUpdatedAt]);

  // Le battement ne sert qu'à relire l'horloge à l'instant exact où un
  // candidat cesse d'être vrai.
  const [battement, setBattement] = useState(0);

  const { etat, signal, reveil } = useMemo(() => {
    void battement;
    const maintenant = Date.now();
    // Le local prime : un onglet qui streame sait ce qu'il fait à la
    // milliseconde, là où le bus ne l'apprendra qu'après coup.
    if (local && local.expire > maintenant) {
      return { etat: local.etat, signal: local.signal, reveil: local.expire };
    }
    const c = choisirEtat(registre, sources, maintenant);
    return { etat: c.etat, signal: c.signal, reveil: c.prochain };
  }, [registre, sources, local, battement]);

  // Une seule minuterie, posée à l'instant exact où un candidat échoit —
  // plutôt qu'un battement à la seconde qui réveillerait l'arbre soixante
  // fois par minute pour ne rien changer.
  useEffect(() => {
    if (reveil === null) return;
    const delai = Math.max(0, reveil - Date.now()) + 40;
    const minuteur = setTimeout(() => setBattement((b) => b + 1), delai);
    return () => clearTimeout(minuteur);
  }, [reveil]);

  const p = POSTURES[etat];
  return { etat, libelle: p.libelle, teinte: p.teinte, signal };
}
