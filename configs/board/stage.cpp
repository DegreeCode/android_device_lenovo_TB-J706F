// SPDX-License-Identifier: Apache-2.0
#define LOG_TAG "J706F-Stage"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/magic.h>
#include <linux/fscrypt.h>
#include <sys/ioctl.h>
#include <log/log.h>
#include <string.h>
#include <stdio.h>
#include <linux/fs.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/system_properties.h>
#include <unistd.h>

#include <android-base/unique_fd.h>

using android::base::unique_fd;

static constexpr int kRead = O_RDONLY | O_CLOEXEC | O_NOFOLLOW;
static constexpr int kDir = kRead | O_DIRECTORY;

// Both factory sources are read-only. Only the sensor cache can survive reboot.
static bool copyFile(int in, int outDir, const char* name, size_t length) {
    unique_fd out(openat(outDir, name, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600));
    if (out < 0) return false;
    char buf[16384];
    while (length) {
        size_t n = length < sizeof(buf) ? length : sizeof(buf);
        auto bytes = TEMP_FAILURE_RETRY(read(in, buf, n));
        if (bytes <= 0 || TEMP_FAILURE_RETRY(write(out, buf, bytes)) != bytes) return false;
        length -= bytes;
    }
    return TEMP_FAILURE_RETRY(read(in, buf, 1)) == 0 && fsync(out) == 0;
}

