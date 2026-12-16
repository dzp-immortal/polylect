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
3. 安装后打开直接进入**课程模式**：7 个单元 / 31 节课 / 52 个活动。
4. 选一课，按活动顺序看目标、内容和文本回退；需要产出时按「录一条」并允许麦克风权限，说展示的单字。旧「单字诊断」入口仍保留在课程页按钮中。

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

- **课程优先**：Orientation + 6 个场景单元，共 31 节课 / 52 个活动；每课有目标、活动说明、文本回退和 can-do 提示。
- **练习态与测试态分离**：练习录音复用现有 DSP 诊断与下一步反馈；测试态首次尝试先记录结果，不即时给过程反馈/重试，重试另记练习。
- 用 48 kHz 单声道录音，纯 DSP 量音高曲线与时长；和该调型的模板比较，给出**一个**主焦点与下一步动作。
- 没有 0–100 分，没有「保证学会」；噪声太大时显示「这次不计掌握度」，这是拒评闸，不是失败。
- Android 与 TUI 共用同一份课程/练习 TSV；旧「单字诊断」入口保留。

## 已知限制

- **还没有真人示范音、听辨 HVPT 与完整对话音频**：缺音频的活动显示文本/罗马字/释义回退，听力目标标为待补，不冒充听力训练。
- **课程/活动进度只在本次打开期间保留**（进程内），重启会重置；这是本预览切片的已知限制。
- **检测的是录音声学诊断，不是自动口语/语法评分**；录音只在设备内存中分析一次。
- debug 签名，不是发布签名；正式 0.0.1 仍需真人试点/验收与签字。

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