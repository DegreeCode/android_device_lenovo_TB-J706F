// SPDX-License-Identifier: Apache-2.0
#define LOG_TAG "J706F-Radio"
#include <android-base/unique_fd.h>
#include <endian.h>
#include <linux/qrtr.h>
#include <log/log.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/system_properties.h>
#include <unistd.h>

// The S630601 remote filesystem server advertises QMI service 14, v1.
// A running init service alone is insufficient. Require a local registration.
static bool registered() {
    android::base::unique_fd sock(socket(AF_QIPCRTR, SOCK_DGRAM | SOCK_CLOEXEC, 0));
    sockaddr_qrtr local{};
    socklen_t len = sizeof(local);
    if (sock < 0 || getsockname(sock, reinterpret_cast<sockaddr*>(&local), &len) ||
        len != sizeof(local) || local.sq_family != AF_QIPCRTR) return false;
    local.sq_port = QRTR_PORT_CTRL;
    qrtr_ctrl_pkt pkt{};
    pkt.cmd = htole32(QRTR_TYPE_NEW_LOOKUP);
    pkt.server.service = htole32(14);
    if (sendto(sock, &pkt, sizeof(pkt), 0, reinterpret_cast<sockaddr*>(&local), len) !=
        sizeof(pkt)) return false;
    pollfd pfd{sock.get(), POLLIN, 0};
    for (int i = 0; i < 5 && poll(&pfd, 1, 1500) > 0; i++) {
        sockaddr_qrtr from{};
        len = sizeof(from);
        if (recvfrom(sock, &pkt, sizeof(pkt), 0, reinterpret_cast<sockaddr*>(&from), &len)
            != sizeof(pkt)) continue;
        if (len == sizeof(from) && from.sq_node == local.sq_node &&
            from.sq_port == QRTR_PORT_CTRL && le32toh(pkt.cmd) == QRTR_TYPE_NEW_SERVER &&
            le32toh(pkt.server.node) == local.sq_node && le32toh(pkt.server.service) == 14 &&
            (le32toh(pkt.server.instance) & 255) == 1 && pkt.server.port) return true;
    }
    return false;
}

int main() {
    for (int i = 0; i < 12; ++i) {
        usleep(500000);
        if (registered()) {
            ALOGI("Local remote storage service registered");
            return __system_property_set("vendor.j706f.radio.ready", "1") ? 1 : 0;
        }
    }
    ALOGE("No local remote storage server, leaving modem off");
    return 1;
}
