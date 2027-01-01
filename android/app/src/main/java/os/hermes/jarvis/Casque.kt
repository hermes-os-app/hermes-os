package os.hermes.jarvis

import android.content.Context
import android.content.Intent
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.media.session.MediaSession
import android.media.session.PlaybackState
import android.os.Build
import android.view.KeyEvent

/** Les écouteurs et la voiture : leur bouton ouvre ou ferme le micro, et leur micro sert à la place de celui du téléphone. */
class Casque(private val c: Context, private val bouton: () -> Unit) {
    private val audio = c.getSystemService(AudioManager::class.java)
    private var session: MediaSession? = null

    /** Android donne le bouton à la dernière application qui jouait : la session n'est là que pendant qu'on se sert de Jarvis. */
    fun ouvrir() {
        if (session != null) return
        session = MediaSession(c, "jarvis").apply {
            setCallback(object : MediaSession.Callback() {
                override fun onMediaButtonEvent(i: Intent): Boolean {
                    @Suppress("DEPRECATION") val e = i.getParcelableExtra<KeyEvent>(Intent.EXTRA_KEY_EVENT) ?: return false
                    if (e.keyCode !in BOUTONS) return false
                    if (e.action == KeyEvent.ACTION_DOWN && e.repeatCount == 0) bouton()
                    return true
                }
            })
            isActive = true
        }
        etat(false)
    }

    fun etat(ecoute: Boolean) {
        session?.setPlaybackState(PlaybackState.Builder().setActions(PlaybackState.ACTION_PLAY_PAUSE or PlaybackState.ACTION_PLAY or PlaybackState.ACTION_PAUSE)
            .setState(if (ecoute) PlaybackState.STATE_PLAYING else PlaybackState.STATE_PAUSED, 0, if (ecoute) 1f else 0f).build())
    }

    fun fermer() {
        micro(false)
        session?.release()
        session = null
    }

    /** Le micro du casque ou de la voiture passe par le son d'un appel : moins beau, donc seulement si c'est demandé. */
    fun micro(oui: Boolean) {
        if (Build.VERSION.SDK_INT < 31) return
        if (!oui) return audio.clearCommunicationDevice()
        audio.availableCommunicationDevices.firstOrNull { it.type == AudioDeviceInfo.TYPE_BLUETOOTH_SCO || it.type == AudioDeviceInfo.TYPE_BLE_HEADSET }
            ?.let { audio.setCommunicationDevice(it) }
    }

    private companion object {
        val BOUTONS = setOf(KeyEvent.KEYCODE_HEADSETHOOK, KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, KeyEvent.KEYCODE_MEDIA_PLAY, KeyEvent.KEYCODE_MEDIA_PAUSE)
    }
}
