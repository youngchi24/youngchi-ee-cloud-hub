package com.cloudhub.companion.receiver

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import com.cloudhub.companion.data.CredentialVault
import com.cloudhub.companion.service.CloudHubSyncService

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        val enabled = context.getSharedPreferences("cloud_hub_runtime", Context.MODE_PRIVATE).getBoolean("auto_start", false)
        if (enabled && CredentialVault.isPaired(context)) {
            try { CloudHubSyncService.start(context) }
            catch (e: Exception) { Log.w("CloudHubBoot", "Android deferred the background service start: ${e.javaClass.simpleName}") }
        }
    }
}
