// SPDX-License-Identifier: Apache-2.0
package org.lineageos.j706f.dolby;

import java.util.Arrays;

public final class DolbyEffectTest {
    private static void expectFailure(Runnable call) {
        try {
            call.run();
            throw new AssertionError("Expected failed audio operation");
        } catch (IllegalStateException expected) {
        }
    }

    public static void main(String[] args) {
        DolbyAudioEffect dap = new DolbyAudioEffect();
        dap.setActive(true);
        assert dap.key == 5 && dap.enabled;
        assert Arrays.equals(dap.packet, new byte[]{0,0,0,0, 1,0,0,0, 1,0,0,0});
        dap.response[0] = 1;
        assert dap.isActive() && dap.key == 5;
        dap.setActive(false);
        assert !dap.enabled && dap.packet[8] == 0;

        for (byte profile = 0; profile < 4; profile++) {
            dap.select(profile);
            assert dap.key == 5;
            assert Arrays.equals(dap.packet, new byte[]{0,0,0,10, 1,0,0,0, profile,0,0,0});
            dap.response[0] = profile;
            assert dap.profile() == profile && dap.key == 0x0a000005;
            assert Arrays.equals(dap.packet, new byte[]{0,0,0,10, 0,0,0,0, 0,0,0,0});
            dap.reset(profile);
            assert dap.key == 5;
            assert Arrays.equals(dap.packet, new byte[]{0,0,0,12, 1,0,0,0, profile,0,0,0});
            for (byte id : new byte[]{101, 102, 103, 105, 111}) {
                for (byte flag = 0; flag <= 1; flag++) {
                    dap.setFeature(profile, id, flag == 1);
                    assert dap.key == 5;
                    assert Arrays.equals(dap.packet,
                            new byte[]{0,0,0,1, 2,0,0,0, profile,0,0,0, id,0,0,0, flag,0,0,0});
                    dap.response[0] = flag;
                    assert dap.feature(profile, id) == (flag == 1);
                    assert dap.key == (0x01000005 | (profile << 8) | (id << 16));
                    assert Arrays.equals(dap.packet, new byte[12]);
                }
            }
        }

        dap.response[0] = 4;
        expectFailure(dap::profile);
        dap.response = new byte[3];
        expectFailure(dap::isActive);
        dap.status = -1;
        expectFailure(() -> dap.setActive(true));
        assert !dap.enabled;
    }
}
