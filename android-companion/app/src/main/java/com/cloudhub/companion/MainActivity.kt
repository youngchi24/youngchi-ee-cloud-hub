package com.cloudhub.companion

import android.Manifest
import android.accessibilityservice.AccessibilityServiceInfo
import androidx.activity.ComponentActivity
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.ViewGroup
import android.net.Uri
import android.view.accessibility.AccessibilityManager
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import android.app.AlertDialog
import androidx.core.content.ContextCompat
import com.cloudhub.companion.data.CredentialVault
import com.cloudhub.companion.data.HubApi
import com.cloudhub.companion.service.CloudHubSyncService
import com.cloudhub.companion.overlay.CloudHubOverlayService
import org.json.JSONArray
import java.util.concurrent.Executors

class MainActivity : ComponentActivity() {
    private val io = Executors.newSingleThreadExecutor()
    private lateinit var status: TextView
    private lateinit var baseUrl: EditText
    private lateinit var pairingCode: EditText
    private lateinit var deviceName: EditText

    private val permissionRequest = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { results ->
        val granted = results.filterValues { it }.keys
        status.text = if (granted.isEmpty()) "No new permissions were granted. You can still pair and use features that do not need them." else "Permissions granted: ${granted.joinToString()}"
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        render()
        refreshStatus()
    }

