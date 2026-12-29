// SPDX-License-Identifier: Apache-2.0
#define LOG_TAG "J706F-Stage"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/magic.h>
#include <log/log.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/system_properties.h>
#include <unistd.h>

#include <android-base/unique_fd.h>

using android::base::unique_fd;

static constexpr int kRead = O_RDONLY | O_CLOEXEC | O_NOFOLLOW;
static constexpr int kDir = kRead | O_DIRECTORY;

// Files never leave tmpfs. No source descriptor is opened for writing.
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
    return TEMP_FAILURE_RETRY(read(in, buf, 1)) == 0;
}

#ifdef J706F_RADIO
static bool stage(int target) {
    const char* names[] = {"modemst1", "modemst2", "fsg", "fsc"};
    unique_fd dir(open("/dev/block/platform/soc/1d84000.ufshc/by-name", O_PATH | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
    if (dir < 0) return false;
    for (auto name : names) {
        // Only the trusted ueventd partition links can be followed.
        unique_fd in(openat(dir, name, O_RDONLY | O_CLOEXEC));
        const off_t bytes = !strcmp(name, "fsc") ? 131072 : 2097152;
        struct stat st;
        if (in < 0 || fstat(in, &st) || !S_ISBLK(st.st_mode) ||
            lseek(in, 0, SEEK_END) != bytes || lseek(in, 0, SEEK_SET) != 0 ||
            !copyFile(in, target, name, bytes)) return false;
    }
    return true;
}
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
            if (mkdirat(to, name, 0700)) break;
            unique_fd src(openat(from, name, kDir)), dst(openat(to, name, kDir));
            if (src < 0 || dst < 0 || !cloneRegistry(src, dst, depth + 1, budget, count)) break;
        } else {
            if (!S_ISREG(st.st_mode) || st.st_size < 0 || (size_t)st.st_size > budget) break;
            unique_fd in(openat(from, name, kRead));
            if (in < 0 || !copyFile(in, to, name, st.st_size)) break;
            budget -= st.st_size;
        }
    }
    closedir(d);
    return ok;
}

static bool stage(int target) {
    unique_fd src(open("/mnt/vendor/persist/sensors/registry", kDir));
    int count = 2048;
    size_t budget = 8 * 1024 * 1024;
    if (src < 0 || !cloneRegistry(src, target, 0, budget, count)) return false;
    unique_fd registry(openat(target, "registry", kDir));
    return registry >= 0;
}
static constexpr char kTarget[] = "/dev/j706f-registry";
static constexpr char kProperty[] = "vendor.j706f.registry.staged";
#endif

int main() {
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
