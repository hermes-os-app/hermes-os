package os.hermes.jarvis

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.app.NotificationManager
import android.content.ContentValues
import android.content.Intent
import android.content.pm.ActivityInfo
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.ImageDecoder
import android.net.Uri
import android.provider.MediaStore
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.util.Base64
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.PermissionRequest
import android.webkit.ValueCallback
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONArray
import android.text.InputType
import com.google.zxing.integration.android.IntentIntegrator
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import org.json.JSONObject

/**
 * La coquille : l'interface reste celle de `mobile/`, servie par le PC. Elle n'ajoute que ce qu'une page ne peut pas faire.
 *
 * Trois `WebView`, jamais confondus : `jarvis` charge le PC et seul lui porte le pont ; `page` montre le web, sans pont, sans
 * micro ; `cockpit` montre le mode complet, sans pont, limité à son origine. Une page lue sur internet ne doit pas pouvoir
 * appeler `HermesAndroid`, et un cadre hérite du pont de son `WebView` : d'où un troisième `WebView` et pas une `iframe`.
 */
private const val PORT_COCKPIT = 8443

class MainActivity : Activity() {
    private var attenteImage: ValueCallback<Array<Uri>>? = null
    private var priseVue: Uri? = null
    /** Écrite par l'écran, lue par le pont depuis un autre fil. */
    @Volatile private var imagePartagee: String? = null

    private lateinit var jarvis: WebView
    private lateinit var page: WebView
    private lateinit var cockpit: WebView
    private var cockpitCharge = false
    private var dernierBillet: String? = null
    private lateinit var calque: FrameLayout
    private lateinit var reglages: Reglages
    private var micOuvert = false
    private var voiture = false

    private lateinit var attente: LinearLayout
    private lateinit var attenteTexte: TextView
    private lateinit var attenteOui: Button
    private lateinit var attenteNon: Button
    private lateinit var attenteNote: LinearLayout
    private lateinit var attenteCompte: TextView
    private lateinit var casque: Casque
    private val horloge = Handler(Looper.getMainLooper())
    private var essaiDeLien = 0
    private var endormi = false

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(etat: Bundle?) {
        super.onCreate(etat)
        reglages = Reglages(this)
        casque = Casque(this) { appeler("bouton()") }
        val racine = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }

        jarvis = WebView(this).apply {
            setBackgroundColor(Color.BLACK)
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.mediaPlaybackRequiresUserGesture = false
            settings.allowFileAccess = false
            addJavascriptInterface(Pont(), "HermesAndroid")
            setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false)
            webChromeClient = object : WebChromeClient() {
                override fun onShowFileChooser(v: WebView, rappel: ValueCallback<Array<Uri>>, p: FileChooserParams): Boolean {
                    choisirImage(rappel)
                    return true
                }

                override fun onPermissionRequest(r: PermissionRequest) {
                    if (r.origin.toString().trimEnd('/') == reglages.adresse) r.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
                    else r.deny()
                }
            }
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(v: WebView, r: WebResourceRequest): Boolean {
                    val url = r.url.toString()
                    // L'origine exacte : ce WebView porte le pont. Un préfixe laissait passer le port 8443 du Cockpit, et
                    // tout nom qui commence comme celui du PC.
                    if (memeOrigine(r.url, Uri.parse(reglages.adresse))) return false
                    if (estCockpit(r.url)) ouvrirCockpit(url) else externe(url)
                    return true
                }

                override fun onReceivedError(v: WebView, r: WebResourceRequest, e: WebResourceError) {
                    if (!r.isForMainFrame) return
                    android.util.Log.i("Liaison", "page : ${e.errorCode} ${e.description}")
                    if (Lien.port > 0) pcMuet() else demanderAdresse("Le PC ne répond pas (${e.description}).")
                }