    private fun render() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(22, 26, 22, 28)
            setBackgroundColor(0xFFF3F6FB.toInt())
        }
        val scroll = ScrollView(this).apply { addView(root) }
        setContentView(scroll)

        root.addView(TextView(this).apply {
            text = "CLOUD HUB COMPANION"
            textSize = 12f
            setTextColor(0xFF4969B4.toInt())
        })
        root.addView(TextView(this).apply {
            text = "Connect this Android phone"
            textSize = 27f
            setTextColor(0xFF19243A.toInt())
            setPadding(0, 7, 0, 8)
        })
        root.addView(TextView(this).apply {
            text = "Pair once, then allow the selected background sync features. Cloud Hub can optionally show a passive status banner over other apps. The banner has no buttons and does not intercept touches. Screen sharing is separate and requires Android's approval whenever a new capture session starts."
            textSize = 14f
            setTextColor(0xFF627088.toInt())
        })

        baseUrl = addField(root, "Cloud Hub HTTPS URL", "https://your-cloud-hub.onrender.com")
        pairingCode = addField(root, "One-time pairing code", "Enter the code from Cloud Hub")
        deviceName = addField(root, "Device name", "My Android phone", Build.MODEL ?: "My Android phone")
        root.addView(button("Pair with Cloud Hub") { pairNow() })
        root.addView(button("Grant SMS permissions") {
            val permissions = mutableListOf(Manifest.permission.READ_SMS, Manifest.permission.RECEIVE_SMS, Manifest.permission.SEND_SMS, Manifest.permission.READ_PHONE_STATE)
            if (Build.VERSION.SDK_INT >= 33) permissions.add(Manifest.permission.POST_NOTIFICATIONS)
            permissionRequest.launch(permissions.toTypedArray())
        })
        root.addView(button("Grant call-history permission") {
            permissionRequest.launch(arrayOf(Manifest.permission.READ_CALL_LOG))
        })
        root.addView(button("Grant Android overlay permission") { requestOverlayPermission() })
        root.addView(button("Show passive Cloud Hub status overlay") { showStatusOverlay() })
        root.addView(button("Hide Cloud Hub status overlay") {
            stopService(Intent(this, CloudHubOverlayService::class.java).setAction(CloudHubOverlayService.ACTION_HIDE))
            status.text = "Cloud Hub status overlay hidden."
        })
        root.addView(button("Start background synchronization") { startSync() })
        root.addView(button("Stop background synchronization") {
            stopService(Intent(this, CloudHubSyncService::class.java))
            getSharedPreferences("cloud_hub_runtime", MODE_PRIVATE).edit().putBoolean("auto_start", false).apply()
            status.text = "Background synchronization stopped on this phone."
        })
        root.addView(button("Start screen sharing") {
            if (!CredentialVault.isPaired(this)) status.text = "Pair this phone before starting screen sharing."
            else startActivity(Intent(this, com.cloudhub.companion.screen.ScreenCaptureActivity::class.java))
        })
        root.addView(button("Set up optional remote taps") {
            AlertDialog.Builder(this)
                .setTitle("Optional remote interaction")
                .setMessage("This opens Android Accessibility settings. Enable Cloud Hub remote interaction only if you want an authorized dashboard viewer to tap and swipe during an active screen-sharing session. This is separate from the passive status overlay. You can disable this at any time.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Open settings") { _, _ -> startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
                .show()
        })
        root.addView(button("Unpair this phone") {
            AlertDialog.Builder(this).setTitle("Unpair device?")
                .setMessage("Cloud Hub will no longer be able to sync from this phone. Revoke this device in the web dashboard as well.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Unpair") { _, _ ->
                    stopService(Intent(this, CloudHubSyncService::class.java))
                    CredentialVault.clear(this)
                    getSharedPreferences("cloud_hub_runtime", MODE_PRIVATE).edit().putBoolean("auto_start", false).apply()
                    refreshStatus()
                }.show()
        })
        status = TextView(this).apply {
            textSize = 14f
            setTextColor(0xFF33415D.toInt())
            setPadding(0, 20, 0, 8)
        }
        root.addView(status)
        root.addView(TextView(this).apply {
            text = "Permissions are optional and feature-specific. SMS and call-log access are sensitive and may be restricted by app-store policies. For personal installations, review every Android permission prompt carefully. Screen content is never captured until you start and approve a screen-sharing session."
            textSize = 12f
            setTextColor(0xFF758197.toInt())
            setPadding(0, 12, 0, 0)
        })
    }

    private fun addField(root: LinearLayout, label: String, hint: String, initial: String = ""): EditText {
        root.addView(TextView(this).apply {
            text = label
            textSize = 13f
            setTextColor(0xFF354258.toInt())
            setPadding(0, 14, 0, 4)
        })
        return EditText(this).apply {
            setSingleLine(true)
            textSize = 14f
            setText(initial)
            this.hint = hint
            setPadding(12, 10, 12, 10)
            setBackgroundColor(0xFFFFFFFF.toInt())
        }.also { root.addView(it, ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)) }
    }

    private fun button(label: String, action: () -> Unit) = Button(this).apply {
        text = label
        isAllCaps = false
        setOnClickListener { action() }
        setPadding(8, 4, 8, 4)
    }

    private fun pairNow() {
        val server = baseUrl.text.toString().trim()
        val code = pairingCode.text.toString().trim()
        if (server.isBlank() || code.isBlank()) {
            status.text = "Enter your Cloud Hub HTTPS URL and one-time pairing code."
            return
        }
        val name = deviceName.text.toString().ifBlank { Build.MODEL ?: "Android phone" }
        status.text = "Pairing…"
        io.execute {
            try {
                val result = HubApi.pair(server, code, name, Build.MODEL ?: "Android", Build.VERSION.RELEASE ?: "", simCardsJson())
                CredentialVault.save(this, server, result.deviceId, result.token)
                runOnUiThread { pairingCode.setText(""); status.text = "Paired successfully. Device ID: ${result.deviceId}" }
            } catch (e: Exception) {
                runOnUiThread { status.text = "Pairing failed: ${e.message}" }
            }
        }
    }

    private fun startSync() {
        if (!CredentialVault.isPaired(this)) {
            status.text = "Pair this phone before starting synchronization."
            return
        }
        val intent = Intent(this, CloudHubSyncService::class.java)
        ContextCompat.startForegroundService(this, intent)
        getSharedPreferences("cloud_hub_runtime", MODE_PRIVATE).edit().putBoolean("auto_start", true).apply()
        status.text = "Background synchronization requested. Check the persistent Cloud Hub notification for service status."
    }

    private fun requestOverlayPermission() {
        if (Settings.canDrawOverlays(this)) {
            status.text = "Android overlay permission is already enabled."
            return
        }
        val intent = Intent(
            Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
            Uri.parse("package:$packageName")
        )
        startActivity(intent)
        status.text = "Enable 'Display over other apps' for Cloud Hub, then return here."
    }

    private fun showStatusOverlay() {
        if (!Settings.canDrawOverlays(this)) {
            status.text = "Grant Android overlay permission first."
            requestOverlayPermission()
            return
        }
        startService(Intent(this, CloudHubOverlayService::class.java).setAction(CloudHubOverlayService.ACTION_SHOW))
        status.text = "Passive status banner shown. It has no buttons and does not intercept touches."
    }

    private fun simCardsJson(): String {
        val array = JSONArray()
        if (Build.VERSION.SDK_INT >= 22 && ContextCompat.checkSelfPermission(this, Manifest.permission.READ_PHONE_STATE) == android.content.pm.PackageManager.PERMISSION_GRANTED) {
            try {
                val manager = getSystemService(Context.TELEPHONY_SUBSCRIPTION_SERVICE) as android.telephony.SubscriptionManager
                manager.activeSubscriptionInfoList.orEmpty().take(4).forEach { info ->
                    array.put(org.json.JSONObject()
                        .put("subscriptionId", info.subscriptionId)
                        .put("slotIndex", info.simSlotIndex)
                        .put("displayName", info.displayName?.toString() ?: "SIM ${info.simSlotIndex + 1}")
                        .put("carrier", info.carrierName?.toString().orEmpty()))
                }
            } catch (_: SecurityException) { }
        }
        return array.toString()
    }

    private fun refreshStatus() {
        val paired = CredentialVault.isPaired(this)
        status.text = if (paired) {
            "Paired: ${CredentialVault.deviceId(this)}\nServer: ${CredentialVault.baseUrl(this)}\nRemote taps enabled: ${remoteAccessibilityEnabled()}\nOverlay permission: ${Settings.canDrawOverlays(this)}"
        } else "Not paired. Generate a code in Cloud Hub → Devices & SMS."
    }

    private fun remoteAccessibilityEnabled(): Boolean {
        val manager = getSystemService(ACCESSIBILITY_SERVICE) as AccessibilityManager
        return manager.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK).any {
            it.resolveInfo?.serviceInfo?.packageName == packageName && it.resolveInfo?.serviceInfo?.name?.contains("CloudHubRemoteAccessibilityService") == true
        }
    }

    override fun onResume() {
        super.onResume()
        if (::status.isInitialized) refreshStatus()
    }
}
