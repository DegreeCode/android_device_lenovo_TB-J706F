# SPDX-License-Identifier: Apache-2.0
# Linux 4.14 scripts/Makefile.headersinst reads no-export-headers per directory.
# Bionic provides both linux/sched/types.h and the POSIX struct in sched.h.
# Do not export the second definition from the kernel's UAPI into Android.
ifeq ($(obj),include/uapi/linux/sched)
    no-export-headers += types.h
endif
