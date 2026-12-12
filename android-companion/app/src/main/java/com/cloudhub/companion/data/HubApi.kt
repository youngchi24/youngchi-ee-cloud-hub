package com.cloudhub.companion.data

import android.content.Context
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

object HubApi {
    private val jsonType = "application/json; charset=utf-8".toMediaType()
    private val client = OkHttpClient.Builder()
        .connectTimeout(12, TimeUnit.SECONDS)
        .readTimeout(25, TimeUnit.SECONDS)
        .writeTimeout(20, TimeUnit.SECONDS)
        .build()

    data class PairCredentials(val deviceId: String, val token: String)

    fun pair(baseUrl: String, code: String, name: String, model: String, androidVersion: String, sims: String): PairCredentials {
        val normalized = normalizeBaseUrl(baseUrl)
        val payload = JSONObject()
            .put("code", code.trim())
            .put("device_name", name)
            .put("model", model)
            .put("android_version", androidVersion)
            .put("sim_cards", org.json.JSONArray(sims))
        val request = Request.Builder()
            .url("$normalized/api/devices/pair")
            .post(payload.toString().toRequestBody(jsonType))
            .build()
        client.newCall(request).execute().use { response ->
            val body = response.body?.string().orEmpty()
            if (!response.isSuccessful) throw IllegalStateException(errorText(body, response.code))
            val json = JSONObject(body)
            return PairCredentials(json.getString("device_id"), json.getString("device_token"))
        }
    }

    fun authorized(context: Context, path: String, method: String = "GET", payload: JSONObject? = null): JSONObject {
        val base = normalizeBaseUrl(CredentialVault.baseUrl(context))
        val token = CredentialVault.token(context)
        check(token.isNotBlank()) { "This phone is not paired." }
        val builder = Request.Builder()
            .url(base + path)
            .header("Authorization", "Bearer $token")
        if (method == "POST") {
            builder.post((payload ?: JSONObject()).toString().toRequestBody(jsonType))
        } else {
            builder.get()
        }
        client.newCall(builder.build()).execute().use { response ->
            val body = response.body?.string().orEmpty()
            if (!response.isSuccessful) throw IllegalStateException(errorText(body, response.code))
            return if (body.isBlank()) JSONObject() else JSONObject(body)
        }
    }


    fun authorizedArray(context: Context, path: String): org.json.JSONArray {
        val base = normalizeBaseUrl(CredentialVault.baseUrl(context))
        val token = CredentialVault.token(context)
        check(token.isNotBlank()) { "This phone is not paired." }
        val request = Request.Builder().url(base + path).header("Authorization", "Bearer $token").get().build()
        client.newCall(request).execute().use { response ->
            val body = response.body?.string().orEmpty()
            if (!response.isSuccessful) throw IllegalStateException(errorText(body, response.code))
            return org.json.JSONArray(body)
        }
    }

    fun websocketUrl(context: Context): String {
        val base = normalizeBaseUrl(CredentialVault.baseUrl(context))
        val deviceId = CredentialVault.deviceId(context)
        val wsBase = when {
            base.startsWith("https://") -> "wss://" + base.removePrefix("https://")
            else -> "ws://" + base.removePrefix("http://")
        }
        return "$wsBase/ws/device/$deviceId/screen"
    }

    private fun normalizeBaseUrl(value: String): String {
        val url = value.trim().trimEnd('/')
        require(url.startsWith("https://")) {
            "Use an HTTPS Cloud Hub URL. The companion does not send device credentials over plain HTTP."
        }
        require(!url.contains(" ")) { "The server URL is invalid." }
        return url
    }

    private fun errorText(body: String, code: Int): String = try {
        JSONObject(body).optString("detail").ifBlank { "Cloud Hub returned HTTP $code" }
    } catch (_: Exception) { "Cloud Hub returned HTTP $code" }
}
