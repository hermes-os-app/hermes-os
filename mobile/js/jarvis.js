// @ts-check
/**
 * Le mode Jarvis : micro → transcription → commande ou conversation →
 * réponse → voix. Aucune intelligence ici, seulement l'enchaînement des
 * routes existantes (`/voice/transcribe`, `/mobile/commands/*`,
 * `/conversation/stream`, `/voice/speak`) — cahier §5, pas de
 * `/voice/mobile/turn` parallèle.
 */
import { estUneCoupure, garder } from "./hors-ligne.js";
import { ConversationDirecte } from "./direct.js";
import { lecteurNdjson, V1 } from "./noyau.js";
import { activiteDOutil, detailDOutil, modeleDEtape } from "./orbe-allures.js";

/** Une lecture toutes les deux secondes : dix minutes de téléphone éveillé. */
const RELECTURES = 300;
/** Une question sans casse ni ponctuation : la dictée n'écrit pas deux fois la même. @param {string} t */
const essentiel = (t) => t.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
/** Ici Hermes ne travaille pas et ne parle pas : l'écran peut s'éteindre. */
const ECRAN_LIBRE = new Set(["repos", "ecoute", "accord", "erreur", "refuse", "interrompu"]);

/** @typedef {ReturnType<typeof import("./noyau.js").client>} Client */

/**
 * Les activités sont celles de l'orbe de l'Assistant (`orbe-allures.js`,
 * transpilé du Cockpit) : la même sphère dit la même chose aux deux endroits.
 * @typedef {"repos" | "ecoute" | "transcription" | "raisonnement" | "redaction" | "parole"
 *   | "accord" | "execution" | "erreur" | "refuse" | "interrompu" | string} Activite
 * @typedef {{ ok: boolean, message: string, command?: string, donnees?: any }} Resultat
 * @typedef {{
 *   etat(texte: string, activite?: Activite, compte?: string): void,
 *   transcription(texte: string): void,
 *   reponse(texte: string, fin?: boolean): void,
 *   proposition(p: { id: string, libelle: string } | null): void,
 *   resultat?(r: Resultat): void,
 *   outil?(nom: string, detail: string): void,
 *   modele?(nom: string, moteur: string): void,
 *   direct?(ouvert: boolean): void,
 *   carte?(c: any): void,
 *   ouvrir?(url: string): void,
 *   voixSimple?(): void,
 * }} Affichage
 */

export class Jarvis {
  /**
   * @param {Client} client
   * @param {Affichage} affichage
   * @param {{ session(): string, poserSession(id: string): void }} memoire
   */
  constructor(client, affichage, memoire) {
    this.client = client;
    this.aff = { ...affichage, etat: (/** @type {string} */ texte, activite = "repos", compte = "") => {
      this.garderAllume(!ECRAN_LIBRE.has(activite));
      affichage.etat(texte, activite, compte);
    } };
    /** L'écran gardé allumé, tant que Hermes travaille ou parle.
     *  @type {Promise<WakeLockSentinel | null> | null} */
    this.allume = null;
    this.memoire = memoire;
    /** @type {MediaRecorder | null} */
    this.enregistreur = null;
    /** @type {Blob[]} */
    this.morceaux = [];
    /** @type {HTMLAudioElement | null} */
    this.lecture = null;
    /** @type {AbortController | null} */
    this.tour = null;
    this.voixActive = true;
    /** L'annulation du tour coupé, tant que le serveur ne l'a pas close.
     *  @type {Promise<void>} */
    this.annulation = Promise.resolve();
    /** Le doigt est-il encore sur le micro ? Le micro met du temps à s'ouvrir (permission) : un relâchement
     *  arrivé avant l'ouverture doit l'annuler, sinon l'enregistrement part et ne s'arrête jamais.
     *  @type {boolean} */
    this.appuye = false;
    /** Du micro ouvert à la phrase comprise : l'écran ne parle plus de la réponse d'avant. */
    this.dictee = false;
    /** La question en cours, pour reconnaître sa répétition. */
    this.demande = "";
    /** Compteur d'interruptions : une étape asynchrone qui rend la main après un « stop » ne doit rien afficher
     *  ni jouer. */
    this.cycle = 0;
    /** Les appels réseau de la voix (transcription, interprétation, exécution, synthèse) : un seul signal les coupe.
     *  @type {AbortController | null} */
    this.requete = null;
    /** La conversation directe avec Omni, ouverte tant que l'écran le demande.
     *  @type {ConversationDirecte | null} */
    this.direct = null;
    /** Omni indisponible : micro maintenu, comme avant, jusqu'à la prochaine ouverture de l'écran. */
    this.degrade = false;
    this.genreVoix = "male";
  }

