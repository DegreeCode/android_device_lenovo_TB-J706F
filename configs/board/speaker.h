// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdint.h>
#include <stddef.h>

// ROW stores one little-endian uint32 per byte of the DSP big-endian word.
static inline bool row_calibration(const uint32_t input[4], uint8_t out[4]) {
    for (size_t i = 0; i < 4; i++) {
        if (input[i] > 255) return false;
    }
    uint32_t r = (input[2] << 8) | input[3];
    if (input[0] || input[1] || r < 0x1fb1 || r > 0x2c40) return false;
    for (size_t i = 0; i < 4; i++) out[i] = input[i];
    return true;
}
