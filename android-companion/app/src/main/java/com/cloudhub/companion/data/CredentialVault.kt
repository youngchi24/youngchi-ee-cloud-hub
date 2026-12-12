package com.cloudhub.companion.data

import android.content.Context
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

/** Stores the device bearer token using an Android Keystore-backed master key. */
object CredentialVault {
    private const val FILE = "cloud_hub_secure_device"
    private fun prefs(context: Context) = EncryptedSharedPreferences.create(
        context,
        FILE,
        MasterKey.Builder(context).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build(),
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
    )

    fun save(context: Context, baseUrl: String, deviceId: String, token: String) {
        prefs(context).edit()
            .putString("base_url", baseUrl.trimEnd('/'))
            .putString("device_id", deviceId)
            .putString("device_token", token)
            .apply()
    }

    fun baseUrl(context: Context) = prefs(context).getString("base_url", "") ?: ""
    fun deviceId(context: Context) = prefs(context).getString("device_id", "") ?: ""
    fun token(context: Context) = prefs(context).getString("device_token", "") ?: ""
    fun isPaired(context: Context) = deviceId(context).isNotBlank() && token(context).isNotBlank()

    fun clear(context: Context) {
        prefs(context).edit().clear().apply()
    }
}
