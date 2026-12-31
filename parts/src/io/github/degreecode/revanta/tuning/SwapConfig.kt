// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.tuning

import java.nio.file.Files
import java.nio.file.Paths
import java.util.Locale

/** Keep these choices in the same order as ram_options and the boot-time ZRAM selectors. */
object SwapConfig {
    const val PROPERTY = "persist.sys.j706f.zram_gb"
    const val DEFAULT_GB = 6
    private val sizes = intArrayOf(0, 2, 3, 4, 6, 12)
    val SIZES_GB: IntArray get() = sizes.copyOf()

    data class MemInfo(val swapTotalKb: Long, val swapFreeKb: Long) {
        init {
            require(swapFreeKb in 0L..swapTotalKb) { "Invalid swap entries" }
        }

        fun swapUsedKb(): Long = swapTotalKb - swapFreeKb
        fun swapEnabled(): Boolean = swapTotalKb > 0
    }

    fun parseMeminfo(text: String?): MemInfo {
        requireNotNull(text) { "Missing meminfo text" }
        var total = -1L
        var free = -1L
        for (raw in text.lineSequence()) {
            val line = raw.trim()
            when {
                line.startsWith("SwapTotal:") -> total = parseKbValue(line)
                line.startsWith("SwapFree:") -> free = parseKbValue(line)
            }
        }
        require(total >= 0 && free >= 0) { "Missing swap fields" }
        return MemInfo(total, free)
    }

    private fun parseKbValue(line: String): Long {
        val token = line.substringAfter(':').trimStart().takeWhile { !it.isWhitespace() }
        val value = requireNotNull(token.toLongOrNull()) { "Invalid swap value" }
        require(value >= 0) { "Negative swap value" }
        return value
    }

    fun readMeminfo(): MemInfo =
        parseMeminfo(String(Files.readAllBytes(Paths.get("/proc/meminfo")), Charsets.UTF_8))

    fun isSupported(gb: Int): Boolean = gb in sizes

    fun normalizeSelection(value: String?): Int =
        value?.trim()?.toIntOrNull()?.takeIf(::isSupported) ?: DEFAULT_GB

    fun toPropertyValue(gb: Int): String {
        require(isSupported(gb)) { "Unsupported ZRAM size: $gb" }
        return gb.toString()
    }

    fun formatKb(kb: Long): String {
        if (kb <= 0) return "0 MB"
        val mb = kb / 1024.0
        return if (mb >= 1024.0) {
            String.format(Locale.ROOT, "%.1f GB", mb / 1024.0)
        } else {
            String.format(Locale.ROOT, "%.0f MB", mb)
        }
    }
}
