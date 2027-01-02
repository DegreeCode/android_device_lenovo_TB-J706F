# SPDX-License-Identifier: Apache-2.0
"""Device-specific contracts for the ROW runtime."""
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / 'configs/board'
POWER = ROOT / 'configs/power'
RES = ROOT / 'overlay/frameworks/base/core/res/res'


class BoardRuntime(unittest.TestCase):
    def test_storage_order_and_permissions(self):
        rc = (BOARD / 'init.j706f.board.rc').read_text()
        self.assertLess(rc.index('on post-fs-data'), rc.index('exec_start vendor.j706f-registry'))
        self.assertIn('mkdir /data/vendor/j706f-sensors 0700 system system', rc)
        mount = '/mnt/vendor/persist/sensors/registry bind'
        for src in ('/data/vendor/j706f-sensors/registry-s630601-v1', '/dev/j706f-registry'):
            self.assertIn('mount none ' + src + ' ' + mount, rc)
        self.assertIn('ro,noload', (ROOT / 'rootdir/etc/fstab.qcom').read_text())
        self.assertIn('FS_IOC_GET_ENCRYPTION_POLICY_EX', (BOARD / 'stage.cpp').read_text())
        te = (ROOT / 'sepolicy/vendor/board.te').read_text()
        self.assertIn('dev_type:blk_file { write append }', te)

    def test_panel_and_overlay_resources(self):
        folder = RES / 'values'
        names = [(r.tag, r.get('name')) for path in folder.glob('*.xml')
                 for r in ET.parse(path).getroot() if r.get('name')]
        self.assertEqual(len(names), len(set(names)), 'duplicate framework overlay resource')
        res = ET.parse(folder / 'j706f_display.xml')
        def values(name):
            return [int(i.text) for i in res.findall(f"integer-array[@name='{name}']/item")]
        levels = values('config_autoBrightnessLevels')
        outputs = values('config_autoBrightnessLcdBacklightValues')
        self.assertEqual(len(levels) + 1, len(outputs))
        self.assertEqual(sorted(set(levels)), levels)
        self.assertEqual(sorted(outputs), outputs)
        self.assertEqual(outputs[-1], 255)
        config = ET.parse(folder / 'config.xml')
        for name in ('enableAutoPowerModes', 'dozeAfterScreenOff', 'supportAudioSourceUnprocessed',
                     'unplugTurnsOnScreen'):
            self.assertEqual(config.findtext(f"bool[@name='config_{name}']"), 'true')
        for name, value in (('screenBrightnessDoze', 17), ('bluetooth_idle_cur_ma', 3),
                            ('bluetooth_rx_cur_ma', 20), ('bluetooth_tx_cur_ma', 33),
                            ('bluetooth_operating_voltage_mv', 3700)):
            self.assertEqual(config.findtext(f"integer[@name='config_{name}']"), str(value))

    def test_power_profile(self):
        profile = ET.parse(RES / 'xml/power_profile.xml')
        self.assertEqual(profile.findtext("item[@name='battery.capacity']"), '8400')

        def array(name, convert=int):
            return [convert(v.text) for v in profile.findall(f"array[@name='{name}']/value")]

        self.assertEqual(array('cpu.clusters.cores'), [6, 2])
        # SDMMAGPIEP inherits the two CPU_COST tables from sdmmagpie.dtsi.
        frequencies = (
            [300000, 576000, 768000, 1017600, 1248000, 1324800, 1497600, 1612800,
             1708800, 1804800],
            [300000, 652800, 806400, 979200, 1094400, 1209600, 1324800, 1555200,
             1708800, 1843200, 1939200, 2169600, 2208000],
        )
        for cluster, expected in enumerate(frequencies):
            speeds = array(f'cpu.core_speeds.cluster{cluster}')
            current = array(f'cpu.core_power.cluster{cluster}', float)
            self.assertEqual(speeds, expected)
            self.assertEqual(len(current), len(expected))
            self.assertEqual((current[0], current[-1]), ((10, 30), (25, 51.72))[cluster])
            for values in (speeds, current):
                self.assertTrue(all(a < b for a, b in zip(values, values[1:])), values)

    def test_power_hint_limits(self):
        config = json.loads((POWER / 'powerhint.json').read_text())
        policy = '/sys/devices/system/cpu/cpufreq/policy'
        limits = {
            'LittleMin': (policy + '0/scaling_min_freq', 300000, 1804800),
            'BigMin': (policy + '6/scaling_min_freq', 300000, 2208000),
            'SchedTuneBoost': ('/dev/stune/top-app/schedtune.boost', 0, 30),
        }
        self.assertCountEqual([n['Name'] for n in config['Nodes']], [*limits, 'DoubleTapToWake'])
        nodes = {n['Name']: n for n in config['Nodes']}
        rc = (POWER / 'init.j706f.power.rc').read_text().splitlines()
        for name, (path, floor, peak) in limits.items():
            node = nodes[name]
            self.assertEqual(node['Paths'], [path])
            self.assertNotIn('Path', node)
            values = list(map(int, node['Values']))
            self.assertEqual(values, sorted(set(values), reverse=True))
            self.assertEqual((values[0], values[-1]), (peak, floor))
            self.assertEqual(node['DefaultIndex'], len(values) - 1)
            if name != 'SchedTuneBoost':
                self.assertIn(f'    write {path} {floor}', rc)
        self.assertEqual(nodes['SchedTuneBoost']['Values'], ['30', '20', '15', '10', '1', '0'])
        self.assertIs(nodes['SchedTuneBoost']['ResetOnInit'], True)
        boosts = [a for a in config['Actions'] if a['PowerHint'] != 'DOUBLE_TAP_TO_WAKE']
        self.assertEqual({a['PowerHint'] for a in boosts},
                         {'INTERACTION', 'INTERACTION_PLACEMENT', 'LAUNCH',
                          'EXPENSIVE_RENDERING', 'DISPLAY_UPDATE_IMMINENT'})
        for action in boosts:
            self.assertIn(action['Node'], limits)
            node = nodes[action['Node']]
            self.assertIn(action['Value'], node['Values'][:-1])
            self.assertTrue(0 < action['Duration'] <= 1000)

    def test_double_tap_to_wake_mode(self):
        config = json.loads((POWER / 'powerhint.json').read_text())
        path = '/devices/platform/goodix_ts.0/gesture/enable'
        node, = [n for n in config['Nodes'] if n['Name'] == 'DoubleTapToWake']
        self.assertEqual(node['Paths'], ['/sys' + path])
        self.assertNotIn('Path', node)
        self.assertEqual(node['Values'], ['1', '0'])
        self.assertEqual(node['DefaultIndex'], 1)
        self.assertIs(node['ResetOnInit'], True)
        # A zero duration holds the mode until EndHint restores the default.
        mode = 'DOUBLE_TAP_TO_WAKE'
        self.assertEqual([a for a in config['Actions'] if a['PowerHint'] == mode], [
            {'PowerHint': mode, 'Node': node['Name'], 'Duration': 0, 'Value': '1'}])

        policy = ROOT / 'sepolicy/vendor'
        label = 'vendor_j706f_sysfs_dt2w'
        contexts = (policy / 'genfs_contexts').read_text().splitlines()
        self.assertEqual([line.split() for line in contexts if label in line],
                         [['genfscon', 'sysfs', path, f'u:object_r:{label}:s0']])
        rules = (policy / 'hw_controls.te').read_text().splitlines()
        self.assertIn(f'type {label}, fs_type, sysfs_type;', rules)
        self.assertIn(f'allow vendor_init {label}:file {{ open write }};', rules)
        self.assertEqual([line for line in rules if 'hal_power_default' in line],
                         [f'allow hal_power_default {label}:file rw_file_perms;'])

    def test_power_callback_and_wakeup_stats(self):
        policy = ROOT / 'sepolicy/vendor'
        rules = (policy / 'hal_power_default.te').read_text().splitlines()
        self.assertEqual([line for line in rules if line.startswith('allow ')],
                         ['allow servicemanager hal_power_default:binder call;'])
        paths = [line.split()[2] for line in (policy / 'genfs_contexts').read_text().splitlines()
                 if 'u:object_r:sysfs_wakeup:s0' in line]
        soc = '/devices/platform/soc/'
        self.assertCountEqual(paths, [soc + path for path in (
            '888000.i2c/i2c-0/0-0060/wakeup',
            'a8c000.i2c/i2c-2/2-0061/wakeup',
            'a8c000.i2c/i2c-2/2-0010/a8c000.i2c:qcom,smb1390@10:qcom,charge_pump/'
            'power_supply/charge_pump_master/wakeup',
            'soc:hall/wakeup')])

    def test_boot_power_and_swap(self):
        commands = [shlex.split(line, comments=True) for line in
                    (POWER / 'init.j706f.power.rc').read_text().splitlines()]
        writes = {}
        for row in filter(None, commands):
            self.assertIn(row[0], ('on', 'write', 'setprop', 'chown', 'chmod'))
            if row[0] == 'write':
                _, path, value = row
                self.assertFalse(path.startswith('/dev/block/'))
                self.assertNotIn(path, writes)
                writes[path] = value
        self.assertEqual(writes['/sys/module/lpm_levels/parameters/sleep_disabled'], '0')
        self.assertNotIn('/sys/devices/system/cpu/cpu0/core_ctl/is_big_cluster', writes)
        self.assertNotIn('/dev/stune/system-background/schedtune.colocate', writes)
        self.assertNotIn('lpm_levels.sleep_disabled=1', (ROOT / 'BoardConfig.mk').read_text())
        self.assertEqual(writes['/proc/sys/vm/watermark_scale_factor'], '30')
        for cpu, down_limit in ((0, '8000'), (6, '10000')):
            policy = f'/sys/devices/system/cpu/cpufreq/policy{cpu}/'
            self.assertEqual(writes[policy + 'schedutil/up_rate_limit_us'], '500')
            self.assertEqual(writes[policy + 'schedutil/down_rate_limit_us'], down_limit)
        self.assertEqual(writes['/proc/sys/kernel/sched_little_cluster_coloc_fmin_khz'], '576000')
        boost = '/sys/module/cpu_boost/parameters/'
        self.assertEqual(writes[boost + 'input_boost_freq'], '0:1248000 6:1555200')
        self.assertEqual(writes[boost + 'input_boost_ms'], '60')
        self.assertEqual(writes['/dev/cpuset/foreground/cpus'], '0-7')
        self.assertEqual(writes['/dev/cpuset/background/cpus'], '0-3')
        for group in ('top-app', 'foreground', 'rt'):
            self.assertEqual(writes[f'/dev/stune/{group}/schedtune.prefer_idle'], '1')
        self.assertEqual(writes['/proc/sys/vm/swappiness'], '100')
        self.assertEqual(writes['/sys/block/sda/queue/read_ahead_kb'], '512')
        mounts = (ROOT / 'rootdir/etc/fstab.qcom').read_text().splitlines()
        self.assertIn(['/dev/block/zram0', 'none', 'swap', 'defaults', 'zramsize=50%'],
                      [line.split() for line in mounts])
        swaps = {}
        current = None
        for line in (POWER / 'init.j706f.swap.rc').read_text().splitlines():
            line = line.partition('#')[0].strip()
            if not line:
                continue
            if line.startswith('on '):
                current = line
                self.assertNotIn(current, swaps)
                swaps[current] = []
            else:
                self.assertIsNotNone(current)
                swaps[current].append(shlex.split(line))
        expected_swaps = {
            'on boot && property:persist.sys.j706f.zram_gb=""':
                '/system_ext/etc/fstab.j706f.zram_6g',
            'on boot && property:persist.sys.j706f.zram_gb=3': '/vendor/etc/fstab.qcom',
            'on boot && property:persist.sys.j706f.zram_gb=2':
                '/system_ext/etc/fstab.j706f.zram_2g',
            'on boot && property:persist.sys.j706f.zram_gb=4':
                '/system_ext/etc/fstab.j706f.zram_4g',
            'on boot && property:persist.sys.j706f.zram_gb=6':
                '/system_ext/etc/fstab.j706f.zram_6g',
            'on boot && property:persist.sys.j706f.zram_gb=12':
                '/system_ext/etc/fstab.j706f.zram_12g',
        }
        self.assertEqual(swaps, {
            trigger: [['write', '/sys/block/zram0/comp_algorithm', 'lz4'],
                      ['swapon_all', target]]
            for trigger, target in expected_swaps.items()
        })
        self.assertNotIn('on boot && property:persist.sys.j706f.zram_gb=0', swaps)
        for suffix, size in (('2g', 2147483648), ('4g', 4294967296), ('6g', 6442450944),
                             ('12g', 12884901888)):
            path = POWER / f'fstab.j706f.zram_{suffix}'
            fstab = path.read_text()
            self.assertNotIn('max_comp_streams', fstab, path.name)
            rows = [line.split() for line in fstab.splitlines()
                    if line.partition('#')[0].strip()]
            self.assertEqual(rows, [['/dev/block/zram0', 'none', 'swap', 'defaults',
                                     f'zramsize={size}']])
            source = f'$(LOCAL_PATH)/configs/power/{path.name}'
            target = f'$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/{path.name}'
            self.assertEqual((ROOT / 'device.mk').read_text().split().count(f'{source}:{target}'), 1)
        swap_rc = ('$(LOCAL_PATH)/configs/power/init.j706f.swap.rc:'
                   '$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/init/init.j706f.swap.rc')
        self.assertEqual((ROOT / 'device.mk').read_text().split().count(swap_rc), 1)
        bus = '/sys/class/devfreq/soc:qcom,'
        for name, interval in (('cpu-cpu-llcc-bw', '50'), ('cpu-llcc-ddr-bw', '40')):
            self.assertEqual(writes[bus + name + '/governor'], 'bw_hwmon')
            self.assertEqual(writes[bus + name + '/polling_interval'], interval)
        self.assertEqual(writes[bus + 'cdsp-cdsp-l3-lat/governor'], 'cdspl3')
        for cpu in ('cpu0', 'cpu6'):
            prefix = bus + cpu + '-'
            self.assertEqual(writes[prefix + 'cpu-ddr-latfloor/governor'], 'compute')
            for target in ('cpu-l3', 'cpu-llcc', 'llcc-ddr'):
                path = prefix + target + '-lat/'
                self.assertEqual(writes[path + 'governor'], 'mem_latency')
                self.assertEqual(writes[path + 'polling_interval'], '10')
                ratio = '4000' if (cpu, target) == ('cpu6', 'cpu-l3') else '400'
                self.assertEqual(writes[path + 'mem_latency/ratio_ceil'], ratio)

    def test_pogo_input(self):
        product = (ROOT / 'device.mk').read_text().split()
        keyboard = 'Vendor_17ef_Product_610b.kl'
        touchpad = 'Vendor_04f3_Product_3164.idc'
        for folder, name in (('keylayout', keyboard), ('idc', touchpad)):
            copy = f'$(LOCAL_PATH)/configs/input/{name}:$(TARGET_COPY_OUT_VENDOR)/usr/{folder}/{name}'
            self.assertEqual(product.count(copy), 1)
        inputs = ROOT / 'configs/input'
        keys = [line.split() for line in (inputs / keyboard).read_text().splitlines()
                if line.startswith('key ')]
        for code, label in (('633', 'LANGUAGE_SWITCH'), ('634', 'VOICE_ASSIST'), ('635', 'F11')):
            self.assertEqual([row[2] for row in keys if row[1] == code], [label])
        self.assertNotIn('FULL_SCREEN', {row[2] for row in keys})
        props = (inputs / touchpad).read_text().splitlines()
        self.assertIn('touch.deviceType = pointer', props)
        self.assertIn('touch.orientationAware = 1', props)

    def test_features_and_camera(self):
        tablet = ET.parse(ROOT / 'configs/permissions/tablet_core_hardware.xml')
        features = {f.get('name') for f in tablet.findall('feature')}
        self.assertIn('android.software.freeform_window_management', features)
        for sensor in ('gyroscope', 'light', 'proximity', 'stepcounter', 'stepdetector'):
            self.assertIn('android.hardware.sensor.' + sensor, features)
        peripherals = (ROOT / 'configs/peripherals/peripherals.mk').read_text()
        product = peripherals.split()
        for feature in ('hardware.camera.flash-autofocus', 'hardware.camera.full',
                        'hardware.camera.raw', 'software.midi'):
            name = f'android.{feature}.xml'
            copy = f'frameworks/native/data/etc/{name}:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/{name}'
            self.assertEqual(product.count(copy), 1)
        for obsolete in ('camera.flash', 'camera.autofocus', 'midi'):
            self.assertNotIn(f'android.hardware.{obsolete}.xml', peripherals)
        profile = 'vendor/etc/media_profiles_vendor.xml'
        self.assertIn(profile, (ROOT / 'proprietary-files.txt').read_text().splitlines())
        self.assertEqual([line for line in peripherals.splitlines() if 'media.settings.xml=' in line],
                         [f'PRODUCT_SYSTEM_PROPERTIES += media.settings.xml=/{profile}'])
        rows = [line.split() for line in (ROOT / 'rootdir/etc/ueventd.rc').read_text().splitlines()]
        for led in ('switch_0', 'switch_1', 'torch_0', 'torch_1'):
            path = '/sys/class/leds/led:' + led
            self.assertEqual([r[1:] for r in rows if r and r[0] == path],
                             [['brightness', '0660', 'system', 'camera']])

    def test_battery_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / 'battery'
            subprocess.run(['c++', '-std=c++17', '-Wall', '-Werror', '-I', str(BOARD),
                            '-x', 'c++', '-', '-o', str(binary)], input=r"""
#include "battery_protect.h"
#include <cassert>
#include <climits>
int main() {
    for (int capacity = -1; capacity <= 101; ++capacity) {
        for (int charging = 0; charging <= 1; ++charging) {
            assert(nextChargingEnabled(false, capacity, charging));
            bool expected = capacity <= 40 || capacity > 100 || (capacity < 60 && charging);
            assert(nextChargingEnabled(true, capacity, charging) == expected);
        }
    }
    assert(nextChargingEnabled(true, INT_MIN, false));
    assert(nextChargingEnabled(true, INT_MAX, false));
    bool charging = true;
    for (int i = 40; i <= 60; ++i) {
        charging = nextChargingEnabled(true, i, charging);
        assert(charging == (i < 60));
    }
    for (int i = 59; i >= 40; --i) {
        charging = nextChargingEnabled(true, i, charging);
        assert(charging == (i == 40));
    }
}
""", text=True, check=True)
            subprocess.run([binary], check=True)

    def test_battery_signal_and_restore_retries(self):
        # Run the daemon against local files. Queue the stop while it is still
        # sampling to exercise the race just before its interruptible wait.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name, value in [('present', '1'), ('capacity', '60'), ('charging_enabled', '1')]:
                (folder / name).write_text(value + '\n')
            (folder / 'log').mkdir()
            (folder / 'log/log.h').write_text('#define ALOGW(...) ((void)0)\n#define ALOGE(...) ((void)0)\n')
            (folder / 'android-base').mkdir()
            (folder / 'android-base/unique_fd.h').write_text(r"""
#include <unistd.h>
namespace android::base {
struct unique_fd {
    int fd;
    explicit unique_fd(int n) : fd(n) {}
    ~unique_fd() { if (fd >= 0) close(fd); }
    operator int() const { return fd; }
};
}
""")
            binary = folder / 'battery'
            subprocess.run(['c++', '-std=c++17', '-Wall', '-Werror', '-I', tmp, str(BOARD / 'battery_protect.cpp'),
                            '-Wl,--wrap=open,--wrap=write', '-x', 'c++', '-', '-o', str(binary)], input=r"""
#include <cassert>
#include <cerrno>
#include <csignal>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <unistd.h>
extern "C" int __real_open(const char*, int, ...);
extern "C" int __wrap_open(const char* path, int flags, ...) {
    return __real_open(strrchr(path, '/') + 1, flags);
}
extern "C" ssize_t __real_write(int, const void*, size_t);
extern "C" ssize_t __wrap_write(int fd, const void* data, size_t size) {
    static int failures = atoi(getenv("FAILURES"));
    assert(size == 1 && __real_write(STDOUT_FILENO, data, size) == 1);
    if (*static_cast<const char*>(data) == '0') {
        raise(atoi(getenv("STOP_SIGNAL")));
    } else if (failures-- > 0) {
        errno = EAGAIN;
        return -1;
    }
    return __real_write(fd, data, size);
}
""", text=True, check=True)
            for sig, failures in ((signal.SIGTERM, 0), (signal.SIGINT, 2), (signal.SIGTERM, 5)):
                with self.subTest(signal=sig, failures=failures):
                    env = dict(os.environ, STOP_SIGNAL=str(int(sig)), FAILURES=str(failures))
                    result = subprocess.run([binary], cwd=tmp, env=env, capture_output=True, timeout=2)
                    self.assertEqual(result.stdout, b'0' + b'1' * min(5, failures + 1))
                    self.assertEqual(result.returncode, 1 if failures == 5 else 0)

    def test_battery_service_scope(self):
        rc = (BOARD / 'init.j706f.board.rc').read_text()
        service = 'vendor.j706f-battery-protect'
        prop = 'persist.vendor.j706f.battery.protect'
        switch = '/sys/class/power_supply/battery/charging_enabled'
        stanza = rc.split(f'service {service} /vendor/bin/j706f-battery-protect\n')[1].split('\n\n')[0]
        self.assertIn('disabled', stanza.split())
        self.assertIn('gentle_kill', stanza.split())
        self.assertIn(f'on property:{prop}=1\n    start {service}', rc)
        for trigger in (f'property:{prop}=0', 'shutdown'):
            self.assertIn(f'on {trigger}\n    stop {service}\n    write {switch} 1', rc)
        source = (BOARD / 'battery_protect.cpp').read_text()
        self.assertIn('/sys/class/power_supply/bq27541-0/present', source)
        self.assertIn('/sys/class/power_supply/bq27541-0/capacity', source)
        self.assertIn(switch, source)
        self.assertNotIn('input_suspend', source)
        policy = ROOT / 'sepolicy/vendor'
        domain = 'vendor_j706f_battery_protect'
        board = (policy / 'board.te').read_text()
        self.assertIn(f'init_daemon_domain({domain})', board)
        self.assertRegex(board, rf'neverallow .*{domain} .*dev_type:blk_file {{ write append }};')
        self.assertIn(f'{prop} u:object_r:{domain}_prop:s0 exact enum 0 1',
                      (policy / 'property_contexts').read_text())
        writes = [line for path in policy.glob('*.te') for line in path.read_text().splitlines()
                  if line.startswith(f'allow {domain} ') and 'write' in line]
        self.assertEqual(writes, [f'allow {domain} vendor_j706f_sysfs_charging:file {{ open read write }};'])

    def test_radio_delta_is_manual_only(self):
        rc = (BOARD / 'init.j706f.board.rc').read_text()
        service = 'vendor.j706f-radio-delta'
        stanza = rc.split(
            f'service {service} /vendor/bin/j706f-radio-stage --measure\n')[1].split('\n\n')[0]
        self.assertIn('disabled', stanza.split())
        self.assertIn('oneshot', stanza.split())
        commands = [line.split() for line in rc.splitlines() if line.strip() and not line.lstrip().startswith('#')]
        self.assertFalse(any(row[:2] in (['start', service], ['enable', service]) for row in commands))

    def test_delta_counts_and_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            binary = folder / 'probe'
            subprocess.run(['c++', '-std=c++17', '-Wall', '-Werror', '-I', str(BOARD),
                            '-x', 'c++', '-', '-o', str(binary)], input=r"""
#include "delta.h"
#include <cstdio>
#include <cstdlib>
int main(int argc, char** argv) {
    if (argc != 3) return 2;
    int a = atoi(argv[1]), v = atoi(argv[2]);
    size_t b = 0, s = 0;
    if (!measureDelta(a, v, 1536, &b, &s)) return 1;
    printf("%zu %zu", b, s);
    return measureDelta(a, v, 512, &b, &s) || measureDelta(a, v, 511, &b, &s);
}
""", text=True, check=True)
            original = folder / 'baseline'
            current = folder / 'runtime'
            original.write_bytes(bytes(1536))
            data = bytearray(1536)
            for i in (0, 511, 1024, 1535):
                data[i] = 1
            current.write_bytes(data)
            for file, counts in [(original, '0 0'), (current, '4 2')]:
                with original.open('rb') as a, file.open('rb') as b:
                    fds = (a.fileno(), b.fileno())
                    out = subprocess.check_output([binary, *map(str, fds)], pass_fds=fds, text=True)
                    self.assertEqual(out, counts)
