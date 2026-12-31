/*
 * DAX3 packet format adapted from Paranoid Android's DolbyAudioEffect.
 * Copyright (C) 2023-24 Paranoid Android
 * SPDX-License-Identifier: Apache-2.0
 */
package org.lineageos.j706f.dolby;

import android.media.audiofx.AudioEffect;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.UUID;

final class DolbyAudioEffect extends AudioEffect {
    static final int PROFILE_COUNT = 4;
    private static final UUID EFFECT_TYPE_DAP =
            UUID.fromString("9d4921da-8225-4f29-aefa-39537a04bcaa");
    private static final int EFFECT_PARAM_CPDP_VALUES = 5;
    private static final int ENABLE = 0;
    private static final int PROFILE = 0x0a000000;
    private static final int RESET_PROFILE_SETTINGS = 0x0c000000;
    private static final int SET_PROFILE_PARAMETER = 0x01000000;
    private static final int GET_PROFILE_PARAMETER = 0x01000005;

    DolbyAudioEffect() {
        super(EFFECT_TYPE_NULL, EFFECT_TYPE_DAP, 0, 0);
    }

    private void write(int... words) {
        ByteBuffer packet = ByteBuffer.allocate(words.length * 4).order(ByteOrder.LITTLE_ENDIAN);
        for (int word : words) {
            packet.putInt(word);
        }
        checkStatus(setParameter(EFFECT_PARAM_CPDP_VALUES, packet.array()));
    }

    private int read(int key, int seed) {
        ByteBuffer packet = ByteBuffer.allocate(12).order(ByteOrder.LITTLE_ENDIAN);
        packet.putInt(0, seed);
        int size = getParameter(key, packet.array());
        if (size < Integer.BYTES) {
            throw new IllegalStateException("Missing DAP response");
        }
        return packet.getInt(0);
    }

    boolean isActive() {
        return read(EFFECT_PARAM_CPDP_VALUES + ENABLE, ENABLE) == 1;
    }

    void setActive(boolean active) {
        write(ENABLE, 1, active ? 1 : 0);
        checkStatus(setEnabled(active));
    }

    int profile() {
        int profile = read(EFFECT_PARAM_CPDP_VALUES + PROFILE, PROFILE);
        if (profile < 0 || profile >= PROFILE_COUNT) {
            throw new IllegalStateException("Invalid DAP profile");
        }
        return profile;
    }

    void select(int profile) {
        write(PROFILE, 1, profile);
    }

    void reset(int profile) {
        write(RESET_PROFILE_SETTINGS, 1, profile);
    }

    boolean feature(int profile, int id) {
        return read(GET_PROFILE_PARAMETER + (profile << 8) + (id << 16), 0) == 1;
    }

    void setFeature(int profile, int id, boolean enabled) {
        // The length counts the parameter ID and value, excluding the profile.
        write(SET_PROFILE_PARAMETER, 2, profile, id, enabled ? 1 : 0);
    }
}