#ifdef J706F_RADIO
#include "delta.h"
#include <initializer_list>
static bool radioFiles(int target, bool measure) {
    const char* names[] = {"modemst1", "modemst2", "fsg", "fsc"};
    unique_fd dir(open("/dev/block/platform/soc/1d84000.ufshc/by-name", O_PATH | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
    if (dir < 0) return false;
    for (auto name : names) {
        // Only the trusted ueventd partition links can be followed.
        unique_fd in(openat(dir, name, O_RDONLY | O_CLOEXEC));
        const off_t bytes = !strcmp(name, "fsc") ? 131072 : 2097152;
        struct stat st;
        if (in < 0 || fstat(in, &st) || !S_ISBLK(st.st_mode) ||
            lseek(in, 0, SEEK_END) != bytes || lseek(in, 0, SEEK_SET) != 0) return false;
        if (measure) {
            unique_fd ram(openat(target, name, kRead));
            size_t changed = 0, sectors = 0;
            if (ram < 0 || !measureDelta(in, ram, bytes, &changed, &sectors)) {
                ALOGW("delta %s unstable or unavailable", name);
            } else {
                ALOGI("delta %s bytes=%zu sectors=%zu", name, changed, sectors);
            }
        } else if (!copyFile(in, target, name, bytes)) {
            return false;
        }
    }
    return true;
}
static bool stage(int target) { return radioFiles(target, false); }
static constexpr char kTarget[] = "/dev/j706f-rmt";
static constexpr char kProperty[] = "vendor.j706f.radio.staged";
#else
static bool cloneRegistry(int from, int to, int depth, size_t& budget, int& count) {
    if (depth > 3) return false;
    // fdopendir takes ownership immediately under Bionic fdsan.
    int fd = fcntl(from, F_DUPFD_CLOEXEC, 0);
    if (fd < 0) return false;
    DIR* d = fdopendir(fd);
    if (!d) {
        close(fd);
        return false;
    }
    bool ok = false;
    while (true) {
        errno = 0;
        auto e = readdir(d);
        if (!e) { ok = errno == 0; break; }
        const char* name = e->d_name;
        if (!strcmp(name, ".") || !strcmp(name, "..")) continue;
        struct stat st;
        if (--count < 0 || fstatat(from, name, &st, AT_SYMLINK_NOFOLLOW)) break;
        if (S_ISDIR(st.st_mode)) {
            if (to >= 0 && mkdirat(to, name, 0700)) break;
            unique_fd src(openat(from, name, kDir)), dst(to < 0 ? -1 : openat(to, name, kDir));
            if (src < 0 || (to >= 0 && dst < 0) || !cloneRegistry(src, dst, depth + 1, budget, count)) break;
        } else {
            if (!S_ISREG(st.st_mode) || st.st_size < 0 || (size_t)st.st_size > budget) break;
            unique_fd in(openat(from, name, kRead));
            if (in < 0 || st.st_nlink != 1 || (to >= 0 && !copyFile(in, to, name, st.st_size))) break;
            budget -= st.st_size;
        }
    }
    closedir(d);
    return ok && (to < 0 || fsync(to) == 0);
}

static bool stage(int target) {
    unique_fd src(open("/mnt/vendor/persist/sensors/registry", kDir));
    int count = 2048;
    size_t budget = 8 * 1024 * 1024;
    if (src < 0 || !cloneRegistry(src, target, 0, budget, count)) return false;
    unique_fd registry(openat(target, "registry", kDir));
    return registry >= 0;
}
// A different on-disk format must use a new generation. Never merge
// untrusted paths or partially seeded files into an existing registry.
static bool validStore(int fd) {
    if (fd < 0) return false;
    unique_fd registry(openat(fd, "registry", kDir));
    int count = 2048;
    size_t budget = 8 * 1024 * 1024;
    return registry >= 0 && cloneRegistry(fd, -1, 0, budget, count) &&
           budget < 8 * 1024 * 1024;
}

static bool persistent() {
    unique_fd parent(open("/data/vendor/j706f-sensors", kDir));
    struct stat st{};
    struct statfs fs{};
    fscrypt_get_policy_ex_arg policy{};
    policy.policy_size = sizeof(policy.policy);
    if (parent < 0 || fstat(parent, &st) || st.st_uid != getuid() || (st.st_mode & 077) ||
        fstatfs(parent, &fs) || fs.f_type != F2FS_SUPER_MAGIC ||
        ioctl(parent, FS_IOC_GET_ENCRYPTION_POLICY_EX, &policy)) {
        ALOGW("Encrypted sensor storage unavailable (%d)", errno);
        return false;
    }
    constexpr char live[] = "registry-s630601-v1";
    unique_fd existing(openat(parent, live, kDir));
    if (existing >= 0) {
        if (!validStore(existing)) return false;
        ALOGI("Reusing encrypted sensor registry");
        return true;
    }
    if (errno != ENOENT) return false;
    char tmp[64];
    snprintf(tmp, sizeof(tmp), ".seed-%d", getpid());
    if (mkdirat(parent, tmp, 0700)) return false;
    unique_fd dest(openat(parent, tmp, kDir));
    if (dest < 0 || !stage(dest) || !validStore(dest) ||
        renameat2(parent, tmp, parent, live, RENAME_NOREPLACE) || fsync(parent)) return false;
    ALOGI("Seeded encrypted sensor registry");
    return true;
}

static constexpr char kTarget[] = "/dev/j706f-registry";
static constexpr char kProperty[] = "vendor.j706f.registry.staged";
#endif

#ifdef J706F_RADIO
int main(int argc, char** argv) {
    if (argc == 2 && !strcmp(argv[1], "--measure")) {
        unique_fd dir(open(kTarget, kDir));
        struct statfs fs;
        if (dir < 0 || fstatfs(dir, &fs) || fs.f_type != TMPFS_MAGIC) return 1;
        for (unsigned delay : {0u, 30u, 90u, 180u}) {
            sleep(delay);
            if (!radioFiles(dir, true)) return 1;
        }
        return 0;
    }
    if (argc != 1) return 1;
#else
int main() {
    if (persistent()) return __system_property_set(kProperty, "disk") ? 1 : 0;
    ALOGW("Using temporary sensor registry");
#endif
    unique_fd target(open(kTarget, kDir));
    struct statfs fs;
    if (target < 0 || fstatfs(target, &fs) || fs.f_type != TMPFS_MAGIC ||
        !stage(target) || __system_property_set(kProperty, "1")) {
        ALOGE("%s not ready (%d)", kTarget, errno);
        return 1;
    }
    ALOGI("%s ready in RAM", kTarget);
    return 0;
}
