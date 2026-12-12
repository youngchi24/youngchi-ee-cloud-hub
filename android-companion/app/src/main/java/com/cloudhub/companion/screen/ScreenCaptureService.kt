package com.cloudhub.companion.screen

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.util.DisplayMetrics
import android.util.Log
import android.view.WindowManager
import androidx.core.app.ServiceCompat
import com.cloudhub.companion.MainActivity
import com.cloudhub.companion.accessibility.CloudHubRemoteAccessibilityService
import com.cloudhub.companion.data.CredentialVault
import com.cloudhub.companion.data.HubApi
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString.Companion.toByteString
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.util.concurrent.TimeUnit

/** User-approved MediaProjection to JPEG frames. Each service start consumes a fresh consent token. */
class ScreenCaptureService : Service() {
    private var projection: MediaProjection? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var imageReader: ImageReader? = null
    private var workerThread: HandlerThread? = null
    private var handler: Handler? = null
    private var webSocket: WebSocket? = null
    private var lastFrameAt = 0L
    private val client = OkHttpClient.Builder().pingInterval(20, TimeUnit.SECONDS).build()

    override fun onCreate() {
        super.onCreate()
        createChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val resultCode = intent?.getIntExtra(EXTRA_RESULT_CODE, ActivityResult.RESULT_CANCELED) ?: ActivityResult.RESULT_CANCELED
        @Suppress("DEPRECATION")
        val resultData = if (Build.VERSION.SDK_INT >= 33) intent?.getParcelableExtra(EXTRA_RESULT_DATA, Intent::class.java) else intent?.getParcelableExtra(EXTRA_RESULT_DATA)
        if (resultCode != ActivityResult.RESULT_OK || resultData == null || !CredentialVault.isPaired(this)) {
            stopSelf()
            return START_NOT_STICKY
        }
        try {
            startProjectionForeground()
            beginCapture(resultCode, resultData)
        } catch (e: Exception) {
            Log.e(TAG, "Could not start screen projection", e)
            stopSelf()
        }
        return START_NOT_STICKY
    }

