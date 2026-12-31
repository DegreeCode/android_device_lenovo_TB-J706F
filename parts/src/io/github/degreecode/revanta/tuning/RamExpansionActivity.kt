// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.tuning

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemProperties
import androidx.preference.Preference
import androidx.preference.PreferenceCategory
import com.android.settingslib.widget.SelectorWithWidgetPreference
import com.android.settingslib.widget.SettingsBasePreferenceFragment
import java.io.IOException

class RamExpansionActivity : TuningActivity() {
    override fun createPage(): SettingsBasePreferenceFragment = RamExpansionPage()
}

class RamExpansionPage : TuningPage() {
    private lateinit var status: Preference
    private val choices = mutableMapOf<Int, SelectorWithWidgetPreference>()
    private val handler = Handler(Looper.getMainLooper())
    private val usageUpdate = object : Runnable {
        override fun run() {
            status.title = usageLabel()
            handler.postDelayed(this, 2_000L)
        }
    }

    override fun onCreatePreferences(savedInstanceState: Bundle?, rootKey: String?) {
        val context = requireContext()
        val screen = preferenceManager.createPreferenceScreen(context)
        preferenceScreen = screen
        status = Preference(context).apply {
            key = "ram_usage"
            isPersistent = false
            isSelectable = false
            isIconSpaceReserved = false
            setTitle(R.string.ram_active_unknown)
        }
        screen.addPreference(status)

        val sizes = PreferenceCategory(context).apply {
            key = "ram_sizes"
            isPersistent = false
            setTitle(R.string.ram_heading)
        }
        screen.addPreference(sizes)
        val labels = resources.getStringArray(R.array.ram_options)
        SwapConfig.SIZES_GB.forEachIndexed { index, gb ->
            val option = SelectorWithWidgetPreference(context).apply {
                key = "ram_size_$gb"
                isPersistent = false
                title = labels[index]
                setOnClickListener { selectSize(gb) }
            }
            choices[gb] = option
            sizes.addPreference(option)
        }
        screen.addPreference(Preference(context).apply {
            key = "ram_reboot_note"
            isPersistent = false
            isSelectable = false
            isIconSpaceReserved = false
            setSummary(R.string.reboot_note)
        })
    }

    override fun onResume() {
        super.onResume()
        refreshSelection()
        usageUpdate.run()
    }

    override fun onPause() {
        handler.removeCallbacks(usageUpdate)
        super.onPause()
    }

    private fun selectedSize(): Int =
        SwapConfig.normalizeSelection(SystemProperties.get(SwapConfig.PROPERTY, ""))

    private fun refreshSelection() {
        val selected = selectedSize()
        choices.forEach { (gb, option) -> option.isChecked = gb == selected }
        status.summary = getString(R.string.ram_pending, choices.getValue(selected).title.toString())
    }

    private fun selectSize(gb: Int) {
        if (gb == selectedSize()) return
        try {
            SystemProperties.set(SwapConfig.PROPERTY, SwapConfig.toPropertyValue(gb))
        } catch (_: RuntimeException) {
            refreshSelection()
            showSaveError()
            return
        }
        refreshSelection()
        confirmReboot()
    }

    private fun usageLabel(): String = try {
        val info = SwapConfig.readMeminfo()
        if (info.swapEnabled()) {
            getString(
                R.string.ram_active,
                SwapConfig.formatKb(info.swapUsedKb()),
                SwapConfig.formatKb(info.swapTotalKb),
            )
        } else {
            getString(R.string.ram_active_off)
        }
    } catch (_: IOException) {
        getString(R.string.ram_active_unknown)
    } catch (_: RuntimeException) {
        getString(R.string.ram_active_unknown)
    }
}
