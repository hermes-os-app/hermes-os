"use client";

import { useState } from "react";
import { Bouton, Etiquette } from "@/components/braise";
import { Repli } from "@/features/atelier/pieces";
import { voiceClient, type ProfilVocalDTO } from "@/services/client";
import {
  useCreerLaVoix, usePreparerRendu, useCreerProfil, useDupliquerProfil, useImporterProfil, useInstallation, useInstaller,
  usePoserReference, useProfilParDefaut, useProfils, useSupprimerProfil, useTache,
} from "./use-profils";

const message = (e: unknown) => (e instanceof Error ? e.message : "échec");
const champ = "b-champ w-full min-w-0";
const discret = "text-petit text-hermes-dim";
const rouge = "text-petit text-hermes-alarm";

/** La bibliothèque de profils et le Studio de création de voix.
 *
 *  Ce que l'écran ne fait jamais : annoncer une voix « prête » parce qu'une
 *  requête est partie. Un profil n'a une référence que si le serveur l'a
 *  validée sur ses octets, et chaque rendu dit son propre statut. */
export function StudioVoix({ actuelle, onChoisir }: { actuelle?: string; onChoisir?: (id: string) => void }) {
  const profils = useProfils();
  const importer = useImporterProfil();
  return (
    <section aria-label="Mes voix">
      <Etiquette>Mes voix</Etiquette>
      {profils.isError && <p className={rouge}>Bibliothèque illisible : {message(profils.error)}</p>}
      {profils.data?.profils.length === 0 && <p className="mt-2 text-corps text-hermes-muted">Aucune voix créée. Décris celle que tu veux entendre.</p>}
      <ul className="mt-2 divide-y divide-hermes-border">
        {profils.data?.profils.map((p) => <LigneProfil key={p.id} p={p} actuelle={actuelle === `profil/${p.id}`} onChoisir={onChoisir} />)}
      </ul>
      <div className="mt-2 divide-y divide-hermes-border border-t border-hermes-border">
        <Repli titre="Créer une voix" note="par description ou à partir d'un enregistrement"><NouveauProfil /></Repli>
        <Repli titre="Importer une voix" note="archive .zip exportée d'ici">
          <input type="file" accept=".zip,application/zip" aria-label="archive de profil" className="text-petit text-hermes-muted"
            onChange={(ev) => { const f = ev.target.files?.[0]; if (f) importer.mutate(f); }} />
          {importer.isError && <p className={rouge}>{message(importer.error)}</p>}
        </Repli>
      </div>
      <InstallationMoteur moteur="qwen3_tts" titre="Qwen3-TTS" role="crée les voix" />
      <InstallationMoteur moteur="pocket_tts" titre="Pocket TTS pour tes voix créées" role="parle avec elles, en plus des voix du catalogue ; il demande d'accepter les conditions de Kyutai sur Hugging Face" />
    </section>
  );
}

/** Un moteur installé n'a rien à dire ici : seul celui qui manque, s'installe ou échoue prend de la place. */
function InstallationMoteur({ moteur, titre, role }: { moteur: string; titre: string; role: string }) {
  const [suivre, setSuivre] = useState(false);
  const etat = useInstallation(moteur, suivre);
  const installer = useInstaller(moteur);
  const [confirme, setConfirme] = useState(false);
  const e = etat.data;
  if (etat.isError) return <p className={`mt-3 ${rouge}`}>{titre} : {message(etat.error)}</p>;
  if (!e || (e.statut === "installe" && !e.erreur && e.environnement !== "non_prepare")) return null;
  return (
    <section aria-label={titre} className="mt-4 space-y-2 border-t border-hermes-border pt-3 text-corps text-hermes-text">
      <p>{titre} {e.statut === "en_cours" ? "s'installe" : e.statut === "installe" ? "est installé, son environnement Python n'est pas prêt" : e.statut === "erreur" ? "n'a pas pu s'installer" : "n'est pas installé"}. <span className="text-hermes-muted">Il {role}.</span></p>
      {e.erreur && <p className={rouge}>{e.erreur}</p>}
      {e.journal.length > 0 && <pre tabIndex={0} aria-label="Journal du téléchargement" className="max-h-24 overflow-auto text-mini text-hermes-dim">{e.journal.slice(-5).join("\n")}</pre>}
      {e.statut !== "installe" && e.statut !== "en_cours" && (
        <>
          {!e.epingle && (
            <>
              <p className={discret}>La version n&apos;est pas figée : les empreintes reçues seront enregistrées sans être comparées à une référence.</p>
              <label className="flex items-start gap-2">
                <input type="checkbox" className="mt-1" checked={confirme} onChange={(ev) => setConfirme(ev.target.checked)} />
                J&apos;accepte une installation non épinglée (plusieurs Gio à télécharger)
              </label>
            </>
          )}
          <Bouton petit disabled={(!e.epingle && !confirme) || installer.isPending} onClick={() => { setSuivre(true); installer.mutate(confirme); }}>Installer</Bouton>
        </>
      )}
      {installer.isError && <p className={rouge}>{message(installer.error)}</p>}
    </section>
  );
}

