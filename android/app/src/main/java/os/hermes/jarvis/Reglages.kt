package os.hermes.jarvis

import android.content.Context

/** Ce que la coquille doit savoir sans la page : le web peut ne pas être chargé quand un service démarre. */
class Reglages(context: Context) {
    private val p = context.getSharedPreferences("jarvis", Context.MODE_PRIVATE)

    init {
        // Les versions d'avant la 1.7 portaient l'adresse du PC de leur auteur : on la garde ici, pour livrer ensuite une application neutre.
        if (!p.contains("adresse") && BuildConfig.ADRESSE_PC.isNotEmpty()) p.edit().putString("adresse", BuildConfig.ADRESSE_PC).apply()
    }

    var adresse: String
        get() = p.getString("adresse", null) ?: BuildConfig.ADRESSE_PC
        set(v) = p.edit().putString("adresse", v.trimEnd('/')).apply()
    /** La clé publique du PC relié sans compte. Vide : liaison par Tailscale. */
    var pc: String
        get() = p.getString("pc", null) ?: ""
        set(v) = p.edit().putString("pc", v).apply()
    var avant: String
        get() = p.getString("avant", null) ?: ""
        set(v) = p.edit().putString("avant", v).apply()
    /** Tailscale dans l'application. Faux : l'application Tailscale fait la liaison, comme avant. */
    var lien: Boolean
        get() = p.getBoolean("lien", true)
        set(v) = p.edit().putBoolean("lien", v).apply()
    var motEveil: Boolean
        get() = p.getBoolean("mot_eveil", false)
        set(v) = p.edit().putBoolean("mot_eveil", v).apply()
    /** Ce que la page a vu en dernier, pour le widget : des nombres et des noms d'articles, jamais un accès. */
    var widget: String
        get() = p.getString("widget", null) ?: "{}"
        set(v) = p.edit().putString("widget", v.take(4000)).apply()
    /** Le micro des écouteurs ou de la voiture, quand il y en a un. */
    var microCasque: Boolean
        get() = p.getBoolean("micro_casque", false)
        set(v) = p.edit().putBoolean("micro_casque", v).apply()
    /** Ce qui s'est noté PC éteint : `[{id, texte, le}]`, jusqu'à ce que le PC l'ait reçu. */
    var enAttente: String
        get() = p.getString("en_attente", null) ?: "[]"
        set(v) = p.edit().putString("en_attente", v).commit().let { }
    var voixFond: Boolean
        get() = p.getBoolean("voix_fond", true)
        set(v) = p.edit().putBoolean("voix_fond", v).apply()
}
