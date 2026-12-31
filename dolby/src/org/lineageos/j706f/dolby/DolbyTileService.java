// SPDX-License-Identifier: Apache-2.0
package org.lineageos.j706f.dolby;

import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

public final class DolbyTileService extends TileService {
    @Override
    public void onStartListening() {
        super.onStartListening();
        DolbyController.run(this, null, false, this::update);
    }

    @Override
    public void onClick() {
        super.onClick();
        DolbyController.run(this, DolbyController::toggle, false, this::update);
    }

    private void update(DolbyController.State state) {
        Tile tile = getQsTile();
        if (tile != null) {
            tile.setState(state == null ? Tile.STATE_UNAVAILABLE
                    : state.enabled ? Tile.STATE_ACTIVE : Tile.STATE_INACTIVE);
            tile.updateTile();
        }
    }
}
