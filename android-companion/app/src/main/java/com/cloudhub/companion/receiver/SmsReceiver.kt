package com.cloudhub.companion.receiver

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Telephony
import android.telephony.SubscriptionManager
import android.util.Log
import com.cloudhub.companion.data.CredentialVault
import com.cloudhub.companion.data.HubApi
import com.cloudhub.companion.service.CloudHubSyncService
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.Executors

/** Receives only Android's standard incoming-SMS broadcast; no notification scraping. */
class SmsReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION || !CredentialVault.isPaired(context)) return
        val messages = Telephony.Sms.Intents.getMessagesFromIntent(intent) ?: return
        if (messages.isEmpty()) return
        val subscriptionId = intent.getIntExtra(SubscriptionManager.EXTRA_SUBSCRIPTION_INDEX, -1).takeIf { it >= 0 }
        val items = JSONArray()
        // One delivered SMS can arrive as several PDU segments. Join segments before
        // forwarding so this event has the same dedupe key as the SMS provider row.
        messages.groupBy { "${it.originatingAddress ?: "Unknown"}|${it.timestampMillis}" }.values.forEach { group ->
            val first = group.first()
            val address = first.originatingAddress ?: "Unknown"
            val timestamp = first.timestampMillis
            val body = group.joinToString(separator = "") { it.messageBody.orEmpty() }
            items.put(JSONObject()
                .put("sim_subscription_id", subscriptionId ?: JSONObject.NULL)
                .put("direction", "inbound")
                .put("address", address)
                .put("body", body)
                .put("timestamp_ms", timestamp)
                .put("dedupe_key", CloudHubSyncService.smsDedupe(address, timestamp, body)))
        }
        val pending = goAsync()
        EXECUTOR.execute {
            try {
                val deviceId = CredentialVault.deviceId(context)
                HubApi.authorized(context, "/api/device/$deviceId/sms/incoming", "POST", JSONObject().put("items", items))
            } catch (e: Exception) {
                Log.w("CloudHubSms", "Incoming SMS will be picked up by the next sync: ${e.javaClass.simpleName}")
            } finally { pending.finish() }
        }
    }

    companion object { private val EXECUTOR = Executors.newSingleThreadExecutor() }
}
