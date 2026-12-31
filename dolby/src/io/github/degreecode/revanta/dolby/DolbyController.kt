// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.dolby

import android.content.Context
import android.media.AudioManager
import android.os.UserManager
import android.util.Log
import java.util.EnumMap
import java.util.concurrent.Executors

class DolbyController private constructor(context: Context) {
    enum class Feature(val id: Int, val label: Int) {
        // DAX3 parameter IDs are not sequential. ID 104 selects the IEQ preset.
        BASS(111, R.string.dolby_bass),
        DIALOGUE(105, R.string.dolby_dialogue),
        LEVELER(103, R.string.dolby_leveler),
        SPEAKER(102, R.string.dolby_speaker),
        HEADPHONE(101, R.string.dolby_headphone);

        fun key(profile: Int) = "$profile.$name"
    }

    data class State(
        val enabled: Boolean,
        val profile: Int = 0,
        val features: Map<Feature, Boolean> = emptyMap(),
        val eq: List<Int>? = null,
    )

    companion object {
        private const val TAG = "DolbyAtmos"
        private const val ENABLED = "enabled"
        private const val PROFILE = "profile"
        private const val CUSTOM_EQ = "custom_geq"

        // Boot, playback, the tile and the settings screen share one session-0
        // handle. Every operation, including server recovery, runs on this worker.
        private val worker = Executors.newSingleThreadExecutor()
        private var effect: DolbyAudioEffect? = null

        fun initialize(app: Context) {
            val callback = object : AudioManager.AudioServerStateCallback() {
                override fun onAudioServerDown() = release()

                override fun onAudioServerUp() = refresh(app)
            }
            try {
                app.getSystemService(AudioManager::class.java)
                    ?.setAudioServerStateCallback(worker, callback)
            } catch (unavailable: RuntimeException) {
                Log.w(TAG, "Cannot monitor audio server restarts", unavailable)
            }
            refresh(app)
        }

        fun refresh(app: Context) = run(app)

        private fun release() {
            val engine = effect ?: return
            effect = null
            try {
                engine.release()
            } catch (_: RuntimeException) {
                // The audio server may already be gone.
            }
        }

        private fun snapshot(details: Boolean): State {
            val engine = effect ?: return State(false)
            val enabled = engine.isActive()
            if (!details || !enabled) return State(enabled)

            val profile = engine.profile()
            val features = EnumMap<Feature, Boolean>(Feature::class.java)
            for (feature in Feature.entries) {
                try {
                    features[feature] = engine.feature(profile, feature.id)
                } catch (_: RuntimeException) {
                    // Missing keys distinguish unreadable controls from disabled ones.
                }
            }
            val eq = if (profile == GraphicEqualizer.CUSTOM_PROFILE) {
                try {
                    engine.readEq().toList()
                } catch (_: RuntimeException) {
                    // An endpoint may support profile switches but no graphic equalizer.
                    null
                }
            } else {
                null
            }
            return State(enabled, profile, features, eq)
        }

        fun run(
            context: Context,
            action: ((DolbyController) -> Unit)? = null,
            details: Boolean = false,
            result: ((State?) -> Unit)? = null,
        ) {
            val app = context.applicationContext
            worker.execute {
                val state = try {
                    // Recheck after dispatch to stop queued playback callbacks
                    // from reclaiming session zero for a background user.
                    val users = app.getSystemService(UserManager::class.java)
                    if (users == null || !users.isUserForeground || !users.isUserUnlocked) {
                        release()
                        null
                    } else {
                        val controller = DolbyController(app)
                        if (action != null) action(controller) else controller.restore()
                        if (result != null) snapshot(details) else null
                    }
                } catch (unavailable: RuntimeException) {
                    release()
                    Log.w(TAG, "Audio effect unavailable", unavailable)
                    null
                }
                if (result != null) app.mainExecutor.execute { result(state) }
            }
        }
    }

    private val prefs = context.getSharedPreferences("dolby", Context.MODE_PRIVATE)

    private fun restore(): DolbyAudioEffect? {
        val requested = if (prefs.contains(ENABLED)) prefs.getBoolean(ENABLED, false) else null
        if (requested == false) {
            // Disabled playback and tile refreshes must not create a DAP client.
            release()
            return null
        }
        return connect(requested)
    }

