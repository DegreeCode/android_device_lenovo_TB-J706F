// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.dolby

import android.app.AlertDialog
import android.app.Dialog
import android.content.Intent
import android.media.AudioDeviceCallback
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.Bundle
import android.widget.Toast
import androidx.fragment.app.DialogFragment
import androidx.preference.Preference
import androidx.preference.PreferenceCategory
import androidx.preference.SwitchPreferenceCompat
import com.android.settingslib.collapsingtoolbar.CollapsingToolbarBaseActivity
import com.android.settingslib.widget.MainSwitchPreference
import com.android.settingslib.widget.SelectorWithWidgetPreference
import com.android.settingslib.widget.SettingsBasePreferenceFragment
import io.github.degreecode.revanta.dolby.DolbyController.Feature
import io.github.degreecode.revanta.dolby.DolbyController.State

class DolbyActivity : CollapsingToolbarBaseActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.settings_page)
        setTitle(R.string.dolby_title)
        if (savedInstanceState == null) {
            supportFragmentManager.beginTransaction()
                .replace(R.id.preferences, DolbyPage())
                .commit()
        }
    }
}

class DolbyPage : SettingsBasePreferenceFragment() {
    companion object {
        private const val CUSTOM = GraphicEqualizer.CUSTOM_PROFILE
        private const val EFFECTS = "effects"
    }

    private lateinit var master: MainSwitchPreference
    private lateinit var profiles: PreferenceCategory
    private lateinit var choices: List<SelectorWithWidgetPreference>
    private lateinit var effects: PreferenceCategory
    private lateinit var controls: Map<Feature, SwitchPreferenceCompat>
    private lateinit var equalizer: Preference
    private lateinit var retry: Preference
    private lateinit var reset: Preference
    private var profile = 0
    private var generation = 0
    private val devices = object : AudioDeviceCallback() {
        override fun onAudioDevicesAdded(added: Array<out AudioDeviceInfo>) = refreshOutput(added)
        override fun onAudioDevicesRemoved(removed: Array<out AudioDeviceInfo>) = refreshOutput(removed)
    }

    override fun onCreatePreferences(savedInstanceState: Bundle?, rootKey: String?) {
        val ctx = preferenceManager.context
        val screen = preferenceManager.createPreferenceScreen(ctx)
        preferenceScreen = screen

        master = MainSwitchPreference(ctx).apply {
            key = "enabled"
            isPersistent = false
            isEnabled = false
            setTitle(R.string.dolby_enable)
            setSummary(R.string.dolby_loading)
            setOnPreferenceChangeListener { _, value ->
                val enabled = value as Boolean
                request({ it.setActive(enabled) }, { it.enabled == enabled })
                false // Display only the state read back from the audio service.
            }
        }
        screen.addPreference(master)
        profiles = PreferenceCategory(ctx).apply {
            key = "profiles"
            setTitle(R.string.dolby_profile)
            isVisible = false
        }
        screen.addPreference(profiles)
        choices = resources.getStringArray(R.array.dolby_profiles).mapIndexed { id, label ->
            SelectorWithWidgetPreference(ctx).apply {
                key = "profile_$id"
                isPersistent = false
                title = label
                setOnClickListener {
                    request({ it.select(id) }, { it.profile == id }, showCustom = id == CUSTOM)
                }
                profiles.addPreference(this)
            }
        }
        effects = PreferenceCategory(ctx).apply {
            key = EFFECTS
            setTitle(R.string.dolby_effects)
            isVisible = false
        }
        screen.addPreference(effects)
        equalizer = Preference(ctx).apply {
            key = "custom_equalizer"
            isVisible = false
            isIconSpaceReserved = false
            setTitle(R.string.dolby_eq_title)
            setOnPreferenceClickListener {
                startActivity(Intent(requireContext(), EqualizerActivity::class.java))
                true
            }
        }
        effects.addPreference(equalizer)
        controls = Feature.entries.associateWith { feature ->
            SwitchPreferenceCompat(ctx).apply {
                key = feature.name
                isPersistent = false
                isIconSpaceReserved = false
                setTitle(feature.label)
                setOnPreferenceChangeListener { _, newValue ->
                    val enabled = newValue as Boolean
                    val selected = profile
                    request(
                        { it.setFeature(selected, feature, enabled) },
                        { it.profile == selected && it.features[feature] == enabled },
                    )
                    false
                }
                effects.addPreference(this)
            }
        }
        retry = Preference(ctx).apply {
            key = "retry"
            isVisible = false
            isIconSpaceReserved = false
            setTitle(R.string.dolby_retry)
            setOnPreferenceClickListener {
                request()
                true
            }
        }
        reset = Preference(ctx).apply {
            key = "reset"
            isVisible = false
            isIconSpaceReserved = false
            setTitle(R.string.dolby_reset)
            setOnPreferenceClickListener {
                if (!childFragmentManager.isStateSaved) {
                    ResetProfileDialog().apply {
                        arguments = Bundle().apply { putInt("profile", profile) }
                    }.show(childFragmentManager, "reset")
                }
                true
            }
        }
        screen.addPreference(retry)
        screen.addPreference(reset)
    }

