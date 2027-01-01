package os.hermes.jarvis

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.Intent
import android.os.Build
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService

/** « Jarvis » dans les réglages rapides : un appui, l'écran s'ouvre et le micro écoute. */
class Tuile : TileService() {
    override fun onStartListening() {
        qsTile?.apply { state = Tile.STATE_INACTIVE; label = "Hermes" }?.updateTile()
    }

    override fun onClick() = if (isLocked) unlockAndRun { ouvrir() } else ouvrir()

    @SuppressLint("StartActivityAndCollapseDeprecated")
    private fun ouvrir() {
        val i = Intent(this, MainActivity::class.java).setAction(EveilService.EVEILLE).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (Build.VERSION.SDK_INT >= 34) startActivityAndCollapse(PendingIntent.getActivity(this, 5, i, PendingIntent.FLAG_IMMUTABLE))
        else @Suppress("DEPRECATION") startActivityAndCollapse(i)
    }
}