  /** La première réponse dépasse souvent la minute : le téléphone s'éteignait avant, et la voix se tait écran éteint (2026-12-29).
   *  Android lâche l'écran dès que la page se cache ; l'état suivant, une seconde plus tard, le redemande. @param {boolean} oui */
  garderAllume(oui) {
    if (!oui) {
      void this.allume?.then((v) => v?.release());
      this.allume = null;
    } else if (!this.allume && navigator.wakeLock) {
      const perdu = () => { if (this.allume === demande) this.allume = null; };
      /** @type {Promise<WakeLockSentinel | null>} */
      const demande = navigator.wakeLock.request("screen").then((v) => {
        v.addEventListener("release", perdu);
        return v;
      }, () => { perdu(); return null; }); // économie d'énergie, page cachée : l'écran s'éteint comme avant
      this.allume = demande;
    }
  }

  /** Toucher la sphère ouvre le micro ; la toucher encore le ferme : rien ne reste ouvert à l'insu de l'opérateur. */
  async basculerDirect() {
    if (this.direct) return this.fermerDirect();
    const d = new ConversationDirecte({
      jeton: () => this.client.jeton(), voix: this.genreVoix, session: () => this.memoire.session(),
      surEvenement: (e) => this.surDirect(e),
      surFermeture: () => {
        if (this.direct !== d) return;
        this.direct = null;
        this.aff.direct?.(false);
        this.aff.etat("Micro fermé", "repos");
      },
    });
    d.muet = !this.voixActive;
    this.direct = d;
    try {
      await d.ouvrir();
      this.aff.direct?.(true);
    } catch (e) {
      this.aff.etat(`Micro refusé : ${message(e)}`, "erreur");
      this.direct = null;
      d.fermer();
    }
  }

  fermerDirect() {
    this.direct?.fermer();
  }

  /** @param {any} e */
  surDirect(e) {
    const d = this.direct;
    if (e.type === "degrade") {
      // Le dire : sans lui, la voix change sans raison apparente (D3).
      this.degrade = true;
      this.fermerDirect();
      this.aff.voixSimple?.();
      // Le geste d'abord : un second toucher bref n'enregistre rien.
      this.aff.etat(`Maintiens pour parler. Voix simple${e.raison ? ` : ${e.raison}` : ""}`, "erreur");
    } else if (e.type === "raccroche") {
      // Un message tapé au chat prend la carte : on ferme pour de bon, sinon l'écran se rebrancherait et la lui reprendrait.
      this.fermerDirect();
      this.aff.etat(e.texte ?? "Micro fermé", "repos");
    } else if (e.type === "patiente") this.aff.etat(e.texte ?? "Un instant…", "raisonnement");
    else if (e.type === "reconnexion") this.aff.etat("Réseau coupé, je me reconnecte. Tu peux continuer à parler.", "raisonnement");
    else if (e.type === "pret") this.aff.etat("Je t'écoute", "ecoute");
    else if (e.type === "debut_parole") this.aff.etat("Je t'écoute", "ecoute");
    else if (e.type === "couper") d?.couper();
    else if (e.type === "transcription") { if (e.texte) this.aff.transcription(e.texte); }
    else if (e.type === "reponse") this.aff.reponse(e.texte, e.fin);
    else if (e.type === "proposition") {
      this.aff.proposition(e.proposition);
      if (e.proposition) this.aff.etat("À confirmer, à la voix ou ici", "accord");
    } else if (e.type === "resultat") this.rendre(e);
    else if (e.type === "carte") this.aff.carte?.(e.carte);
    else if (e.type === "ouvrir") this.aff.ouvrir?.(e.url);
    else if (e.type === "session") this.memoire.poserSession(e.id);
    else if (e.type === "erreur") this.aff.etat(e.detail ?? "erreur", "erreur");
    else if (e.type === "activite") {
      this.aff.etat(e.activite === "repos" ? "Je t'écoute" : "", e.activite === "repos" ? "ecoute" : e.activite);
    }
  }

