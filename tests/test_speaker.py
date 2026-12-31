# SPDX-License-Identifier: Apache-2.0
"""Exercise the j706f-speaker mixer setup against mock tinyalsa controls."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "configs/board"


class SpeakerRouting(unittest.TestCase):
    def test_stock_ch_bal_without_asprx_slot_flip(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "tinyalsa").mkdir()
            (folder / "log").mkdir()
            (folder / "tinyalsa/asoundlib.h").write_text(r"""
#pragma once
#include <stddef.h>
#include <stdint.h>
#define MIXER_CTL_TYPE_BYTE 0
struct mixer;
struct mixer_ctl;
struct mixer *mixer_open(unsigned int card);
int mixer_close(struct mixer *mixer);
struct mixer_ctl *mixer_get_ctl_by_name(struct mixer *mixer, const char *name);
int mixer_ctl_get_type(struct mixer_ctl *ctl);
unsigned int mixer_ctl_get_num_values(struct mixer_ctl *ctl);
int mixer_ctl_set_value(struct mixer_ctl *ctl, unsigned int id, int value);
int mixer_ctl_get_value(struct mixer_ctl *ctl, unsigned int id);
int mixer_ctl_set_array(struct mixer_ctl *ctl, const void *values, size_t count);
int mixer_ctl_get_array(struct mixer_ctl *ctl, void *values, size_t count);
""")
            (folder / "log/log.h").write_text(
                "#pragma once\n"
                "#define ALOGE(...) ((void)0)\n"
                "#define ALOGI(...) ((void)0)\n"
                "#define ALOGW(...) ((void)0)\n")
            binary = folder / "speaker"
            source = r"""
#include <cassert>
#include <cstdio>
#include <cstring>
#include <cstdint>

#define main j706f_speaker_entry
#include "speaker.cpp"
#undef main

struct mixer { int unused; };
struct mixer_ctl {
    int channel;
    int slot;
    uint8_t array[4];
    int set_value_calls;
    int set_array_calls;
};

static mixer_ctl cal[4], bal[4], rx1[4], rx2[4];
static mixer_ctl *read_error, *write_error, *lost_write;
static bool bad_pair, finish_rotation;
static int reads;

static void route(int mask) {
    for (int i = 0; i < 4; ++i) {
        memset(bal[i].array, 0, sizeof(bal[i].array));
        if (mask & (1 << i)) bal[i].array[1] = 0x40;
    }
}

static void expect_route(int mask) {
    for (int i = 0; i < 4; ++i) {
        const uint8_t word[4] = {0, static_cast<uint8_t>(mask & (1 << i) ? 0x40 : 0), 0, 0};
        assert(memcmp(bal[i].array, word, 4) == 0);
        assert(rx1[i].slot == 0 && rx2[i].slot == 1);
        assert(rx2[i].set_value_calls == 0);
    }
}

struct mixer *mixer_open(unsigned int) { return nullptr; }
int mixer_close(struct mixer *) { return 0; }
int mixer_ctl_get_type(struct mixer_ctl *) { return MIXER_CTL_TYPE_BYTE; }
unsigned int mixer_ctl_get_num_values(struct mixer_ctl *) { return 4; }

struct mixer_ctl *mixer_get_ctl_by_name(struct mixer *, const char *name) {
    for (int i = 0; i < 4; i++) {
        char expected[64];
        snprintf(expected, sizeof(expected),
                 "SPK%d DSP1X protection cd CAL_R", i + 1);
        if (!strcmp(name, expected)) return &cal[i];
        snprintf(expected, sizeof(expected),
                 "SPK%d DSP1X protection cd CH_BAL", i + 1);
        if (!strcmp(name, expected)) return &bal[i];
        snprintf(expected, sizeof(expected),
                 "SPK%d ASPRX1 Slot Position", i + 1);
        if (!strcmp(name, expected)) return &rx1[i];
        snprintf(expected, sizeof(expected),
                 "SPK%d ASPRX2 Slot Position", i + 1);
        if (!strcmp(name, expected)) return &rx2[i];
    }
    return nullptr;
}

