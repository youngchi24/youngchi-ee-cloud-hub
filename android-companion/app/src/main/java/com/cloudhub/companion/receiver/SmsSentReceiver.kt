package com.cloudhub.companion.receiver

import android.app.Activity
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import com.cloudhub.companion.data.CredentialVault
import com.cloudhub.companion.data.HubApi
import com.cloudhub.companion.service.CloudHubSyncService
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.Executors

/** Aggregates multipart SMS send callbacks before acknowledging one outbox item. */
class SmsSentReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val deviceId = intent.getStringExtra(CloudHubSyncService.EXTRA_DEVICE_ID) ?: return
        val messageId = intent.getLongExtra(CloudHubSyncService.EXTRA_MESSAGE_ID, -1L)
        if (messageId <= 0L || deviceId != CredentialVault.deviceId(context)) return

        val partIndex = intent.getIntExtra(CloudHubSyncService.EXTRA_PART_INDEX, 0).coerceAtLeast(0)
        val partCount = intent.getIntExtra(CloudHubSyncService.EXTRA_PART_COUNT, 1).coerceIn(1, 100)
        val partOk = resultCode == Activity.RESULT_OK
        val prefs = context.getSharedPreferences("cloud_hub_sms_callbacks", Context.MODE_PRIVATE)
        var completed = false
        var allSucceeded = false

        synchronized(LOCK) {
            val key = "message_$messageId"
            val saved = try { JSONObject(prefs.getString(key, "") ?: "") } catch (_: Exception) { JSONObject() }
            val savedCount = saved.optInt("count", -1)
            val statuses = if (savedCount == partCount) saved.optJSONArray("parts") ?: JSONArray() else JSONArray()
            if (statuses.length() != partCount) {
                while (statuses.length() < partCount) statuses.put(JSONObject.NULL)
            }
            if (partIndex < partCount && statuses.isNull(partIndex)) statuses.put(partIndex, partOk)
            saved.put("count", partCount).put("parts", statuses)
            prefs.edit().putString(key, saved.toString()).apply()
            completed = (0 until partCount).all { !statuses.isNull(it) }
            if (completed) {
                allSucceeded = (0 until partCount).all { statuses.optBoolean(it, false) }
                prefs.edit().remove(key).apply()
            }
        }
        if (!completed) return

        val error = if (allSucceeded) "" else "One or more SMS parts could not be submitted by Android"
        val pending = goAsync()
        EXECUTOR.execute {
            try {
                HubApi.authorized(context, "/api/device/$deviceId/outbox/$messageId/ack", "POST", JSONObject().put("ok", allSucceeded).put("error", error))
            } catch (e: Exception) {
                Log.w("CloudHubSms", "Could not acknowledge SMS submission: ${e.javaClass.simpleName}")
            } finally { pending.finish() }
        }
    }

    companion object {
        private val EXECUTOR = Executors.newSingleThreadExecutor()
        private val LOCK = Any()
    }
}