  /** Le niveau de l'audio entendu, pour la figure. */
  niveau() {
    return this.direct?.niveau() ?? { graves: 0, medium: 0, aigus: 0, parle: false };
  }

  /** @param {string} genre */
  choisirVoix(genre) {
    this.genreVoix = genre;
    this.direct?.envoyer({ type: "voix", voix: genre });
  }

  /** Le signal des appels de la voix ; un nouveau après chaque interruption. */
  signal() {
    if (!this.requete || this.requete.signal.aborted) this.requete = new AbortController();
    return this.requete.signal;
  }

  async ecouter() {
    // Parler par-dessus Hermes fait taire sa voix. Sa réponse n'est coupée que par une nouvelle phrase (`converser`) : un simple toucher
    // la perdait, et le PC refusait la suite tant qu'il n'avait pas fini (« HTTP 409 », 2026-12-29).
    this.taire();
    this.appuye = true;
    const cycle = this.cycle;
    if (!navigator.mediaDevices?.getUserMedia) {
      this.aff.etat("Micro indisponible : il faut HTTPS (tailscale serve)", "erreur");
      return;
    }
    try {
      const flux = await navigator.mediaDevices.getUserMedia({ audio: true });
      // Relâché ou interrompu pendant l'ouverture du micro : on le referme sans rien enregistrer.
      if (!this.appuye || cycle !== this.cycle) {
        flux.getTracks().forEach((t) => t.stop());
        return;
      }
      // Opus/WebM sur Android : faster-whisper le décode par PyAV.
      const type = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"]
        .find((t) => MediaRecorder.isTypeSupported(t)) ?? "";
      this.morceaux = [];
      this.enregistreur = new MediaRecorder(flux, type ? { mimeType: type } : undefined);
      this.enregistreur.ondataavailable = (e) => { if (e.data.size) this.morceaux.push(e.data); };
      this.enregistreur.start();
      this.dictee = true;
      this.aff.etat("Je t'écoute…", "ecoute");
    } catch (e) {
      this.aff.etat(`Micro refusé : ${e instanceof Error ? e.message : e}`, "erreur");
    }
  }

  /** Jeter l'enregistrement en cours sans le transcrire, et fermer le micro. */
  abandonnerEcoute() {
    this.dictee = false;
    const rec = this.enregistreur;
    this.enregistreur = null;
    this.morceaux = [];
    if (!rec) return;
    rec.ondataavailable = null;
    rec.onstop = null;
    if (rec.state !== "inactive") {
      try { rec.stop(); } catch { /* déjà arrêté */ }
    }
    rec.stream.getTracks().forEach((t) => t.stop());
  }

  async relacher() {
    this.appuye = false;
    const rec = this.enregistreur;
    if (!rec || rec.state === "inactive") return;
    const cycle = this.cycle;
    const signal = this.signal();
    const fini = new Promise((ok) => { rec.onstop = ok; });
    rec.stop();
    await fini;
    rec.stream.getTracks().forEach((t) => t.stop());
    this.enregistreur = null;
    if (cycle !== this.cycle) return; // « stop » pendant que le micro se fermait
    const audio = new Blob(this.morceaux, { type: rec.mimeType || "audio/webm" });
    if (audio.size < 2000) {
      this.dictee = false;
      this.aff.etat("Trop court — maintenir pour parler", "repos");
      return;
    }
    this.aff.etat("Transcription…", "transcription");
    try {
      const corps = new FormData();
      const ext = (rec.mimeType || "").includes("mp4") ? "m4a" : "webm";
      corps.append("fichier", audio, `dictee.${ext}`);
      const r = await this.client.json(`${V1}/voice/transcribe`, { method: "POST", body: corps, signal });
      if (cycle !== this.cycle) return;
      const texte = String(r.texte || "").trim();
      this.dictee = false;
      if (!texte) {
        this.aff.etat("Je n'ai rien entendu", "repos");
        return;
      }
      await this.traiter(texte);
    } catch (e) {
      if (cycle !== this.cycle) return; // interrompu : l'écran dit déjà « Interrompu »
      this.dictee = false;
      this.aff.etat(`Transcription impossible : ${message(e)}`, "erreur");
    }
  }

