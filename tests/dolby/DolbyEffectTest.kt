// SPDX-License-Identifier: Apache-2.0
package io.github.degreecode.revanta.dolby

private fun expectFailure(action: () -> Unit) {
    try {
        action()
    } catch (expected: IllegalStateException) {
        return
    }
    error("Expected failed audio operation")
}

private fun expectInvalid(action: () -> Unit) {
    check(runCatching(action).exceptionOrNull() is IllegalArgumentException)
}

// Encode independent reference bytes instead of sharing the effect's ByteBuffer code.
private fun IntArray.wireBytes() =
    ByteArray(size * 4) { i -> (this[i / 4] ushr (8 * (i % 4))).toByte() }

private fun testCustomEq() {
    // Native band order of the ROW Custom GEQ preset.
    val hz = listOf(
        47, 141, 234, 328, 469, 656, 844, 1031, 1313, 1688,
        2250, 3000, 3750, 4688, 5813, 7125, 9000, 11250, 13875, 19688,
    )
    check(GraphicEqualizer.frequencies == hz && GraphicEqualizer.CUSTOM_PROFILE == 3)
    val maxDb = GraphicEqualizer.MAX_DB
    val scale = GraphicEqualizer.UNITS_PER_DB
    check(maxDb == 10 && scale == 10)
    val limit = maxDb * scale
    val effect = DolbyAudioEffect()
    // Include non-whole-dB native values to detect unrequested rounding on other bands.
    val original = IntArray(hz.size) { (it - 10).coerceIn(-limit, limit) }
    val saved = GraphicEqualizer.encode(original)
    check(GraphicEqualizer.decode(saved)?.contentEquals(original) == true)
    for (invalid in listOf(null, "", "1", "$saved,0", "bad," + saved.substringAfter(','))) {
        check(GraphicEqualizer.decode(invalid) == null)
    }
    for (bytes in listOf(80, 88)) {
        effect.eqResponse = original.wireBytes().copyOf(bytes)
        check(effect.readEq().contentEquals(original))
        check(effect.key == 0x016e0305 && effect.packet.contentEquals(ByteArray(88)))
    }
    val header = intArrayOf(0x01000000, 21, 3, 110)
    for (index in hz.indices) {
        for (db in -maxDb..maxDb) {
            val starting = original.copyOf()
            val changed = GraphicEqualizer.withBand(starting, index, db)
            val expected = original.copyOf().apply { this[index] = db * scale }
            check(starting.contentEquals(original) && changed.contentEquals(expected))
            effect.writeEq(changed)
            check(effect.key == 5 && effect.packet.contentEquals((header + expected).wireBytes()))
            check(effect.readEq().contentEquals(expected))
        }
    }

    // A successful SET status alone does not guarantee a route honored the edit.
    val flat = IntArray(hz.size)
    effect.ignoreEqWrite = true
    effect.writeEq(flat)
    check(!effect.readEq().contentEquals(flat))
    effect.ignoreEqWrite = false
    effect.writeEq(flat)
    check(effect.packet.contentEquals((header + flat).wireBytes()))
    check(effect.readEq().contentEquals(flat))

    val writes = effect.parameterWrites
    for (index in listOf(-1, hz.size)) {
        expectInvalid { GraphicEqualizer.withBand(original, index, 0) }
    }
    for (db in listOf(-maxDb - 1, maxDb + 1, Int.MIN_VALUE, Int.MAX_VALUE)) {
        expectInvalid { GraphicEqualizer.withBand(original, 0, db) }
    }
    for (count in listOf(0, 19, 21)) {
        expectInvalid { GraphicEqualizer.withBand(IntArray(count), 0, 0) }
        expectInvalid { effect.writeEq(IntArray(count)) }
    }
    for (bad in listOf(-limit - 1, limit + 1, Int.MIN_VALUE, Int.MAX_VALUE)) {
        val gains = original.copyOf().apply { this[lastIndex] = bad }
        check(GraphicEqualizer.decode(gains.joinToString(",")) == null)
        expectInvalid { effect.writeEq(gains) }
        effect.eqResponse = gains.wireBytes()
        expectFailure { effect.readEq() }
    }
    for (length in listOf(0, 4, 76, 79, 89)) {
        effect.eqResponse = ByteArray(length)
        expectFailure { effect.readEq() }
    }
    check(effect.parameterWrites == writes)
    effect.eqResponse = original.wireBytes()
    effect.status = -1
    expectFailure { effect.readEq() }
    expectFailure { effect.writeEq(flat) }
    effect.status = 0
    check(effect.readEq().contentEquals(original))
}

