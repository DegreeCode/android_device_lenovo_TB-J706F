// SPDX-License-Identifier: Apache-2.0
#ifndef J706F_DELTA_H
#define J706F_DELTA_H

#include <cerrno>
#include <cstddef>
#include <cstring>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

namespace j706f_delta_detail {

constexpr size_t kSector = 512;
constexpr size_t kMaxBytes = 2u * 1024u * 1024u;

inline bool preadFull(int fd, void* dst, size_t len, off_t offset) {
    char* out = static_cast<char*>(dst);
    size_t done = 0;
    while (done < len) {
        const ssize_t got = pread(fd, out + done, len - done,
                                  offset + static_cast<off_t>(done));
        if (got < 0) {
            if (errno == EINTR) continue;
            return false;
        }
        if (got == 0) return false;
        done += static_cast<size_t>(got);
    }
    return true;
}

inline bool sameVersion(const struct stat& a, const struct stat& b) {
    if (a.st_dev != b.st_dev || a.st_ino != b.st_ino ||
        a.st_mode != b.st_mode || a.st_size != b.st_size ||
        a.st_mtime != b.st_mtime || a.st_ctime != b.st_ctime) {
        return false;
    }
#if defined(__linux__) || defined(__ANDROID__)
    if (a.st_mtim.tv_sec != b.st_mtim.tv_sec ||
        a.st_mtim.tv_nsec != b.st_mtim.tv_nsec ||
        a.st_ctim.tv_sec != b.st_ctim.tv_sec ||
        a.st_ctim.tv_nsec != b.st_ctim.tv_nsec) {
        return false;
    }
#endif
    return true;
}

}  // namespace j706f_delta_detail

inline static bool measureDelta(int original, int current, size_t bytes,
                                size_t* changedBytes, size_t* changedSectors) {
    using namespace j706f_delta_detail;

    if (!changedBytes || !changedSectors) return false;
    *changedBytes = 0;
    *changedSectors = 0;
    if (bytes == 0 || bytes % kSector != 0 || bytes > kMaxBytes) return false;

    struct stat currentBefore;
    if (fstat(current, &currentBefore) != 0 ||
        !S_ISREG(currentBefore.st_mode) || currentBefore.st_size < 0 ||
        static_cast<size_t>(currentBefore.st_size) != bytes) {
        return false;
    }

    struct stat originalStat;
    if (fstat(original, &originalStat) != 0 ||
        (!S_ISREG(originalStat.st_mode) && !S_ISBLK(originalStat.st_mode))) {
        return false;
    }
    if (S_ISREG(originalStat.st_mode) &&
        (originalStat.st_size < 0 ||
         static_cast<size_t>(originalStat.st_size) < bytes)) {
        return false;
    }

    unsigned char originalBuf[kSector];
    unsigned char currentFirst[kSector];
    unsigned char currentSecond[kSector];
    size_t changed = 0;
    size_t sectors = 0;
    const off_t limit = static_cast<off_t>(bytes);
    for (off_t offset = 0; offset < limit;
         offset += static_cast<off_t>(kSector)) {
        if (!preadFull(original, originalBuf, kSector, offset) ||
            !preadFull(current, currentFirst, kSector, offset) ||
            !preadFull(current, currentSecond, kSector, offset) ||
            std::memcmp(currentFirst, currentSecond, kSector) != 0) {
            return false;
        }
        bool sectorChanged = false;
        for (size_t i = 0; i < kSector; ++i) {
            if (originalBuf[i] != currentFirst[i]) {
                ++changed;
                sectorChanged = true;
            }
        }
        if (sectorChanged) ++sectors;
    }

    struct stat currentAfter;
    if (fstat(current, &currentAfter) != 0 ||
        !sameVersion(currentBefore, currentAfter)) {
        return false;
    }
    *changedBytes = changed;
    *changedSectors = sectors;
    return true;
}

#endif  // J706F_DELTA_H