  /** @param {string} image Une image en `data:`, déjà réduite : elle ne reste ni ici ni sur le PC. */
  async regarder(image) {
    if (!this.direct) await this.basculerDirect();
    this.direct?.envoyer({ type: "image", image });
  }

  /**
   * Une phrase, dite ou tapée — ou une commande nommée par l'écran.
   * @param {string} texte
   * @param {{ commande?: string, arguments?: Record<string, unknown> }} [force]
   */
  async traiter(texte, force = {}) {
    if (this.direct && !force.commande) {
      this.aff.transcription(texte);
      this.direct.envoyer({ type: "texte", texte });
      return;
    }
    const cycle = this.cycle;
    const signal = this.signal();
    this.aff.transcription(texte);
    this.aff.proposition(null);
    this.aff.etat("Hermes réfléchit…", "raisonnement");
    let r;
    try {
      r = await this.client.json(`${V1}/mobile/commands/interpret`, {
        method: "POST",
        json: force.commande ? { command: force.commande, arguments: force.arguments ?? {} }
          : { text: texte },
        signal,
      });
    } catch (e) {
      if (cycle !== this.cycle) return;
      if (estUneCoupure(e) && !force.commande) {
        garder(texte);
        this.aff.etat("Le PC ne répond pas : gardé sur le téléphone, je le lui donne à son retour", "erreur");
        return;
      }
      this.aff.etat(message(e), "erreur");
      return;
    }
    if (cycle !== this.cycle) return;
    if (r.command === null) return this.converser(texte);
    if (r.proposition) {
      this.aff.proposition(r.proposition);
      this.aff.etat("À confirmer", "accord");
      await this.dire(r.message);
      return;
    }
    this.rendre(r);
    await this.dire(r.message);
  }

  /** @param {Resultat} r */
  rendre(r) {
    if (this.aff.resultat) this.aff.resultat(r);
    else this.aff.reponse(r.message, true);
    this.aff.etat(r.ok ? "Fait" : "Refusé", r.ok ? "repos" : "refuse");
  }

  /** @param {string} id */
  async confirmer(id) {
    this.direct?.envoyer({ type: "proposition_fermee" });
    const cycle = this.cycle;
    const signal = this.signal();
    this.aff.proposition(null);
    this.aff.etat("Exécution…", "execution");
    try {
      const r = await this.client.json(`${V1}/mobile/commands/execute`, {
        method: "POST", json: { proposition_id: id }, signal,
      });
      if (cycle !== this.cycle) return;
      this.rendre(r);
      await this.dire(r.message);
    } catch (e) {
      if (cycle !== this.cycle) return;
      this.aff.etat(message(e), "erreur");
    }
  }

  annulerProposition() {
    this.direct?.envoyer({ type: "proposition_fermee" });
    this.aff.proposition(null);
    this.aff.etat("Annulé", "repos");
  }

