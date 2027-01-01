package os.hermes.jarvis

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.provider.Settings
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.InetSocketAddress
import java.net.Proxy
import java.net.URL
import java.security.MessageDigest
import kotlin.concurrent.thread

/**
 * L'application se met à jour depuis le PC, à la demande. La page déclenche, mais ne choisit ni l'adresse ni le fichier : tout vient du
 * PC réglé ici. Android refuse de lui-même un fichier signé par une autre clé.
 *
 * Une seule touche suffit (2026-12-31 : il en fallait deux). Elle est retenue pendant le passage par les réglages d'Android ; une
 * coupure reprend là où elle s'est arrêtée ; un refus d'Android sans avoir rien demandé est retenté avec sa fenêtre de confirmation.
 */
object MiseAJour {
    /** Assez pour un redémarrage du serveur (~20 s) ou un changement de réseau. */
    private val PAUSES = longArrayOf(1, 2, 4, 8, 15, 15)

    @Volatile var enCours = false
        private set
    @Volatile var dire: (String) -> Unit = {}
    @Volatile private var attendAccord = false
    /** Android a montré sa fenêtre : ce qui suit est la réponse de quelqu'un, pas la sienne. */
    @Volatile internal var demandee = false
    @Volatile private var avecFenetre = false

    fun lancer(c: Context, adresse: String) {
        val app = c.applicationContext
        if (!app.packageManager.canRequestPackageInstalls()) {
            attendAccord = true
            dire("Autorise l'installation, puis reviens ici : la mise à jour partira seule.")
            c.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${app.packageName}")))
            return
        }
        attendAccord = false
        if (enCours) return dire("La mise à jour est déjà en route…")
        enCours = true
        avecFenetre = false
        dire("Téléchargement…")
        thread {
            val echec = runCatching { installer(app, recevoir(app, adresse)) }.exceptionOrNull()
            enCours = false
            if (echec != null) dire("Mise à jour impossible : ${echec.message ?: "le PC ne répond pas"}.")
        }
    }

    /** De retour des réglages d'Android. */
    fun reprendre(c: Context, adresse: String) {
        if (!attendAccord) return
        if (c.packageManager.canRequestPackageInstalls()) lancer(c, adresse)
        else {
            attendAccord = false
            dire("L'installation n'est pas autorisée : touche « Mettre à jour » pour y revenir.")
        }
    }

    /** Refusé sans que personne n'ait rien vu : une seconde fois, en demandant. Rend `false` si c'est déjà fait. */
    internal fun redemander(c: Context): Boolean {
        val app = c.applicationContext
        val fichier = app.cacheDir.listFiles { f -> f.name.endsWith(".apk") }?.firstOrNull()
        if (demandee || avecFenetre || fichier == null) return false
        avecFenetre = true
        dire("Android demande ta confirmation…")
        thread { runCatching { installer(app, fichier) }.onFailure { dire("Mise à jour impossible : ${it.message}.") } }
        return true
    }

    private fun ouvrir(url: String, debut: Long = 0): HttpURLConnection {
        val voie = if (Lien.port > 0) Proxy(Proxy.Type.HTTP, InetSocketAddress("127.0.0.1", Lien.port)) else Proxy.NO_PROXY
        return (URL(url).openConnection(voie) as HttpURLConnection).apply {
            connectTimeout = 15_000
            readTimeout = 20_000
            instanceFollowRedirects = false
            useCaches = false
            if (debut > 0) setRequestProperty("Range", "bytes=$debut-")
            if (responseCode != 200 && responseCode != 206) throw IOException("le PC a répondu $responseCode")
        }
    }

    private fun recevoir(app: Context, adresse: String): File {
        var ratees = 0
        while (true) {
            var avant = 0L
            try {
                // Relue à chaque essai : le PC a pu recevoir une version plus récente entre deux.
                val fiche = JSONObject(ouvrir("$adresse/mobile/jarvis.json").inputStream.use { it.readBytes().decodeToString() })
                check(fiche.getInt("version") > BuildConfig.VERSION_CODE) { "cette version est déjà installée" }
                val somme = fiche.getString("sha256")
                val fichier = app.cacheDir.resolve("maj-${somme.take(16).filter { it.isLetterOrDigit() }}.apk")
                app.cacheDir.listFiles { f -> f.name.endsWith(".apk") && f != fichier }?.forEach { it.delete() }
                avant = fichier.length()
                telecharger("$adresse/mobile/jarvis.apk", fichier, fiche.getLong("octets"))
                if (empreinte(fichier) == somme) return fichier
                fichier.delete()
                throw IOException("le fichier reçu est abîmé")
            } catch (e: IOException) {
                // Un essai qui a avancé ne compte pas : seul un PC muet épuise les pauses.
                val avance = app.cacheDir.listFiles { f -> f.name.endsWith(".apk") }?.any { it.length() > avant } == true
                if (avance) ratees = 0
                if (ratees >= PAUSES.size) throw e
                dire("Coupure : je reprends…")
                Thread.sleep(PAUSES[ratees++] * 1000)
            }
        }
    }

