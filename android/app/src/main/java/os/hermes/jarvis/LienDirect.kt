package os.hermes.jarvis

import android.content.Context
import android.util.Log
import computer.iroh.Connection
import computer.iroh.Endpoint
import computer.iroh.EndpointAddr
import computer.iroh.EndpointId
import computer.iroh.EndpointOptions
import computer.iroh.SecretKey
import computer.iroh.presetN0
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeout
import org.json.JSONObject
import java.io.BufferedInputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.atomic.AtomicInteger
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec

/**
 * Le PC sans compte ni VPN (`backend/mobile/liaison.py`) : on le joint par sa clé publique, lue dans le QR. Un mandataire local, comme
 * pour Tailscale, ne sert que ses deux portes.
 */
object LienDirect {
    const val HOTE = "hermes.localhost"
    const val COCKPIT = "cockpit.hermes.localhost"
    private val ALPN = "hermes-os/mobile/1".toByteArray()
    private val ALPN_CODE = "hermes-os/code/1".toByteArray()
    private const val TETE_MAX = 65536
    private const val TROU_NS = 800_000_000L

    private var portee: CoroutineScope? = null
    private var point: Endpoint? = null
    private var porte: ServerSocket? = null
    private var pc = ""
    private val verrou = Mutex()
    private val ouverts = AtomicInteger()
    private var releve: Job? = null
    private var perduA = 0L
    @Volatile private var courante: Connection? = null
    @Volatile private var etat = "arret"
    @Volatile private var erreur = ""
    /** La page gardée en mémoire s'affiche même sans le PC : c'est à l'écran de dire que ce téléphone a été retiré. */
    @Volatile var auRefus: () -> Unit = {}

    private fun cle(app: Context): SecretKey {
        val f = app.filesDir.resolve("liaison.cle")
        val brut = runCatching { f.readBytes() }.getOrNull()?.takeIf { it.size == 32 }
        return if (brut != null) SecretKey.fromBytes(brut) else SecretKey.generate().also { f.writeBytes(it.toBytes()) }
    }

    /** La clé publique de ce téléphone : le PC la garde à l'appairage, et n'écoute plus qu'elle. */
    fun identite(app: Context): String = cle(app).public().toString()

    /** Le code tapé à la main donne la clé provisoire sous laquelle le PC attend (`liaison.py`) ; il y répond par la sienne. */
    suspend fun chercher(code: String): String? {
        val sel = PBEKeySpec(code.toCharArray(), ALPN_CODE, 600_000, 256)
        val cible = SecretKey.fromBytes(SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(sel).encoded).public()
        val p = Endpoint.bind(EndpointOptions(preset = presetN0(), alpns = listOf(ALPN_CODE)))
        try {
            // Des essais courts : le PC s'annonce une ou deux secondes après avoir affiché le code, et un essai parti trop tôt n'aboutit jamais.
            repeat(7) { essai ->
                val t = System.nanoTime()
                val r = runCatching {
                    withTimeout(3_000) {
                        val c = p.connect(EndpointAddr(cible, null, emptyList()), ALPN_CODE)
                        val f = c.openBi()
                        f.send().writeAll("?".toByteArray())
                        var lu = ByteArray(0)
                        while (lu.size < 64) { val x = f.recv().read(64u); if (x.isEmpty()) break; lu += x }
                        runCatching { c.close(0, ByteArray(0)) }
                        lu.decodeToString().takeIf { Regex("[0-9a-f]{64}").matches(it) }
                    }
                }.getOrNull()
                Log.i("Liaison", "code, essai ${essai + 1} : ${r != null} en ${(System.nanoTime() - t) / 1_000_000} ms")
                if (r != null) return r
                delay(500)
            }
            return null
        } finally {
            runCatching { p.shutdown() }
        }
    }

