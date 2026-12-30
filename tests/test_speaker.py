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

static mixer_ctl cal[4], bal[4], slot_ctl[4];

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
        if (!strcmp(name, expected)) return &slot_ctl[i];
    }
    return nullptr;
}

int mixer_ctl_set_value(struct mixer_ctl *ctl, unsigned int, int value) {
    ctl->slot = value;
    ctl->set_value_calls++;
    return 0;
}

int mixer_ctl_get_value(struct mixer_ctl *ctl, unsigned int) {
    return ctl->slot;
}

int mixer_ctl_set_array(struct mixer_ctl *ctl, const void *values, size_t count) {
    if (count != 4) return -1;
    memcpy(ctl->array, values, count);
    ctl->set_array_calls++;
    return 0;
}

int mixer_ctl_get_array(struct mixer_ctl *ctl, void *values, size_t count) {
    if (count != 4) return -1;
    memcpy(values, ctl->array, count);
    return 0;
}

int main() {
    struct mixer card;
    for (int i = 0; i < 4; i++) {
        cal[i] = {i + 1, 0, {}, 0, 0};
        bal[i] = {i + 1, 0, {}, 0, 0};
        slot_ctl[i] = {i + 1, 99, {}, 0, 0};
    }
    uint8_t values[4][4] = {
        {0, 0, 0x1f, 0xb1}, {0, 0, 0x20, 0x00},
        {0, 0, 0x25, 0x80}, {0, 0, 0x2c, 0x40},
    };
    assert(load(&card, values));
    for (int i = 0; i < 4; i++) {
        assert(slot_ctl[i].set_value_calls == 1);
        assert(slot_ctl[i].slot == 0);
        uint8_t expected[4] = {0, static_cast<uint8_t>(i % 2 == 0 ? 0x40 : 0), 0, 0};
        assert(bal[i].set_array_calls == 1);
        assert(memcmp(bal[i].array, expected, 4) == 0);
        assert(cal[i].set_array_calls == 1);
        assert(memcmp(cal[i].array, values[i], 4) == 0);
    }

    // Simulate boot_completed rerun after HAL already set rotation 90 (SPK2/3 right).
    uint8_t rot90[4][4] = {{0, 0, 0, 0}, {0, 0x40, 0, 0}, {0, 0x40, 0, 0}, {0, 0, 0, 0}};
    for (int i = 0; i < 4; i++) {
        memcpy(bal[i].array, rot90[i], 4);
    }
    assert(load(&card, values));
    for (int i = 0; i < 4; i++) {
        assert(slot_ctl[i].set_value_calls == 2);
        assert(slot_ctl[i].slot == 0);
        assert(bal[i].set_array_calls == 1);
        assert(memcmp(bal[i].array, rot90[i], 4) == 0);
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
