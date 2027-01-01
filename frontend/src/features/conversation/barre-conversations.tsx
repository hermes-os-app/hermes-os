"use client";

/**
 * La barre des conversations (lot 5, 2026-10-14 ; refaite le 2026-12-23).
 *
 * Une ligne par conversation : son état, son titre, le modèle qui a répondu et son âge. Les brouillons viennent en tête,
 * une conversation dupliquée se range sous celle dont elle part, et les gestes tiennent dans un menu : cinq icônes de
 * dix pixels au survol étaient invisibles au clavier comme au doigt. Chaque état vient du serveur : `generating` et
 * `attend_accord` du registre des tours, le titre choisi rangé à part du titre dérivé (il survit aux tours).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Archive, ArchiveRestore, Download, Ellipsis, Pencil, Pin, PinOff, Plus, Search, Trash2, X,
} from "lucide-react";
import { useProjects } from "@/hooks/use-api";
import { ImporterConversations } from "./importer-conversations";
import { conversationClient, type ConversationSummaryDTO } from "@/services/client";
import { nomModele, sujetDe } from "@/lib/noms";
import { ecrireStockage, lireStockage } from "@/lib/stockage";
import { useBrouillons } from "./brouillons";

type Groupe = { cle: string; titre: string; sessions: ConversationSummaryDTO[] };

/** Épinglées d'abord, puis par ancienneté de la dernière activité. */
export function grouperParDate(sessions: ConversationSummaryDTO[], maintenant = new Date()): Groupe[] {
  const debutJour = new Date(maintenant.getFullYear(), maintenant.getMonth(), maintenant.getDate()).getTime();
  const J = 86_400_000;
  const bornes: [string, string, number][] = [
    ["aujourdhui", "Aujourd'hui", debutJour],
    ["hier", "Hier", debutJour - J],
    ["semaine", "7 derniers jours", debutJour - 7 * J],
    ["mois", "30 derniers jours", debutJour - 30 * J],
    ["ancien", "Plus ancien", -Infinity],
  ];
  const groupes: Groupe[] = [{ cle: "epinglees", titre: "Épinglées", sessions: [] },
    ...bornes.map(([cle, titre]) => ({ cle, titre, sessions: [] as ConversationSummaryDTO[] }))];
  for (const s of sessions) {
    if (s.pinned) { groupes[0].sessions.push(s); continue; }
    const t = Date.parse(s.updated_at) || 0;
    const i = bornes.findIndex(([, , borne]) => t >= borne);
    groupes[1 + (i < 0 ? bornes.length - 1 : i)].sessions.push(s);
  }
  return groupes.filter((g) => g.sessions.length > 0);
}

/** Les conversations dupliquées, rangées sous celle dont elles partent. Une branche dont l'origine n'est pas dans la
 *  liste (effacée, archivée, hors du filtre) reste une ligne comme les autres. */
export function rangerLesBranches(sessions: ConversationSummaryDTO[]): { racines: ConversationSummaryDTO[]; branches: Map<string, ConversationSummaryDTO[]> } {
  const presentes = new Set(sessions.map((s) => s.session_id));
  const branches = new Map<string, ConversationSummaryDTO[]>();
  const racines = sessions.filter((s) => {
    if (!s.branche_de || !presentes.has(s.branche_de)) return true;
    branches.set(s.branche_de, [...(branches.get(s.branche_de) ?? []), s]);
    return false;
  });
  return { racines, branches };
}

export function age(iso: string, maintenant = Date.now()): string {
  const min = Math.floor((maintenant - Date.parse(iso)) / 60_000);
  if (!Number.isFinite(min)) return "";
  if (min < 1) return "à l'instant";
  if (min < 60) return `${min} min`;
  if (min < 24 * 60) return `${Math.floor(min / 60)} h`;
  return `${Math.floor(min / 1440)} j`;
}

const CLE_VUES = "hermes.conversations.vues";

