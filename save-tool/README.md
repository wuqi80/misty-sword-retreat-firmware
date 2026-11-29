# 雾山小筑保档工具

适用于已安装《雾山小筑》的 FoloToy AI Passport 徽章。支持导出、导入和保档升级。以后发布兼容的应用固件时，继续用此工具选择新的 `FoloToy-AI-Passport.bin` 即可。

## 打开工具

1. 下载并解压 [misty-save-tool.zip](https://github.com/wuqi80/misty-sword-retreat-firmware/releases/download/save-tool-v1.0.0/misty-save-tool.zip)。
2. 安装 Python 3.10 或更新版本，需包含 Tkinter。Windows 和 macOS 可用 [Python 官方安装包](https://www.python.org/downloads/)。首次在解压目录打开终端，运行 `python -m pip install -r requirements.txt`。macOS 若命令是 `python3`，以下两条命令都用 `python3`。
3. 用数据线连接徽章，在解压目录运行 `python misty_save.py`。窗口中选择徽章串口。操作时设备会重启，请保持 USB 连接。

## 三个操作

| 操作 | 用法 |
| --- | --- |
| **导出存档** | 选保存位置，得到可供以后恢复的 `.xiansave` 文件。 |
| **导入存档** | 选同一枚徽章导出的 `.xiansave`，确认恢复，再为当前进度选一个备份保存位置。 |
| **保档升级** | 选 [应用固件 FoloToy-AI-Passport.bin](https://github.com/wuqi80/misty-sword-retreat-firmware/releases/latest/download/FoloToy-AI-Passport.bin)，再选操作前的备份保存位置。工具会校验固件及设备分区，只写入应用区。 |

备份会包含同一枚徽章的游戏进度及存储区设置，请保存在自己电脑上。用同版或支持该存档的新版本恢复；工具仅支持相同分区布局，发现不同会停止。Cardputer-Adv 和社区的 `-full.bin` 不适用。

工具使用 Espressif 的 [esptool](https://docs.espressif.com/projects/esptool/en/release-v4/esp32c3/esptool/basic-commands.html)。装好依赖后，操作全程在本机进行。
