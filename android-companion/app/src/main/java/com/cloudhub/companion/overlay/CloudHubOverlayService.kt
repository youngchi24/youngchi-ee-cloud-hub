package com.cloudhub.companion.overlay

import android.app.Service
import android.content.Intent
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.IBinder
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.TextView
import android.util.TypedValue
import com.cloudhub.companion.data.CredentialVault

/**
 * Optional passive status banner. It deliberately has no buttons and is not touchable,
 * so touches pass through to the app underneath. It is not an Assistive Touch widget.
 */
class CloudHubOverlayService : Service() {
    companion object {
        const val ACTION_SHOW = "com.cloudhub.companion.overlay.SHOW"
        const val ACTION_HIDE = "com.cloudhub.companion.overlay.HIDE"
    }

    private var windowManager: WindowManager? = null
    private var overlayView: View? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_HIDE -> {
                removeOverlay()
                stopSelf()
            }
            ACTION_SHOW, null -> showOverlay()
            else -> stopSelf()
        }
        return START_NOT_STICKY
    }

    private fun showOverlay() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && !Settings.canDrawOverlays(this)) {
            stopSelf()
            return
        }
        if (overlayView != null) return

        val linked = CredentialVault.isPaired(this)
        val syncEnabled = getSharedPreferences("cloud_hub_runtime", MODE_PRIVATE)
            .getBoolean("auto_start", false)
        val label = when {
            !linked -> "CLOUD HUB  •  NOT PAIRED"
            syncEnabled -> "CLOUD HUB  •  BACKGROUND SYNC ENABLED"
            else -> "CLOUD HUB  •  DEVICE PAIRED"
        }

        val density = resources.displayMetrics.density
        val text = TextView(this).apply {
            this.text = label
            setTextColor(0xFFFFFFFF.toInt())
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            setTypeface(Typeface.DEFAULT, Typeface.BOLD)
            setPadding((14 * density).toInt(), (9 * density).toInt(), (14 * density).toInt(), (9 * density).toInt())
            background = GradientDrawable().apply {
                setColor(0xE6222B3A.toInt())
                cornerRadius = 18 * density
                setStroke((1 * density).toInt(), 0x995E83C8.toInt())
            }
            contentDescription = "Cloud Hub status overlay: $label"
            isClickable = false
            isFocusable = false
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_YES
        }

        // minSdk is 26, so TYPE_APPLICATION_OVERLAY is available on every supported device.
        val type = WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY

        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            type,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL
            y = (32 * density).toInt()
        }

        try {
            windowManager = getSystemService(WINDOW_SERVICE) as WindowManager
            windowManager?.addView(text, params)
            overlayView = text
        } catch (_: SecurityException) {
            stopSelf()
        } catch (_: WindowManager.BadTokenException) {
            stopSelf()
        }
    }

    private fun removeOverlay() {
        val view = overlayView ?: return
        try {
            windowManager?.removeView(view)
        } catch (_: IllegalArgumentException) {
            // Already removed by the window manager.
        } finally {
            overlayView = null
            windowManager = null
        }
    }

    override fun onDestroy() {
        removeOverlay()
        super.onDestroy()
    }
}
