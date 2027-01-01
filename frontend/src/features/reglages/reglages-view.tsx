"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Bouton, Segment } from "@/components/braise";
import { useAutonomy, useSetAutonomy } from "@/hooks/use-api";
import { usePreferences, type Animations, type Contraste, type Langue, type Mode, type TailleTexte } from "@/hooks/use-preferences";
import { useCockpitStore } from "@/hooks/use-store";
import { useTelephone } from "@/hooks/use-telephone";
import { choisirTheme, useChoixTheme, type ChoixTheme } from "@/features/theme/choix-theme";
import { useEtatPaletteOmarchy } from "@/features/theme/omarchy-theme-bridge";
import { effetNiveau, nomNiveau } from "@/features/garde/garde-noms";
import { useMaj, aMettreAJour } from "@/features/system/mises-a-jour";
import { pluriel } from "@/lib/noms";
import { DossiersLecture } from "./dossiers-lecture";
import { Raccourcis, RACCOURCIS_CLAVIER } from "./raccourcis";
import { NavigateurAssistant } from "./navigateur-assistant";

/** Un réglage : ce que c'est, ce que ça change, et la commande à droite. `mots` sert à la recherche. */
interface Reglage { titre: string; effet: ReactNode; commande: ReactNode; mots: string; large?: boolean }
interface Section { id: string; titre: string; reglages: Reglage[] }

const sansAccent = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

/** Réglages (2026-12-23) : le thème était dans le rail, la voix dans Dialogue, l'autonomie dans Garde et les
 *  notifications dans la file du Studio. Ils se trouvent ici ; ce qui demande un écran entier garde son lieu et y
 *  mène en un clic. */
