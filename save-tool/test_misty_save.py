from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import misty_save as tool


def test_image():
    body = bytearray(128)
    struct.pack_into("<I", body, 0, 0xABCD5432)
    body[48:48 + len(b"FoloToy-AI-Passport")] = b"FoloToy-AI-Passport"
    body[84:84 + len(tool.GAME)] = tool.GAME
    header = bytearray(24)
    header[:2] = bytes((0xE9, 1))
    header[12], header[23] = 5, 1
    image = bytes(header) + struct.pack("<II", 0x3C000020, len(body)) + body
    check = 0xEF
    for byte in body:
        check ^= byte
    image += bytes(15) + bytes((check,))
    return image + bytes.fromhex(tool.digest(image))


class Flash:
    def __init__(self):
        self.storage = bytearray(b"\xff" * (tool.APP_ADDR + tool.HEADER_SIZE))
        self.storage[tool.TABLE_ADDR:tool.TABLE_ADDR + 4] = b"nvs!"
        self.write_test_image()
        self.writes = []

    def write_test_image(self):
        image = test_image()
        self.storage[tool.APP_ADDR:tool.APP_ADDR + len(image)] = image

    def read_mac(self):
        return bytes(range(6))

    def read_flash(self, address, length):
        return self.storage[address:address + length]

    def write_flash(self, address, image):
        self.storage[address:address + len(image)] = image
        self.writes.append((address, len(image)))


class SaveTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.flash = Flash()
        table = tool.digest(self.flash.read_flash(tool.TABLE_ADDR, tool.TABLE_SIZE))
        patcher = patch.object(tool, "TABLE_SHA", table)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.badge = tool.Badge(self.flash)
        self.badge.write = self.flash.write_flash

    def test_esptool_initializes_xmc_before_checking_capacity(self):
        for found_id, error in ((0x174020, None), (0x164020, "容量与受支持"),
                                (0xFFFFFF, "未能读取闪存容量")):
            with self.subTest(found_id=hex(found_id)):
                rom = Mock(CHIP_NAME="ESP32-C3", secure_download_mode=False)
                rom.get_secure_boot_enabled.return_value = False
                rom.get_flash_encryption_enabled.return_value = False
                rom.flash_id.side_effect = AssertionError("The ROM flash ID was read too early")
                stub = rom.run_stub.return_value
                stub.CHIP_NAME = "ESP32-C3"
                stub.secure_download_mode = False
                stub.IS_STUB = True
                stub.cache = {"flash_id": None}
                stub.get_chip_features.return_value = []
                stub.get_usb_mode.return_value = None
                stub.flash_type.return_value = 0
                stub.read_mac.side_effect = lambda *args: self.flash.read_mac()
                stub.read_spiflash_sfdp.return_value = 0x20
                stub.read_flash.side_effect = self.flash.read_flash

                def flash_id():
                    stub.flash_spi_attach.assert_called_once_with(0)
                    if stub.cache["flash_id"] is None:
                        initialized = any(call.args == (0x99,) for call in stub.run_spiflash_command.call_args_list)
                        stub.cache["flash_id"] = found_id if initialized else 0xFFFFFF
                    return stub.cache["flash_id"]

                stub.flash_id.side_effect = flash_id
                with patch("esptool.detect_chip", return_value=rom), patch.object(
                    tool, "connected_ports", return_value=["test-port"]
                ), redirect_stdout(io.StringIO()):
                    if error:
                        with self.assertRaisesRegex(ValueError, error), tool.connection("test-port"):
                            self.fail("An unsupported flash must not be used")
                        stub.read_flash.assert_not_called()
                    else:
                        with tool.connection("test-port") as badge:
                            export = self.path / "xmc.xiansave"
                            tool.apply(badge, "export", export)
                            self.assertEqual(tool.decode_backup(export)[1],
                                             self.flash.read_flash(tool.NVS_ADDR, tool.NVS_SIZE))
                        stub.flash_set_parameters.assert_called_once_with(8 * 1024 * 1024)
                stub.hard_reset.assert_called_once_with(uses_usb=True)
                stub._port.close.assert_called_once_with()

    def test_roundtrip_and_preimport_backup(self):
        original = b"old!" * (tool.NVS_SIZE // 4)
        current = b"new!" * (tool.NVS_SIZE // 4)
        self.flash.storage[tool.NVS_ADDR:tool.NVS_ADDR + tool.NVS_SIZE] = original
        export = self.path / "original.xiansave"
        tool.apply(self.badge, "export", export)
        self.assertFalse(self.flash.writes)
        self.assertEqual(tool.decode_backup(export)[1], original)
        self.flash.storage[tool.NVS_ADDR:tool.NVS_ADDR + tool.NVS_SIZE] = current
        overwrite_backup = self.path / "before-import.xiansave"
        tool.apply(self.badge, "import", export, overwrite_backup, tool.decode_backup(export))
        self.assertEqual(tool.decode_backup(overwrite_backup)[1], current)
        self.assertEqual(self.flash.read_flash(tool.NVS_ADDR, tool.NVS_SIZE), original)
        self.assertEqual(self.flash.writes, [(tool.NVS_ADDR, tool.NVS_SIZE)])

    def test_foreign_or_damaged_backups_refused(self):
        export = self.path / "original.xiansave"
        tool.apply(self.badge, "export", export)
        metadata, data = tool.decode_backup(export)
        metadata["device"] = "0" * 64
        with self.assertRaises(ValueError):
            tool.apply(self.badge, "import", export, self.path / "unused", (metadata, data))
        payload = json.loads(export.read_bytes())
        payload["data_sha256"] = "0" * 64
        export.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(ValueError):
            tool.decode_backup(export)
        self.assertFalse(self.flash.writes)

    def test_upgrade_writes_only_app_and_retains_save(self):
        initial = bytes(self.flash.storage[:tool.APP_ADDR])
        app = self.path / "game.bin"
        image = test_image()
        app.write_bytes(image)
        backup = self.path / "before-upgrade.xiansave"
        tool.apply(self.badge, "upgrade", app, backup, tool.firmware(app))
        self.assertEqual(initial, self.flash.storage[:tool.APP_ADDR])
        self.assertEqual(self.flash.writes, [(tool.APP_ADDR, len(image))])
        self.assertEqual(tool.decode_backup(backup)[1], self.flash.read_flash(tool.NVS_ADDR, tool.NVS_SIZE))

    def test_upgrade_stops_if_backup_cannot_be_created(self):
        app = self.path / "game.bin"
        app.write_bytes(test_image())
        existing = self.path / "existing.xiansave"
        existing.write_bytes(b"old backup")
        with self.assertRaises(FileExistsError):
            tool.apply(self.badge, "upgrade", app, existing, tool.firmware(app))
        self.assertEqual(existing.read_bytes(), b"old backup")
        self.assertFalse(self.flash.writes)

    def test_merged_wrong_game_and_corrupt_binary_refused(self):
        path = self.path / "firmware.bin"
        image = test_image()
        for wrong in (bytes(tool.APP_ADDR) + image, image.replace(tool.GAME, b"OTHER GAME"),
                      image[:-1], image[:-1] + bytes((image[-1] ^ 1,))):
            path.write_bytes(wrong)
            with self.assertRaises(ValueError):
                tool.firmware(path)

    def test_unexpected_live_layout_refused(self):
        self.flash.storage[tool.TABLE_ADDR] = 0xFF
        with self.assertRaises(ValueError):
            tool.Badge(self.flash)


if __name__ == "__main__":
    unittest.main()
