// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.dolby

object GraphicEqualizer {
    const val CUSTOM_PROFILE = 3

    // Match the DAX3 client convention. Only convert the band the user edits.
    const val UNITS_PER_DB = 10
    const val MAX_DB = 10
    private const val LIMIT = MAX_DB * UNITS_PER_DB

    // Center frequencies in Hz, in the order used by the stock DAX configuration.
    @JvmField
    val frequencies = listOf(
        47, 141, 234, 328, 469, 656, 844, 1031, 1313, 1688,
        2250, 3000, 3750, 4688, 5813, 7125, 9000, 11250, 13875, 19688,
    )

    fun valid(gains: IntArray): Boolean =
        gains.size == frequencies.size && gains.all { it in -LIMIT..LIMIT }

    fun withBand(gains: IntArray, index: Int, db: Int): IntArray {
        require(valid(gains))
        require(index in gains.indices && db in -MAX_DB..MAX_DB)
        return gains.copyOf().also { it[index] = db * UNITS_PER_DB }
    }

    // Store a complete verified curve as one preference. Reject partial snapshots.
    fun encode(gains: IntArray): String {
        require(valid(gains))
        return gains.joinToString(",")
    }

    fun decode(text: String?): IntArray? {
        val fields = text?.split(',') ?: return null
        if (fields.size != frequencies.size) return null
        val gains = IntArray(fields.size)
        for (i in fields.indices) gains[i] = fields[i].toIntOrNull() ?: return null
        return gains.takeIf(::valid)
    }
}
