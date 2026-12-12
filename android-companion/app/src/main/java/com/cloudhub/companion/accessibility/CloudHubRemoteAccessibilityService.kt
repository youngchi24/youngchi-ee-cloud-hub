package com.cloudhub.companion.accessibility

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Path
import android.util.DisplayMetrics
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent

/** Optional remote gesture bridge. No Assistive Touch controls, keylogging, or window-content scraping. */
class CloudHubRemoteAccessibilityService : AccessibilityService() {
    override fun onAccessibilityEvent(event: AccessibilityEvent?) { /* No event contents are collected. */ }
    override fun onInterrupt() { }

    override fun onServiceConnected() {
        super.onServiceConnected()
        current = this
    }

    override fun onDestroy() {
        if (current === this) current = null
        super.onDestroy()
    }

    fun dispatchNormalized(points: List<Pair<Float, Float>>, isSwipe: Boolean) {
        if (points.isEmpty() || points.size > 2) return
        val metrics = DisplayMetrics()
        @Suppress("DEPRECATION")
        (getSystemService(WINDOW_SERVICE) as WindowManager).defaultDisplay.getRealMetrics(metrics)
        val start = points.first()
        val end = points.last()
        val x1 = (start.first.coerceIn(0f, 1f) * metrics.widthPixels).coerceIn(0f, (metrics.widthPixels - 1).toFloat())
        val y1 = (start.second.coerceIn(0f, 1f) * metrics.heightPixels).coerceIn(0f, (metrics.heightPixels - 1).toFloat())
        val x2 = (end.first.coerceIn(0f, 1f) * metrics.widthPixels).coerceIn(0f, (metrics.widthPixels - 1).toFloat())
        val y2 = (end.second.coerceIn(0f, 1f) * metrics.heightPixels).coerceIn(0f, (metrics.heightPixels - 1).toFloat())
        val path = Path().apply {
            moveTo(x1, y1)
            if (isSwipe) lineTo(x2, y2) else lineTo(x1 + 1f, y1 + 1f)
        }
        val duration = if (isSwipe) 350L else 90L
        val gesture = GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(path, 0, duration)).build()
        dispatchGesture(gesture, null, null)
    }

    companion object {
        @Volatile var current: CloudHubRemoteAccessibilityService? = null
            private set

        fun dispatch(points: List<Pair<Float, Float>>, swipe: Boolean) {
            current?.dispatchNormalized(points, swipe)
        }
    }
}
