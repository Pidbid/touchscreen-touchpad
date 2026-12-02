# 🖐️ touchscreen-touchpad

**把触摸屏变成一块真正的 Linux 触摸板。**

<p>
  <img alt="Platform" src="https://img.shields.io/badge/platform-Ubuntu%2026.04-E95420?logo=ubuntu&logoColor=white">
  <img alt="Python" src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="libinput" src="https://img.shields.io/badge/powered%20by-libinput-4A90D9">
</p>

一块 5 点触控屏，一条命令，立刻获得笔记本级的操作体验：**轻点即点、双指滚动、按压拖拽、指针加速、手掌抑制**——全部由系统自带的 libinput 原生提供。

不用改内核，不用编译驱动，不用折腾 X11 配置。装上就能用。⚡

```sh
git clone https://github.com/Pidbid/touchscreen-touchpad.git
cd touchscreen-touchpad && ./install.sh
```

---

## ✨ 它让触摸屏脱胎换骨

普通 HID 触摸屏是**直接设备**：手指落在哪里，光标就到哪里，没有惯性、没有轻点、没有滚动，长按拖拽还容易误触。

`touchscreen-touchpad` 在中间加了一层「翻译」：

```mermaid
flowchart LR
  A[🖐️ 触摸屏 MT-B 触点] --> B[🔒 独占抓取]
  B --> C[🔁 映射 · 旋转 · 反转]
  C --> D[🖱️ uinput 虚拟触摸板]
  D --> E[⚙️ libinput]
  E --> F[✨ 指针加速<br/>轻点 · 双指滚动 · 手势]
```

系统看到的不再是一块触摸屏，而是一块**带真实物理尺寸的真触摸板**；剩下的手势、加速、撤销、边界逻辑，交给 libinput 这位行家。

| 体验 | 原生触摸屏 | touchscreen-touchpad |
|---|:---:|:---:|
| 指针加速与惯性 | ❌ | ✅ |
| 轻点即点击 | ❌ | ✅ |
| 双指滚动 | ❌ | ✅ |
| 按压拖拽 / 轻点拖拽 | ❌ | ✅ |
| 捏合、滑动等手势 | ❌ | ✅ |
| 手掌抑制 | ❌ | ✅ |
| 竖屏旋转映射 | ❌ | ✅ |
| 安装方式 | — | 一条命令 🎉 |

> ✅ 已在 Ubuntu 26.04 / GNOME Wayland 与一块 `SHI Touch` 5 点 MT-B 面板上实机验证：虚拟设备被 libinput 识别为触摸板，轻点能产生 `BTN_LEFT`，双指移动能触发滚动，旋转 90° 后尺寸与指针方向正确。

---

## 🚀 快速开始

### 1. 安装依赖

```sh
sudo apt install python3-evdev
```

### 2. 一键安装

```sh
./install.sh
```

脚本会为你做好所有事：

- 📦 安装 `~/.local/bin/touchscreen-touchpad`
- 🔧 注册 systemd 用户服务（图形会话启动即运行、掉线自动重启）
- 🔐 添加 `/etc/udev/rules.d/72-touchscreen-touchpad.rules`，让桌面用户无需 root 就能访问 `/dev/uinput` 与触摸屏
- ♻️ 重载 udev 并立即启动服务

> 请以**桌面用户**身份运行，而不是 `sudo ./install.sh`；脚本只在写 udev 规则时调用 `sudo`。

### 3. 打开轻点

进入 **设置 → 鼠标与触摸板**，你会看到新设备 **Touchscreen Touchpad**：

- 勾选 **轻点即点击**（面板没有物理按键）
- 按喜好调整自然滚动、指针速度与手势

搞定。现在用手指滚动网页、拖动窗口、双指翻页吧。🖱️

---

## 💡 适合谁

- 🖥️ 用便携屏 / 工控一体机跑 Linux 桌面的人
- 📱 把平板或触控笔记本改造成纯触摸操作的人
- 🔄 竖屏、倒装、旋转安装的显示设备
- 🧩 任何想让「点按」升级为「触摸板体验」的 MT-B 触摸屏

---

## 🎛️ 常用命令

```sh
# 看看系统里有哪些输入设备
touchscreen-touchpad --list

# 自动侦测并前台运行（推荐先这样调试）
touchscreen-touchpad --debug

# 指定设备节点
touchscreen-touchpad --device /dev/input/event21 --debug

# 按设备身份锁定，避免 event 编号漂移
touchscreen-touchpad --name "SHI Touch" --vendor 0x1a86 --product 0xe2e4
```