export function BarreConversations({ sessionId, version, onOuvrir, onNouvelle, onSupprimee, onFermer }: {
  sessionId: string;
  /** Incrémenté à chaque tour fini : la liste se relit (titres, ordre). */
  version: number;
  onOuvrir: (id: string) => void;
  onNouvelle: () => void;
  onSupprimee: (id: string) => void;
  /** Sur petit écran, la barre est un panneau qui se referme. */
  onFermer?: () => void;
}) {
  const [sessions, setSessions] = useState<ConversationSummaryDTO[] | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [recherche, setRecherche] = useState("");
  const [archivees, setArchivees] = useState(false);
  const [projet, setProjet] = useState("");
  const { data: projets = [] } = useProjects();
  const [edition, setEdition] = useState<{ id: string; titre: string } | null>(null);
  const [menu, setMenu] = useState<string | null>(null);
  const [confirmation, setConfirmation] = useState<string | null>(null);
  const [vues, setVues] = useState<Record<string, string>>({});
  const brouillons = useBrouillons((s) => s.brouillons);
  const listeRef = useRef<HTMLDivElement>(null);

  useEffect(() => { setVues(lireStockage<Record<string, string>>(CLE_VUES, {})); }, []);

  const charger = useCallback(async () => {
    try {
      const r = await conversationClient.sessions({ q: recherche.trim() || undefined,
        archivees: archivees ? "oui" : "non", projet: projet || undefined, limit: 200 });
      setSessions(r.sessions);
      setErreur(null);
    } catch {
      setErreur("La liste ne répond pas.");
    }
  }, [recherche, archivees, projet]);

  // Recherche différée : une requête par pause de frappe, pas par touche.
  useEffect(() => {
    const t = window.setTimeout(() => void charger(), recherche ? 250 : 0);
    return () => window.clearTimeout(t);
  }, [charger, recherche, version, sessionId]);

  // L'état des autres conversations se met à jour seul : vite tant que l'une travaille, au calme sinon, jamais cachée.
  const travaille = !!sessions?.some((s) => s.generating);
  useEffect(() => {
    const t = window.setInterval(() => { if (!document.hidden) void charger(); }, travaille ? 4000 : 20_000);
    return () => window.clearInterval(t);
  }, [charger, travaille]);

  // Lue jusqu'ici : sert à dire laquelle a répondu pendant que l'opérateur était ailleurs.
  const courante = sessions?.find((s) => s.session_id === sessionId)?.updated_at;
  useEffect(() => {
    if (!sessionId || !courante) return;
    setVues((v) => {
      if (v[sessionId] === courante) return v;
      const suite = { ...v, [sessionId]: courante };
      ecrireStockage(CLE_VUES, suite);
      return suite;
    });
  }, [sessionId, courante]);

  const { groupes, branches, enBrouillon } = useMemo(() => {
    const { racines, branches: b } = rangerLesBranches(sessions ?? []);
    const connues = new Set((sessions ?? []).map((s) => s.session_id));
    // Un brouillon dans une conversation jamais envoyée n'existe que dans ce navigateur.
    const seuls = recherche || archivees || projet ? [] : Object.entries(brouillons)
      .filter(([id]) => !connues.has(id)).sort(([, x], [, y]) => y.a - x.a);
    return { groupes: grouperParDate(racines), branches: b, enBrouillon: seuls };
  }, [sessions, brouillons, recherche, archivees, projet]);

  const annoter = async (id: string, champs: Parameters<typeof conversationClient.annoter>[1]) => {
    try {
      const r = await conversationClient.annoter(id, champs);
      setSessions((prev) => (prev ?? []).map((s) => (s.session_id === id ? { ...s, ...r.session, generating: s.generating } : s)));
      if (champs.archive !== undefined) void charger();
    } catch {
      setErreur("La modification n'a pas été enregistrée.");
    }
  };

  const renommer = async () => {
    if (!edition) return;
    const { id, titre } = edition;
    setEdition(null);
    // Vide = revenir au titre dérivé du premier message.
    await annoter(id, { titre: titre.trim() ? titre.trim() : null });
  };

  // Deux clics, la ligne du menu devient sa propre confirmation. Refusé côté serveur pendant une génération (409).
  const supprimer = async (s: ConversationSummaryDTO) => {
    if (confirmation !== s.session_id) { setConfirmation(s.session_id); return; }
    setConfirmation(null);
    setMenu(null);
    try {
      await conversationClient.remove(s.session_id);
      setSessions((prev) => (prev ?? []).filter((x) => x.session_id !== s.session_id));
      onSupprimee(s.session_id);
    } catch {
      setErreur("Suppression refusée : une réponse s'écrit peut-être encore dans cette conversation.");
    }
  };

  const exporter = async (id: string, format: "md" | "json") => {
    setMenu(null);
    try {
      const { nom, contenu } = await conversationClient.exporter(id, format);
      const url = URL.createObjectURL(contenu);
      const a = document.createElement("a");
      a.href = url; a.download = nom; a.click();
      URL.revokeObjectURL(url);
    } catch {
      setErreur("Export impossible.");
    }
  };

  // Flèches haut/bas entre les conversations, Entrée pour ouvrir.
  const naviguer = (e: React.KeyboardEvent) => {
    if (e.key === "Escape" && menu) { setMenu(null); return; }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const lignes = Array.from(listeRef.current?.querySelectorAll<HTMLButtonElement>("[data-ligne]") ?? []);
    const i = lignes.indexOf(document.activeElement as HTMLButtonElement);
    const suivant = lignes[Math.max(0, Math.min(lignes.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))];
    if (suivant) { e.preventDefault(); suivant.focus(); }
  };

  const ligne = (s: ConversationSummaryDTO, branche = false) => {
    const active = s.session_id === sessionId;
    // Un titre choisi se garde mot pour mot ; un titre tiré du premier message ne montre que le sujet.
    const titre = (/^(Branche|Détaché) · /.test(s.title_custom ?? "") ? "" : s.title_custom) || sujetDe(s.title) || "Sans titre";
    if (edition?.id === s.session_id) {
      return (
        <input key={s.session_id} autoFocus value={edition.titre} aria-label="Nouveau titre" className="conv-edition"
          placeholder={s.title_auto || "titre tiré du premier message"}
          onChange={(e) => setEdition({ id: s.session_id, titre: e.target.value })}
          onKeyDown={(e) => { if (e.key === "Enter") void renommer(); if (e.key === "Escape") setEdition(null); }}
          onBlur={() => void renommer()} />
      );
    }
    const nonLue = !active && !s.generating && vues[s.session_id] !== undefined && s.updated_at > vues[s.session_id];
    const etat = s.attend_accord ? { classe: "accord", nom: "attend ton accord" }
      : s.generating ? { classe: "vif", nom: "génère" } : nonLue ? { classe: "neuf", nom: "nouvelle réponse" } : null;
    return (
      <div key={s.session_id} className={`conv-ligne ${active ? "active" : ""} ${branche ? "branche" : ""}`}>
        <button data-ligne type="button" onClick={() => onOuvrir(s.session_id)} aria-current={active ? "true" : undefined}
          title={[(s.title || titre).replace(/^Branche · /, ""), s.modele && nomModele(s.modele)].filter(Boolean).join("\n")}>
          <span className={`conv-etat ${etat?.classe ?? ""}`} {...(etat ? { role: "img", "aria-label": etat.nom, title: etat.nom } : { "aria-hidden": true })} />
          <span className="min-w-0 flex-1">
            <span translate="no" className={`block truncate ${nonLue ? "font-semibold" : ""}`}>{titre}</span>
            {s.extrait && <span translate="no" className="block truncate text-petit text-hermes-muted">{s.extrait}</span>}
          </span>
          {brouillons[s.session_id] && <span className="shrink-0 text-petit text-hermes-amber">brouillon</span>}
          <span className="conv-age">{s.attend_accord ? "accord" : age(s.updated_at)}</span>
        </button>
        <button type="button" className="conv-plus" aria-label={`Actions · ${titre}`} aria-expanded={menu === s.session_id}
          onClick={() => { setConfirmation(null); setMenu((m) => (m === s.session_id ? null : s.session_id)); }}>
          <Ellipsis size={16} aria-hidden />
        </button>
        {menu === s.session_id && (
          <>
            <div className="fixed inset-0 z-10" onClick={() => setMenu(null)} />
            <div role="menu" className="conv-menu">
              <button role="menuitem" onClick={() => { setMenu(null); setEdition({ id: s.session_id, titre: s.title_custom ?? s.title ?? "" }); }}>
                <Pencil size={14} aria-hidden /> Renommer
              </button>
              <button role="menuitem" onClick={() => { setMenu(null); void annoter(s.session_id, { epingle: !s.pinned }); }}>
                {s.pinned ? <PinOff size={14} aria-hidden /> : <Pin size={14} aria-hidden />} {s.pinned ? "Désépingler" : "Épingler"}
              </button>
              <button role="menuitem" onClick={() => { setMenu(null); void annoter(s.session_id, { archive: !s.archived }); }}>
                {s.archived ? <ArchiveRestore size={14} aria-hidden /> : <Archive size={14} aria-hidden />} {s.archived ? "Désarchiver" : "Archiver"}
              </button>
              <button role="menuitem" onClick={() => void exporter(s.session_id, "md")}><Download size={14} aria-hidden /> Exporter en texte</button>
              <button role="menuitem" onClick={() => void exporter(s.session_id, "json")}><Download size={14} aria-hidden /> Exporter en données</button>
              <button role="menuitem" className="danger" disabled={s.generating} onClick={() => void supprimer(s)}
                title={s.generating ? "Une réponse s'écrit : l'arrêter avant de supprimer" : undefined}>
                <Trash2 size={14} aria-hidden /> {confirmation === s.session_id ? "Confirmer la suppression" : "Supprimer"}
              </button>
            </div>
          </>
        )}
      </div>
    );
  };

  return (
    <nav aria-label="Conversations" className="conv-barre">
      <div className="flex items-center gap-2 p-3 pb-2">
        <button type="button" onClick={onNouvelle} className="b-bouton p flex-1"><Plus size={16} aria-hidden /> Nouvelle conversation</button>
        {onFermer && (
          <button type="button" onClick={onFermer} aria-label="Fermer la liste" className="grid h-9 w-9 place-items-center rounded-md md:hidden"><X size={16} aria-hidden /></button>
        )}
      </div>
      <div className="flex flex-col gap-2 px-3 pb-2">
        <label className="conv-cherche">
          <Search size={15} aria-hidden />
          <input value={recherche} onChange={(e) => setRecherche(e.target.value)} placeholder="Chercher" aria-label="Rechercher dans les conversations" />
        </label>
        <div className="flex items-center gap-2 text-petit">
          <select value={projet} onChange={(e) => setProjet(e.target.value)} aria-label="Filtrer par projet" className="conv-filtre min-w-0 flex-1">
            <option value="">Tous les projets</option>
            {projets.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <button type="button" onClick={() => setArchivees((a) => !a)} aria-pressed={archivees} className="conv-filtre">Archivées</button>
        </div>
      </div>
      {erreur && <p className="px-3 pb-1 text-petit text-hermes-red" role="alert">{erreur}</p>}
      <div ref={listeRef} onKeyDown={naviguer} className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {sessions === null && !erreur && <p className="px-2 py-2 text-petit text-hermes-dim">Lecture en cours…</p>}
        {sessions !== null && sessions.length === 0 && enBrouillon.length === 0 && (
          <p className="px-2 py-2 text-petit text-hermes-dim">
            {recherche ? "Aucune conversation ne correspond." : archivees ? "Aucune conversation archivée." : "Aucune conversation pour l'instant."}
          </p>
        )}
        {enBrouillon.length > 0 && (
          <section>
            <h2>Brouillons</h2>
            {enBrouillon.map(([id, b]) => (
              <div key={id} className={`conv-ligne ${id === sessionId ? "active" : ""}`}>
                <button data-ligne type="button" onClick={() => onOuvrir(id)} aria-current={id === sessionId ? "true" : undefined}>
                  <span className="conv-etat brouillon" aria-hidden />
                  <span className="min-w-0 flex-1 truncate text-hermes-muted">{b.texte.split("\n")[0]}</span>
                </button>
                <button type="button" className="conv-plus" aria-label="Effacer ce brouillon" onClick={() => useBrouillons.getState().garder(id, "")}>
                  <X size={15} aria-hidden />
                </button>
              </div>
            ))}
          </section>
        )}
        {groupes.map((g) => (
          <section key={g.cle}>
            <h2>{g.titre}</h2>
            {g.sessions.map((s) => (
              <div key={s.session_id}>
                {ligne(s)}
                {branches.get(s.session_id)?.map((b) => ligne(b, true))}
              </div>
            ))}
          </section>
        ))}
      </div>
      <ImporterConversations onFini={() => void charger()} />
    </nav>
  );
}
