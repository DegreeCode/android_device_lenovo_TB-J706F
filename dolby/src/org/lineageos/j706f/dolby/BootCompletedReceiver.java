// SPDX-License-Identifier: Apache-2.0
package org.lineageos.j706f.dolby;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

public final class BootCompletedReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        if (Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) {
            PendingResult pending = goAsync();
            DolbyController.run(context, DolbyController::restore, false, state -> pending.finish());
        }
    }
}