    @Synchronized fun demarrer(app: Context, cible: String): Int {
        porte?.let { if (cible == pc && !it.isClosed) return it.localPort }
        arreter()
        pc = cible
        etat = "demarre"
        erreur = ""
        val s = ServerSocket(0, 50, InetAddress.getByName("127.0.0.1")).also { porte = it }
        val p = CoroutineScope(SupervisorJob() + Dispatchers.IO).also { portee = it }
        point = runBlocking { Endpoint.bind(EndpointOptions(preset = presetN0(), secretKey = cle(app).toBytes(), alpns = listOf(ALPN))) }
        p.launch { while (true) { val c = runCatching { s.accept() }.getOrNull() ?: break; launch { relier(c) } } }
        p.launch {
            var essais = 0
            while (etat != "refuse") {
                val r = runCatching { liaison() }
                if (r.isSuccess) break
                Log.i("Liaison", "essai ${essais + 1} : ${r.exceptionOrNull()?.message?.take(300)}")
                if (++essais >= 3) { etat = "erreur"; erreur = r.exceptionOrNull()?.message ?: "" }
                delay(1000)
            }
        }
        return s.localPort
    }

    @Synchronized fun arreter() {
        releve = null
        portee?.cancel()
        portee = null
        runCatching { porte?.close() }
        porte = null
        val (c, p) = courante to point
        courante = null
        point = null
        etat = "arret"
        runCatching { c?.close(0, ByteArray(0)) }
        if (p != null) CoroutineScope(Dispatchers.IO).launch { runCatching { p.shutdown() } }
    }

    fun etat(): JSONObject = JSONObject().put("etat", etat).put("erreur", erreur)

    private suspend fun ouvrir(): Connection =
        withTimeout(10_000) { (point ?: error("liaison fermée")).connect(EndpointAddr(EndpointId.fromString(pc), null, emptyList()), ALPN) }

    private suspend fun liaison(): Connection {
        courante?.takeIf { it.closeReason() == null }?.let { return it }
        return verrou.withLock {
            courante?.takeIf { it.closeReason() == null } ?: ouvrir().also { prendre(it) }
        }
    }

    private fun prendre(c: Connection) {
        courante = c
        etat = "pret"
        portee?.launch {
            val fin = c.closed()
            Log.i("Liaison", "fermée : ${fin.take(200)}")
            // Le PC a retiré ce téléphone, ou ne l'a jamais connu : réessayer ne changerait rien.
            if ("retire" in fin || "inconnu" in fin) { if (courante === c) { etat = "refuse"; auRefus() } }
        }
    }

    private fun recus(c: Connection) = runCatching { c.paths().sumOf { it.stats.udpRxDatagrams.toLong() } }.getOrDefault(0L)

    /**
     * Le Wi-Fi vient de laisser la place à la 4G, ou l'inverse. D'ordinaire la connexion suit d'elle-même en un dixième de seconde.
     * Après quelques secondes sans réseau, le protocole espace ses essais : six secondes de silence après le retour, mesurées le
     * 2026-12-31. Une connexion neuve s'ouvre aussitôt et prend la relève si l'ancienne est restée muette.
     */
    @Synchronized fun reseauPerdu() { if (perduA == 0L) perduA = System.nanoTime() }

    @Synchronized fun reseauChange() {
        // Quelques paquets reçus ne prouvent rien après un vrai trou : l'ancienne connexion en recevait, et sa voix restait bloquée.
        val trou = perduA != 0L && System.nanoTime() - perduA > TROU_NS
        perduA = 0L
        Log.i("Liaison", "le réseau change")
        val ancienne = courante ?: return
        val p = point ?: return
        if (releve?.isActive == true) return
        releve = portee?.launch {
            runCatching { p.networkChange() }
            val vus = recus(ancienne)
            repeat(20) {
                val t = System.nanoTime()
                val neuve = runCatching { ouvrir() }.onFailure { x -> Log.i("Liaison", "relève impossible : ${x.message?.take(160)}") }.getOrNull()
                Log.i("Liaison", "neuve en ${(System.nanoTime() - t) / 1_000_000} ms, reçus ${recus(ancienne) - vus}")
                if (neuve == null) { delay(300); return@repeat }
                delay(150)
                verrou.withLock {
                    val muette = trou || ancienne.closeReason() != null || recus(ancienne) == vus
                    if (courante === ancienne && muette) {
                        Log.i("Liaison", "relève, ${ouverts.get()} flux à reprendre")
                        prendre(neuve)
                        runCatching { ancienne.close(0, ByteArray(0)) }
                    } else runCatching { neuve.close(0, ByteArray(0)) }
                }
                return@launch
            }
        }
    }

