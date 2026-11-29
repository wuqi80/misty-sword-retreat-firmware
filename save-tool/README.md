# 雾山小筑保档工具

适用于已安装《雾山小筑》的 FoloToy AI Passport 徽章。可以用这个工具导出存档，再用社区页面安装新版，最后用同一个工具导入存档。

## 打开工具

1. 下载并解压 [misty-save-tool.zip](https://github.com/wuqi80/misty-sword-retreat-firmware/releases/download/save-tool-v1.0.0/misty-save-tool.zip)。
2. 安装 Python 3.10 或更新版本，需包含 Tkinter。Windows 和 macOS 可用 [Python 官方安装包](https://www.python.org/downloads/)。首次在解压目录打开终端，运行 `python -m pip install -r requirements.txt`。macOS 若命令是 `python3`，以下两条命令都用 `python3`。
3. 用数据线连接徽章，在解压目录运行 `python misty_save.py`。窗口中选择徽章串口。操作时设备会重启，请保持 USB 连接。

## 用社区一键安装更新并保留存档

1. 在工具里连接徽章，点「导出存档」。等工具显示导出成功，把 `.xiansave` 文件留在电脑上。
2. 打开[社区《雾山小筑》页面](https://ai-passport.folotoy.cn/plays/2754/)安装最新版，等徽章重启进入游戏。安装完成后，关闭社区安装窗口，释放串口。
3. 回到保档工具，选同一枚徽章的串口，点「导入存档」，选择第 1 步的 `.xiansave` 文件并确认。等徽章再次重启，在游戏中检查原来的进度。

这条流程需要新版本继续支持原有存档和分区布局。社区一键安装可能清除设备上的存档，请确认导出成功后再安装。

## 直接刷应用固件与各按钮用法

| 操作 | 用法 |
| --- | --- |
| **导出存档** | 选保存位置，得到可供以后恢复的 `.xiansave` 文件。 |
| **导入存档** | 选同一枚徽章导出的 `.xiansave`，确认恢复，再为当前进度选一个备份保存位置。 |
| **保档升级** | 选 [应用固件 FoloToy-AI-Passport.bin](https://github.com/wuqi80/misty-sword-retreat-firmware/releases/latest/download/FoloToy-AI-Passport.bin)，再选操作前的备份保存位置。工具会校验固件及设备分区，只写入应用区。 |

备份会包含同一枚徽章的游戏进度及存储区设置，请保存在自己电脑上。用同版或支持该存档的新版本恢复；工具仅支持相同分区布局，发现不同会停止。Cardputer-Adv 存档不适用。社区的 `-full.bin` 由社区安装器处理，工具的「保档升级」输入为独立应用固件。

工具使用 Espressif 的 [esptool](https://docs.espressif.com/projects/esptool/en/release-v4/esp32c3/esptool/basic-commands.html)。装好依赖后，操作全程在本机进行。
