package os.hermes.jarvis

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.view.View
import android.widget.RemoteViews
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * L'écran d'accueil : parler à Hermes, les courses et les décisions qui attendent.
 *
 * Il n'interroge pas le PC : aucun jeton ne quitte la page. Il montre ce qu'elle a vu la dernière fois, avec l'heure, et la page le
 * remet à jour à chaque ouverture.
 */
class AccueilWidget : AppWidgetProvider() {
    override fun onUpdate(c: Context, g: AppWidgetManager, ids: IntArray) = ids.forEach { g.updateAppWidget(it, vue(c)) }

    companion object {
        const val VOIR = "os.hermes.jarvis.VOIR"

        fun rafraichir(c: Context) {
            val g = AppWidgetManager.getInstance(c)
            g.getAppWidgetIds(ComponentName(c, AccueilWidget::class.java)).forEach { g.updateAppWidget(it, vue(c)) }
        }

        private fun ouvrir(c: Context, code: Int, action: String, vue: String = ""): PendingIntent = PendingIntent.getActivity(c, code,
            Intent(c, MainActivity::class.java).setAction(action).putExtra("vue", vue).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)

        private fun vue(c: Context): RemoteViews {
            val v = RemoteViews(c.packageName, R.layout.accueil)
            val o = runCatching { JSONObject(Reglages(c).widget) }.getOrDefault(JSONObject())
            val decisions = o.optInt("decisions")
            val articles = o.optJSONArray("courses")
            val noms = (0 until (articles?.length() ?: 0)).map { articles!!.optString(it) }
            v.setOnClickPendingIntent(R.id.demander, ouvrir(c, 1, EveilService.EVEILLE))
            v.setOnClickPendingIntent(R.id.decisions, ouvrir(c, 2, VOIR, "accords"))
            v.setOnClickPendingIntent(R.id.courses, ouvrir(c, 3, Intent.ACTION_MAIN))
            v.setViewVisibility(R.id.decisions, if (decisions > 0) View.VISIBLE else View.GONE)
            v.setTextViewText(R.id.decisions, if (decisions > 1) "$decisions décisions t'attendent" else "Une décision t'attend")
            v.setTextViewText(R.id.courses, when {
                !o.has("le") -> "Ouvre Hermes une fois pour remplir ce widget"
                noms.isEmpty() -> "Rien à acheter"
                else -> "À acheter : " + noms.joinToString(", ") + o.optInt("reste").let { if (it > 0) " et $it de plus" else "" }
            })
            v.setTextViewText(R.id.heure, if (o.has("le")) "Vu à " + SimpleDateFormat("HH:mm, d MMM", Locale.FRANCE).format(Date(o.optLong("le"))) else "")
            return v
        }
    }
}
