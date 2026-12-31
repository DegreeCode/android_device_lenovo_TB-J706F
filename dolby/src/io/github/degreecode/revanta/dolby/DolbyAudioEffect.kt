/*
 * DAX3 packet format adapted from Paranoid Android's DolbyAudioEffect.
 * Copyright (C) 2023-24 Paranoid Android
 * SPDX-License-Identifier: Apache-2.0
 */
package io.github.degreecode.revanta.dolby

import android.media.audiofx.AudioEffect
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.UUID

class DolbyAudioEffect : AudioEffect(AudioEffect.EFFECT_TYPE_NULL, EFFECT_TYPE_DAP, 0, 0) {
    companion object {
        const val PROFILE_COUNT = 4
        private val EFFECT_TYPE_DAP = UUID.fromString("9d4921da-8225-4f29-aefa-39537a04bcaa")
        private const val EFFECT_PARAM_CPDP_VALUES = 5
        private const val ENABLE = 0
        private const val PROFILE = 0x0a000000
        private const val RESET_PROFILE_SETTINGS = 0x0c000000
        private const val SET_PROFILE_PARAMETER = 0x01000000
        private const val GET_PROFILE_PARAMETER = 0x01000005
        private const val GEQ_BAND_GAINS = 110
    }

    private fun write(vararg words: Int) {
        val packet = ByteBuffer.allocate(words.size * Int.SIZE_BYTES).order(ByteOrder.LITTLE_ENDIAN)
        for (word in words) packet.putInt(word)
        checkStatus(setParameter(EFFECT_PARAM_CPDP_VALUES, packet.array()))
    }

    private fun read(key: Int, seed: Int): Int {
        val packet = ByteBuffer.allocate(12).order(ByteOrder.LITTLE_ENDIAN)
        packet.putInt(0, seed)
        val size = getParameter(key, packet.array())
        check(size >= Int.SIZE_BYTES) { "Missing DAP response" }
        return packet.getInt(0)
    }

    private fun isDapEnabled() = read(EFFECT_PARAM_CPDP_VALUES + ENABLE, ENABLE) == 1

    fun isActive() = isDapEnabled() && getEnabled()

    // DMS retains its setting across client restarts, while a new AudioFlinger
    // handle starts disabled. Keep the device default until the first choice.
    fun reconcile(requested: Boolean?) {
        val dap = isDapEnabled()
        val target = requested ?: dap
        if (target != dap) {
            setActive(target)
        } else if (target != getEnabled()) {
            setEngineEnabled(target)
        }
    }

    fun setActive(active: Boolean) {
        write(ENABLE, 1, if (active) 1 else 0)
        setEngineEnabled(active)
    }

    private fun setEngineEnabled(active: Boolean) {
        checkStatus(setEnabled(active))
        check(getEnabled() == active) { "AudioFlinger rejected Dolby state" }
    }

    fun profile(): Int {
        val profile = read(EFFECT_PARAM_CPDP_VALUES + PROFILE, PROFILE)
        check(profile in 0 until PROFILE_COUNT) { "Invalid DAP profile" }
        return profile
    }

    fun select(profile: Int) = write(PROFILE, 1, profile)

    fun reset(profile: Int) = write(RESET_PROFILE_SETTINGS, 1, profile)

    fun feature(profile: Int, id: Int): Boolean {
        val value = read(GET_PROFILE_PARAMETER + (profile shl 8) + (id shl 16), 0)
        check(value == 0 || value == 1) { "Invalid DAP feature state" }
        return value == 1
    }

    fun setFeature(profile: Int, id: Int, enabled: Boolean) {
        // The length counts the parameter ID and value, excluding the profile.
        write(SET_PROFILE_PARAMETER, 2, profile, id, if (enabled) 1 else 0)
    }

    fun readEq(): IntArray {
        val key = GET_PROFILE_PARAMETER +
            (GraphicEqualizer.CUSTOM_PROFILE shl 8) + (GEQ_BAND_GAINS shl 16)
        val count = GraphicEqualizer.frequencies.size
        // DAX3 needs two spare words in the destination, but writes gains at offset zero.
        val buffer = ByteBuffer.allocate((count + 2) * Int.SIZE_BYTES).order(ByteOrder.LITTLE_ENDIAN)
        val bytes = getParameter(key, buffer.array())
        check(bytes in (count * Int.SIZE_BYTES)..buffer.capacity()) { "Incomplete DAP equalizer response" }
        val gains = IntArray(count) { buffer.getInt() }
        check(GraphicEqualizer.valid(gains)) { "Invalid DAP equalizer gains" }
        return gains
    }

    fun writeEq(gains: IntArray) {
        require(GraphicEqualizer.valid(gains))
        write(
            SET_PROFILE_PARAMETER,
            gains.size + 1,
            GraphicEqualizer.CUSTOM_PROFILE,
            GEQ_BAND_GAINS,
            *gains,
        )
    }
}