const ETAT_TACHE: Record<string, string> = { en_cours: "en cours", termine: "terminée", erreur: "échouée", interrompu: "interrompue" };

/** « Utiliser cette voix » change la voix du serveur. L'ancien « Par défaut » ne posait qu'une marque que rien ne lisait :
 *  le bouton ne changeait pas la voix entendue (2026-12-26). La marque suit, elle garde la voix en service d'un effacement. */
function LigneProfil({ p, actuelle, onChoisir }: { p: ProfilVocalDTO; actuelle: boolean; onChoisir?: (id: string) => void }) {
  const defaut = useProfilParDefaut();
  const dupliquer = useDupliquerProfil();
  const supprimer = useSupprimerProfil();
  const reference = usePoserReference();
  const creer = useCreerLaVoix();
  const preparer = usePreparerRendu();
  const [tacheId, setTacheId] = useState<string | null>(null);
  const tache = useTache(tacheId);
  const [texte, setTexte] = useState("Bonjour, voici un essai de ma nouvelle voix.");
  const [transcription, setTranscription] = useState("");
  const erreur = [defaut, dupliquer, supprimer, reference, creer].find((m) => m.isError)?.error;
  const occupe = tache.data?.statut === "en_cours";
  const prete = p.rendus.pocket_tts?.statut === "pret";
  const rate = tache.data?.statut === "erreur" || tache.data?.statut === "interrompu";

  return (
    <li className="space-y-2 py-4 first:pt-1" data-testid={`profil-${p.id}`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[1.0625rem] font-semibold text-hermes-text-bright">{p.nom}
          {actuelle && <small className="ml-2 text-petit font-normal text-hermes-sodium">voix utilisée</small>}</p>
        {!actuelle && prete && onChoisir && <Bouton petit disabled={defaut.isPending} onClick={() => { onChoisir(`profil/${p.id}`); defaut.mutate(p.id); }}>Utiliser cette voix</Bouton>}
      </div>
      {p.description && <p className="max-w-prose text-corps leading-snug text-hermes-muted">{p.description}</p>}
      {p.reference
        ? <audio controls preload="none" src={`/api/v1/voice/profils/${p.id}/reference`} aria-label={`Écouter ${p.nom}`} className="h-10 w-full max-w-md" />
        : <p className={discret}>Aucune référence audio.</p>}

      {p.origine === "echantillon" && !p.reference && (
        <div className="flex flex-col gap-2">
          <input value={transcription} onChange={(ev) => setTranscription(ev.target.value)} aria-label="transcription de l'échantillon"
            placeholder="Ce qui est dit dans l'enregistrement" className={champ} />
          <input type="file" accept=".wav,audio/wav" aria-label="échantillon WAV" className="text-petit text-hermes-muted"
            onChange={(ev) => {
              const f = ev.target.files?.[0];
              if (f) reference.mutate({ id: p.id, fichier: f, transcription });
            }} />
        </div>
      )}
      {p.reference && !prete && (
        <div className="flex flex-wrap items-center gap-3">
          <Bouton petit variante="p" disabled={preparer.isPending || occupe} onClick={() => preparer.mutate(p.id, { onSuccess: (r) => setTacheId(r.tache.id) })}>Préparer cette voix</Bouton>
          <span className={discret}>{p.rendus.pocket_tts?.detail || "Elle ne peut pas encore parler dans le chat."}</span>
        </div>
      )}
      {tache.data && (
        <p className={rate ? rouge : discret} role="status">
          Préparation {ETAT_TACHE[tache.data.statut] ?? tache.data.statut.replaceAll("_", " ")}{tache.data.erreur ? ` : ${tache.data.erreur}` : ""}
        </p>
      )}
      {erreur ? <p className={rouge}>{message(erreur)}</p> : null}
      <Repli titre="Modifier, copier, exporter" note={p.reference ? `référence de ${p.reference.duree_s.toLocaleString("fr-FR")} s` : undefined}>
        {(p.origine === "description" || (p.origine === "echantillon" && p.reference)) && (
          <div className="mb-3 flex flex-wrap gap-2">
            <input value={texte} onChange={(ev) => setTexte(ev.target.value)} aria-label="texte de démonstration" className={`${champ} max-w-md flex-1 basis-56`} />
            <Bouton petit disabled={creer.isPending || occupe} onClick={() => creer.mutate({ id: p.id, texte }, { onSuccess: (r) => setTacheId(r.tache.id) })}>Refaire la voix</Bouton>
          </div>
        )}
        {p.consentement?.atteste && <p className={`mb-2 ${discret}`}>Accord de la personne enregistré le {new Date(p.consentement.horodatage).toLocaleDateString("fr-FR")}.</p>}
        <div className="flex flex-wrap gap-2">
          <Bouton petit onClick={() => dupliquer.mutate(p.id)}>Dupliquer</Bouton>
          <a className="b-bouton s" href={voiceClient.urlExport(p.id)} download>Exporter</a>
          <Bouton petit disabled={p.par_defaut || actuelle} title={p.par_defaut || actuelle ? "Cette voix est utilisée : choisis-en une autre d'abord." : undefined}
            onClick={() => { if (window.confirm(`Supprimer la voix « ${p.nom} » ? Elle ne pourra pas être récupérée.`)) supprimer.mutate(p.id); }}>Supprimer</Bouton>
        </div>
      </Repli>
    </li>
  );
}

function NouveauProfil() {
  const creer = useCreerProfil();
  const [nom, setNom] = useState("");
  const [origine, setOrigine] = useState<"description" | "echantillon">("description");
  const [description, setDescription] = useState("");
  const [consent, setConsent] = useState(false);
  const pret = nom.trim() && (origine === "description" ? description.trim() : consent);
  return (
    <div className="flex flex-col gap-3 text-corps text-hermes-text">
      <input value={nom} onChange={(e) => setNom(e.target.value)} placeholder="Nom de la voix" aria-label="nom du profil" className={champ} />
      <select value={origine} onChange={(e) => setOrigine(e.target.value as typeof origine)} aria-label="origine" className={champ}>
        <option value="description">Décrire la voix</option>
        <option value="echantillon">Copier une voix enregistrée</option>
      </select>
      {origine === "description" ? (
        <textarea value={description} onChange={(e) => setDescription(e.target.value)} aria-label="description de la voix"
          placeholder="Voix féminine posée, chaleureuse, débit lent" rows={3} className={champ} />
      ) : (
        <label className="flex items-start gap-2">
          <input type="checkbox" className="mt-1" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          La personne dont la voix sera copiée est d&apos;accord. Cet accord est enregistré avec la date.
        </label>
      )}
      <Bouton petit variante="p" className="self-start" disabled={!pret || creer.isPending}
        onClick={() => creer.mutate({ nom, origine, description, consentement: consent },
          { onSuccess: () => { setNom(""); setDescription(""); setConsent(false); } })}>
        Créer la voix
      </Bouton>
      {creer.isError && <p className={rouge}>{message(creer.error)}</p>}
    </div>
  );
}
