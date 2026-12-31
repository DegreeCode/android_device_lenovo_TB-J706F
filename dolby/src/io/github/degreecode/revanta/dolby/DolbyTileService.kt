// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.dolby

import android.service.quicksettings.Tile
import android.service.quicksettings.TileService

class DolbyTileService : TileService() {
    override fun onStartListening() {
        super.onStartListening()
        DolbyController.run(this, result = ::update)
    }

    override fun onClick() {
        super.onClick()
        val tile = qsTile ?: return
        if (tile.state == Tile.STATE_UNAVAILABLE) return
        // Capture the user's intention before recovering a stale native handle.
        val enable = tile.state != Tile.STATE_ACTIVE
        DolbyController.run(this, action = { it.setActive(enable) }, result = ::update)
    }

    private fun update(state: DolbyController.State?) {
        val tile = qsTile ?: return
        tile.state = when {
            state == null -> Tile.STATE_UNAVAILABLE
            state.enabled -> Tile.STATE_ACTIVE
            else -> Tile.STATE_INACTIVE
        }
        tile.updateTile()
    }
}