    private fun telecharger(url: String, fichier: File, octets: Long) {
        if (fichier.length() > octets) fichier.delete()
        var fait = fichier.length()
        if (fait == octets) return
        val lien = ouvrir(url, fait)
        // Un serveur qui ne sait pas reprendre renvoie tout.
        if (lien.responseCode == 200) fait = 0
        var dit = -1
        lien.inputStream.use { de ->
            java.io.FileOutputStream(fichier, fait > 0).use { vers ->
                val t = ByteArray(1 shl 16)
                while (true) {
                    val n = de.read(t)
                    if (n < 0) break
                    vers.write(t, 0, n)
                    fait += n
                    val pc = (fait * 100 / octets).toInt().coerceAtMost(100)
                    if (pc / 5 != dit) {
                        dit = pc / 5
                        dire("Téléchargement : $pc %")
                    }
                }
            }
        }
        if (fait < octets) throw IOException("la liaison s'est coupée")
    }

    private fun empreinte(f: File): String {
        val e = MessageDigest.getInstance("SHA-256")
        f.inputStream().use { de ->
            val t = ByteArray(1 shl 16)
            while (true) { val n = de.read(t); if (n < 0) break; e.update(t, 0, n) }
        }
        return e.digest().joinToString("") { "%02x".format(it) }
    }

    private fun installer(app: Context, fichier: File) {
        demandee = false
        dire("Installation. L'application va se fermer : touche la notification pour la rouvrir.")
        val pose = app.packageManager.packageInstaller
        val p = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
            setAppPackageName(app.packageName)
            setSize(fichier.length())
            if (Build.VERSION.SDK_INT >= 31) setRequireUserAction(if (avecFenetre) PackageInstaller.SessionParams.USER_ACTION_REQUIRED
                else PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }
        val id = pose.createSession(p)
        pose.openSession(id).use { s ->
            s.openWrite("jarvis", 0, fichier.length()).use { vers ->
                fichier.inputStream().use { it.copyTo(vers) }
                s.fsync(vers)
            }
            val drapeaux = PendingIntent.FLAG_UPDATE_CURRENT or if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
            s.commit(PendingIntent.getBroadcast(app, id, Intent(app, SuiteInstallation::class.java), drapeaux).intentSender)
        }
    }

    /** Android ferme l'application et ne la rouvre pas : sans rien, une mise à jour réussie ressemble à un plantage. */
    internal fun finie(c: Context) {
        c.cacheDir.listFiles { f -> f.name.endsWith(".apk") }?.forEach { it.delete() }
        val g = c.getSystemService(NotificationManager::class.java)
        g.createNotificationChannel(NotificationChannel("maj", "Mises à jour", NotificationManager.IMPORTANCE_HIGH))
        val ouvrir = PendingIntent.getActivity(c, 5, Intent(c, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE)
        g.notify(NOTIF_MAJ, Notification.Builder(c, "maj").setSmallIcon(R.drawable.icone_notification).setContentTitle("Hermes OS est à jour")
            .setContentText("Version ${BuildConfig.VERSION_NAME}. Touche pour rouvrir.").setContentIntent(ouvrir).setAutoCancel(true).build())
    }

    const val NOTIF_MAJ = 45
}

/** Android répond ici : demander l'accord, ou dire pourquoi c'est refusé. Hors de portée des autres applications (`exported=false`). */
class SuiteInstallation : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) {
        when (i.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> @Suppress("DEPRECATION") i.getParcelableExtra<Intent>(Intent.EXTRA_INTENT)?.let {
                MiseAJour.demandee = true
                c.startActivity(it.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
            PackageInstaller.STATUS_SUCCESS -> MiseAJour.finie(c)
            PackageInstaller.STATUS_FAILURE_ABORTED -> if (!MiseAJour.redemander(c)) MiseAJour.dire("Mise à jour annulée.")
            else -> if (!MiseAJour.redemander(c))
                MiseAJour.dire("Android a refusé la mise à jour : ${i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "raison inconnue"}.")
        }
    }
}
