# CatWand Prototype

一个基于猫咪视频姿态帧库的网页原型。移动鼠标时，页面会把鼠标当作逗猫棒，并从 337 帧完整视频画面中选择最接近当前方向的姿态。

## 预览

```bash
cd CatWandApp
python3 -m http.server 8765
```

然后打开：

```text
http://127.0.0.1:8765/
```

## 重新生成姿态素材

```bash
python3 scripts/prepare_assets.py \
  --video /Users/xpeng/Downloads/20260601_video_基于输入照片中的同一只猫，生成_132044_1.mp4 \
  --asset-dir Assets/Cat \
  --frame-count 337 \
  --mode full-frame \
  --format webp \
  --force
```

输出内容：

- `Assets/Cat/poses/*.webp`: 337 个完整视频姿态帧
- `Assets/Cat/cat_pose_config.json`: 姿态配置
- `Assets/Cat/qa/pose-contact-sheet.png`: 姿态检查图

## 当前版本说明

- 已实现：鼠标方向追踪、337 帧 full-frame 姿态库、方向姿态锁定、轻量轨迹段稳定、快速段内时间平滑、单帧切换、`hold/follow/catchUp` 真实猫咪反应模型、调试面板。
- 当前调参偏响应优先：慢速移动默认保持 `follow`；快速甩动超过约 `3000px/s` 才进入 `hold`，`hold` 会冻结当前姿态不乱看，稳定后切到目标方向，不再播放中间时间轴导致甩头。
- 暂未实现：桌面悬浮窗、点击穿透、系统菜单栏、完整状态机。
- 当前版本不抠图、不裁剪，优先验证动作清晰度和自然度；如果要做最终桌面宠物，后续再单独做高质量透明素材。
