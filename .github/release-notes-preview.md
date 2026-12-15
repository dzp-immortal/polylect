# Polylect 0.0.1 preview

**这是预览版，不是验收发布。** 它可以安装、可以试着说，但 G6 验收
（20 条真实录音、母语者听评、SCED、可懂度）尚未执行，所以它不是
签字发布件。

## 下载

三个资产，按设备选一个：

| 资产 | 用途 |
|---|---|
| `polylect-0.0.1-preview-debug.apk` | Android（arm64-v8a、x86_64） |
| `polylect-tui-0.0.1-x86_64-linux.tar.gz` | 任意 Linux 桌面，解压即用 |
| `polylect-tui-0.0.1preview.3-1-x86_64.pkg.tar.zst` | Arch Linux 包 |

### Android

1. 在手机上允许「安装未知来源应用」。
2. 如果装过旧预览版且提示签名不一致，先卸载旧版再安装（预览版使用 CI 的临时 debug 签名）。
3. 安装后打开，允许麦克风权限。
4. 选一个场景，按「录一条」，说一个词。

### Linux 终端

```bash
tar xzf polylect-tui-0.0.1-x86_64-linux.tar.gz
./polylect-tui-0.0.1-x86_64-linux/polylect-tui
```

需要终端支持 ANSI，麦克风通过 ALSA（PipeWire 系统装 `pipewire-alsa`）。

### Arch Linux

```bash
sudo pacman -U polylect-tui-0.0.1preview.3-1-x86_64.pkg.tar.zst
polylect-tui
```

或者从源码构建：`cd packaging/arch && makepkg -si`（仓库里有 PKGBUILD）。

## 它做什么

- 用 48 kHz 单声道录音，纯 DSP 量音高曲线与时长。
- 和该调型的模板比较，给出**一个**主焦点与下一步动作。
- 没有 0–100 分，没有「保证学会」。
- 噪声太大时显示「这次不计掌握度」，这是拒评闸，不是失败。

## 已知限制

- Android 与 TUI 共用同一份练习内容：六个场景都可选，每个场景有真实单字条目，可点「下一条」切换。
- 还没有示范音频与完整对话流程（缺少真人录音）。
- debug 签名，不是发布签名。

## 隐私

录音只在设备内存里参与一次评分，不上传、不保存、不收集遥测。
应用没有 `INTERNET` 权限。

## 许可

应用与内容 GPL-3.0；测量内核 `engine/` 与 `engine/ffi/` Apache-2.0。

## 校验

各资产的 SHA-256 见 job summary 与下方说明；下载后可对比：

```bash
sha256sum polylect-0.0.1-preview-debug.apk
sha256sum polylect-tui-0.0.1preview.3-1-x86_64.pkg.tar.zst
```