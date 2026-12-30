// SPDX-License-Identifier: Apache-2.0
#include <stddef.h>
#include <stdint.h>

// S630601 libwvhidl calls the former out-of-line BoringSSL byte string initializer.
typedef struct {
    const uint8_t *data;
    size_t len;
} CBS;

__attribute__((visibility("default")))
void CBS_init(CBS *c, const uint8_t *data, size_t len) {
    c->data = data;
    c->len = len;
}