    override fun onResume() {
        super.onResume()
        request()
        requireContext().getSystemService(AudioManager::class.java)
            ?.registerAudioDeviceCallback(devices, null)
    }

    override fun onPause() {
        requireContext().getSystemService(AudioManager::class.java)
            ?.unregisterAudioDeviceCallback(devices)
        generation++
        super.onPause()
    }

    private fun refreshOutput(devices: Array<out AudioDeviceInfo>) {
        if (isResumed && devices.any { it.isSink }) request()
    }

    fun resetProfile(selected: Int) {
        if (selected == profile) request({ it.reset(selected) })
    }

    private fun request(
        action: ((DolbyController) -> Unit)? = null,
        accepted: ((State) -> Boolean)? = null,
        showCustom: Boolean = false,
    ) {
        val token = ++generation
        preferenceScreen.isEnabled = false
        DolbyController.run(requireContext(), action, details = true) { state ->
            if (token != generation || !isResumed || view == null) return@run
            render(state)
            if (state != null && accepted?.invoke(state) == false) {
                Toast.makeText(requireContext(), R.string.dolby_change_failed, Toast.LENGTH_SHORT).show()
            } else if (showCustom && state?.enabled == true && state.profile == CUSTOM) {
                scrollToPreference(EFFECTS)
            }
        }
    }

    private fun render(state: State?) {
        val enabled = state?.enabled == true
        val unreadable = enabled && state?.features.isNullOrEmpty()
        master.isEnabled = state != null
        master.isChecked = enabled
        master.summary = null
        profiles.isVisible = enabled
        val custom = enabled && state?.profile == CUSTOM
        effects.isVisible = enabled && (custom || !unreadable)
        equalizer.isVisible = custom
        equalizer.setSummary(if (state?.eq == null) R.string.dolby_eq_retry else R.string.dolby_eq_summary)
        retry.isVisible = state == null || unreadable
        retry.setSummary(if (state == null) R.string.dolby_unavailable else R.string.dolby_no_controls)
        reset.isVisible = enabled
        if (state != null && enabled) {
            profile = state.profile
            choices.forEachIndexed { id, choice ->
                choice.isChecked = id == profile
                choice.summary = if (id == CUSTOM && id == profile && !unreadable) {
                    getString(R.string.dolby_custom_summary)
                } else null
            }
            effects.setTitle(if (profile == CUSTOM) R.string.dolby_custom_effects else R.string.dolby_effects)
            controls.forEach { (feature, control) ->
                val current = state.features[feature]
                control.isVisible = !unreadable
                control.isEnabled = current != null
                control.isChecked = current == true
                control.summary = if (current == null) getString(R.string.dolby_read_failed) else null
            }
        }
        preferenceScreen.isEnabled = true
    }
}

class ResetProfileDialog : DialogFragment() {
    override fun onCreateDialog(savedInstanceState: Bundle?): Dialog =
        AlertDialog.Builder(requireContext())
            .setTitle(R.string.dolby_reset)
            .setMessage(R.string.dolby_reset_message)
            .setNegativeButton(android.R.string.cancel, null)
            .setPositiveButton(R.string.dolby_reset) { _, _ ->
                (requireParentFragment() as DolbyPage).resetProfile(requireArguments().getInt("profile"))
            }
            .create()
}
