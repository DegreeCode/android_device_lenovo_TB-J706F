# SPDX-License-Identifier: Apache-2.0
"""Device-specific contracts for the ROW runtime."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / 'configs/board'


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

    def test_panel_and_power_limits(self):
        res = ET.parse(ROOT / 'overlay/frameworks/base/core/res/res/values/j706f_display.xml')
        def values(name):
            return [int(i.text) for i in res.findall(f"integer-array[@name='{name}']/item")]
        levels = values('config_autoBrightnessLevels')
        outputs = values('config_autoBrightnessLcdBacklightValues')
        self.assertEqual(len(levels) + 1, len(outputs))
        self.assertEqual(sorted(set(levels)), levels)
        self.assertEqual(sorted(outputs), outputs)
        self.assertEqual(outputs[-1], 255)
        config = json.loads((ROOT / 'configs/power/powerhint.json').read_text())
        for action in config['Actions']:
            node, = [n for n in config['Nodes'] if n['Name'] == action['Node']]
            self.assertIn(action['Value'], node['Values'])
            self.assertTrue(0 < action['Duration'] <= 1000)
            self.assertTrue(node['Path'].endswith('/scaling_min_freq'))
            self.assertEqual(node['Values'][node['DefaultIndex']], '300000')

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
