// SPDX-License-Identifier: Apache-2.0
#define LOG_TAG "J706F-Speaker"
#include "speaker.h"

#include <errno.h>
#include <fcntl.h>
#include <log/log.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <tinyalsa/asoundlib.h>
#include <unistd.h>

static bool read_channel(int channel, uint8_t value[4]) {
    char path[64];
    snprintf(path, sizeof(path), "/mnt/vendor/persist/audio/spk%d_cal", channel);
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return false;
    uint32_t raw[4];
    struct stat st;
    bool ok = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_size == sizeof(raw) &&
              TEMP_FAILURE_RETRY(read(fd, raw, sizeof(raw))) == sizeof(raw) &&
              row_calibration(raw, value);
    close(fd);
    return ok;
}

// Only use the real board's CAL_R. The kernel owns DSP validation, the
// protection handshake and mute, and rejects late or conflicting writes.
static bool load(struct mixer* card, uint8_t values[4][4]) {
    struct mixer_ctl *ctl[4], *balance[4], *slot[4];
    // Stock ROW CS35L41 routing keeps ASPRX1 slot 0 (Left) and ASPRX2 slot 1
    // (Right) on all four amps. DSP1X CH_BAL selects DSP input 1 (ASPRX1) for
    // left and input 2 (ASPRX2) for right, so never flip the ASPRX slot here:
    // doing both double-swaps SPK1/SPK3 back to Left. Default landscape
    // rotation 0 (camera on top): SPK1/SPK3 right, SPK2/SPK4 left.
    for (int i = 0; i < 4; i++) {
        char name[64];
        snprintf(name, sizeof(name), "SPK%d DSP1X protection cd CAL_R", i + 1);
        ctl[i] = mixer_get_ctl_by_name(card, name);
        if (!ctl[i] || mixer_ctl_get_type(ctl[i]) != MIXER_CTL_TYPE_BYTE ||
            mixer_ctl_get_num_values(ctl[i]) != 4) return false;
        snprintf(name, sizeof(name), "SPK%d DSP1X protection cd CH_BAL", i + 1);
        balance[i] = mixer_get_ctl_by_name(card, name);
        if (!balance[i] || mixer_ctl_get_type(balance[i]) != MIXER_CTL_TYPE_BYTE ||
            mixer_ctl_get_num_values(balance[i]) != 4) return false;
        snprintf(name, sizeof(name), "SPK%d ASPRX1 Slot Position", i + 1);
        slot[i] = mixer_get_ctl_by_name(card, name);
        if (!slot[i]) return false;
    }
    bool ch_bal_set = false;
    for (int i = 0; i < 4; i++) {
        uint8_t cur[4] = {};
        if (mixer_ctl_get_array(balance[i], cur, 4) == 0 &&
            (cur[0] | cur[1] | cur[2] | cur[3]) != 0) {
            ch_bal_set = true;
        }
    }
    for (int i = 0; i < 4; i++) {
        int right = (i % 2 == 0);
        uint8_t bal[4] = {0, static_cast<uint8_t>(right ? 0x40 : 0), 0, 0};
        if (mixer_ctl_set_value(slot[i], 0, 0) < 0 ||
            mixer_ctl_get_value(slot[i], 0) != 0) return false;
        if (!ch_bal_set && mixer_ctl_set_array(balance[i], bal, 4)) return false;
    }
    for (int i = 0; i < 4; i++) {
        uint8_t check[4] = {};
        if (mixer_ctl_set_array(ctl[i], values[i], 4) ||
            mixer_ctl_get_array(ctl[i], check, 4) || memcmp(values[i], check, 4)) return false;
    }
    return true;
}

int main() {
    uint8_t values[4][4];
    for (int i = 0; i < 4; i++) {
        if (!read_channel(i + 1, values[i])) {
            ALOGE("Missing or invalid factory input for channel %d", i + 1);
            return 1;
        }
    }
    for (int attempt = 0; attempt < 40; attempt++) {
        struct mixer* card = mixer_open(0);
        if (card) {
            bool ok = load(card, values);
            mixer_close(card);
            if (ok) {
                ALOGI("Confirmed four protection controls");
                return 0;
            }
        }
        usleep(250000);
    }
    ALOGE("Protection controls unavailable or rejected");
    return 1;
}
