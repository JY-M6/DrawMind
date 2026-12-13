# 示例图纸与素材说明

本目录及 `static/samples/` 提供用于快速体验和自动化回归测试的机械工程示例图纸与辅助脚本：

- `mechanical_test_drawing.png` 及对应坐标描述 `mechanical_test_drawing.boxes.json`：由本目录绘制脚本生成的二维机械零件标准示例图，配合 `demo_ocr_text.txt` 支撑离线高保真 Demo 模式的原图坐标高亮与完整复核链路演示。
- `electrical_test_drawing.png`：保留用于历史兼容性测试的辅助示例图像资产（平台主业务范围聚焦二维机械零件图）。
- 真实生产级机械零件图测试集与双人签名真值见 `data/incoming/truth/`（遵循 `CC BY-SA 4.0` 许可协议，详细署名见 `data/incoming/ATTRIBUTION.md`）。