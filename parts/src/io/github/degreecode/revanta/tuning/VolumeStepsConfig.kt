// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.tuning

/** Settings.System keys read by AudioService at boot, independent of the APK package name. */
object VolumeStepsConfig {
    const val KEY_MUSIC = "j706f_vol_steps_music"
    const val KEY_ALARM = "j706f_vol_steps_alarm"
    const val KEY_RING = "j706f_vol_steps_ring"
    const val KEY_NOTIFICATION = "j706f_vol_steps_notification"
    const val KEY_VOICE_CALL = "j706f_vol_steps_voice_call"
    const val KEY_SYSTEM = "j706f_vol_steps_system"

    enum class Stream(val key: String, val defaultValue: Int, private val steps: IntArray) {
        MUSIC(KEY_MUSIC, 15, intArrayOf(15, 25, 30, 45, 60)),
        ALARM(KEY_ALARM, 7, intArrayOf(7, 15, 30)),
        RING(KEY_RING, 7, intArrayOf(7, 15, 30)),
        NOTIFICATION(KEY_NOTIFICATION, 7, intArrayOf(7, 15, 30)),
        VOICE_CALL(KEY_VOICE_CALL, 5, intArrayOf(5, 10, 15)),
        SYSTEM(KEY_SYSTEM, 7, intArrayOf(7, 15, 30));

        fun options(): IntArray = steps.copyOf()
        fun accepts(value: Int): Boolean = value in steps
        fun normalize(value: Int): Int = if (accepts(value)) value else defaultValue
        fun parse(raw: String?): Int = raw?.trim()?.toIntOrNull()?.let(::normalize) ?: defaultValue
        fun indexOf(value: Int): Int = steps.indexOf(normalize(value))
    }

    enum class Preset(private val steps: IntArray) {
        // Columns follow Stream declaration order.
        DEFAULT(intArrayOf(15, 7, 7, 7, 5, 7)),
        FINE_2X(intArrayOf(30, 15, 15, 15, 10, 15)),
        ULTRA_FINE(intArrayOf(60, 30, 30, 30, 15, 30));

        fun valueFor(stream: Stream): Int = stream.normalize(steps[stream.ordinal])
    }

    fun normalize(stream: Stream, value: Int): Int = stream.normalize(value)
    fun parse(stream: Stream, raw: String?): Int = stream.parse(raw)

    fun matchPreset(values: IntArray?): Preset? {
        require(values != null && values.size == Stream.entries.size) {
            "Expected one value per stream"
        }
        return Preset.entries.firstOrNull { preset ->
            Stream.entries.all { stream ->
                stream.normalize(values[stream.ordinal]) == preset.valueFor(stream)
            }
        }
    }
}