int mixer_ctl_set_value(struct mixer_ctl *ctl, unsigned int, int value) {
    assert(ctl == &rx1[ctl->channel - 1] && value == 0);
    ctl->slot = value;
    rx2[ctl->channel - 1].slot = bad_pair ? 0 : 1;
    ctl->set_value_calls++;
    return 0;
}

int mixer_ctl_get_value(struct mixer_ctl *ctl, unsigned int) {
    return ctl->slot;
}

int mixer_ctl_set_array(struct mixer_ctl *ctl, const void *values, size_t count) {
    if (count != 4 || ctl == write_error) return -1;
    if (ctl == lost_write) return 0;
    memcpy(ctl->array, values, count);
    ctl->set_array_calls++;
    return 0;
}

int mixer_ctl_get_array(struct mixer_ctl *ctl, void *values, size_t count) {
    if (count != 4 || ctl == read_error) return -1;
    if (finish_rotation && ++reads == 5) route(0x09);
    memcpy(values, ctl->array, count);
    return 0;
}

int main() {
    struct mixer card;
    for (int i = 0; i < 4; i++) {
        cal[i] = {i + 1, 0, {}, 0, 0};
        bal[i] = {i + 1, 0, {}, 0, 0};
        rx1[i] = {i + 1, 99, {}, 0, 0};
        rx2[i] = {i + 1, 99, {}, 0, 0};
    }
    uint8_t values[4][4] = {
        {0, 0, 0x1f, 0xb1}, {0, 0, 0x20, 0x00},
        {0, 0, 0x25, 0x80}, {0, 0, 0x2c, 0x40},
    };
    assert(load(&card, values));
    expect_route(0x05);
    for (int i = 0; i < 4; i++) {
        assert(rx1[i].set_value_calls == 1);
        assert(bal[i].set_array_calls == 1);
        assert(cal[i].set_array_calls == 1);
        assert(memcmp(cal[i].array, values[i], 4) == 0);
    }

    // Boot-completed reruns must preserve 90 (SPK1/4 right) and 270 (SPK2/3 right).
    const int rotations[] = {0x05, 0x09, 0x0a, 0x06};
    for (int mask : rotations) {
        route(mask);
        assert(load(&card, values));
        expect_route(mask);
        for (const auto& ctl : bal) assert(ctl.set_array_calls == 1);
    }

    // A new HAL rotation completed between two snapshots. Retry without writing.
    route(0x01);
    finish_rotation = true;
    assert(!load(&card, values));
    finish_rotation = false;
    assert(load(&card, values));
    expect_route(0x09);
    for (const auto& ctl : bal) assert(ctl.set_array_calls == 1);

    // Do not submit calibration after an uncertain read or a bad slot pair.
    read_error = &bal[1];
    assert(!load(&card, values));
    read_error = nullptr;
    bad_pair = true;
    assert(!load(&card, values));
    bad_pair = false;
    for (const auto& ctl : cal) assert(ctl.set_array_calls == 6);
    assert(load(&card, values));
    expect_route(0x09);

    // A failed third write leaves SPK1 as the only right channel.
    route(0);
    write_error = &bal[2];
    assert(!load(&card, values));
    write_error = nullptr;
    expect_route(0x01);
    assert(load(&card, values));
    expect_route(0x05);

    // Read back the last word too, even after a successful write return.
    route(0x0d);
    lost_write = &bal[3];
    assert(!load(&card, values));
    lost_write = nullptr;
    assert(load(&card, values));
    expect_route(0x05);

    // A two-and-two split across diagonals is not a valid rotation.
    route(0x03);
    assert(load(&card, values));
    expect_route(0x05);

    // A non-endpoint word invalidates an otherwise valid route.
    route(0x06);
    bal[1].array[3] = 1;
    assert(load(&card, values));
    expect_route(0x05);
    for (int i = 0; i < 4; i++) {
        assert(memcmp(cal[i].array, values[i], 4) == 0);
    }
    return 0;
}
"""
            subprocess.run(
                ["c++", "-std=c++17", "-Wall", "-Werror", "-I", tmp, "-I", str(BOARD),
                 "-x", "c++", "-", "-o", str(binary)],
                input=source, text=True, check=True)
            subprocess.run([binary], check=True)


if __name__ == "__main__":
    unittest.main()
