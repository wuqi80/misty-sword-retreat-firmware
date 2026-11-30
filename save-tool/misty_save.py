"""Offline save backup, restore and app-only updates for the AI Passport badge."""

import argparse
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import reduce
from hashlib import sha256
import io
import json
import operator
import os
from pathlib import Path
from struct import unpack_from
from types import SimpleNamespace

TABLE_ADDR, TABLE_SIZE = 0x8000, 0xC00
TABLE_SHA = "420931e3f5af072d899b5357c043fd9f283bf165fc9df6113b6d43d82b48a06d"
NVS_ADDR, NVS_SIZE = 0x9000, 0x6000
APP_ADDR, APP_SIZE = 0x10000, 0x7F0000
HEADER_SIZE = 0x10000
FORMAT = "misty-sword-badge-save-v1"
GAME = b"Misty Sword Retreat starting"


def digest(data):
    return sha256(data).hexdigest()


def game_header(data):
    if len(data) < 128:
        return False
    return (data[0] == 0xE9 and unpack_from("<H", data, 12)[0] == 5
            and unpack_from("<I", data, 32)[0] == 0xABCD5432
            and data[80:112].split(b"\0")[0] == b"FoloToy-AI-Passport"
            and GAME in data[:HEADER_SIZE])


def firmware(path):
    with path.open("rb") as stream:
        data = stream.read(APP_SIZE + 1)
    if len(data) > APP_SIZE or not game_header(data):
        raise ValueError("请选择《雾山小筑》徽章版 FoloToy-AI-Passport.bin 应用固件。")
    if data[23] != 1 or not 1 <= data[1] <= 16:
        raise ValueError("应用固件缺少完整性校验或段数量无效。")
    cursor, checksum = 24, 0xEF
    for _ in range(data[1]):
        if cursor + 8 > len(data):
            raise ValueError("应用固件不完整。")
        size = unpack_from("<I", data, cursor + 4)[0]
        cursor += 8
        end = cursor + size
        if end > len(data):
            raise ValueError("应用固件不完整。")
        checksum = reduce(operator.xor, memoryview(data)[cursor:end], checksum)
        cursor = end
    digest_at = (cursor | 15) + 1
    if (len(data) != digest_at + 32 or data[digest_at - 1] != checksum
            or sha256(data[:digest_at]).digest() != data[digest_at:]):
        raise ValueError("应用固件校验失败，请重新下载。")
    return data


def connected_ports():
    from serial.tools.list_ports import comports

    return sorted(p.device for p in comports() if (p.vid, p.pid) == (0x303A, 0x1001))


class Badge:
    def __init__(self, chip):
        self.chip = chip
        self.identity = digest(bytes(chip.read_mac()))
        self.table = digest(self.read(TABLE_ADDR, TABLE_SIZE))
        if self.table != TABLE_SHA:
            raise ValueError("徽章分区与《雾山小筑》保档升级要求不一致。")
        if not game_header(self.read(APP_ADDR, HEADER_SIZE)):
            raise ValueError("当前徽章没有可识别的《雾山小筑》应用。")

    def read(self, address, size):
        data = bytes(self.chip.read_flash(address, size))
        if len(data) != size:
            raise ValueError("徽章读取不完整。")
        return data

    def write(self, address, data):
        from esptool.cmds import write_flash

        with io.BytesIO(data) as image:
            image.name = "misty-sword.bin" if address == APP_ADDR else "misty-save.bin"
            write_flash(self.chip, SimpleNamespace(
                addr_filename=[(address, image)], compress=True, no_compress=False,
                no_stub=False, encrypt=False, encrypt_files=None, erase_all=False,
                flash_mode="keep", flash_size="keep", flash_freq="keep", force=False,
                ignore_flash_encryption_efuse_setting=False,
            ))