  /** Le chemin réel de l'Assistant, session persistante. @param {string} texte */
  async converser(texte) {
    // La même question, répétée pendant l'attente, est déjà partie. Une autre la remplace : le PC ne porte qu'une réponse par conversation.
    if (this.tour && this.demande === essentiel(texte)) return;
    this.couperLeTour();
    const tour = this.tour = new AbortController();
    this.demande = essentiel(texte);
    const debut = Date.now();
    let reponse = "", erreur = "", prevu = 0;
    /** @type {[string, Activite]} */
    let phase = ["Hermes réfléchit…", "raisonnement"];
    // Charger le modèle demande parfois plus d'une minute : sans compteur, l'écran semblait figé, et on reparlait par-dessus.
    const montrer = (/** @type {string} */ quoi, /** @type {Activite} */ activite) => {
      phase = [quoi, activite];
      if (this.dictee || this.tour !== tour) return;
      const s = reponse || activite === "accord" || activite === "erreur" ? 0 : Math.round((Date.now() - debut) / 1000);
      this.aff.etat(quoi, activite, s < 5 ? "" : ` ${s} s${prevu ? ` sur ${prevu} environ` : ""}`);
    };
    const horloge = setInterval(() => { if (!reponse) montrer(...phase); }, 1000);
    try {
      // Le serveur refuse (409) un tour tant que le précédent n'est pas clos :
      // c'était le « HTTP 409 » du deuxième message (2026-11-04).
      await this.annulation;
      const envoyer = () => this.client.brut(`${V1}/conversation/stream`, {
        method: "POST",
        json: { session_id: this.memoire.session() || undefined, message: texte },
        signal: tour.signal,
      });
      let r = await envoyer();
      if (r.status === 409) {
        // Une réponse que cet écran ne suit plus : application rouverte, ou page rechargée. La dernière phrase gagne.
        await this.annulerSurLePc();
        r = await envoyer();
      }
      if (!r.ok || !r.body) {
        throw new Error(r.status === 409 ? "Hermes finit ta demande d'avant, réessaie dans un instant" : `HTTP ${r.status}`);
      }
      const session = r.headers.get("X-Hermes-Session") ?? this.memoire.session();
      if (session) this.memoire.poserSession(session);
      const modele = r.headers.get("X-Hermes-Model");
      if (modele) this.aff.modele?.(modele, r.headers.get("X-Hermes-Runtime") ?? "");
      const lecteur = r.body.getReader();
      const decodeur = new TextDecoder();
      const ndjson = lecteurNdjson();
      const traiterEvt = (/** @type {any} */ e) => {
        if (e.kind === "content") {
          reponse += e.text ?? "";
          this.aff.reponse(reponse);
          montrer("Hermes répond…", "redaction");
        } else if (e.kind === "thinking") {
          if (!reponse) montrer("Hermes réfléchit…", "raisonnement");
        } else if (e.kind === "etape") {
          if (e.attente_s) prevu = Number(e.attente_s);
          montrer(modeleDEtape(e.text ?? "") ? "Hermes prépare le modèle…" : e.text ?? "…", "chargement"); // jamais « compactage » : le mot ne venait que d'un nom de modèle (2026-12-26)
        } else if (e.kind === "tool_calls") {
          // Le nom de l'outil dit ce que l'agent fait — la même lecture que
          // l'orbe de l'Assistant (orbe-allures), pas une seconde table.
          for (const c of e.tool_calls ?? []) {
            const nom = c?.function?.name;
            if (!nom) continue;
            const detail = detailDOutil(nom, c.function.arguments);
            this.aff.outil?.(nom, detail);
            montrer(detail || nom, activiteDOutil(nom));
          }
        } else if (e.kind === "tool_result") {
          montrer("Hermes lit le résultat…", "raisonnement");
        } else if (e.kind === "approval_required") {
          montrer("Aegis demande un accord — voir Accords", "accord");
        } else if (e.kind === "error") {
          erreur = String(e.error ?? "erreur");
          montrer(erreur, "erreur");
        } else if (e.kind === "done" && e.session_id) {
          this.memoire.poserSession(e.session_id);
          if (e.sans_outil) this.aff.reponse(`${reponse}\n\n⚠️ « ${e.sans_outil} » : aucun outil n'a tourné dans ce tour.`);
        }
      };
      try {
        for (;;) {
          const { value, done } = await lecteur.read();
          if (done) break;
          ndjson.pousser(decodeur.decode(value, { stream: true })).forEach(traiterEvt);
        }
        ndjson.finir().forEach(traiterEvt);
      } catch (e) {
        if (!estUneCoupure(e) || tour.signal.aborted || !session) throw e;
        // Écran verrouillé, réseau perdu : le PC, lui, a continué. Sa réponse se relit dans la conversation.
        montrer("Hermes travaille encore…", "raisonnement");
        reponse = await this.retrouver(tour, session) || reponse;
        if (!reponse) erreur = "La réponse n'est pas arrivée. Regarde l'historique, ou redemande";
      }
      if (this.tour !== tour) return;
      if (reponse) this.aff.reponse(reponse, true);
      // Le tour est fini : couper la voix ne doit pas annuler côté agent.
      this.tour = null;
      const rate = erreur !== "" && !reponse; // « Prêt » effaçait l'erreur aussitôt
      if (!this.dictee) this.aff.etat(rate ? erreur : "Prêt", rate ? "erreur" : "repos");
      if (reponse.trim() && !this.dictee) await this.dire(reponse);
    } catch (e) {
      if (!tour.signal.aborted) this.aff.etat(`Conversation impossible : ${message(e)}`, "erreur");
      else if (!this.tour) this.aff.etat("Interrompu", "interrompu");
    } finally {
      clearInterval(horloge);
      if (this.tour === tour) this.tour = null;
    }
  }

