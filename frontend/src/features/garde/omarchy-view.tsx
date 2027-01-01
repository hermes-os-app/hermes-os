"use client";

/** Garde › Omarchy : le nuancier des thèmes installés. On choisit un échantillon, puis on l'applique : la demande
 *  passe par Aegis (`omarchy.theme.set`) et le changement est relu avant d'être annoncé. Le reste (état du bureau,
 *  commandes, fichiers de réglages, extensions) est replié : on y vient quand quelque chose ne va pas. */
import { useEffect, useState } from "react";
import { pluriel } from "@/lib/noms";
import { Bouton } from "@/components/braise";
import { useCockpitStore } from "@/hooks/use-store";
import {
  useOmarchyCapabilities, useOmarchyConfig, useOmarchyConfigBackups, useOmarchyConfigFile,
  useOmarchyCurrentTheme, useOmarchyHealth, useOmarchyPlugins, useOmarchyShellOperation,
  useOmarchyThemes, useRestoreOmarchyConfig, useSetOmarchyTheme, useWriteOmarchyConfig,
} from "@/hooks/use-omarchy";
import { echantillonDe } from "./nuancier-omarchy";
import { Chargement, Erreur, KV, Replie, Tableau, Vide, messageErreur } from "./garde-ui";

const ACTIONS_SHELL = [
  { id: "ping", label: "Vérifier qu'il répond", accord: false },
  { id: "rescan_plugins", label: "Relire les extensions", accord: true },
  { id: "reload_config", label: "Recharger les réglages", accord: true },
  { id: "apply_theme", label: "Réappliquer le thème", accord: true },
] as const;

const ATTEND_ACCORD = "Aegis attend ton accord : rien n'est encore changé.";

export function OmarchyView() {
  const setActiveView = useCockpitStore((s) => s.setActiveView);
  const health = useOmarchyHealth();
  const capacites = useOmarchyCapabilities();
  const cliPret = health.data?.cli_available === true;
  const shellPret = health.data?.runtime.shell_available === true;
  const themes = useOmarchyThemes(cliPret);
  const courant = useOmarchyCurrentTheme(cliPret);
  const appliquer = useSetOmarchyTheme();
  const shell = useOmarchyShellOperation();
  const [choix, setChoix] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  const actif = courant.data?.theme ?? "";
  const nomChoisi = choix || actif;
  const liste = themes.data?.themes ?? [];

  const demander = () => {
    if (!choix) return;
    setMessage(null);
    appliquer.mutate(choix, {
      onSuccess: (r) => setMessage(
        r.executed && r.verified ? `Thème ${r.name} appliqué.`
          : r.mutation.verdict === "require_human_validation" ? ATTEND_ACCORD
          : r.reason || "Le thème n'a pas été appliqué."),
      onError: (e) => setMessage(messageErreur(e)),
    });
  };
  const lancer = (operation: string, nom: string) => {
    setMessage(null);
    shell.mutate({ operation }, {
      onSuccess: (r) => setMessage(
        r.executed && r.verified ? `${nom} : fait.`
          : r.verdict === "require_human_validation" ? ATTEND_ACCORD
          : r.reason || `${nom} : rien n'a été fait.`),
      onError: (e) => setMessage(messageErreur(e)),
    });
  };

  if (health.isPending) return <Chargement quoi="Lecture d'Omarchy" />;
  if (health.isError || !health.data) return <Erreur quoi="Omarchy illisible" erreur={health.error} />;
  const h = health.data;

  return (
    <div className="min-w-0 pb-10">
      <p className="text-lu text-hermes-text">
        {actif ? <>Ton bureau porte <b className="text-hermes-text-bright">{actif}</b>. Hermes OS en reprend les couleurs.</> : "Le thème du bureau n'a pas pu être lu."}
      </p>

      {!cliPret ? <Vide>La commande Omarchy ne répond pas : les thèmes ne peuvent pas être lus.</Vide>
        : themes.isError ? <Erreur quoi="Thèmes illisibles" erreur={themes.error} />
        : themes.isPending ? <Chargement quoi="Lecture des thèmes" />
        : liste.length === 0 ? <Vide>Aucun thème installé.</Vide>
        : (
          <div className="mt-5 grid gap-x-4 gap-y-6 [grid-template-columns:repeat(auto-fill,minmax(128px,1fr))]" role="group" aria-label="Thèmes Omarchy" data-testid="nuancier">
            {liste.map((nom) => <Echantillon key={nom} nom={nom} actif={nom === actif} choisi={nom === nomChoisi} onChoisir={() => setChoix(nom)} />)}
          </div>
        )}

      {/* Collée en bas : le nuancier est long, et le geste doit rester sous la main après avoir choisi. */}
      <div className="garde-appliquer">
        <p className="min-w-0 flex-1 text-corps text-hermes-muted" role="status">
          {message ?? (choix && choix !== actif ? `${choix} changera tout le bureau.` : "Choisis un thème, puis applique-le à tout le bureau.")}{" "}
          {message === ATTEND_ACCORD ? <button type="button" className="garde-lien" onClick={() => setActiveView("governance")}>Répondre à Aegis</button> : null}
        </p>
        <Bouton variante="p" disabled={!choix || choix === actif || appliquer.isPending || !cliPret} onClick={demander}>
          {appliquer.isPending ? "Un instant…" : "Appliquer la sélection"}
        </Bouton>
      </div>

      <Replie titre="État du bureau" resume={cliPret && shellPret ? "Omarchy répond" : "quelque chose ne répond pas"} auTelephone>
        <div className="max-w-[640px]">
          <KV k="Omarchy" v={h.detected ? "installé" : "introuvable"} />
          <KV k="Commande" v={cliPret ? "prête" : "absente"} titre={h.cli_path ?? undefined} />
          <KV k="Barre et panneaux" v={shellPret ? "prêts" : "ne répondent pas"} />
          <KV k="Mode d'emploi pour l'agent" v={h.skill_file ? "installé" : "absent"} titre={h.skill_file ?? undefined} />
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          {ACTIONS_SHELL.map((a) => (
            <Bouton key={a.id} variante="f" disabled={!shellPret || shell.isPending} title={a.accord ? "Aegis te demandera ton accord" : "Ne change rien"} onClick={() => lancer(a.id, a.label)}>{a.label}</Bouton>
          ))}
          <Bouton variante="f" onClick={() => { void health.refetch(); void capacites.refetch(); void themes.refetch(); void courant.refetch(); }}>Relire l&apos;état</Bouton>
        </div>
      </Replie>

      <Configuration />

      <Replie titre="Ce que Hermes OS peut faire sur le bureau" resume={capacites.data ? pluriel(capacites.data.capabilities.length, "commande") : ""}>
        {capacites.isError ? <Erreur quoi="Commandes illisibles" erreur={capacites.error} /> : (
          <Tableau legende="Commandes Omarchy" colonnes={["Commande", "Effet"]} testid="capacites">
            {(capacites.data?.capabilities ?? []).map((c) => (
              <tr key={c.id}>
                <th scope="row"><span className="break-all">{c.id.replace(/^omarchy\./, "")}</span><span className="block font-normal text-hermes-muted">{c.description}</span></th>
                <td className="whitespace-nowrap">{c.kind === "mutation" ? "écrit" : "lit"}{c.requires_human_validation ? ", avec ton accord" : ""}</td>
              </tr>
            ))}
          </Tableau>
        )}
      </Replie>
    </div>
  );
}

