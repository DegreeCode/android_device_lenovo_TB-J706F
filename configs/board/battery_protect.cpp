// SPDX-License-Identifier: Apache-2.0
#define LOG_TAG "J706F-BatteryProtect"

#include "battery_protect.h"

#include <android-base/unique_fd.h>
#include <fcntl.h>
#include <log/log.h>
#include <signal.h>
#include <sys/select.h>
#include <unistd.h>

#include <atomic>
#include <cerrno>
#include <charconv>
#include <system_error>

namespace {
constexpr char kPresent[] = "/sys/class/power_supply/bq27541-0/present";
constexpr char kCapacity[] = "/sys/class/power_supply/bq27541-0/capacity";
constexpr char kCharging[] = "/sys/class/power_supply/battery/charging_enabled";

static_assert(std::atomic<bool>::is_always_lock_free);
std::atomic<bool> stopRequested{false};

void requestStop(int) {
    stopRequested.store(true, std::memory_order_relaxed);
}

bool installStopHandlers(sigset_t* waitMask) {
    struct sigaction action {};
    action.sa_handler = requestStop;
    sigemptyset(&action.sa_mask);
    sigaddset(&action.sa_mask, SIGTERM);
    sigaddset(&action.sa_mask, SIGINT);
    // Deliver pending stops atomically at pselect, including any signal
    // received between sampling the switch and entering the wait.
    if (sigprocmask(SIG_BLOCK, &action.sa_mask, waitMask) != 0 ||
        sigaction(SIGTERM, &action, nullptr) != 0 || sigaction(SIGINT, &action, nullptr) != 0) {
        return false;
    }
    sigdelset(waitMask, SIGTERM);
    sigdelset(waitMask, SIGINT);
    return true;
}

int readValue(const char* path) {
    android::base::unique_fd fd(open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW));
    if (fd < 0) return -1;
    char text[16];
    const ssize_t size = TEMP_FAILURE_RETRY(read(fd, text, sizeof(text)));
    if (size <= 0 || size == sizeof(text)) return -1;
    const char* end = text + size;
    if (end[-1] == '\n') --end;
    int value;
    auto result = std::from_chars(text, end, value);
    return result.ec == std::errc{} && result.ptr == end ? value : -1;
}

bool requestCharging(bool enable) {
    // SMB5 changes only USER_VOTER and checks thermal safety on resume.
    android::base::unique_fd fd(open(kCharging, O_WRONLY | O_CLOEXEC | O_NOFOLLOW));
    return fd >= 0 && TEMP_FAILURE_RETRY(write(fd, enable ? "1" : "0", 1)) == 1;
}
}  // namespace

int main() {
    sigset_t waitMask;
    if (!installStopHandlers(&waitMask)) {
        ALOGE("Cannot install battery protection stop handlers");
        return 1;
    }
    while (!stopRequested.load(std::memory_order_relaxed)) {
        const int capacity = readValue(kPresent) == 1 ? readValue(kCapacity) : -1;
        // Read the effective switch each time. A temporary thermal veto must
        // never turn into a persistent user vote in the hysteresis band.
        const int charging = readValue(kCharging);
        const bool next = nextChargingEnabled(true, capacity, charging != 0);
        if (charging != next && !requestCharging(next)) {
            ALOGW("Charging request declined, retrying on next sample");
        }
        const timespec interval{30, 0};
        if (pselect(0, nullptr, nullptr, nullptr, &interval, &waitMask) < 0 && errno != EINTR) {
            ALOGE("Battery protection wait failed");
            break;
        }
    }

    // Retry transient SMB5 sampling failures within init's gentle_kill window.
    for (int attempt = 0; attempt < 5; ++attempt) {
        if (attempt) usleep(20000);
        if (requestCharging(true)) return 0;
    }
    ALOGW("Charging restoration declined, leaving the final request to init");
    return 1;
}