    private fun connect(requested: Boolean?): DolbyAudioEffect {
        val existing = effect
        if (existing != null) {
            try {
                existing.reconcile(requested)
                return existing
            } catch (_: RuntimeException) {
                // Recreate a dead handle once, without replaying the user action.
                release()
            }
        }
        val engine = DolbyAudioEffect()
        effect = engine
        restoreProfile(engine)
        engine.reconcile(requested)
        restoreEq(engine)
        return engine
    }

    fun setActive(enabled: Boolean) {
        if (!enabled) {
            // Save the choice before touching an engine that may have just died.
            if (!prefs.edit().putBoolean(ENABLED, false).commit()) {
                Log.w(TAG, "Could not save disabled state")
            }
            try {
                effect?.setActive(false)
            } catch (stale: RuntimeException) {
                Log.w(TAG, "Releasing unavailable effect on disable", stale)
            } finally {
                release()
            }
            return
        }
        connect(true)
        prefs.edit().putBoolean(ENABLED, true).apply()
    }

    fun select(profile: Int) {
        require(profile in 0 until DolbyAudioEffect.PROFILE_COUNT)
        val engine = restore() ?: return
        engine.select(profile)
        if (engine.profile() == profile) {
            prefs.edit().putInt(PROFILE, profile).apply()
            if (profile == GraphicEqualizer.CUSTOM_PROFILE) restoreEq(engine)
        }
    }

    fun setFeature(profile: Int, feature: Feature, enabled: Boolean) {
        require(profile in 0 until DolbyAudioEffect.PROFILE_COUNT)
        val engine = restore() ?: return
        engine.setFeature(profile, feature.id, enabled)
        // A route can ignore a supported parameter without reporting an error.
        if (engine.feature(profile, feature.id) == enabled) {
            prefs.edit().putBoolean(feature.key(profile), enabled).apply()
        }
    }

    fun reset(profile: Int) {
        require(profile in 0 until DolbyAudioEffect.PROFILE_COUNT)
        val engine = restore() ?: return
        engine.reset(profile)
        val editor = prefs.edit()
        for (feature in Feature.entries) editor.remove(feature.key(profile))
        if (profile == GraphicEqualizer.CUSTOM_PROFILE) editor.remove(CUSTOM_EQ)
        editor.apply()
    }

    fun setBand(index: Int, db: Int) {
        val engine = effect ?: return
        updateEq(engine, persist = true) { GraphicEqualizer.withBand(it, index, db) }
    }

    fun flattenEq() {
        val engine = effect ?: return
        updateEq(engine, persist = true) { IntArray(it.size) }
    }

    private fun restoreEq(engine: DolbyAudioEffect) {
        val text = try {
            prefs.getString(CUSTOM_EQ, null)
        } catch (_: ClassCastException) {
            return
        } ?: return
        val saved = GraphicEqualizer.decode(text) ?: return
        updateEq(engine, persist = false) { saved }
    }

    private fun updateEq(
        engine: DolbyAudioEffect,
        persist: Boolean,
        edit: (IntArray) -> IntArray,
    ) {
        try {
            // The same worker serializes profile switches and slider commits.
            if (!engine.isActive() || engine.profile() != GraphicEqualizer.CUSTOM_PROFILE) return
            val current = engine.readEq()
            val target = edit(current)
            if (!current.contentEquals(target)) {
                engine.writeEq(target)
                if (!engine.readEq().contentEquals(target)) {
                    Log.w(TAG, "Audio route rejected equalizer gains")
                    return
                }
            }
            if (persist) {
                prefs.edit().putString(CUSTOM_EQ, GraphicEqualizer.encode(target)).apply()
            }
        } catch (unavailable: RuntimeException) {
            // Keep the master effect and previous saved curve on a rejected operation.
            Log.w(TAG, "Cannot apply custom equalizer", unavailable)
        }
    }

    private fun restoreProfile(engine: DolbyAudioEffect) {
        // Keep device defaults for untouched profiles and endpoints.
        if (prefs.contains(PROFILE)) {
            val selected = prefs.getInt(PROFILE, 0)
            if (selected in 0 until DolbyAudioEffect.PROFILE_COUNT) engine.select(selected)
        }
        for (profile in 0 until DolbyAudioEffect.PROFILE_COUNT) {
            for (feature in Feature.entries) {
                val key = feature.key(profile)
                if (!prefs.contains(key)) continue
                try {
                    engine.setFeature(profile, feature.id, prefs.getBoolean(key, false))
                } catch (_: RuntimeException) {
                    // Restore other settings even if the audio route changed.
                }
            }
        }
    }
}
