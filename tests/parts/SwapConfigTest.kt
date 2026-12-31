// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.tuning

object SwapConfigTest {
    private fun expectFailure(call: () -> Unit) {
        check(runCatching(call).exceptionOrNull() is IllegalArgumentException)
    }

    @JvmStatic
    fun main(args: Array<String>) {
        val active = SwapConfig.parseMeminfo(
            """
            MemTotal: 5792000 kB
            SwapCached: 1024 kB
            SwapTotal: 3145728 kB
            SwapFree: 2097152 kB
            """.trimIndent()
        )
        check(active.swapTotalKb == 3145728L && active.swapFreeKb == 2097152L)
        check(active.swapUsedKb() == 1048576L && active.swapEnabled())

        val off = SwapConfig.parseMeminfo("SwapTotal:       0 kB\nSwapFree:        0 kB\n")
        check(off.swapTotalKb == 0L && off.swapFreeKb == 0L && !off.swapEnabled())

        val fullSize = SwapConfig.parseMeminfo(" SwapFree:\t2097152 kB\r\nSwapTotal: 12582912 kB")
        check(SwapConfig.formatKb(fullSize.swapTotalKb) == "12.0 GB")
        check(SwapConfig.formatKb(fullSize.swapUsedKb()) == "10.0 GB")

        for (invalid in listOf(
            null,
            "MemTotal: 1 kB\n",
            "SwapTotal: 100 kB\nSwapFree: 200 kB\n",
            "SwapTotal: -1 kB\nSwapFree: 0 kB\n",
            "SwapTotal: 0 kB\nSwapFree: -1 kB\n",
            "SwapTotal: bad kB\nSwapFree: 0 kB\n",
            "SwapTotal: kB\nSwapFree: 0 kB\n",
            "SwapTotal: 9223372036854775808 kB\nSwapFree: 0 kB",
            "SwapTotal: 10 kB\nSwapFree: \n"
        )) {
            expectFailure { SwapConfig.parseMeminfo(invalid) }
        }
        expectFailure { SwapConfig.MemInfo(-1, 0) }

        check(SwapConfig.PROPERTY == "persist.sys.j706f.zram_gb")
        check(SwapConfig.DEFAULT_GB == 6)
        val choices = intArrayOf(0, 2, 3, 4, 6, 12)
        check(SwapConfig.SIZES_GB.contentEquals(choices))
        SwapConfig.SIZES_GB[0] = -1
        check(SwapConfig.SIZES_GB.contentEquals(choices))
        for (gb in choices) {
            check(SwapConfig.isSupported(gb))
            check(SwapConfig.toPropertyValue(gb) == gb.toString())
            check(SwapConfig.normalizeSelection(gb.toString()) == gb)
        }
        for (gb in intArrayOf(-1, 1, 5, 8, 13)) {
            check(!SwapConfig.isSupported(gb))
            expectFailure { SwapConfig.toPropertyValue(gb) }
        }
        for (invalid in listOf(null, "", "  ", "1", "oops", "2147483648")) {
            check(SwapConfig.normalizeSelection(invalid) == 6)
        }
        check(SwapConfig.normalizeSelection(" 2 ") == 2)
        check(SwapConfig.formatKb(0) == "0 MB")
        check(SwapConfig.formatKb(-1) == "0 MB")
        check(SwapConfig.formatKb(512) == "1 MB")
        check(SwapConfig.formatKb(2097152L) == "2.0 GB")
        check(SwapConfig.formatKb(3145728L) == "3.0 GB")
    }
}
