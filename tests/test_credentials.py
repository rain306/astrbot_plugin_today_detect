"""Offline checks for configuration, credential ingress and UI isolation."""

import json
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from astrbot_plugin_today_detect import professional as pro
from astrbot_plugin_today_detect import settings, studio


class Config(dict):
    async def save_config_async(self):
        self.snapshot = json.dumps(self)
        return True


class SettingsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "professional.json"
        for mock in [
            patch.dict(os.environ, {}, clear=True),
            patch.object(pro, "store_path", return_value=self.path),
        ]:
            mock.start()
            self.addCleanup(mock.stop)
        self.fields = settings.SCHEMA["credentials"]["items"]
        self.values = {k: secrets.token_hex(15) for k in self.fields}
        self.conf = Config(credentials=self.values.copy())

    async def test_ingress_and_state(self):
        for k, spec in self.fields.items():
            self.assertTrue(spec["secret"])
            self.assertEqual(spec["default"], "")
            self.assertNotIn(k, settings.options(self.conf))
        p = SimpleNamespace(
            raw_config=self.conf,
            context=SimpleNamespace(get_all_providers=lambda: []),
            stats={},
            pending=set(),
            active=0,
            closed=False,
        )
        page = studio.Studio(p)
        rev = page.revision()
        self.assertFalse(await pro.import_native(self.conf))
        self.assertEqual(rev, page.revision())
        state = await page.state()
        for vendor, keys in pro.NATIVE_KEYS.items():
            self.assertEqual(pro.credentials(vendor)[1], [self.values[k] for k in keys])
        for val in self.values.values():
            self.assertNotIn(val, self.conf.snapshot + json.dumps(state))
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        replacement = secrets.token_hex(16)
        result = await page.execute(
            dict(op="credentials", vendor=pro.ZHU, keys=[replacement])
        )
        self.assertNotIn(replacement, json.dumps(result))
        self.assertEqual(pro.credentials(pro.ZHU)[1], [replacement])
        self.assertEqual(
            pro.credentials(pro.ALI)[1],
            [self.values[k] for k in pro.NATIVE_KEYS[pro.ALI]],
        )

    async def test_preserve(self):
        await pro.import_native(self.conf)
        before = self.path.read_bytes()
        self.assertFalse(await pro.import_native(self.conf))
        self.conf["credentials"].update(
            aliyun_access_key_id=secrets.token_hex(9), zhuque_api_key="********"
        )
        self.assertEqual(set(await pro.import_native(self.conf)), set(pro.ENV))
        self.assertEqual(self.path.read_bytes(), before)
        os.environ[pro.ENV[pro.ZHU][0]] = secrets.token_hex(12)
        self.conf["credentials"]["zhuque_api_key"] = secrets.token_hex(12)
        self.assertIn(pro.ZHU, await pro.import_native(self.conf))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(any(self.conf["credentials"].values()))

    def test_defaults(self):
        self.assertEqual(
            settings.SCHEMA,
            json.loads(
                Path(settings.__file__).with_name("_conf_schema.json").read_bytes()
            ),
        )
        for key, (group, spec) in settings.FIELDS.items():
            if spec["type"] == "int":
                lo, hi = settings.BOUNDS[key]
                self.assertTrue(lo <= spec["default"] <= hi)
            if spec["type"] == "text":
                self.assertTrue(spec["default"])
            self.assertEqual(settings.options({group: {key: ""}})[key], spec["default"])