                override fun onRenderProcessGone(v: WebView, d: RenderProcessGoneDetail): Boolean {
                    recreate()
                    return true
                }
            }
        }
        page = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.allowFileAccess = false
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(v: WebView, r: WebResourceRequest): Boolean {
                    if (r.url.scheme in setOf("http", "https")) return false
                    return true // tel:, intent: : une page ne déclenche rien seule
                }
            }
        }
        CookieManager.getInstance().setAcceptThirdPartyCookies(page, false)
        cockpit = WebView(this).apply {
            visibility = View.GONE
            setBackgroundColor(Color.BLACK)
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.mediaPlaybackRequiresUserGesture = false
            settings.allowFileAccess = false
            webChromeClient = object : WebChromeClient() {
                override fun onShowFileChooser(v: WebView, rappel: ValueCallback<Array<Uri>>, p: FileChooserParams): Boolean {
                    choisirImage(rappel)
                    return true
                }

                override fun onPermissionRequest(r: PermissionRequest) {
                    if (estCockpit(Uri.parse(r.origin.toString()))) r.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
                    else r.deny()
                }
            }
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(v: WebView, r: WebResourceRequest): Boolean {
                    if (estCockpit(r.url)) return false
                    externe(r.url.toString())
                    return true
                }

                override fun onReceivedError(v: WebView, r: WebResourceRequest, e: WebResourceError) {
                    if (r.isForMainFrame) {
                        cockpitCharge = false
                        fermerCockpit()
                    }
                }

                /** La session de la porte a expiré pendant que l'application dormait : le billet tout frais la rouvre. */
                override fun onReceivedHttpError(v: WebView, r: WebResourceRequest, e: WebResourceResponse) {
                    if (!r.isForMainFrame || e.statusCode != 401) return
                    val billet = dernierBillet ?: return
                    dernierBillet = null
                    v.loadUrl(billet)
                }

                override fun onRenderProcessGone(v: WebView, d: RenderProcessGoneDetail): Boolean {
                    recreate()
                    return true
                }
            }
        }
        val fermer = TextView(this).apply {
            text = "✕"
            textSize = 22f
            setTextColor(Color.WHITE)
            setBackgroundColor(0xCC000000.toInt())
            gravity = Gravity.CENTER
            setOnClickListener { fermerPage() }
        }
        val taille = (56 * resources.displayMetrics.density).toInt()
        calque = FrameLayout(this).apply {
            visibility = View.GONE
            setBackgroundColor(Color.BLACK)
            addView(page, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
            addView(fermer, FrameLayout.LayoutParams(taille, taille, Gravity.TOP or Gravity.END))
        }
        racine.addView(jarvis, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        racine.addView(calque, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        racine.addView(cockpit, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        attente = ecranDAttente()
        racine.addView(attente, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        setContentView(racine)

        val manque = listOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS)
            .filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (manque.isNotEmpty()) requestPermissions(manque.toTypedArray(), 1)

        LienDirect.auRefus = { runOnUiThread { if (!isDestroyed) accueillir("Ce téléphone n'est plus relié à ton PC.") } }
        if (!relierDepuis(intent)) { if (reglages.adresse.isEmpty()) accueillir() else charger(partage(intent)) }
        getSystemService(NotificationManager::class.java).cancel(EveilService.NOTIF_REVEIL)
        if (reglages.motEveil) runCatching { startForegroundService(Intent(this, EveilService::class.java)) }
    }

    /** La page du PC, une fois la liaison prête. */
    private fun charger(suite: String = "") {
        val essai = ++essaiDeLien
        val ouvrir = {
            attente.visibility = View.GONE
            jarvis.loadUrl("${reglages.adresse}/mobile/$suite")
        }
        val direct = Lien.direct(reglages.adresse)
        if (!direct && !reglages.lien || !Lien.possible(reglages.adresse)) return if (Lien.port > 0) Lien.fermer(this, ouvrir) else ouvrir()
        montrer("Connexion à ton PC…")
        Lien.ouvrir(this, reglages.adresse) { echec ->
            if (essai != essaiDeLien || isDestroyed) return@ouvrir
            if (echec != null && direct) pcMuet() else if (echec != null) sansLien("La connexion intégrée ne démarre pas ($echec).", suite) else patienter(essai, suite, ouvrir)
        }
    }

    private fun patienter(essai: Int, suite: String, ouvrir: () -> Unit, tours: Int = 0) {
        if (essai != essaiDeLien || isDestroyed) return
        val e = Lien.etat()
        when (e.optString("etat")) {
            "pret" -> return ouvrir()
            "connexion" -> montrer("Une seule fois : connecte ce téléphone au compte Tailscale de ton PC.",
                "Se connecter" to { externe(e.optString("url")) }, "Garder l'application Tailscale" to { sansTailscaleIntegre(suite) })
            "approbation" -> montrer("Ton compte Tailscale demande d'approuver ce téléphone : login.tailscale.com, Machines.")
            "refuse" -> return accueillir("Ce téléphone n'est plus relié à ton PC.")
            "erreur" -> if (Lien.direct(reglages.adresse)) return pcMuet() else if (tours > 50) return sansLien("Tailscale répond : ${e.optString("erreur")}.", suite)
            else -> if (tours == 160) montrer("Ça prend plus de temps que d'habitude. Vérifie ta connexion à Internet.",
                "Réessayer" to { charger(suite) }, "Garder l'application Tailscale" to { sansTailscaleIntegre(suite) })
        }
        horloge.postDelayed({ patienter(essai, suite, ouvrir, tours + 1) }, 150)
    }

    private fun sansTailscaleIntegre(suite: String) {
        reglages.lien = false
        charger(suite)
    }

    private fun sansLien(raison: String, suite: String) =
        montrer(raison, "Réessayer" to { charger(suite) }, "Garder l'application Tailscale" to { sansTailscaleIntegre(suite) })

    /** Le premier écran d'un téléphone neuf : un seul geste. */
    private fun accueillir(raison: String = "Bienvenue dans Hermes OS.") =
        montrer("$raison\n\nSur ton PC, ouvre Hermes OS, puis Garde et « Relier mon téléphone ». Un QR s'affiche : scanne-le ici.",
            "Scanner le QR" to { scanner() }, "Taper le code" to { demanderCode() })

    /** Pour qui n'a pas d'appareil photo, ou un écran que le lecteur ne voit pas. */
    private fun demanderCode() {
        val champ = EditText(this).apply {
            hint = "ABCD 2345"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        }
        AlertDialog.Builder(this).setTitle("Code affiché sur ton PC").setView(champ)
            .setPositiveButton("Relier") { _, _ -> chercher(champ.text.toString().uppercase().filter { it.isLetterOrDigit() }) }
            .setNegativeButton("Annuler", null)
            .setNeutralButton("J'ai une adresse") { _, _ -> demanderAdresse("Adresse de ton PC (https://….ts.net)") }.show()
    }

    private fun chercher(code: String) {
        if (!Regex("[A-Z0-9]{8}").matches(code)) return accueillir("Le code a huit lettres ou chiffres.")
        montrer("Je cherche ton PC…")
        CoroutineScope(Dispatchers.IO).launch {
            val pc = runCatching { LienDirect.chercher(code) }.getOrNull()
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                if (pc == null || !relier("hermes-os://relier?pc=$pc&code=$code"))
                    accueillir("Aucun PC n'attend ce code. Vérifie-le, ou affiche-en un nouveau : il ne sert qu'une fois.")
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun scanner() = IntentIntegrator(this).setDesiredBarcodeFormats(IntentIntegrator.QR_CODE).setBeepEnabled(false)
        .setPrompt("Vise le QR affiché sur ton PC").setOrientationLocked(true).initiateScan()

    /** `hermes-os://relier?pc=<clé>&code=<code>`, ou la page d'installation du PC. */
    private fun relier(texte: String): Boolean {
        val lu = runCatching { Uri.parse(texte.trim()) }.getOrNull()?.takeIf { it.isHierarchical } ?: return false
        // Le même QR sert à installer (`backend/mobile/envoi.py`) : la clé et le code y sont dans le fragment.
        val u = if (lu.scheme == "http") Uri.parse("hermes-os://relier?" + (lu.encodedFragment ?: "")) else lu
        if (u.scheme != "hermes-os" || u.host != "relier") return false
        val pc = u.getQueryParameter("pc")?.takeIf { Regex("[0-9a-f]{64}").matches(it) } ?: return false
        val code = u.getQueryParameter("code")?.takeIf { Regex("[A-Z0-9]{4,16}").matches(it) } ?: return false
        if (!Lien.direct(reglages.adresse)) reglages.avant = reglages.adresse
        reglages.pc = pc
        reglages.adresse = "http://${LienDirect.HOTE}"
        // L'ancienne liaison mène peut-être à un autre PC.
        Lien.fermer(this) { charger("#pair=$code") }
        return true
    }

    /** Un lien touché ailleurs peut venir de n'importe qui : relier à un PC inconnu lui donnerait le micro. On demande. */
    private fun relierDepuis(i: Intent?): Boolean {
        val lien = i?.takeIf { it.action == Intent.ACTION_VIEW }?.dataString ?: return false
        i.action = null
        AlertDialog.Builder(this).setTitle("Relier ce téléphone ?")
            .setMessage("Continue seulement si tu viens d'afficher ce QR sur ton propre PC.")
            .setCancelable(false).setPositiveButton("Relier") { _, _ -> if (!relier(lien)) accueillir("Ce QR n'est pas celui de Hermes OS.") }
            .setNegativeButton("Annuler") { _, _ -> if (reglages.adresse.isEmpty()) accueillir() else charger() }.show()
        return true
    }

    private fun pcMuet() {
        val direct = Lien.direct(reglages.adresse)
        if (direct && Lien.etat().optString("etat") == "refuse") return accueillir("Ce téléphone n'est plus relié à ton PC.")
        montrer("Ton PC ne répond pas. Vérifie qu'il est allumé et que Hermes OS tourne.",
            "Réessayer" to { charger() }, if (direct) "Relier à nouveau" to { accueillir("Relie ce téléphone à ton PC.") } else "Changer d'adresse" to { demanderAdresse("Adresse de ton PC (https://….ts.net)") })
        attenteNote.visibility = View.VISIBLE
        direAttente()
    }

    private fun direAttente(prefixe: String = "") {
        val n = runCatching { JSONArray(reglages.enAttente).length() }.getOrDefault(0)
        attenteCompte.text = prefixe + when (n) {
            0 -> "Une note, un rappel ou une course : je la garde ici et je la donne au PC dès son retour. Un rappel ne sonne qu'une fois le PC rallumé."
            1 -> "Une phrase attend le PC."
            else -> "$n phrases attendent le PC."
        }
    }

    private fun garderPhrase(texte: String) {
        val propre = texte.trim().take(500)
        if (propre.isEmpty()) return
        val liste = runCatching { JSONArray(reglages.enAttente) }.getOrDefault(JSONArray())
        liste.put(JSONObject().put("id", java.util.UUID.randomUUID().toString()).put("texte", propre).put("le", System.currentTimeMillis() / 1000))
        reglages.enAttente = liste.toString()
    }

    private fun montrer(texte: String, oui: Pair<String, () -> Unit>? = null, non: Pair<String, () -> Unit>? = null) {
        attenteTexte.text = texte
        attenteNote.visibility = View.GONE
        for ((b, g) in listOf(attenteOui to oui, attenteNon to non)) {
            b.visibility = if (g == null) View.GONE else View.VISIBLE
            b.text = g?.first
            b.setOnClickListener { g?.second?.invoke() }
        }
        attente.visibility = View.VISIBLE
    }

    private fun ecranDAttente(): LinearLayout {
        val pas = (24 * resources.displayMetrics.density).toInt()
        attenteTexte = TextView(this).apply {
            textSize = 18f
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            setPadding(0, 0, 0, pas)
        }
        attenteOui = Button(this)
        attenteNon = Button(this)
        attenteCompte = TextView(this).apply { textSize = 14f; setTextColor(0xFFBBBBBB.toInt()); setPadding(0, pas / 4, 0, pas) }
        val saisie = EditText(this).apply {
            hint = "Rappelle-moi de…"
            setTextColor(Color.WHITE)
            setHintTextColor(0xFF888888.toInt())
        }
        attenteNote = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
            val garder = Button(this@MainActivity).apply {
                text = "Garder pour le PC"
                setOnClickListener {
                    if (saisie.text.isNotBlank()) {
                        garderPhrase(saisie.text.toString())
                        saisie.text.clear()
                        direAttente("Gardé. ")
                    }
                }
            }
            for (v in listOf(saisie, garder, attenteCompte)) addView(v, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        }
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(pas, pas, pas, pas)
            setBackgroundColor(Color.BLACK)
            isClickable = true
            visibility = View.GONE
            for (v in listOf(attenteTexte, attenteNote, attenteOui, attenteNon)) addView(v, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        }
    }

    /** Sans écran ni micro, la liaison se ferme : le mot d'éveil garde l'application en vie, pas la connexion. */
    private val endormir = Runnable {
        if (!micOuvert && !MiseAJour.enCours && Lien.port > 0) {
            endormi = true
            Lien.fermer(this)
        }
    }

    override fun onStop() {
        super.onStop()
        if (!micOuvert) casque.fermer()
        horloge.postDelayed(endormir, BuildConfig.VEILLE_LIEN_MS)
    }

    override fun onStart() {
        super.onStart()
        horloge.removeCallbacks(endormir)
        casque.ouvrir()
        MiseAJour.reprendre(this, reglages.adresse)
        if (!endormi) return
        endormi = false
        // La page est encore là : elle reprend son flux dès que la liaison répond.
        Lien.ouvrir(this, reglages.adresse) { echec ->
            if (echec == null) jarvis.evaluateJavascript("dispatchEvent(new Event('online'))", null)
        }
    }

    /** L'application peut être fermée quand on l'appelle : l'intention passe alors par l'adresse. */
    private fun partage(i: Intent?): String = when (i?.action) {
        Intent.ACTION_SEND -> if (garderImage(i)) "?image=1" else i.getStringExtra(Intent.EXTRA_TEXT)?.let { "?partage=" + Uri.encode(it) } ?: ""
        Intent.ACTION_ASSIST, Intent.ACTION_VOICE_COMMAND, EveilService.EVEILLE -> "?ecoute=1"
        AccueilWidget.VOIR -> "#vue=" + Uri.encode(i.getStringExtra("vue") ?: "")
        else -> ""
    }

    /** Une image partagée depuis une autre application. Elle ne passe pas par l'adresse (quelques centaines de Ko) : la page
     *  vient la chercher par le pont, une fois. Réduite ici, comme une photo choisie dans la page. */
    @Suppress("DEPRECATION")
    private fun garderImage(i: Intent): Boolean {
        val uri = i.getParcelableExtra<Uri>(Intent.EXTRA_STREAM)?.takeIf { it.scheme == "content" && i.type?.startsWith("image/") == true } ?: return false
        imagePartagee = runCatching {
            val image = ImageDecoder.decodeBitmap(ImageDecoder.createSource(contentResolver, uri)) { d, info, _ ->
                d.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
                val r = minOf(1f, 1600f / maxOf(info.size.width, info.size.height))
                d.setTargetSize((info.size.width * r).toInt().coerceAtLeast(1), (info.size.height * r).toInt().coerceAtLeast(1))
            }
            val octets = java.io.ByteArrayOutputStream().also { image.compress(Bitmap.CompressFormat.JPEG, 85, it) }.toByteArray()
            "data:image/jpeg;base64," + Base64.encodeToString(octets, Base64.NO_WRAP)
        }.getOrDefault("illisible")
        return true
    }

    private fun appeler(js: String) = jarvis.post { jarvis.evaluateJavascript("window.hermesJarvis?.$js", null) }

    override fun onNewIntent(i: Intent) {
        super.onNewIntent(i)
        if (relierDepuis(i)) return
        getSystemService(NotificationManager::class.java).cancel(EveilService.NOTIF_REVEIL)
        when (i.action) {
            Intent.ACTION_ASSIST, Intent.ACTION_VOICE_COMMAND, EveilService.EVEILLE -> appeler("ecouter()")
            Intent.ACTION_SEND -> if (garderImage(i)) appeler("imagePartagee()")
                else appeler("partager(${JSONObject.quote(i.getStringExtra(Intent.EXTRA_TEXT) ?: "")})")
            EcouteService.ARRETER -> appeler("arreter()")
            AccueilWidget.VOIR -> jarvis.post { jarvis.evaluateJavascript("window.hermesVue?.(${JSONObject.quote(i.getStringExtra("vue") ?: "")})", null) }
        }
    }

    private fun demanderAdresse(titre: String) {
        val champ = EditText(this).apply { setText(reglages.adresse.ifEmpty { "https://" }) }
        AlertDialog.Builder(this).setTitle(titre).setView(champ).setCancelable(false).setPositiveButton("Connecter") { _, _ ->
            reglages.adresse = champ.text.toString().trim()
            charger()
        }.show()
    }

    /** Sans ce relais, un `<input type=file>` ne fait rien dans un WebView. L'appareil photo écrit dans la galerie : pas de
     *  permission à demander, et l'opérateur retrouve son image. */
    private fun choisirImage(rappel: ValueCallback<Array<Uri>>) {
        attenteImage?.onReceiveValue(null)
        attenteImage = rappel
        priseVue = contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.Images.Media.DISPLAY_NAME, "jarvis-${System.currentTimeMillis()}.jpg")
            put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
        })
        val photo = Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT, priseVue)
        val galerie = Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("image/*")
        startActivityForResult(Intent.createChooser(galerie, "Montrer à Hermes")
            .putExtra(Intent.EXTRA_INITIAL_INTENTS, arrayOf(photo)), CODE_IMAGE)
    }

    override fun onActivityResult(code: Int, resultat: Int, donnees: Intent?) {
        super.onActivityResult(code, resultat, donnees)
        IntentIntegrator.parseActivityResult(code, resultat, donnees)?.let { lu ->
            if (lu.contents != null && !relier(lu.contents)) accueillir("Ce QR n'est pas celui de Hermes OS.")
            return
        }
        if (code != CODE_IMAGE) return
        val choisie = donnees?.data
        val image = if (resultat == RESULT_OK) choisie ?: priseVue else null
        if (image != priseVue) priseVue?.let { contentResolver.delete(it, null, null) }
        attenteImage?.onReceiveValue(image?.let { arrayOf(it) })
        attenteImage = null
        priseVue = null
    }

    private fun memeOrigine(a: Uri, b: Uri) = a.scheme == b.scheme && a.host == b.host && a.port == b.port

    private fun externe(url: String) {
        if (Uri.parse(url).scheme !in setOf("http", "https", "tel", "sms")) return
        runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
    }

    /** Le PC, port de la porte complète (`backend/mobile/porte_complete.py`). Rien d'autre n'entre dans ce `WebView`. */
    private fun estCockpit(u: Uri): Boolean {
        val pc = Uri.parse(reglages.adresse)
        if (Lien.direct(reglages.adresse)) return u.scheme == "http" && u.host == LienDirect.COCKPIT && u.port == -1
        return u.scheme == "https" && u.host == pc.host && u.port == PORT_COCKPIT
    }

    /** Déjà chargé, il revient tel qu'on l'a laissé : le billet demandé pour l'ouvrir ne sert qu'en cas de session expirée. */
    private fun ouvrirCockpit(url: String) {
        dernierBillet = url
        if (!cockpitCharge) {
            cockpitCharge = true
            cockpit.loadUrl(url)
        }
        cockpit.visibility = View.VISIBLE
        cockpit.requestFocus()
    }

    private fun fermerCockpit() {
        cockpit.visibility = View.GONE
    }

    private fun fermerPage() {
        page.loadUrl("about:blank")
        calque.visibility = View.GONE
    }

    @Deprecated("Le retour ferme d'abord la page")
    override fun onBackPressed() {
        when {
            cockpit.visibility == View.VISIBLE -> if (cockpit.canGoBack()) cockpit.goBack() else fermerCockpit()
            calque.visibility != View.VISIBLE -> @Suppress("DEPRECATION") super.onBackPressed()
            page.canGoBack() -> page.goBack()
            else -> fermerPage()
        }
    }

    override fun onDestroy() {
        stopService(Intent(this, EcouteService::class.java))
        horloge.removeCallbacksAndMessages(null)
        MiseAJour.dire = {}
        LienDirect.auRefus = {}
        casque.fermer()
        if (isFinishing) Lien.fermer(this)
        super.onDestroy()
    }

    /** Ce que la page peut demander. Rien n'exécute une commande : des gestes nommés, et des adresses contrôlées. */
    inner class Pont {
        /** L'image partagée en attente, rendue une seule fois. Vide : aucune ; « illisible » : le fichier n'a pas pu être lu. */
        @JavascriptInterface fun prendreImage(): String = (imagePartagee ?: "").also { imagePartagee = null }

        @JavascriptInterface fun ouvrirPage(url: String) = runOnUiThread {
            if (Uri.parse(url).scheme in setOf("http", "https")) {
                calque.visibility = View.VISIBLE
                page.loadUrl(url)
            }
        }

        @JavascriptInterface fun fermerPage() = runOnUiThread { this@MainActivity.fermerPage() }

        @JavascriptInterface fun ouvrirExterne(url: String) = runOnUiThread { externe(url) }

        @JavascriptInterface fun widget(json: String) {
            reglages.widget = json
            AccueilWidget.rafraichir(this@MainActivity)
        }

        @JavascriptInterface fun version(): Int = BuildConfig.VERSION_CODE

        @JavascriptInterface fun mettreAJour() = runOnUiThread {
            MiseAJour.dire = { t -> jarvis.post { jarvis.evaluateJavascript("window.hermesMaj?.(${JSONObject.quote(t)})", null) } }
            MiseAJour.lancer(this@MainActivity, reglages.adresse)
        }

        /** Vide si le téléphone ne sait pas le faire ; sinon « oui » ou « non ». */
        @JavascriptInterface fun lienIntegre(): String =
            if (Lien.direct(reglages.adresse) || !Lien.possible(reglages.adresse)) "" else if (reglages.lien) "oui" else "non"

        /** Ce que le PC retient à l'appairage. Vide par Tailscale, qui a sa propre identité. */
        @JavascriptInterface fun identiteLiaison(): String = if (Lien.direct(reglages.adresse)) LienDirect.identite(this@MainActivity) else ""

        @JavascriptInterface fun nomDuTelephone(): String = "${android.os.Build.MANUFACTURER} ${android.os.Build.MODEL}".trim().take(60)

        /** Relier à un autre PC, ou passer de Tailscale à la liaison sans compte. */
        @JavascriptInterface fun scannerUnQr() = runOnUiThread { scanner() }

        @JavascriptInterface fun taperUnCode() = runOnUiThread { demanderCode() }

        /** L'adresse par Tailscale d'avant le QR : l'appairage fait là-bas vaut toujours. */
        @JavascriptInterface fun liaisonDAvant(): String = if (Lien.direct(reglages.adresse)) reglages.avant else ""

        @JavascriptInterface fun revenirALaLiaisonDAvant() = runOnUiThread {
            if (Lien.direct(reglages.adresse) && reglages.avant.isNotEmpty()) {
                reglages.adresse = reglages.avant
                Lien.fermer(this@MainActivity) { charger() }
            }
        }

        /** Ce qui s'est noté PC éteint, et l'accusé de réception qui le retire. */
        @JavascriptInterface fun enAttente(): String = reglages.enAttente

        @JavascriptInterface fun recu(ids: String) = runOnUiThread {
            runCatching {
                val faits = JSONArray(ids).let { a -> (0 until a.length()).map { a.getString(it) }.toSet() }
                val reste = JSONArray(reglages.enAttente).let { a -> (0 until a.length()).map { a.getJSONObject(it) }.filter { it.optString("id") !in faits } }
                reglages.enAttente = JSONArray(reste).toString()
            }
        }

        @JavascriptInterface fun microCasque(): Boolean = reglages.microCasque

        /** Au volant : l'écran reste allumé, tourne avec le support, et le micro de la voiture sert s'il y en a un. */
        @JavascriptInterface fun voiture(oui: Boolean) = runOnUiThread {
            voiture = oui
            if (oui) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            requestedOrientation = if (oui) ActivityInfo.SCREEN_ORIENTATION_SENSOR else ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
            if (micOuvert) casque.micro(oui || reglages.microCasque)
        }

        @JavascriptInterface fun ecouteDeFond(): Boolean = reglages.voixFond

        /** Le micro de la conversation s'ouvre : le service le tient, et le mot d'éveil lui rend le sien. */
        @JavascriptInterface fun ecoute(ouvert: Boolean) = runOnUiThread {
            micOuvert = ouvert
            val service = Intent(this@MainActivity, EcouteService::class.java)
            EveilService.suspendu = ouvert
            casque.etat(ouvert)
            casque.micro(ouvert && (reglages.microCasque || voiture))
            if (ouvert) {
                if (reglages.voixFond) runCatching { startForegroundService(service) }
            } else {
                stopService(service)
            }
        }

        @JavascriptInterface fun regler(json: String) = runOnUiThread {
            val o = JSONObject(json)
            if (o.has("micro_casque")) reglages.microCasque = o.getBoolean("micro_casque")
            if (o.has("voix_fond")) reglages.voixFond = o.getBoolean("voix_fond")
            if (o.has("lien") && o.getBoolean("lien") != reglages.lien) {
                reglages.lien = o.getBoolean("lien")
                charger()
            }
            if (o.has("mot_eveil")) {
                reglages.motEveil = o.getBoolean("mot_eveil")
                val eveil = Intent(this@MainActivity, EveilService::class.java)
                if (reglages.motEveil) startForegroundService(eveil) else stopService(eveil)
                EveilService.suspendu = micOuvert
            }
        }

        /** Le mot d'éveil ouvre l'écran par-dessus une autre application ; HyperOS le demande en plus de la notification. */
        @JavascriptInterface fun ouvrirReglagesSurimpression() = runOnUiThread {
            startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
        }

        @JavascriptInterface fun ouvrirReglagesAssistant() = runOnUiThread {
            startActivity(Intent(Settings.ACTION_VOICE_INPUT_SETTINGS))
        }

        @SuppressLint("BatteryLife")
        @JavascriptInterface fun ouvrirReglagesBatterie() = runOnUiThread {
            val g = getSystemService(PowerManager::class.java)
            if (!g.isIgnoringBatteryOptimizations(packageName)) {
                startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
            }
        }
    }
}

private const val CODE_IMAGE = 41
