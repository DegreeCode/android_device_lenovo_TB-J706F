# SPDX-License-Identifier: Apache-2.0
"""S630601 BpHw method signatures, in Binder transaction order."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "vendor.goodix.hardware.biometrics.fingerprint@2.1"
BASE = "IGoodixFingerprintDaemon"
PACKAGE_ROOT = ROOT / "configs/fingerprint/interfaces/goodix"
DIRECTORY = PACKAGE_ROOT / "hardware/biometrics/fingerprint/2.1"

# Argument types from demangled proxy symbols. Scalar returns and oneway
# flags come from the proxy's Parcel reads and IBinder::transact calls.
TRANSACTIONS = {
    "": [
        "initCallback(IGoodixFingerprintDaemonCallback)",
        "testCmd(uint32_t,vec<uint8_t>)->int32_t",
    ],
    "Callback": [
        "oneway onEnrollResult(int64_t,int32_t,int32_t,int32_t)",
        "oneway onAcquired(int64_t,int32_t)",
        "oneway onAuthenticated(int64_t,int32_t,int32_t,vec<uint8_t>)",
        "oneway onError(int64_t,int32_t)",
        "oneway onRemoved(int64_t,int32_t,int32_t)",
        "oneway onTestCmd(int64_t,int32_t,vec<uint8_t>)",
    ],
    "Ext": [
        "initCallback(IGoodixFingerprintDaemonExtCallback)",
        "setSafeClass(uint32_t)->int32_t",
        "navigate(uint32_t)->int32_t",
        "stopNavigation()->int32_t",
        "enableFingerprintModule(uint8_t)->int32_t",
        "cameraCapture()->int32_t",
        "stopCameraCapture()->int32_t",
        "enableFfFeature(uint8_t)->int32_t",
        "screenOn()->int32_t",
        "screenOff()->int32_t",
        "enumerate()->int32_t",
        "reset_lockout()->int32_t",
        "dumpCmd(uint32_t,vec<uint8_t>)->int32_t",
        "lockout()->int32_t",
        "pauseEnroll()->int32_t",
        "resumeEnroll()->int32_t",
    ],
    "ExtCallback": ["oneway onDump(int64_t,int32_t,vec<uint8_t>)"],
    "Fido": [
        "initCallback(IGoodixFingerprintDaemonFidoCallback)",
        "authenticateFido(uint32_t,vec<uint8_t>,vec<uint8_t>)->int32_t",
        "stopAuthenticateFido()->int32_t",
        "isIdValid(uint32_t,uint32_t)->int32_t",
        "getIdList(uint32_t)->int32_t,vec<int32_t>",
        "invokeFidoCommand(vec<uint8_t>)->int32_t,vec<uint8_t>",
    ],
    "FidoCallback": ["oneway onAuthenticatedFido(int64_t,int32_t,vec<uint8_t>)"],
    "Hbd": [
        "initCallback(IGoodixFingerprintDaemonHbdCallback)",
        "startHbd()->int32_t",
        "stopHbd()->int32_t",
        "enableBioAssayFeature(uint8_t)->int32_t",
    ],
    "HbdCallback": ["onHbdData(int64_t,int32_t,int32_t,vec<int32_t>,vec<int32_t>)"],
}


def types(parameters):
    return ",".join(field.split()[0] for field in parameters.split(",") if field.strip())


class GoodixHidl(unittest.TestCase):
    def test_module(self):
        root = (PACKAGE_ROOT / "Android.bp").read_text()
        self.assertIn("hidl_package_root {", root)
        self.assertIn('name: "vendor.goodix"', root)
        self.assertIn(f'path: "device/lenovo/J706F/{PACKAGE_ROOT.relative_to(ROOT)}"', root)
        bp = (DIRECTORY / "Android.bp").read_text()
        self.assertIn("hidl_interface {", bp)
        self.assertIn(f'name: "{PACKAGE}"', bp)
        self.assertIn('root: "vendor.goodix"', bp)
        self.assertNotIn("vendor: true", bp)
        self.assertIn('"android.hidl.base@1.0"', bp)
        files = [BASE + suffix + ".hal" for suffix in TRANSACTIONS]
        self.assertCountEqual(re.findall(r'"(\w+\.hal)"', bp), files)
        self.assertCountEqual([path.name for path in DIRECTORY.glob("*.hal")], files)

    def test_wire_signatures(self):
        for suffix, expected in TRANSACTIONS.items():
            name = BASE + suffix
            with self.subTest(interface=name):
                source = (DIRECTORY / (name + ".hal")).read_text()
                source = " ".join(re.sub(r"//.*", "", source).split())
                self.assertTrue(source.startswith(f"package {PACKAGE};"))
                if not name.endswith("Callback"):
                    self.assertIn(f"import {name}Callback;", source)
                body = source.split(f"interface {name} {{", 1)[1].removesuffix("};").strip()
                self.assertTrue(body.endswith(";"))
                actual = []
                for line in body[:-1].split(";"):
                    method = re.fullmatch(r"((?:oneway )?\w+)\(([^)]*)\)(?: generates \(([^)]*)\))?",
                                          line.strip())
                    self.assertIsNotNone(method, line)
                    function, args, returns = method.groups()
                    result = "->" + types(returns) if returns else ""
                    actual.append(f"{function}({types(args)}){result}")
                self.assertEqual(actual, expected)
