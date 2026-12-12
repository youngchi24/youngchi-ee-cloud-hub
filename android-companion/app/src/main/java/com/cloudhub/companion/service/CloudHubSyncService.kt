package com.cloudhub.companion.service

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.BatteryManager
import android.os.Build
import android.os.IBinder
import android.provider.CallLog
import android.provider.Telephony
import android.telephony.SmsManager
import android.telephony.SubscriptionManager
import android.util.Log
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import com.cloudhub.companion.MainActivity
import com.cloudhub.companion.data.CredentialVault
import com.cloudhub.companion.data.HubApi
import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class CloudHubSyncService : Service() {
    private val executor = Executors.newSingleThreadScheduledExecutor()
    private val runtimePrefs by lazy { getSharedPreferences("cloud_hub_runtime", MODE_PRIVATE) }
    @Volatile private var syncing = false

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        startAsForeground()
        executor.scheduleWithFixedDelay({
            if (!syncing && CredentialVault.isPaired(this)) {
                syncing = true
                try { syncOnce() } catch (e: Exception) { Log.w(TAG, "Cloud Hub sync cycle failed: ${e.javaClass.simpleName}") }
                finally { syncing = false }
            }
        }, 0, 20, TimeUnit.SECONDS)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (!CredentialVault.isPaired(this)) stopSelf()
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        executor.shutdownNow()
        super.onDestroy()
    }

    private fun startAsForeground() {
        val notification = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle("Cloud Hub is connected")
            .setContentText("Synchronizing enabled phone features")
            .setOngoing(true)
            .setContentIntent(PendingIntent.getActivity(this, 11, Intent(this, MainActivity::class.java), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
            .build()
        if (Build.VERSION.SDK_INT >= 34) {
            ServiceCompat.startForeground(this, NOTIFICATION_ID, notification, android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_REMOTE_MESSAGING)
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            val channel = NotificationChannel(CHANNEL_ID, "Cloud Hub background connection", NotificationManager.IMPORTANCE_LOW).apply {
                description = "Visible status for the user-enabled Cloud Hub device connection"
            }
            getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
    }

    private fun syncOnce() {
        val deviceId = CredentialVault.deviceId(this)
        val simCards = readActiveSimCards()
        val battery = registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = battery?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = battery?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
        val percent = if (level >= 0 && scale > 0) level * 100 / scale else JSONObject.NULL
        val heartbeat = JSONObject()
            .put("model", Build.MODEL ?: "Android")
            .put("android_version", Build.VERSION.RELEASE ?: "")
            .put("sim_cards", simCards)
            .put("battery_percent", percent)
        HubApi.authorized(this, "/api/device/$deviceId/heartbeat", "POST", heartbeat)

        syncSmsHistory(deviceId)
        syncCallHistory(deviceId)
        sendQueuedSms(deviceId)
    }

    private fun readActiveSimCards(): JSONArray {
        val array = JSONArray()
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.READ_PHONE_STATE) != PackageManager.PERMISSION_GRANTED) return array
        try {
            val manager = getSystemService(Context.TELEPHONY_SUBSCRIPTION_SERVICE) as SubscriptionManager
            manager.activeSubscriptionInfoList.orEmpty().take(4).forEach { info ->
                array.put(JSONObject()
                    .put("subscriptionId", info.subscriptionId)
                    .put("slotIndex", info.simSlotIndex)
                    .put("displayName", info.displayName?.toString() ?: "SIM ${info.simSlotIndex + 1}")
                    .put("carrier", info.carrierName?.toString().orEmpty()))
            }
        } catch (e: SecurityException) { Log.i(TAG, "SIM details permission not granted") }
        return array
    }

    private fun syncSmsHistory(deviceId: String) {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.READ_SMS) != PackageManager.PERMISSION_GRANTED) return
        val defaultCursor = System.currentTimeMillis() - TimeUnit.DAYS.toMillis(7)
        val lastDate = runtimePrefs.getLong("sms_cursor_date", runtimePrefs.getLong("sms_cursor", defaultCursor))
        val lastId = runtimePrefs.getLong("sms_cursor_id", -1L)
        var batch = JSONArray()
        var newestDate = lastDate
        var newestId = lastId
        val projection = arrayOf(Telephony.Sms._ID, Telephony.Sms.ADDRESS, Telephony.Sms.BODY, Telephony.Sms.DATE, Telephony.Sms.TYPE, Telephony.Sms.SUBSCRIPTION_ID)
        val selection = "((${Telephony.Sms.DATE} > ?) OR (${Telephony.Sms.DATE} = ? AND ${Telephony.Sms._ID} > ?)) AND ${Telephony.Sms.TYPE} IN (?, ?)"
        val cursor = contentResolver.query(
            Telephony.Sms.CONTENT_URI,
            projection,
            selection,
            arrayOf(lastDate.toString(), lastDate.toString(), lastId.toString(), Telephony.Sms.MESSAGE_TYPE_INBOX.toString(), Telephony.Sms.MESSAGE_TYPE_SENT.toString()),
            "${Telephony.Sms.DATE} ASC, ${Telephony.Sms._ID} ASC"
        ) ?: return
        cursor.use {
            val idCol = it.getColumnIndexOrThrow(Telephony.Sms._ID)
            val addressCol = it.getColumnIndexOrThrow(Telephony.Sms.ADDRESS)
            val bodyCol = it.getColumnIndexOrThrow(Telephony.Sms.BODY)
            val dateCol = it.getColumnIndexOrThrow(Telephony.Sms.DATE)
            val typeCol = it.getColumnIndexOrThrow(Telephony.Sms.TYPE)
            val subCol = it.getColumnIndex("sub_id")
            while (it.moveToNext()) {
                val id = it.getLong(idCol)
                val address = it.getString(addressCol).orEmpty()
                val body = it.getString(bodyCol).orEmpty()
                val date = it.getLong(dateCol)
                val type = it.getInt(typeCol)
                val sub = if (subCol >= 0 && !it.isNull(subCol)) it.getInt(subCol) else JSONObject.NULL
                val direction = if (type == Telephony.Sms.MESSAGE_TYPE_SENT) "outbound" else "inbound"
                batch.put(JSONObject()
                    .put("sim_subscription_id", sub)
                    .put("direction", direction)
                    .put("address", address.ifBlank { "Unknown" })
                    .put("body", body)
                    .put("timestamp_ms", date)
                    .put("dedupe_key", smsDedupe(address, date, body)))
                newestDate = date
                newestId = id
                if (batch.length() >= 100) {
                    HubApi.authorized(this, "/api/device/$deviceId/sms/incoming", "POST", JSONObject().put("items", batch))
                    runtimePrefs.edit().putLong("sms_cursor_date", newestDate).putLong("sms_cursor_id", newestId).putLong("sms_cursor", newestDate).apply()
                    batch = JSONArray()
                }
            }
        }
        if (batch.length() > 0) {
            HubApi.authorized(this, "/api/device/$deviceId/sms/incoming", "POST", JSONObject().put("items", batch))
            runtimePrefs.edit().putLong("sms_cursor_date", newestDate).putLong("sms_cursor_id", newestId).putLong("sms_cursor", newestDate).apply()
        }
    }

    private fun syncCallHistory(deviceId: String) {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.READ_CALL_LOG) != PackageManager.PERMISSION_GRANTED) return
        val defaultCursor = System.currentTimeMillis() - TimeUnit.DAYS.toMillis(7)
        val lastDate = runtimePrefs.getLong("call_cursor_date", runtimePrefs.getLong("call_cursor", defaultCursor))
        val lastId = runtimePrefs.getLong("call_cursor_id", -1L)
        var batch = JSONArray()
        var newestDate = lastDate
        var newestId = lastId
        val projection = arrayOf(CallLog.Calls._ID, CallLog.Calls.NUMBER, CallLog.Calls.CACHED_NAME, CallLog.Calls.TYPE, CallLog.Calls.DATE, CallLog.Calls.DURATION, CallLog.Calls.PHONE_ACCOUNT_ID)
        val selection = "(${CallLog.Calls.DATE} > ?) OR (${CallLog.Calls.DATE} = ? AND ${CallLog.Calls._ID} > ?)"
        val cursor = contentResolver.query(
            CallLog.Calls.CONTENT_URI, projection, selection,
            arrayOf(lastDate.toString(), lastDate.toString(), lastId.toString()),
            "${CallLog.Calls.DATE} ASC, ${CallLog.Calls._ID} ASC"
        ) ?: return
        cursor.use {
            val idCol = it.getColumnIndexOrThrow(CallLog.Calls._ID)
            val numberCol = it.getColumnIndexOrThrow(CallLog.Calls.NUMBER)
            val nameCol = it.getColumnIndexOrThrow(CallLog.Calls.CACHED_NAME)
            val typeCol = it.getColumnIndexOrThrow(CallLog.Calls.TYPE)
            val dateCol = it.getColumnIndexOrThrow(CallLog.Calls.DATE)
            val durationCol = it.getColumnIndexOrThrow(CallLog.Calls.DURATION)
            val accountCol = it.getColumnIndex(CallLog.Calls.PHONE_ACCOUNT_ID)
            while (it.moveToNext()) {
                val id = it.getLong(idCol)
                val type = when (it.getInt(typeCol)) {
                    CallLog.Calls.INCOMING_TYPE -> "incoming"
                    CallLog.Calls.OUTGOING_TYPE -> "outgoing"
                    CallLog.Calls.MISSED_TYPE -> "missed"
                    CallLog.Calls.REJECTED_TYPE -> "rejected"
                    CallLog.Calls.BLOCKED_TYPE -> "blocked"
                    else -> "unknown"
                }
                val date = it.getLong(dateCol)
                batch.put(JSONObject()
                    .put("phone_number", it.getString(numberCol).orEmpty())
                    .put("contact_name", it.getString(nameCol).orEmpty())
                    .put("call_type", type)
                    .put("timestamp_ms", date)
                    .put("duration_seconds", it.getLong(durationCol))
                    .put("subscription_id", if (accountCol >= 0) it.getString(accountCol).orEmpty() else "")
                    .put("dedupe_key", "call-log:$id"))
                newestDate = date
                newestId = id
                if (batch.length() >= 500) {
                    HubApi.authorized(this, "/api/device/$deviceId/calls/sync", "POST", JSONObject().put("items", batch))
                    runtimePrefs.edit().putLong("call_cursor_date", newestDate).putLong("call_cursor_id", newestId).putLong("call_cursor", newestDate).apply()
                    batch = JSONArray()
                }
            }
        }
        if (batch.length() > 0) {
            HubApi.authorized(this, "/api/device/$deviceId/calls/sync", "POST", JSONObject().put("items", batch))
            runtimePrefs.edit().putLong("call_cursor_date", newestDate).putLong("call_cursor_id", newestId).putLong("call_cursor", newestDate).apply()
        }
    }

    private fun sendQueuedSms(deviceId: String) {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.SEND_SMS) != PackageManager.PERMISSION_GRANTED) return
        val outbox = HubApi.authorizedArray(this, "/api/device/$deviceId/outbox")
        for (i in 0 until outbox.length()) {
            val item = outbox.getJSONObject(i)
            val messageId = item.getLong("id")
            val recipient = item.getString("recipient")
            val body = item.getString("body")
            try {
                val subscriptionId = if (item.isNull("sim_subscription_id")) null else item.getInt("sim_subscription_id")
                val manager = if (subscriptionId != null && subscriptionId >= 0 && Build.VERSION.SDK_INT >= 22)
                    SmsManager.getSmsManagerForSubscriptionId(subscriptionId) else SmsManager.getDefault()
                val parts = manager.divideMessage(body)
                val intents = ArrayList<PendingIntent>()
                parts.forEachIndexed { partIndex, _ ->
                    val callback = Intent(this, com.cloudhub.companion.receiver.SmsSentReceiver::class.java)
                        .setAction(ACTION_SMS_SENT)
                        .putExtra(EXTRA_DEVICE_ID, deviceId)
                        .putExtra(EXTRA_MESSAGE_ID, messageId)
                        .putExtra(EXTRA_PART_INDEX, partIndex)
                        .putExtra(EXTRA_PART_COUNT, parts.size)
                    intents.add(PendingIntent.getBroadcast(this, (messageId % 1_000_000).toInt() + partIndex, callback, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
                }
                if (parts.size == 1) manager.sendTextMessage(recipient, null, body, intents.first(), null)
                else manager.sendMultipartTextMessage(recipient, null, parts, intents, null)
            } catch (e: Exception) {
                try {
                    HubApi.authorized(this, "/api/device/$deviceId/outbox/$messageId/ack", "POST", JSONObject().put("ok", false).put("error", e.message ?: "SMS submission failed"))
                } catch (_: Exception) { }
            }
        }
    }

    companion object {
        const val TAG = "CloudHubSync"
        const val CHANNEL_ID = "cloud_hub_connection"
        const val NOTIFICATION_ID = 821
        const val ACTION_SMS_SENT = "com.cloudhub.companion.SMS_SENT"
        const val EXTRA_DEVICE_ID = "cloud_hub_device_id"
        const val EXTRA_MESSAGE_ID = "cloud_hub_message_id"
        const val EXTRA_PART_INDEX = "cloud_hub_part_index"
        const val EXTRA_PART_COUNT = "cloud_hub_part_count"

        fun start(context: Context) {
            ContextCompat.startForegroundService(context, Intent(context, CloudHubSyncService::class.java))
        }

        fun smsDedupe(address: String, timestamp: Long, body: String): String {
            val input = "$address|$timestamp|$body".toByteArray()
            return MessageDigest.getInstance("SHA-256").digest(input).joinToString("") { "%02x".format(it) }
        }
    }
}
