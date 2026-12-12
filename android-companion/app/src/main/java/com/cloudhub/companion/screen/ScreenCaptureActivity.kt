package com.cloudhub.companion.screen

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.os.Bundle
import android.widget.Toast
import androidx.core.content.ContextCompat
import com.cloudhub.companion.data.CredentialVault

/** Launches Android's system-owned, explicit screen-capture consent prompt. */
class ScreenCaptureActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (!CredentialVault.isPaired(this)) {
            Toast.makeText(this, "Pair this phone with Cloud Hub first.", Toast.LENGTH_LONG).show()
            finish()
            return
        }
        val manager = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        startActivityForResult(manager.createScreenCaptureIntent(), REQUEST_CAPTURE)
    }

    @Deprecated("Uses the platform activity result for MediaProjection consent")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQUEST_CAPTURE && resultCode == RESULT_OK && data != null) {
            val start = Intent(this, ScreenCaptureService::class.java)
                .putExtra(ScreenCaptureService.EXTRA_RESULT_CODE, resultCode)
                .putExtra(ScreenCaptureService.EXTRA_RESULT_DATA, data)
            ContextCompat.startForegroundService(this, start)
            Toast.makeText(this, "Screen sharing started. Stop it from the Cloud Hub notification.", Toast.LENGTH_LONG).show()
        } else {
            Toast.makeText(this, "Screen sharing was not started.", Toast.LENGTH_SHORT).show()
        }
        finish()
    }

    companion object { private const val REQUEST_CAPTURE = 9021 }
}