function Echantillon({ nom, actif, choisi, onChoisir }: { nom: string; actif: boolean; choisi: boolean; onChoisir: () => void }) {
  const e = echantillonDe(nom);
  return (
    <button type="button" onClick={onChoisir} aria-pressed={choisi} aria-label={`Thème ${nom}${actif ? " (actif)" : ""}`}
      className={`flex flex-col rounded-lg text-left ${choisi ? "outline outline-2 outline-offset-4 outline-[var(--ember)]" : ""}`}>
      {/* Les couleurs de l'échantillon sont des données (palette du thème), pas l'habillage. */}
      <span className={`flex w-full items-end border border-[var(--line)] p-2.5 text-[20px] font-semibold leading-none ${e ? "h-[76px] rounded-t-lg" : "h-[88px] rounded-lg"}`}
        style={e ? { background: e.fond, color: e.texte, fontFamily: "var(--f-titre)" } : undefined}>
        {e ? "Aa" : <span className="text-petit font-normal leading-snug text-hermes-muted">palette non relevée</span>}
      </span>
      {e ? (
        <span className="flex h-3 w-full flex-nowrap overflow-hidden rounded-b-lg">
          {[e.accent, e.rouge, e.vert, e.jaune].map((c, i) => <i key={i} className="flex-1" style={{ background: c }} />)}
        </span>
      ) : null}
      <b className={`mt-2 text-corps font-medium leading-snug ${choisi ? "text-hermes-text-bright" : "text-hermes-text"}`}>
        {nom}{actif ? <span className="block text-petit font-normal text-[var(--ember)]">en place</span> : null}
      </b>
    </button>
  );
}

/* ── Section repliée : fichiers de réglages et extensions du bureau ── */

