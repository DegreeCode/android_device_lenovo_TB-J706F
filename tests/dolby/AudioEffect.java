// SPDX-License-Identifier: Apache-2.0
package android.media.audiofx;

import java.util.Arrays;
import java.util.UUID;

// Host stand-in records the exact arguments crossing the AudioEffect boundary.
public class AudioEffect {
    public static final UUID EFFECT_TYPE_NULL = new UUID(0, 0);
    public int key;
    public byte[] packet;
    public boolean enabled;
    public boolean ignoreEnable;
    public int enableWrites;
    public int parameterWrites;
    public int status;
    public byte[] response = new byte[4];
    public byte[] eqResponse = new byte[80];
    public boolean ignoreEqWrite;

    public AudioEffect(UUID type, UUID implementation, int priority, int session) {
        assert type.equals(EFFECT_TYPE_NULL) && priority == 0 && session == 0;
        assert implementation.toString().equals("9d4921da-8225-4f29-aefa-39537a04bcaa");
    }

    public int setParameter(int key, byte[] payload) {
        this.key = key;
        packet = payload.clone();
        parameterWrites++;
        if (status >= 0 && key == 5 && payload.length == 12 &&
                payload[0] == 0 && payload[1] == 0 && payload[2] == 0 && payload[3] == 0) {
            response[0] = payload[8];
        }
        if (status >= 0 && !ignoreEqWrite && key == 5 && payload.length == 96 &&
                payload[3] == 1 && payload[4] == 21 && payload[8] == 3 && payload[12] == 110) {
            eqResponse = Arrays.copyOfRange(payload, 16, payload.length);
        }
        return status;
    }

    public int getParameter(int key, byte[] payload) {
        this.key = key;
        packet = payload.clone();
        if (status < 0) return status;
        byte[] reply = key == 0x016e0305 ? eqResponse : response;
        System.arraycopy(reply, 0, payload, 0, Math.min(reply.length, payload.length));
        return reply.length;
    }

    public int setEnabled(boolean enabled) {
        enableWrites++;
        if (!ignoreEnable && status >= 0) {
            this.enabled = enabled;
        }
        return status;
    }

    public boolean getEnabled() {
        return enabled;
    }

    public static void checkStatus(int status) {
        if (status < 0) {
            throw new IllegalStateException();
        }
    }
}