@contextmanager
def connection(port):
    import esptool

    if esptool.__version__ != "4.13.0":
        raise ValueError("请按说明安装 esptool 4.13.0。")
    if port not in connected_ports():
        raise ValueError("请重新连接徽章并选择对应的 USB 串口。")

    # Start at the ROM baud rate so recovery works even after a previous interrupted session.
    chip = esptool.detect_chip(port, connect_attempts=3)
    try:
        if chip.CHIP_NAME != "ESP32-C3" or chip.secure_download_mode:
            raise ValueError("当前设备不是受支持的 ESP32-C3 徽章。")
        if chip.get_secure_boot_enabled() or chip.get_flash_encryption_enabled():
            raise ValueError("当前徽章启用了安全启动或闪存加密。")
        chip = chip.run_stub()
        # Reuse esptool's flash initialization and XMC startup handling on this stub.
        esptool.main(["--chip", "esp32c3", "--port", port, "--baud", "460800",
                      "--before", "no_reset", "--after", "no_reset_stub",
                      "--no-stub", "flash_id"], esp=chip)
        # esptool probes flash before its startup sequence as well. Read the final ID
        # again so a pre-initialization response cannot survive in esptool's cache.
        chip.cache["flash_id"] = None
        flash_id = chip.flash_id()
        if flash_id in (0x000000, 0xFFFFFF, 0xFFFF3F):
            raise ValueError("已连接徽章，但未能读取闪存容量。请重新插拔数据线后重试。")
        if flash_id >> 16 != 0x17:
            raise ValueError("检测到的闪存容量与受支持的 8 MB 徽章不一致。")
        chip.flash_set_parameters(8 * 1024 * 1024)
        yield Badge(chip)
    finally:
        try:
            chip.hard_reset(uses_usb=True)
        finally:
            chip._port.close()


def encode_backup(badge, data):
    return (json.dumps({
        "format": FORMAT,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "device": badge.identity,
        "partition_sha256": badge.table,
        "data_sha256": digest(data),
        "data": base64.b64encode(data).decode("ascii"),
    }, ensure_ascii=True, indent=2) + "\n").encode("utf-8")


def decode_backup(path):
    with path.open("rb") as stream:
        raw = stream.read(65537)
    try:
        if len(raw) > 65536:
            raise ValueError("large save")
        save = json.loads(raw)
        if save["format"] != FORMAT:
            raise ValueError("unknown format")
        data = base64.b64decode(save["data"], validate=True)
        if len(data) != NVS_SIZE or digest(data) != save["data_sha256"]:
            raise ValueError("checksum")
        if not isinstance(save["device"], str) or len(save["device"]) != 64:
            raise ValueError("identity")
        if save["partition_sha256"] != TABLE_SHA:
            raise ValueError("partition")
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise ValueError("存档文件格式不正确或校验失败。") from error
    return save, data


def write_backup(badge, path):
    data = badge.read(NVS_ADDR, NVS_SIZE)
    stream = path.open("xb")
    try:
        with stream:
            stream.write(encode_backup(badge, data))
            stream.flush()
            os.fsync(stream.fileno())
        _, verified = decode_backup(path)
        if verified != data:
            raise ValueError("导出的存档与徽章读取结果不一致。")
    except (OSError, ValueError):
        path.unlink(missing_ok=True)
        raise
    return data


def apply(badge, action, path, backup=None, prepared=None):
    if action == "export":
        write_backup(badge, path)
        return
    if action == "import":
        metadata, data = prepared
        if metadata["device"] != badge.identity or metadata["partition_sha256"] != badge.table:
            raise ValueError("这份存档不属于当前徽章，或分区已经变更。")
        if data == badge.read(NVS_ADDR, NVS_SIZE):
            return
        write_backup(badge, backup)
        badge.write(NVS_ADDR, data)
        if badge.read(NVS_ADDR, NVS_SIZE) != data:
            raise ValueError("导入后的存档回读校验失败。请保留自动生成的备份。")
        return
    if action != "upgrade":
        raise ValueError("不支持的操作。")
    saved = write_backup(badge, backup)
    badge.write(APP_ADDR, prepared)
    if badge.read(NVS_ADDR, NVS_SIZE) != saved:
        raise ValueError("升级后存档与操作前不同。请保留自动生成的备份。")


def run(action, port, path, backup=None):
    if action in {"upgrade", "import"} and not backup:
        raise ValueError("请选择操作前的备份保存位置。")
    if path == backup:
        raise ValueError("操作前备份需要使用不同文件名。")
    prepared = firmware(path) if action == "upgrade" else decode_backup(path) if action == "import" else None
    with connection(port) as badge:
        apply(badge, action, path, backup, prepared)


