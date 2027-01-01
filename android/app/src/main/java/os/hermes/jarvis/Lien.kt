package os.hermes.jarvis

import android.content.Context
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.net.Network
import android.net.Uri
import androidx.webkit.ProxyConfig
import androidx.webkit.ProxyController
import androidx.webkit.WebViewFeature
import org.json.JSONObject
import os.hermes.lien.Reseau
import java.net.NetworkInterface
import java.util.concurrent.Executors
import os.hermes.lien.Lien as Noeud

/**
 * Tailscale dans l'application (`android/lien`) : ni VPN, ni application Tailscale. Un mandataire local ne sert que l'adresse du PC ;
 * le reste du web garde le chemin normal.
 */
object Lien {
    /** Zéro : pas de connexion intégrée. */
    @Volatile var port = 0
        private set
    private val fil = Executors.newSingleThreadExecutor()
    private var veille: ConnectivityManager.NetworkCallback? = null

    fun direct(adresse: String) = Uri.parse(adresse).host == LienDirect.HOTE

    fun possible(adresse: String): Boolean {
        val u = Uri.parse(adresse)
        return (u.scheme == "https" && u.host?.endsWith(".ts.net") == true || direct(adresse)) &&
            WebViewFeature.isFeatureSupported(WebViewFeature.PROXY_OVERRIDE) &&
            WebViewFeature.isFeatureSupported(WebViewFeature.PROXY_OVERRIDE_REVERSE_BYPASS)
    }

    /** Rappelle sur le fil de l'écran, avec une phrase en cas d'échec et `null` sinon. */
    fun ouvrir(c: Context, adresse: String, suite: (String?) -> Unit) {
        val app = c.applicationContext
        val hote = Uri.parse(adresse).host ?: ""
        val nom = "hermes-" + android.os.Build.MODEL.lowercase().replace(Regex("[^a-z0-9]+"), "-").trim('-').take(40)
        fil.execute {
            val pc = Reglages(app).pc
            val r = if (direct(adresse)) runCatching { LienDirect.demarrer(app, pc) }
                else runCatching { Noeud.demarrer(app.filesDir.resolve("lien").path, nom, hote, BuildConfig.CONTROLE, Interfaces).toInt() }
            app.mainExecutor.execute {
                r.onFailure { suite(it.message ?: "la connexion intégrée ne démarre pas") }.onSuccess { p ->
                    port = p
                    suivreLeReseau(app)
                    val regle = ProxyConfig.Builder().addProxyRule("http://127.0.0.1:$p").addBypassRule(hote).setReverseBypassEnabled(true)
                        // Pas de `removeImplicitRules` ici : avec la règle inversée, il renvoie `.localhost` au téléphone lui-même.
                        .apply { if (direct(adresse)) addBypassRule(LienDirect.COCKPIT) }.build()
                    ProxyController.getInstance().setProxyOverride(regle, app.mainExecutor) { suite(null) }
                }
            }
        }
    }

    /** arret, demarre, connexion (avec `url`), approbation, pret, erreur. */
    fun etat(): JSONObject = LienDirect.etat().takeIf { it.optString("etat") != "arret" } ?: JSONObject(Noeud.etat())

    fun fermer(c: Context, apres: () -> Unit = {}) {
        val app = c.applicationContext
        port = 0
        veille?.let { runCatching { app.getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(it) } }
        veille = null
        if (WebViewFeature.isFeatureSupported(WebViewFeature.PROXY_OVERRIDE)) ProxyController.getInstance().clearProxyOverride(app.mainExecutor) { apres() }
        else apres()
        fil.execute { LienDirect.arreter(); Noeud.arreter() }
    }

    private fun suivreLeReseau(app: Context) {
        if (veille != null) return
        veille = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(n: Network) = fil.execute { LienDirect.reseauChange(); Noeud.reseauChange() }
            override fun onLost(n: Network) = fil.execute { LienDirect.reseauPerdu() }
            override fun onLinkPropertiesChanged(n: Network, l: LinkProperties) = fil.execute { LienDirect.reseauChange(); Noeud.reseauChange() }
        }.also { app.getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(it) }
    }

    /** Android refuse cette liste au code natif. */
    private object Interfaces : Reseau {
        override fun interfaces(): String = runCatching {
            NetworkInterface.getNetworkInterfaces().toList().joinToString("\n") { i ->
                val drapeaux = buildString {
                    if (i.isUp) append('u')
                    if (i.isLoopback) append('l')
                    if (i.isPointToPoint) append('p')
                    if (i.supportsMulticast()) append('m')
                }
                val adresses = i.interfaceAddresses.joinToString(",") { "${it.address.hostAddress?.substringBefore('%')}/${it.networkPrefixLength}" }
                "${i.name}|${i.index}|${i.mtu}|$drapeaux|$adresses"
            }
        }.getOrDefault("")
    }
}