| 选项 | 作用 |
|---|---|
| `--device PATH` | 指定输入事件节点，支持 `event21` 简写 |
| `--name NAME` | 按设备名精确匹配 |
| `--vendor ID` / `--product ID` | 按 USB/HID ID 匹配，支持 `0x` 十六进制 |
| `--width-mm` / `--height-mm` | 覆盖有效触控区的物理尺寸 |
| `--rotate DEG` | 顺时针旋转映射角度 |
| `--invert-x` / `--invert-y` | 反转单个坐标轴 |
| `--no-touch-major` | 不转发接触面积（手掌抑制效果不佳时试试） |
| `--list` | 列出输入设备及其属性 |
| `--debug` | 输出设备选择与几何信息 |
| `--version` | 显示版本号 |

---

## 🧭 竖屏？倒装？一句话搞定

`--rotate` 顺时针旋转映射，90° 时虚拟触摸板的长宽会精确互换：

```sh
touchscreen-touchpad --rotate 90    # 逆时针转 90° / 竖屏
touchscreen-touchpad --rotate 180   # 倒装
touchscreen-touchpad --rotate 270   # 另一个竖屏方向
```

让服务永久生效：

```sh
systemctl --user edit touchscreen-touchpad.service
```

```ini
[Service]
ExecStart=
ExecStart=%h/.local/bin/touchscreen-touchpad --rotate 90
```

```sh
systemctl --user daemon-reload
systemctl --user restart touchscreen-touchpad.service
```

> 非 90° 倍数也支持，此时虚拟触摸板为旋转后的外接矩形，四角不属于有效区域；想要无死角就选最近的 90° 档位。方向不对就换 270°，或叠加 `--invert-x` / `--invert-y`。

---

## 🎚️ 手感微调

libinput 依据物理尺寸推算光标速度与手势阈值。如果光标太快或太慢，直接量出有效区域填入：

```sh
touchscreen-touchpad --width-mm 191.7 --height-mm 115.3
```

尺寸来源优先级：显式参数 → udev 的 `ID_INPUT_WIDTH_MM` / `ID_INPUT_HEIGHT_MM` → 触摸屏坐标轴分辨率 → 内置默认值。

- 方向反了？`--invert-x` / `--invert-y`
- 手掌误触？`--no-touch-major`（部分面板的接触面积数值不可靠）
- 找不到设备？先 `--list`，再用 `--name` / `--vendor` / `--product` 锁定

---

## 🩺 出问题了？

```sh
systemctl --user status touchscreen-touchpad.service
journalctl --user -u touchscreen-touchpad.service -f
libinput list-devices | grep -A12 -i "Touchscreen Touchpad"
```

确认虚拟设备真的被识别为触摸板：

```sh
udevadm info --query=property --name=/dev/input/eventN \
  | grep -E 'ID_INPUT_(TOUCHPAD|TOUCHSCREEN)'
```

虚拟设备必须带有 `ID_INPUT_TOUCHPAD=1`。

---

## ⚠️ 需要知道的几件事

- 🚫 **触摸屏独占**：守护进程运行时，物理触摸屏被 grab，不能再当普通触摸屏使用；停止服务即恢复。
- 👆 **没有物理按键**：请开启「轻点即点击」。
- 🔌 **外接设备定位**：GNOME 可能把它与笔记本内置触摸板分开显示，这是正常的。
- 🤝 **手势来自 libinput**：捏合、滑动等能力由系统提供，本项目负责把触点翻译对。
- 🧩 **兼容范围**：任何上报 slotted MT protocol B（`ABS_MT_SLOT`、`ABS_MT_TRACKING_ID`、`ABS_MT_POSITION_X/Y`）的触摸屏都应可用；已在 `1a86:e2e4 SHI Touch` 面板验证。

---

## 🧪 开发与测试

单元测试不需要触摸屏，也不需要 `/dev/uinput`：

```sh
uv sync
uv run python -m unittest discover -s tests -v
uv run python -m py_compile touchscreen_touchpad.py
```

依赖由 [uv](https://docs.astral.sh/uv/) 管理并锁定在 `uv.lock`。`uv sync` 会从源码编译 `evdev`，需要本地 C 编译器；也可以用 `uv build` 生成 wheel 与 sdist。

覆盖坐标映射、旋转与反转、能力声明、MT-B 到触摸板的事件帧翻译。端到端验证需要 udev 规则与 `/dev/uinput` 访问权限。

---

## 🗑️ 卸载

```sh
./uninstall.sh
```

停止并移除用户服务、可执行文件、systemd 单元与 udev 规则，干干净净。

---

## 📄 许可证

[MIT](LICENSE) © Pidbid

---

<p align="center">
  <b>如果它让你的触摸屏好用了，欢迎点个 ⭐ Star！</b><br>
  <sub>让更多人把触摸屏用成触摸板。</sub>
</p>