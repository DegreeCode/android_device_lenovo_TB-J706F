// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.dolby

import android.app.AlertDialog
import android.app.Dialog
import android.media.AudioDeviceCallback
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.Bundle
import android.widget.Toast
import androidx.fragment.app.DialogFragment
import androidx.preference.Preference
import androidx.preference.PreferenceCategory
import com.android.settingslib.collapsingtoolbar.CollapsingToolbarBaseActivity
import com.android.settingslib.widget.SettingsBasePreferenceFragment
import com.android.settingslib.widget.SliderPreference
import kotlin.math.roundToInt

class EqualizerActivity : CollapsingToolbarBaseActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.settings_page)
        setTitle(R.string.dolby_eq_title)
        if (savedInstanceState == null) {
            supportFragmentManager.beginTransaction()
                .replace(R.id.preferences, EqualizerPage())
                .commit()
        }
    }
}

class EqualizerPage : SettingsBasePreferenceFragment() {
    private val sections = mutableListOf<PreferenceCategory>()
    private val bands = mutableListOf<SliderPreference>()
    private lateinit var reset: Preference
    private lateinit var retry: Preference
    private var generation = 0

    private val outputs = object : AudioDeviceCallback() {
        override fun onAudioDevicesAdded(added: Array<out AudioDeviceInfo>) = refresh(added)
        override fun onAudioDevicesRemoved(removed: Array<out AudioDeviceInfo>) = refresh(removed)
    }

    override fun onCreatePreferences(savedInstanceState: Bundle?, rootKey: String?) {
        val ctx = preferenceManager.context
        val screen = preferenceManager.createPreferenceScreen(ctx)
        preferenceScreen = screen
        sections.clear()
        bands.clear()
        retry = Preference(ctx).apply {
            key = "eq_retry"
            isIconSpaceReserved = false
            setTitle(R.string.dolby_loading)
            setOnPreferenceClickListener {
                update()
                true
            }
        }
        screen.addPreference(retry)
        reset = Preference(ctx).apply {
            key = "eq_flat"
            isIconSpaceReserved = false
            isVisible = false
            setTitle(R.string.dolby_eq_flat)
            setOnPreferenceClickListener {
                if (!childFragmentManager.isStateSaved &&
                    childFragmentManager.findFragmentByTag("flatten") == null
                ) {
                    FlattenDialog().show(childFragmentManager, "flatten")
                }
                true
            }
        }
        screen.addPreference(reset)

        GraphicEqualizer.frequencies.forEachIndexed { index, hz ->
            val group = when {
                hz < 300 -> R.string.dolby_eq_bass
                hz < 4000 -> R.string.dolby_eq_mid
                else -> R.string.dolby_eq_treble
            }
            if (sections.lastOrNull()?.title != getString(group)) {
                val section = PreferenceCategory(ctx).apply {
                    key = "eq_section_$hz"
                    setTitle(group)
                    isVisible = false
                }
                screen.addPreference(section)
                sections.add(section)
            }
            val band = SliderPreference(ctx).apply {
                key = "eq_$hz"
                title = getString(R.string.dolby_eq_frequency, hz)
                isIconSpaceReserved = false
                isPersistent = false
                min = -GraphicEqualizer.MAX_DB
                max = GraphicEqualizer.MAX_DB
                sliderIncrement = 1
                setTickVisible(true)
                setShowSliderValue(true)
                setLabelFormater { db -> gainLabel(db.roundToInt()) }
                setHapticFeedbackMode(SliderPreference.HAPTIC_FEEDBACK_MODE_NONE)
                // Commit only on release. Keyboard and accessibility actions also work.
                setUpdatesContinuously(false)
                setOnPreferenceChangeListener { _, value ->
                    val db = value as Int
                    update({ it.setBand(index, db) }) {
                        it[index] == db * GraphicEqualizer.UNITS_PER_DB
                    }
                    true
                }
            }
            sections.last().addPreference(band)
            bands.add(band)
        }
    }

    override fun onResume() {
        super.onResume()
        update()
        requireContext().getSystemService(AudioManager::class.java)
            ?.registerAudioDeviceCallback(outputs, null)
    }

    override fun onPause() {
        requireContext().getSystemService(AudioManager::class.java)
            ?.unregisterAudioDeviceCallback(outputs)
        generation++
        super.onPause()
    }

    private fun refresh(devices: Array<out AudioDeviceInfo>) {
        if (isResumed && devices.any { it.isSink }) update()
    }

    private fun gainLabel(db: Int): String =
        getString(R.string.dolby_eq_gain, if (db > 0) "+$db" else db.toString())

    fun flatten() = update({ it.flattenEq() }) { gains -> gains.all { it == 0 } }

    private fun update(
        action: ((DolbyController) -> Unit)? = null,
        accepted: ((List<Int>) -> Boolean)? = null,
    ) {
        val token = ++generation
        preferenceScreen.isEnabled = false
        DolbyController.run(requireContext(), action, details = true) { state ->
            if (!isResumed || view == null || token != generation) return@run
            val gains = state?.eq?.takeIf { it.size == bands.size }
            val available = gains != null
            retry.isVisible = !available
            reset.isVisible = available
            sections.forEach { it.isVisible = available }
            if (gains == null) {
                retry.setTitle(R.string.dolby_retry)
                retry.setSummary(R.string.dolby_eq_unavailable)
            } else {
                reset.isEnabled = gains.any { it != 0 }
                bands.forEachIndexed { index, band ->
                    val db = (gains[index].toFloat() / GraphicEqualizer.UNITS_PER_DB).roundToInt()
                    band.value = db
                    band.summary = gainLabel(db)
                    band.setSliderStateDescription(band.summary)
                }
                if (accepted?.invoke(gains) == false) {
                    Toast.makeText(requireContext(), R.string.dolby_change_failed, Toast.LENGTH_SHORT).show()
                }
            }
            preferenceScreen.isEnabled = true
        }
    }
}

class FlattenDialog : DialogFragment() {
    override fun onCreateDialog(savedInstanceState: Bundle?): Dialog =
        AlertDialog.Builder(requireContext())
            .setTitle(R.string.dolby_eq_flat)
            .setMessage(R.string.dolby_eq_flat_message)
            .setNegativeButton(android.R.string.cancel, null)
            .setPositiveButton(R.string.dolby_eq_flat) { _, _ ->
                (requireParentFragment() as EqualizerPage).flatten()
            }
            .create()
}