def show_window():
    from queue import Empty, Queue
    from threading import Thread
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("雾山小筑 · 保档工具")
    root.minsize(475, 260)
    view = ttk.Frame(root, padding=22)
    view.pack(fill="both", expand=True)
    view.columnconfigure(0, weight=1)
    ttk.Label(view, text="雾山小筑", font=("TkDefaultFont", 22, "bold")).grid(sticky="w")
    ttk.Label(view, text="适用于 AI Passport 徽章，存档文件保存在本机。").grid(sticky="w", pady=(4, 16))
    port = tk.StringVar()
    status = tk.StringVar(value="连接徽章后选择串口。")
    ports = ttk.Combobox(view, textvariable=port, state="readonly")
    ports.grid(row=2, column=0, sticky="ew", padx=(0, 8))
    actions = ttk.Frame(view)
    actions.grid(row=3, column=0, columnspan=2, sticky="w", pady=16)
    ttk.Label(view, textvariable=status, wraplength=430).grid(row=4, column=0, columnspan=2, sticky="w")

    def refresh():
        values = connected_ports()
        ports["values"] = values
        if port.get() not in values:
            port.set(values[0] if len(values) == 1 else "")
        status.set("请选择操作。" if port.get() else "请连接徽章并选择对应串口。")

    refresh_button = ttk.Button(view, text="刷新串口", command=refresh)
    refresh_button.grid(row=2, column=1)
    buttons = []
    errors = Queue()

    def start(action):
        selected = port.get()
        if not selected:
            messagebox.showinfo("请选择串口", "请连接徽章并选择对应串口。")
            return

        now = datetime.now().strftime("%Y%m%d-%H%M%S")
        save_types = [("雾山小筑存档", "*.xiansave")]
        save_options = {"defaultextension": ".xiansave", "filetypes": save_types}
        backup = None
        if action == "export":
            choice = filedialog.asksaveasfilename(initialfile=f"misty-{now}.xiansave", **save_options)
        elif action == "import":
            choice = filedialog.askopenfilename(filetypes=save_types)
            if choice and not messagebox.askyesno("导入存档", "导入会将同一徽章的游戏进度与设置恢复到备份时的状态。继续前会先备份当前存档。"):
                return
        else:
            choice = filedialog.askopenfilename(filetypes=[("应用固件", "*.bin")])
        if not choice:
            return
        if action != "export":
            target = filedialog.asksaveasfilename(title="保存操作前备份", initialfile=f"misty-before-{now}.xiansave", **save_options)
            if not target:
                return
            backup = Path(target)
        if (action == "export" and Path(choice).exists()) or (backup and backup.exists()):
            messagebox.showinfo("请更换文件名", "工具会保留原有备份，请选择一个新文件名。")
            return

        for button in (*buttons, refresh_button):
            button.configure(state="disabled")
        ports.configure(state="disabled")
        root.protocol("WM_DELETE_WINDOW", lambda: None)
        status.set("正在处理，徽章会重启。请保持 USB 连接。")

        def worker():
            try:
                run(action, selected, Path(choice), backup)
            except Exception as error:
                errors.put(str(error))
            else:
                errors.put("")

        def finished():
            try:
                error = errors.get_nowait()
            except Empty:
                root.after(100, finished)
                return
            for button in (*buttons, refresh_button):
                button.configure(state="normal")
            ports.configure(state="readonly")
            root.protocol("WM_DELETE_WINDOW", root.destroy)
            if error:
                status.set("操作未完成。")
                if backup and backup.exists():
                    error += "\n\n已保留操作前备份。"
                messagebox.showerror("操作未完成", error)
            else:
                status.set({"export": "存档已导出并校验。", "import": "存档已核对，徽章正在启动。",
                            "upgrade": "应用固件已更新并校验，徽章正在启动。"}[action])

        Thread(target=worker, daemon=True).start()
        root.after(100, finished)

    for action, title in (("export", "导出存档"), ("import", "导入存档"), ("upgrade", "保档升级")):
        button = ttk.Button(actions, text=title, command=lambda name=action: start(name))
        button.pack(side="left", padx=(0, 8))
        buttons.append(button)
    refresh()
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=("export", "import", "upgrade"))
    parser.add_argument("file", nargs="?", type=Path)
    parser.add_argument("--port", help="徽章 USB 串口，例如 COM4")
    parser.add_argument("--backup", type=Path, help="操作前自动备份的输出文件")
    parser.add_argument("--confirm-restore", action="store_true", help="确认覆盖当前徽章的存档与设置")
    args = parser.parse_args()
    if not args.action:
        show_window()
        return
    if not args.file or not args.port:
        parser.error("请指定文件与 --port。")
    if args.action == "import" and not args.confirm_restore:
        parser.error("导入会覆盖当前存档与设置，请加 --confirm-restore 确认。")
    try:
        run(args.action, args.port, args.file, args.backup)
    except Exception as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
