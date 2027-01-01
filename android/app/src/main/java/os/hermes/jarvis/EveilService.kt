package os.hermes.jarvis

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.IBinder
import android.util.Log
import com.k2fsa.sherpa.onnx.FeatureConfig
import com.k2fsa.sherpa.onnx.OnlineModelConfig
import com.k2fsa.sherpa.onnx.OnlineRecognizer
import com.k2fsa.sherpa.onnx.OnlineRecognizerConfig
import com.k2fsa.sherpa.onnx.OnlineTransducerModelConfig
import com.k2fsa.sherpa.onnx.SileroVadModelConfig
import com.k2fsa.sherpa.onnx.Vad
import com.k2fsa.sherpa.onnx.VadModelConfig
import java.text.Normalizer
import kotlin.concurrent.thread

/** Le mot d'éveil, entièrement sur le téléphone : aucun son ne quitte l'appareil avant qu'il soit reconnu. */
class EveilService : Service() {
    @Volatile private var actif = false

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val ouvrir = PendingIntent.getActivity(this, 3, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        startForeground(2, EcouteService.canal(this).setContentTitle("Mot d'éveil actif").setSmallIcon(R.drawable.icone_notification)
            .setContentIntent(ouvrir).setOngoing(true).build(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        if (!actif) {
            actif = true
            suspendu = false
            thread(name = "mot-eveil") { ecouter() }
        }
        return START_STICKY
    }

    /**
     * Un détecteur de mot-clé anglais n'entendait pas « Jarvis », le nom d'alors, dit en français (une détection sur 18 essais, 2026-11-04).
     * La reconnaissance française l'entend, mais ne tourne que sur la parole : Silero écoute le reste du temps, pour la batterie.
     */
    @SuppressLint("MissingPermission")
    private fun ecouter() {
        val dossier = "eveil"
        val vad = Vad(assets, VadModelConfig(
            sileroVadModelConfig = SileroVadModelConfig(model = "$dossier/silero_vad.onnx", threshold = 0.5f,
                minSilenceDuration = 0.5f, minSpeechDuration = 0.2f, windowSize = FENETRE, maxSpeechDuration = 10f),
            sampleRate = HZ, numThreads = 1, provider = "cpu"))
        val stt = OnlineRecognizer(assets, OnlineRecognizerConfig(
            featConfig = FeatureConfig(sampleRate = HZ, featureDim = 80),
            modelConfig = OnlineModelConfig(
                transducer = OnlineTransducerModelConfig(
                    encoder = "$dossier/encoder.onnx", decoder = "$dossier/decoder.onnx", joiner = "$dossier/joiner.onnx"),
                tokens = "$dossier/tokens.txt", numThreads = 1, provider = "cpu"),
            decodingMethod = "greedy_search"))
        val flux = stt.createStream("")
        val taille = maxOf(AudioRecord.getMinBufferSize(HZ, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT) * 2, HZ)
        val micro = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, HZ, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT, taille)
        val tampon = ShortArray(FENETRE)
        val avant = ArrayDeque<FloatArray>() // Silero décide après 0,2 s : sans ce tampon, le début du mot serait perdu.
        var enregistre = false
        var fenetres = 0
        while (actif) {
            // Le service reste vivant pendant la conversation : relancé depuis l'arrière-plan, Android lui refuserait le micro.
            if (suspendu) {
                if (enregistre) micro.stop()
                enregistre = false
                Thread.sleep(200)
                continue
            }
            if (!enregistre) {
                micro.startRecording()
                enregistre = true
            }
            var lus = 0
            while (lus < FENETRE && actif) {
                val n = micro.read(tampon, lus, FENETRE - lus)
                if (n <= 0) break
                lus += n
            }
            if (lus < FENETRE) continue
            val son = FloatArray(FENETRE) { tampon[it] / 32768f }
            vad.acceptWaveform(son)
            while (!vad.empty()) vad.pop()
            if (!vad.isSpeechDetected()) {
                if (fenetres > 0) {
                    stt.reset(flux)
                    fenetres = 0
                }
                avant.addLast(son)
                if (avant.size > AVANT) avant.removeFirst()
                continue
            }
            // Le mot vient au début de la phrase : au-delà de quatre secondes, écouter ne servirait qu'à vider la batterie.
            if (fenetres >= PHRASE_MAX) continue
            while (avant.isNotEmpty()) {
                flux.acceptWaveform(avant.removeFirst(), HZ)
                fenetres++
            }
            flux.acceptWaveform(son, HZ)
            fenetres++
            while (stt.isReady(flux)) stt.decode(flux)
            if (entendu(stt.getResult(flux).text)) {
                Log.i("Hermes", "mot d'éveil reconnu")
                stt.reset(flux)
                fenetres = 0
                // Le micro se libère avant que le WebView ne le demande : Android n'en donne qu'un à la fois.
                suspendu = true
                reveiller()
            }
        }
        if (enregistre) micro.stop()
        micro.release()
        flux.release()
        stt.release()
        vad.release()
        stopSelf()
    }

    /** Android refuse d'ouvrir une activité depuis l'arrière-plan sans surimpression : la notification plein écran prend le relais. */
    private fun reveiller() {
        val i = Intent(this, MainActivity::class.java).setAction(EVEILLE).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        val g = getSystemService(NotificationManager::class.java)
        g.createNotificationChannel(NotificationChannel("eveil", "Réveil de Hermes", NotificationManager.IMPORTANCE_HIGH))
        val ouvrir = PendingIntent.getActivity(this, 4, i, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        g.notify(NOTIF_REVEIL, Notification.Builder(this, "eveil").setSmallIcon(R.drawable.icone_notification).setContentTitle("Hermes")
            .setContentText("Je t'écoute").setContentIntent(ouvrir).setFullScreenIntent(ouvrir, true).setAutoCancel(true).build())
        runCatching { startActivity(i) }
    }

    override fun onDestroy() {
        actif = false
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        const val HZ = 16000
        const val NOTIF_REVEIL = 3
        private const val FENETRE = 512
        private const val AVANT = 20
        private const val PHRASE_MAX = HZ * 4 / FENETRE
        // Le modèle écrit « Hermès » ; dit d'un trait, « Ok Hermes » devient « Okermes ». Mesuré le 2026-12-31 avec ce même modèle : 19 sur 20,
        // contre 11 pour « Jarvis », le nom d'avant ; ni « fermes », ni « termes », ni « germes » ne réveillent.
        private val MOT = Regex("^(ok|o)?h?er+mes+e?$")

        /** Le nom, dans les quatre premiers mots : « parle-moi de Hermes » en fin de phrase ne réveille rien. */
        fun entendu(texte: String): Boolean {
            val mots = Normalizer.normalize(texte.lowercase(), Normalizer.Form.NFD).replace(Regex("\\p{M}"), "")
                .replace(Regex("[^a-z]+"), " ").trim().split(" ").take(4)
            return mots.any { MOT.matches(it) } || mots.zipWithNext().any { (a, b) -> MOT.matches(a + b) }
        }
        @Volatile var suspendu = false
        const val EVEILLE = "os.hermes.jarvis.EVEILLE"
    }
}
