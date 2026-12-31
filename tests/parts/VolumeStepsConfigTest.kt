// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.tuning

import io.github.degreecode.revanta.tuning.VolumeStepsConfig.Preset
import io.github.degreecode.revanta.tuning.VolumeStepsConfig.Stream

object VolumeStepsConfigTest {
    @JvmStatic
    fun main(args: Array<String>) {
        val expectedKeys = listOf(
            "j706f_vol_steps_music",
            "j706f_vol_steps_alarm",
            "j706f_vol_steps_ring",
            "j706f_vol_steps_notification",
            "j706f_vol_steps_voice_call",
            "j706f_vol_steps_system"
        )
        check(Stream.entries.map { it.key } == expectedKeys)
        check(Stream.MUSIC.defaultValue == 15)
        check(Stream.MUSIC.options().contentEquals(intArrayOf(15, 25, 30, 45, 60)))
        for (stream in listOf(Stream.ALARM, Stream.RING, Stream.NOTIFICATION, Stream.SYSTEM)) {
            check(stream.defaultValue == 7)
            check(stream.options().contentEquals(intArrayOf(7, 15, 30)))
        }
        check(Stream.VOICE_CALL.defaultValue == 5)
        check(Stream.VOICE_CALL.options().contentEquals(intArrayOf(5, 10, 15)))

        for (stream in Stream.entries) {
            for ((index, option) in stream.options().withIndex()) {
                check(stream.accepts(option))
                check(stream.normalize(option) == option)
                check(stream.parse(option.toString()) == option)
                check(stream.parse(" $option ") == option)
                check(stream.indexOf(option) == index)
            }
            check(stream.normalize(-1) == stream.defaultValue)
            check(stream.normalize(999) == stream.defaultValue)
            check(stream.indexOf(999) == stream.indexOf(stream.defaultValue))
            for (bad in listOf(null, "", "bad", "2147483648", "2")) {
                check(stream.parse(bad) == stream.defaultValue)
            }
            check(VolumeStepsConfig.normalize(stream, 999) == stream.defaultValue)
            check(VolumeStepsConfig.parse(stream, "2") == stream.defaultValue)
            stream.options()[0] = -7
            check(stream.options()[0] != -7)
        }

        val presets = mapOf(
            Preset.DEFAULT to intArrayOf(15, 7, 7, 7, 5, 7),
            Preset.FINE_2X to intArrayOf(30, 15, 15, 15, 10, 15),
            Preset.ULTRA_FINE to intArrayOf(60, 30, 30, 30, 15, 30)
        )
        check(Preset.entries.toList() == presets.keys.toList())
        for ((preset, values) in presets) {
            for (stream in Stream.entries) {
                val value = preset.valueFor(stream)
                check(stream.accepts(value) && value == values[stream.ordinal])
            }
            check(VolumeStepsConfig.matchPreset(values) == preset)
        }
        val mixed = Stream.entries.map { it.defaultValue }.toIntArray()
        mixed[Stream.MUSIC.ordinal] = 25
        check(VolumeStepsConfig.matchPreset(mixed) == null)
        mixed[Stream.MUSIC.ordinal] = -1
        check(VolumeStepsConfig.matchPreset(mixed) == Preset.DEFAULT)
        for (invalid in listOf(null, IntArray(1), IntArray(7))) {
            val error = runCatching { VolumeStepsConfig.matchPreset(invalid) }.exceptionOrNull()
            check(error is IllegalArgumentException)
        }
    }
}