function Configuration() {
  const config = useOmarchyConfig();
  const plugins = useOmarchyPlugins();
  const ecrire = useWriteOmarchyConfig();
  const restaurer = useRestoreOmarchyConfig();
  const [fichier, setFichier] = useState("");
  const [edite, setEdite] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const contenu = useOmarchyConfigFile(fichier, Boolean(fichier));
  const sauvegardes = useOmarchyConfigBackups(fichier, Boolean(fichier));

  useEffect(() => { if (contenu.data?.content !== undefined) setEdite(contenu.data.content || ""); }, [fichier, contenu.data?.content]);

  const choisir = (p: string) => { setFichier(p); setEdite(""); setMessage(null); };
  const sauver = () => {
    if (!fichier) return;
    setMessage(null);
    ecrire.mutate({ path: fichier, content: edite }, {
      onSuccess: (r) => setMessage(r.executed && r.verified ? `${r.path} enregistré.` : r.reason),
      onError: (e) => setMessage(messageErreur(e)),
    });
  };
  const restituer = (chemin: string) => {
    if (!fichier) return;
    setMessage(null);
    restaurer.mutate({ path: fichier, backup_path: chemin }, {
      onSuccess: (r) => setMessage(r.executed && r.verified ? `${r.path} remis dans son état d'avant.` : r.reason),
      onError: (e) => setMessage(messageErreur(e)),
    });
  };

  return (
    <Replie titre="Fichiers de réglages du bureau" resume={config.data ? pluriel(config.data.existing_count, "fichier") : ""}>
      <p className="mb-2 text-corps text-hermes-muted">Chaque enregistrement passe par Aegis et garde une copie de l&apos;ancien fichier.</p>
      {config.isError ? <Erreur quoi="Liste illisible" erreur={config.error} /> : (
        <div className="max-h-56 overflow-y-auto">
          {(config.data?.entries ?? []).map((e) => (
            <button key={e.path} type="button" disabled={!e.exists} aria-pressed={fichier === e.path} onClick={() => choisir(e.path)}
              className={`garde-ligne disabled:opacity-50 ${fichier === e.path ? "!text-[var(--ember)]" : ""}`}>
              <span className="min-w-0 break-all">{e.path}</span><span className="flex-none text-hermes-muted">{e.exists ? "ouvrir" : "absent"}</span>
            </button>
          ))}
        </div>
      )}
      {fichier ? (
        <div className="mt-4">
          <label className="mb-1.5 block text-corps text-hermes-text" htmlFor="omarchy-fichier">{contenu.isPending ? "Lecture…" : contenu.isError ? "Ce fichier ne peut pas être lu." : fichier}</label>
          <textarea id="omarchy-fichier" value={edite} onChange={(e) => setEdite(e.target.value)} rows={12} spellCheck={false}
            className="b-mono w-full resize-y rounded-lg border border-[var(--line-2)] bg-hermes-bg-deep p-3 text-corps text-hermes-text outline-none focus:border-[var(--ember)]" />
          <Bouton className="mt-2" disabled={ecrire.isPending || contenu.isPending || contenu.data?.readable === false} onClick={sauver}>
            {ecrire.isPending ? "Enregistrement…" : "Enregistrer"}
          </Bouton>
          <h4 className="mb-1 mt-5 text-lu font-medium text-hermes-text-bright">Copies d&apos;avant</h4>
          {sauvegardes.isPending ? <Chargement quoi="Recherche des copies" />
            : sauvegardes.data?.backups.length ? sauvegardes.data.backups.map((b) => (
              <div key={b.path} className="garde-ligne" title={`SHA ${b.sha256?.slice(0, 12) ?? "non mesuré"}`}>
                <span className="min-w-0 break-all">{b.path}</span>
                <Bouton petit variante="f" disabled={restaurer.isPending} aria-label={`Remettre ${b.path}`} onClick={() => restituer(b.path)}>Remettre</Bouton>
              </div>
            )) : <Vide>Aucune copie.</Vide>}
        </div>
      ) : null}
      {message ? <p role="status" className="mt-2 text-corps text-hermes-text-bright">{message}</p> : null}

      <h4 className="mb-1 mt-5 text-lu font-medium text-hermes-text-bright">Extensions du bureau</h4>
      {plugins.data?.available && plugins.data.plugins.length > 0 ? plugins.data.plugins.map((p) => (
        <div key={p.path} className="garde-ligne" title={p.path}><span>{p.name}</span><span className="text-hermes-muted">{p.kind}</span></div>
      )) : <Vide>Aucune extension ajoutée.</Vide>}
    </Replie>
  );
}
