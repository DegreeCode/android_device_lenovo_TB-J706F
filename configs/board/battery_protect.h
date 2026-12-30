// SPDX-License-Identifier: Apache-2.0
#pragma once

constexpr bool nextChargingEnabled(bool enabled, int capacity, bool currentlyCharging) {
    // An unavailable or implausible gauge must never latch a charging stop.
    if (!enabled || capacity < 0 || capacity > 100) return true;
    if (capacity >= 60) return false;
    if (capacity <= 40) return true;
    return currentlyCharging;
}
