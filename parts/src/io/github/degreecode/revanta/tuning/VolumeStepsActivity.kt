// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.tuning

import android.media.AudioManager
import android.os.Bundle
import android.provider.Settings
import androidx.preference.ListPreference
import androidx.preference.Preference
import androidx.preference.PreferenceCategory
import com.android.settingslib.widget.SelectorWithWidgetPreference
import com.android.settingslib.widget.SettingsBasePreferenceFragment
import io.github.degreecode.revanta.tuning.VolumeStepsConfig.Preset
import io.github.degreecode.revanta.tuning.VolumeStepsConfig.Stream

class VolumeStepsActivity : TuningActivity() {
    override fun createPage(): SettingsBasePreferenceFragment = VolumeStepsPage()
}

class VolumeStepsPage : TuningPage() {
    private val presets = mutableMapOf<Preset, SelectorWithWidgetPreference>()
    private val streams = mutableMapOf<Stream, ListPreference>()

    override fun onCreatePreferences(savedInstanceState: Bundle?, rootKey: String?) {
        val context = requireContext()
        val screen = preferenceManager.createPreferenceScreen(context)
        preferenceScreen = screen
        val quickChoices = PreferenceCategory(context).apply {
            key = "volume_presets"
            isPersistent = false
            setTitle(R.string.vol_presets_heading)
        }
        screen.addPreference(quickChoices)
        val labels = resources.getStringArray(R.array.vol_presets)
        for (preset in Preset.entries) {
            val option = SelectorWithWidgetPreference(context).apply {
                key = "volume_preset_${preset.name}"
                isPersistent = false
                title = labels[preset.ordinal]
                setOnClickListener { applyValues(Stream.entries.associateWith(preset::valueFor)) }
            }
            presets[preset] = option
            quickChoices.addPreference(option)
        }

        val individual = PreferenceCategory(context).apply {
            key = "volume_streams"
            isPersistent = false
            setTitle(R.string.vol_streams_heading)
        }
        screen.addPreference(individual)
        for (stream in Stream.entries) {
            val options = stream.options()
            val row = ListPreference(context).apply {
                key = stream.key
                isPersistent = false
                isIconSpaceReserved = false
                setTitle(stream.titleRes())
                dialogTitle = title
                entries = options.map { getString(R.string.vol_option, it) }.toTypedArray()
                entryValues = options.map { it.toString() }.toTypedArray()
                setOnPreferenceChangeListener { _, raw ->
                    val selected = (raw as? String)?.toIntOrNull()
                    if (selected != null && stream.accepts(selected)) {
                        applyValues(mapOf(stream to selected))
                    }
                    // Always use the provider's value, including after a failed write.
                    false
                }
            }
            streams[stream] = row
            individual.addPreference(row)
        }
        screen.addPreference(Preference(context).apply {
            key = "volume_reboot_note"
            isPersistent = false
            isSelectable = false
            isIconSpaceReserved = false
            setSummary(R.string.reboot_note)
        })
    }

    override fun onResume() {
        super.onResume()
        refresh()
    }

    private fun refresh() {
        val resolver = requireContext().contentResolver
        val audioManager = requireContext().getSystemService(AudioManager::class.java)
        val values = IntArray(Stream.entries.size)
        for ((stream, row) in streams) {
            val selected = try {
                stream.parse(Settings.System.getString(resolver, stream.key))
            } catch (_: RuntimeException) {
                stream.defaultValue
            }
            values[stream.ordinal] = selected
            row.value = selected.toString()
            val max = audioManager?.getStreamMaxVolume(stream.audioType()) ?: stream.defaultValue
            row.summary = "${row.entry} · ${getString(R.string.vol_max, max)}"
        }
        val matched = VolumeStepsConfig.matchPreset(values)
        presets.forEach { (preset, row) -> row.isChecked = preset == matched }
    }

    private fun applyValues(values: Map<Stream, Int>) {
        val resolver = requireContext().contentResolver
        val previous = mutableMapOf<Stream, String?>()
        try {
            for ((stream, value) in values) {
                val raw = Settings.System.getString(resolver, stream.key)
                if (stream.parse(raw) == value) continue
                check(Settings.System.putInt(resolver, stream.key, value))
                previous[stream] = raw
            }
        } catch (_: RuntimeException) {
            // Preserve unset keys and attempt every rollback even if one fails.
            for ((stream, raw) in previous) {
                try {
                    Settings.System.putString(resolver, stream.key, raw)
                } catch (_: RuntimeException) {
                    // The refreshed rows show any settings the provider could not restore.
                }
            }
            refresh()
            showSaveError()
            return
        }
        refresh()
        if (previous.isNotEmpty()) confirmReboot()
    }

    private fun Stream.titleRes(): Int = when (this) {
        Stream.MUSIC -> R.string.vol_music
        Stream.ALARM -> R.string.vol_alarm
        Stream.RING -> R.string.vol_ring
        Stream.NOTIFICATION -> R.string.vol_notification
        Stream.VOICE_CALL -> R.string.vol_voice_call
        Stream.SYSTEM -> R.string.vol_system
    }

    private fun Stream.audioType(): Int = when (this) {
        Stream.MUSIC -> AudioManager.STREAM_MUSIC
        Stream.ALARM -> AudioManager.STREAM_ALARM
        Stream.RING -> AudioManager.STREAM_RING
        Stream.NOTIFICATION -> AudioManager.STREAM_NOTIFICATION
        Stream.VOICE_CALL -> AudioManager.STREAM_VOICE_CALL
        Stream.SYSTEM -> AudioManager.STREAM_SYSTEM
    }
}