    // ── Le mandataire local ────────────────────────────────────────────

    private fun tete(e: BufferedInputStream): String? {
        val b = java.io.ByteArrayOutputStream()
        var fin = 0
        while (b.size() < TETE_MAX) {
            val o = e.read()
            if (o < 0) return null
            b.write(o)
            fin = if (o == '\n'.code && fin % 2 == 1 || o == '\r'.code && fin % 2 == 0) fin + 1 else if (o == '\r'.code) 1 else 0
            if (fin == 4) return b.toByteArray().toString(Charsets.ISO_8859_1)
        }
        return null
    }

    private fun choix(hote: String): ByteArray? = when (hote.lowercase()) {
        HOTE -> "m"; COCKPIT -> "c"; else -> null
    }?.toByteArray()

    /** Une fermeture sèche sur tout échec : le WebView y lit « le PC ne répond pas », une page d'erreur à nous passerait pour la sienne. */
    private suspend fun relier(s: Socket) {
        try {
            s.tcpNoDelay = true  // sinon chaque petit paquet de voix attend 40 ms
            val e = BufferedInputStream(s.getInputStream(), 65536)
            val brute = tete(e) ?: return s.close()
            val lignes = brute.trimEnd().split("\r\n")
            val (methode, cible, version) = lignes[0].split(" ").takeIf { it.size == 3 } ?: return s.close()
            val tunnel = methode == "CONNECT"
            val u = if (tunnel) null else java.net.URI(cible)
            val vers = choix(if (tunnel) cible.substringBeforeLast(':') else u?.host ?: "") ?: return s.close()
            var premier = vers
            if (u != null) {
                // Une demande par connexion : pas à relire la suivante dans le même flux.
                val entetes = lignes.drop(1).filterNot { it.startsWith("connection:", true) || it.startsWith("proxy-", true) }
                val chemin = (u.rawPath.ifEmpty { "/" }) + (u.rawQuery?.let { "?$it" } ?: "")
                premier += (listOf("$methode $chemin $version") + entetes + "Connection: close").joinToString("\r\n", postfix = "\r\n\r\n").toByteArray(Charsets.ISO_8859_1)
            }
            val c = liaison()
            val f = c.openBi()
            val vus = recus(c)
            ouverts.incrementAndGet()
            try {
                val sortie = f.send()
                sortie.writeAll(premier)
                if (tunnel) s.getOutputStream().write("HTTP/1.1 200 OK\r\n\r\n".toByteArray())
                portee?.launch {
                    // Tout envoi reçoit un accusé. Aucun en trois secondes : le PC s'est arrêté net, inutile d'attendre les trente du protocole.
                    delay(3000)
                    if (recus(c) == vus && c.closeReason() == null) {
                        Log.i("Liaison", "PC muet, connexion abandonnée")
                        runCatching { c.close(0, ByteArray(0)) }
                    }
                }
                val aller = portee?.launch {
                    runCatching {
                        val t = ByteArray(65536)
                        while (true) { val n = e.read(t); if (n < 0) break; sortie.writeAll(t.copyOf(n)) }
                    }
                    // La page est partie : le PC l'apprend par la fin du flux, et `read` ci-dessous rend la main.
                    runCatching { sortie.finish() }
                }
                val entree = f.recv()
                val vers2 = s.getOutputStream()
                while (true) { val x = entree.read(65536u); if (x.isEmpty()) break; vers2.write(x) }
                aller?.cancel()
            } finally {
                ouverts.decrementAndGet()
            }
        } catch (x: Exception) {
            Log.i("Liaison", "flux perdu : ${x.message?.take(200) ?: x.javaClass.simpleName}")
        } finally {
            runCatching { s.close() }
        }
    }
}