    private fun startProjectionForeground() {
        val stopIntent = PendingIntent.getService(this, 92, Intent(this, ScreenCaptureService::class.java).setAction(ACTION_STOP), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val notification = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_menu_view)
            .setContentTitle("Cloud Hub screen sharing is active")
            .setContentText("Your screen is being shared with your Cloud Hub account")
            .setOngoing(true)
            .addAction(Notification.Action.Builder(android.graphics.drawable.Icon.createWithResource(this, android.R.drawable.ic_media_pause), "Stop sharing", stopIntent).build())
            .setContentIntent(PendingIntent.getActivity(this, 93, Intent(this, MainActivity::class.java), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
            .build()
        if (Build.VERSION.SDK_INT >= 29) {
            ServiceCompat.startForeground(this, NOTIFICATION_ID, notification, android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            getSystemService(NotificationManager::class.java).createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "Cloud Hub screen sharing", NotificationManager.IMPORTANCE_LOW).apply {
                    description = "Visible while this phone is sharing its screen"
                }
            )
        }
    }

    private fun beginCapture(resultCode: Int, data: Intent) {
        val manager = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        projection = manager.getMediaProjection(resultCode, data)
        val metrics = DisplayMetrics()
        @Suppress("DEPRECATION")
        (getSystemService(WINDOW_SERVICE) as WindowManager).defaultDisplay.getRealMetrics(metrics)
        val width = metrics.widthPixels.coerceAtMost(1440)
        val height = (metrics.heightPixels.toFloat() * width / metrics.widthPixels).toInt().coerceAtLeast(1)
        workerThread = HandlerThread("CloudHubScreenFrames").also { it.start() }
        handler = Handler(workerThread!!.looper)
        imageReader = ImageReader.newInstance(width, height, PixelFormat.RGBA_8888, 2)
        imageReader?.setOnImageAvailableListener({ reader -> captureFrame(reader) }, handler)
        projection?.registerCallback(object : MediaProjection.Callback() {
            override fun onStop() {
                Log.i(TAG, "Android stopped the media projection")
                stopSelf()
            }
        }, handler)
        virtualDisplay = projection?.createVirtualDisplay(
            "CloudHubScreen",
            width,
            height,
            metrics.densityDpi,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
            imageReader?.surface,
            null,
            handler
        )
        connectWebSocket()
    }

    private fun connectWebSocket() {
        val request = Request.Builder()
            .url(HubApi.websocketUrl(this))
            .header("Authorization", "Bearer ${CredentialVault.token(this)}")
            .build()
        webSocket = client.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: okhttp3.Response) {
                Log.i(TAG, "Screen stream connected")
                webSocket.send("{\"type\":\"ping\"}")
            }
            override fun onMessage(webSocket: WebSocket, text: String) {
                try {
                    val message = JSONObject(text)
                    val type = message.optString("type")
                    if (type == "tap" || type == "swipe") {
                        val arr = message.optJSONArray("points") ?: return
                        val points = (0 until arr.length()).map { index ->
                            val p = arr.getJSONObject(index)
                            p.getDouble("x").toFloat() to p.getDouble("y").toFloat()
                        }
                        CloudHubRemoteAccessibilityService.dispatch(points, type == "swipe")
                    }
                } catch (e: Exception) { Log.w(TAG, "Ignored invalid remote gesture message") }
            }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: okhttp3.Response?) {
                Log.w(TAG, "Screen WebSocket interrupted: ${t.javaClass.simpleName}")
                if (projection != null && !Thread.currentThread().isInterrupted) handler?.postDelayed({ if (projection != null) connectWebSocket() }, 5000)
            }
        })
    }

    private fun captureFrame(reader: ImageReader) {
        val now = System.currentTimeMillis()
        if (now - lastFrameAt < 250) return // cap at about 4 frames per second for mobile data use
        val image = try { reader.acquireLatestImage() } catch (_: Exception) { null } ?: return
        image.use { frame ->
            try {
                val plane = frame.planes.firstOrNull() ?: return
                val buffer: ByteBuffer = plane.buffer
                val pixelStride = plane.pixelStride
                val rowStride = plane.rowStride
                val paddedWidth = rowStride / pixelStride
                val bitmap = Bitmap.createBitmap(paddedWidth, frame.height, Bitmap.Config.ARGB_8888)
                buffer.rewind()
                bitmap.copyPixelsFromBuffer(buffer)
                val cropped = if (paddedWidth != frame.width) Bitmap.createBitmap(bitmap, 0, 0, frame.width, frame.height) else bitmap
                val scaled = if (cropped.width > 720) {
                    val scaledHeight = (cropped.height.toFloat() * 720 / cropped.width).toInt().coerceAtLeast(1)
                    Bitmap.createScaledBitmap(cropped, 720, scaledHeight, true)
                } else cropped
                val output = ByteArrayOutputStream()
                scaled.compress(Bitmap.CompressFormat.JPEG, 42, output)
                webSocket?.send(output.toByteArray().toByteString())
                if (scaled !== cropped && scaled !== bitmap) scaled.recycle()
                if (cropped !== bitmap) cropped.recycle()
                bitmap.recycle()
                lastFrameAt = now
            } catch (e: Exception) { Log.w(TAG, "Could not encode screen frame: ${e.javaClass.simpleName}") }
        }
    }

    override fun onDestroy() {
        try { webSocket?.close(1000, "Screen sharing stopped") } catch (_: Exception) { }
        webSocket = null
        virtualDisplay?.release(); virtualDisplay = null
        imageReader?.close(); imageReader = null
        try { projection?.stop() } catch (_: Exception) { }
        projection = null
        workerThread?.quitSafely(); workerThread = null
        handler = null
        client.dispatcher.executorService.shutdown()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        const val TAG = "CloudHubScreen"
        const val CHANNEL_ID = "cloud_hub_screen_share"
        const val NOTIFICATION_ID = 822
        const val EXTRA_RESULT_CODE = "projection_result_code"
        const val EXTRA_RESULT_DATA = "projection_result_data"
        const val ACTION_STOP = "com.cloudhub.companion.STOP_SCREEN"
        private object ActivityResult { const val RESULT_OK = -1; const val RESULT_CANCELED = 0 }
    }
}
