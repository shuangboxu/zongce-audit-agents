#!/usr/bin/env python
"""兼容入口：准备综测审核证据和 AI 视觉审核队列。

实际逻辑在 audit_materials.py 中，保留本文件是为了让“准备材料”和“完整审核”
两种叫法都能找到同一套无 OCR 流程。
"""

from __future__ import annotations

from audit_materials import main


if __name__ == "__main__":
    main()
