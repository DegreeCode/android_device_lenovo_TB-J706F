// SPDX-License-Identifier: Apache-2.0
package android.media.audiofx;

import java.util.UUID;

// Host stand-in records the exact arguments crossing the AudioEffect boundary.
public class AudioEffect {
    public static final UUID EFFECT_TYPE_NULL = new UUID(0, 0);
    public int key;
    public byte[] packet;
    public boolean enabled;
    public int status;
    public byte[] response = new byte[4];

    public AudioEffect(UUID type, UUID implementation, int priority, int session) {
        assert type.equals(EFFECT_TYPE_NULL) && session == 0;
        assert implementation.toString().equals("9d4921da-8225-4f29-aefa-39537a04bcaa");
    }

    public int setParameter(int key, byte[] payload) {
        this.key = key;
        packet = payload.clone();
        return status;
    }

    public int getParameter(int key, byte[] payload) {
        this.key = key;
        packet = payload.clone();
        System.arraycopy(response, 0, payload, 0, response.length);
        return response.length;
    }

    public int setEnabled(boolean enabled) {
        this.enabled = enabled;
        return status;
    }

    public static void checkStatus(int status) {
        if (status < 0) {
            throw new IllegalStateException();
        }
    }
}