export function ReglagesView() {
  const [cherche, setCherche] = useState("");
  const setActiveView = useCockpitStore((s) => s.setActiveView);
  const { operateurVisible, basculerOperateur } = useCockpitStore();
  const { tailleTexte, animations, projetsEssai, mode, contraste, langue, regler } = usePreferences();
  const theme = useChoixTheme();
  const palette = useEtatPaletteOmarchy();
  const { data: maj } = useMaj();
  const majs = aMettreAJour(maj).length;
  const ouvrir = (vue: string, libelle: string, onglet?: string) => (
    <Bouton petit onClick={() => setActiveView(vue, onglet)}>{libelle}</Bouton>
  );

  const sections: Section[] = [
    {
      id: "apparence", titre: "Apparence", reglages: [
        {
          titre: "Mode", mots: "mode simple complet debutant avance arsenal garde detail",
          effet: mode === "simple" ? "L'Arsenal, les mesures de la machine et le détail de la Garde sont repliés. Hermes OS fait et surveille la même chose."
            : "Tout est affiché. Le mode Simple garde le Dialogue, le quotidien et tes travaux, et replie le reste.",
          commande: <Segment<Mode> label="Mode" valeur={mode} onChange={(v) => regler({ mode: v })}
            options={[{ id: "simple", label: "Simple" }, { id: "complet", label: "Complet" }]} />,
        },
        {
          titre: "Langue de l'interface", mots: "langue anglais francais english language",
          effet: langue === "en" ? "Les écrans sont en anglais. Ce que tu as écrit et ce que Hermes répond ne changent pas." : "Les écrans sont en français. Hermes répond dans la langue où tu lui écris.",
          commande: <Segment<Langue> label="Langue de l'interface" valeur={langue} onChange={(v) => regler({ langue: v })}
            options={[{ id: "fr", label: "Français" }, { id: "en", label: "English" }]} />,
        },
        {
          titre: "Couleurs", mots: "theme couleur braise omarchy sombre clair",
          effet: theme === "omarchy"
            ? palette.isError || palette.data?.available === false
              ? "Aucun thème Omarchy lu sur ce PC : ce sont les couleurs de Hermes OS (Braise) qui s'affichent."
              : `Suit ton thème Omarchy${palette.data?.theme ? ` (${palette.data.theme})` : ""} et change avec lui.`
            : "Les couleurs propres à Hermes OS, quel que soit ton thème Omarchy.",
          commande: <Segment<ChoixTheme> label="Couleurs" valeur={theme} onChange={choisirTheme}
            options={[{ id: "omarchy", label: "Omarchy" }, { id: "braise", label: "Braise" }]} />,
        },
        {
          titre: "Taille du texte", mots: "taille texte police zoom lisible grand",
          effet: "Agrandit tout le texte de l'interface, menus et tableaux compris.",
          commande: <Segment<string> label="Taille du texte" valeur={String(tailleTexte)}
            onChange={(v) => regler({ tailleTexte: Number(v) as TailleTexte })}
            options={[{ id: "100", label: "Normale" }, { id: "115", label: "Grande" }, { id: "130", label: "Très grande" }, { id: "150", label: "Maximale" }]} />,
        },
        {
          titre: "Contraste", mots: "contraste lisible vue accessibilite filet gris",
          effet: "Fort : les textes gris passent au clair, les filets se voient et le clavier laisse un cadre épais.",
          commande: <Segment<Contraste> label="Contraste" valeur={contraste} onChange={(v) => regler({ contraste: v })}
            options={[{ id: "normal", label: "Normal" }, { id: "fort", label: "Fort" }]} />,
        },
        {
          titre: "Animations", mots: "animation mouvement carte graphique gpu calme",
          effet: "Les réduire libère la carte graphique et repose les yeux. Pendant un rendu du Studio, elles s'arrêtent toujours.",
          commande: <Segment<Animations> label="Animations" valeur={animations} onChange={(v) => regler({ animations: v })}
            options={[{ id: "systeme", label: "Normales" }, { id: "reduites", label: "Réduites" }]} />,
        },
        {
          titre: "Projets d'essai", mots: "projet essai banc factory menu cacher",
          effet: projetsEssai ? "Affichés dans les menus avec les autres." : "Ceux que créent les bancs et la Factory sont cachés des menus. Rien n'est effacé.",
          commande: <Bouton petit aria-pressed={projetsEssai} onClick={() => regler({ projetsEssai: !projetsEssai })}>{projetsEssai ? "Cacher" : "Afficher"}</Bouton>,
        },
        {
          titre: "Nuée du téléphone", mots: "nuee operateur 3d figure foyer telephone",
          effet: operateurVisible ? "Affichée sur le Foyer du téléphone. Sur ordinateur, elle vit dans la barre de gauche." : "Masquée jusqu'à la prochaine ouverture.",
          commande: <Bouton petit aria-pressed={operateurVisible} onClick={basculerOperateur}>{operateurVisible ? "Masquer" : "Afficher"}</Bouton>,
        },
      ],
    },
    {
      id: "voix", titre: "Voix et notifications", reglages: [
        {
          titre: "Voix de l'assistant et micro", mots: "voix micro ecoute parole jarvis pocket whisper",
          effet: "Choisir la voix, sa vitesse, le micro et le mot d'éveil.",
          commande: ouvrir("voice", "Ouvrir la voix"),
        },
        { titre: "Notifications sur ce PC", mots: "notification alerte bureau", effet: <EffetNotifications />, commande: <CommandeNotifications /> },
        {
          titre: "Téléphones", mots: "telephone appareil appairer mobile android notification push",
          effet: "Relier un téléphone, voir ceux qui le sont, retirer un appareil perdu.",
          commande: ouvrir("security", "Gérer les téléphones"),
        },
      ],
    },
    {
      id: "securite", titre: "Autonomie et sécurité", reglages: [
        { titre: "Autonomie de l'agent", mots: "autonomie aegis niveau full permission accord securite", effet: <EffetAutonomie />, commande: <CommandeAutonomie /> },
        {
          titre: "Dossiers que l'assistant peut lire", mots: "dossier acces lecture coffre obsidian projet fichier disque", large: true,
          effet: "En plus du projet lié à la conversation. Il lit leurs fichiers et ne modifie que ceux marqués « écriture » ; les clés et les mots de passe restent masqués.",
          commande: <DossiersLecture />,
        },
        {
          titre: "Navigateur de l'assistant", mots: "navigateur internet page web site connexion compte chromium fenetre", large: true,
          effet: "Sa propre fenêtre, séparée de ton navigateur : il n'a que les comptes où tu te connectes dedans. Vaut dès la prochaine conversation.",
          commande: <NavigateurAssistant />,
        },
        {
          titre: "Historique des décisions", mots: "registre audit decision approbation historique",
          effet: "Tout ce qui a été autorisé, refusé, ou qui a attendu ton accord.",
          commande: ouvrir("governance", "Voir l'historique"),
        },
      ],
    },
    {
      id: "modeles", titre: "Modèles", reglages: [
        {
          titre: "Quel modèle fait quoi", mots: "modele role affectation chat code factory",
          effet: "Le modèle du chat, celui qui écrit le code, celui qui relit.",
          commande: ouvrir("roles", "Ouvrir les rôles"),
        },
        {
          titre: "Compétences de l'agent", mots: "competence skill outil mcp capacite",
          effet: "Ce que l'agent sait faire, et ce que tu lui permets d'utiliser.",
          commande: ouvrir("capacites", "Ouvrir les compétences"),
        },
      ],
    },
    {
      id: "systeme", titre: "Système", reglages: [
        {
          titre: "Mises à jour", mots: "mise a jour version update strata llama hermes agent",
          effet: majs ? pluriel(majs, "mise à jour disponible", "mises à jour disponibles") : maj ? "Tout est à jour." : "Lecture en cours…",
          commande: ouvrir("system", majs ? "Voir et installer" : "Voir les versions", "maj"),
        },
        {
          titre: "Sauvegardes", mots: "sauvegarde copie restaurer point de retour",
          effet: "Prendre une copie de l'état de Hermes OS, ou revenir à une ancienne.",
          commande: ouvrir("system", "Ouvrir les sauvegardes", "instantanes"),
        },
        {
          titre: "Services", mots: "service demarrer arreter redemarrer comfyui",
          effet: "Ce qui tourne en arrière-plan, et ce que tu peux arrêter pour libérer de la mémoire.",
          commande: ouvrir("system", "Voir les services"),
        },
      ],
    },
    {
      id: "raccourcis", titre: "Raccourcis clavier", reglages: RACCOURCIS_CLAVIER.map((g) => ({
        titre: g.ou, mots: `raccourci clavier touche ${g.touches.map(([, fait]) => fait).join(" ")}`, large: true, effet: null, commande: <Raccourcis touches={g.touches} />,
      })),
    },
  ];

  const telephone = useTelephone();
  const q = sansAccent(cherche.trim());
  // Pas de clavier au téléphone : ses raccourcis n'y servent à rien.
  const visibles = sections.filter((s) => !(telephone && s.id === "raccourcis"))
    .map((s) => ({ ...s, reglages: q ? s.reglages.filter((r) => sansAccent(`${s.titre} ${r.titre} ${r.mots}`).includes(q)) : s.reglages }))
    .filter((s) => s.reglages.length);

  return (
    <div className="reglages">
      <div className="reglages-cote">
        <label className="reglages-cherche">
          <span className="sr-only">Chercher un réglage</span>
          <input type="search" value={cherche} onChange={(e) => setCherche(e.target.value)} placeholder="Chercher" />
        </label>
        <nav aria-label="Parties des réglages">
          {visibles.map((s) => (
            <button key={s.id} type="button" onClick={() => document.getElementById(`reg-${s.id}`)?.scrollIntoView({ block: "start", behavior: "smooth" })}>{s.titre}</button>
          ))}
        </nav>
      </div>
      <div className="reglages-liste">
      {visibles.map((s) => (
        <section key={s.id} aria-labelledby={`reg-${s.id}`}>
          <h2 id={`reg-${s.id}`}>{s.titre}</h2>
          {s.reglages.map((r) => (
            <div key={r.titre} className={`reglage ${r.large ? "large" : ""}`}>
              <div><h3>{r.titre}</h3>{r.effet ? <p>{r.effet}</p> : null}</div>
              <div className="commande">{r.commande}</div>
            </div>
          ))}
        </section>
      ))}
      {visibles.length === 0 ? <p role="status">Aucun réglage ne correspond à « {cherche} ».</p> : null}
      </div>
    </div>
  );
}