  /** Relit la conversation jusqu'à ce que le PC ait répondu, ou qu'une autre phrase prenne la place.
   *  @param {AbortController} tour @param {string} session @returns {Promise<string>} */
  async retrouver(tour, session) {
    for (let i = 0; i < RELECTURES && this.tour === tour; i++) {
      await new Promise((ok) => setTimeout(ok, 2000));
      const h = await this.client.json(`${V1}/conversation/${encodeURIComponent(session)}`).catch(() => null);
      const dernier = h?.messages?.at(-1);
      if (dernier && dernier.role !== "user" && h.status !== "processing") return String(dernier.content ?? "");
    }
    return "";
  }

  /** Arrête la réponse en cours, ici et sur le PC. */
  couperLeTour() {
    if (!this.tour) return;
    this.tour.abort();
    this.tour = null;
    void this.annulerSurLePc();
  }

  /** Rend la main quand le PC a clos sa réponse : il refuse la suivante tant que ce n'est pas fait. */
  annulerSurLePc() {
    const session = this.memoire.session();
    this.annulation = !session ? Promise.resolve() : this.client.brut(`${V1}/conversation/${encodeURIComponent(session)}/cancel`,
      { method: "POST" }).then(() => {}, () => {});
    return this.annulation;
  }

  /** Le « stop » : coupe tout ce qui est en cours, quelle que soit l'étape — micro ouvert, transcription,
   *  interprétation, conversation, exécution, voix — et remet l'écran au repos. */
  interrompre() {
    this.direct?.couper();
    this.direct?.envoyer({ type: "couper" });
    this.cycle += 1;
    this.appuye = false;
    this.couperLeTour();
    this.requete?.abort();
    this.requete = null;
    this.abandonnerEcoute();
    this.taire();
    this.aff.proposition(null);
    this.aff.etat("Interrompu", "interrompu");
  }

  taire() {
    this.direct?.couper();
    this.lecture?.pause();
    this.lecture = null;
  }

  /** La voix locale de Hermes OS (`/voice/speak`, Supertonic, CPU). @param {string} texte */
  async dire(texte) {
    if (!this.voixActive || !texte.trim()) return;
    const cycle = this.cycle;
    const signal = this.signal();
    // Une réponse longue se lit à l'écran ; on n'en dit que le début.
    const court = texte.length > 600 ? `${texte.slice(0, 600)}…` : texte;
    try {
      const r = await this.client.brut(`${V1}/voice/speak`, { method: "POST", json: { texte: court }, signal });
      if (!r.ok) return;
      const blob = await r.blob();
      // « Stop » (ou nouvelle phrase) pendant la synthèse : la voix ne doit pas partir après coup.
      if (cycle !== this.cycle || this.dictee) return;
      const url = URL.createObjectURL(blob);
      this.taire();
      const audio = new Audio(url);
      this.lecture = audio;
      audio.onended = () => {
        URL.revokeObjectURL(url);
        if (this.lecture === audio) this.aff.etat("Prêt", "repos");
      };
      await audio.play();
      this.aff.etat("Hermes parle…", "parole");
    } catch {
      // Sans voix, la réponse reste à l'écran : rien d'autre à faire.
    }
  }
}

/** @param {unknown} e */
function message(e) {
  if (estUneCoupure(e)) return "le PC ne répond pas. Vérifie qu'il est allumé, et que Tailscale est ouvert si tu passes par un navigateur";
  return e instanceof Error ? e.message : String(e);
}
