package os.hermes.jarvis

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.os.PowerManager

/** Sans service de premier plan `microphone`, Android coupe le micro dès que l'application passe derrière (D26). */
class EcouteService : Service() {
    private var verrou: PowerManager.WakeLock? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ARRETER) {
            startActivity(Intent(this, MainActivity::class.java).setAction(ARRETER)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            stopSelf()
            return START_NOT_STICKY
        }
        val arret = PendingIntent.getService(this, 1, Intent(this, EcouteService::class.java).setAction(ARRETER),
            PendingIntent.FLAG_IMMUTABLE)
        val ouvrir = PendingIntent.getActivity(this, 2, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        startForeground(1, canal(this).setContentTitle("Hermes écoute").setSmallIcon(R.drawable.icone_notification).setContentIntent(ouvrir)
            .addAction(Notification.Action.Builder(null, "Arrêter", arret).build()).setOngoing(true).build(),
            ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        if (verrou == null) {
            verrou = (getSystemService(POWER_SERVICE) as PowerManager)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "jarvis:ecoute").apply { acquire(4 * 3600_000L) }
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        verrou?.takeIf { it.isHeld }?.release()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        const val ARRETER = "os.hermes.jarvis.ARRETER"

        fun canal(c: Context): Notification.Builder {
            val g = c.getSystemService(NotificationManager::class.java)
            g.createNotificationChannel(NotificationChannel("ecoute", "Écoute de Hermes", NotificationManager.IMPORTANCE_LOW))
            return Notification.Builder(c, "ecoute")
        }
    }
}