function usePermissionNotifications() {
  const [etat, setEtat] = useState<NotificationPermission | "absent">("default");
  useEffect(() => { setEtat(typeof Notification === "undefined" ? "absent" : Notification.permission); }, []);
  return [etat, setEtat] as const;
}

function EffetNotifications() {
  const [etat] = usePermissionNotifications();
  return <>{etat === "granted" ? "Activées : tu es prévenu quand un travail finit et que cette fenêtre est cachée."
    : etat === "denied" ? "Refusées dans le navigateur. Pour les rétablir : l'icône à gauche de l'adresse, puis Notifications."
    : etat === "absent" ? "Ce navigateur n'en propose pas." : "Être prévenu quand un travail finit et que cette fenêtre est cachée."}</>;
}

function CommandeNotifications() {
  const [etat, setEtat] = usePermissionNotifications();
  if (etat !== "default") return null;
  return <Bouton petit variante="p" onClick={() => void Notification.requestPermission().then(setEtat)}>Activer</Bouton>;
}

export function EffetAutonomie() {
  const { data } = useAutonomy();
  if (!data) return <>Lecture en cours…</>;
  const effet = effetNiveau(data.level, data.levels.find((l) => l.name === data.level)?.effect);
  return (
    <>
      <b>{nomNiveau(data.level)}.</b> {effet}
      {data.expire_a ? <> Prend fin le {new Date(data.expire_a * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" })}, puis retour au niveau « {nomNiveau("medium")} ».</> : null}
    </>
  );
}

function CommandeAutonomie() {
  const { data } = useAutonomy();
  const regler = useSetAutonomy();
  const [vise, setVise] = useState<string | null>(null);
  const options = useMemo(() => (data?.levels ?? []).map((l) => ({ id: l.name, label: nomNiveau(l.name) })), [data?.levels]);
  if (!data) return null;
  // Resserrer s'applique tout de suite ; élargir demande une confirmation, c'est le sens qui engage.
  const rang = (n: string) => data.levels.findIndex((l) => l.name === n);
  const choisir = (n: string) => (rang(n) > rang(data.level) ? setVise(n) : regler.mutate(n));
  return (
    <div className="flex flex-col items-end gap-2">
      <Segment<string> label="Niveau d'autonomie" valeur={data.level} onChange={choisir} options={options} />
      {data.expire_a ? <Bouton petit disabled={regler.isPending} onClick={() => regler.mutate(data.level)}>Prolonger de 30 jours</Bouton> : null}
      {vise ? (
        <div className="flex items-center gap-2">
          <span>Passer à « {nomNiveau(vise)} » ?</span>
          <Bouton petit variante="p" onClick={() => { regler.mutate(vise); setVise(null); }}>Confirmer</Bouton>
          <Bouton petit onClick={() => setVise(null)}>Garder</Bouton>
        </div>
      ) : null}
      {regler.isError ? <span role="alert" className="text-hermes-alarm">Le changement n&apos;a pas été enregistré.</span> : null}
    </div>
  );
}