private fun testRestore() {
    for (requested in listOf(null, true, false)) {
        for (dms in listOf(true, false)) {
            for (engine in listOf(true, false)) {
                val dap = DolbyAudioEffect()
                dap.response[0] = if (dms) 1 else 0
                dap.enabled = engine
                check(dap.isActive() == (dms && engine))
                val target = requested ?: dms
                dap.reconcile(requested)
                check(dap.isActive() == target && dap.enabled == target)
                check(dap.parameterWrites == (if (target == dms) 0 else 1))
                val writes = dap.enableWrites
                dap.reconcile(requested)
                check(dap.enableWrites == writes)
            }
        }
    }

    val stale = DolbyAudioEffect()
    stale.response[0] = 1
    stale.ignoreEnable = true
    expectFailure { stale.reconcile(null) }
    check(!stale.isActive())
}

fun main() {
    testRestore()
    testCustomEq()
    val dap = DolbyAudioEffect()
    dap.setActive(true)
    check(dap.key == 5 && dap.enabled)
    check(dap.packet.contentEquals(byteArrayOf(0, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)))
    dap.response[0] = 1
    check(dap.isActive() && dap.key == 5)
    dap.setActive(false)
    check(!dap.enabled && dap.packet[8].toInt() == 0)

    check(DolbyAudioEffect.PROFILE_COUNT == 4)
    for (profile in 0 until DolbyAudioEffect.PROFILE_COUNT) {
        val index = profile.toByte()
        dap.select(profile)
        check(dap.key == 5)
        check(dap.packet.contentEquals(byteArrayOf(0, 0, 0, 10, 1, 0, 0, 0, index, 0, 0, 0)))
        dap.response[0] = index
        check(dap.profile() == profile && dap.key == 0x0a000005)
        check(dap.packet.contentEquals(byteArrayOf(0, 0, 0, 10, 0, 0, 0, 0, 0, 0, 0, 0)))
        dap.reset(profile)
        check(dap.key == 5)
        check(dap.packet.contentEquals(byteArrayOf(0, 0, 0, 12, 1, 0, 0, 0, index, 0, 0, 0)))
        for (id in listOf(101, 102, 103, 105, 111)) {
            for (flag in 0..1) {
                dap.setFeature(profile, id, flag == 1)
                check(dap.key == 5)
                check(dap.packet.contentEquals(byteArrayOf(
                    0, 0, 0, 1, 2, 0, 0, 0, index, 0, 0, 0,
                    id.toByte(), 0, 0, 0, flag.toByte(), 0, 0, 0,
                )))
                dap.response[0] = flag.toByte()
                check(dap.feature(profile, id) == (flag == 1))
                check(dap.key == (0x01000005 or (profile shl 8) or (id shl 16)))
                check(dap.packet.contentEquals(ByteArray(12)))
            }
            // Invalid replies must not masquerade as a disabled control.
            dap.response[0] = 2
            expectFailure { dap.feature(profile, id) }
        }
    }

    dap.response[0] = 4
    expectFailure { dap.profile() }
    dap.response = ByteArray(3)
    expectFailure { dap.isActive() }
    expectFailure { dap.feature(3, 101) }
    dap.status = -1
    expectFailure { dap.setActive(true) }
    check(!dap.enabled)
}
