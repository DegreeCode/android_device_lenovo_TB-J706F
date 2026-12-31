// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.dolby

import android.app.Application
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.media.AudioManager
import android.media.AudioPlaybackConfiguration
import android.util.Log

class DolbyApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        // Session zero is device-wide. Refresh ownership on both sides of
        // a user switch, even if playback continues without interruption.
        val switches = IntentFilter(Intent.ACTION_USER_BACKGROUND).apply {
            addAction(Intent.ACTION_USER_FOREGROUND)
        }
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) {
                DolbyController.refresh(this@DolbyApplication)
            }
        }
        registerReceiver(receiver, switches, Context.RECEIVER_NOT_EXPORTED)

        // BOOT_COMPLETED is not delivered again if Android restarts the owner.
        DolbyController.initialize(this)

        // Retry a missing boot-time route only when playback actually starts.
        val playback = object : AudioManager.AudioPlaybackCallback() {
            private var playing = false

            override fun onPlaybackConfigChanged(configs: List<AudioPlaybackConfiguration>) {
                val active = configs.any { it.isActive }
                if (active && !playing) DolbyController.refresh(this@DolbyApplication)
                playing = active
            }
        }
        try {
            getSystemService(AudioManager::class.java)?.registerAudioPlaybackCallback(playback, null)
        } catch (unavailable: RuntimeException) {
            Log.w("DolbyAtmos", "Cannot monitor playback changes", unavailable)
        }
    }
}
