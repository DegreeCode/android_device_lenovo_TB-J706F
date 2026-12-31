// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.tuning

import android.app.AlertDialog
import android.app.Dialog
import android.os.Bundle
import android.os.PowerManager
import android.widget.Toast
import androidx.fragment.app.DialogFragment
import com.android.settingslib.collapsingtoolbar.CollapsingToolbarBaseActivity
import com.android.settingslib.widget.SettingsBasePreferenceFragment

abstract class TuningActivity : CollapsingToolbarBaseActivity() {
    protected abstract fun createPage(): SettingsBasePreferenceFragment

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.settings_page)
        setTitle(title)
        if (savedInstanceState == null) {
            supportFragmentManager.beginTransaction()
                .replace(R.id.preferences, createPage())
                .commit()
        }
    }
}

abstract class TuningPage : SettingsBasePreferenceFragment() {
    protected fun confirmReboot() {
        val manager = childFragmentManager
        if (!manager.isStateSaved && manager.findFragmentByTag("reboot") == null) {
            RebootDialog().show(manager, "reboot")
        }
    }

    protected fun showSaveError() {
        Toast.makeText(requireContext(), R.string.setting_save_failed, Toast.LENGTH_LONG).show()
    }
}

class RebootDialog : DialogFragment() {
    override fun onCreateDialog(savedInstanceState: Bundle?): Dialog =
        AlertDialog.Builder(requireContext())
            .setTitle(R.string.reboot_title)
            .setMessage(R.string.reboot_message)
            .setNegativeButton(android.R.string.cancel, null)
            .setPositiveButton(R.string.reboot_now) { _, _ ->
                requireContext().getSystemService(PowerManager::class.java)?.reboot(null)
            }
            .create()
}
