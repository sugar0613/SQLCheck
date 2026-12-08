# -*- coding: utf-8 -*-
"""
mindmap —— 生成「整体工作流程思维导图」PNG
================================================================
跑法：python run.py mindmap
输出：docs/工作流程思维导图.png（2400x1500，可直接插进汇报材料）
依赖：Pillow（pip install pillow）
"""

from __future__ import annotations

import os

from PIL import Image, ImageDraw, ImageFont

from .paths import DOCS_DIR, MINDMAP_PNG

OUT = str(MINDMAP_PNG)

W, H = 2400, 1700
BG = (247, 249, 252)
INK = (33, 41, 54)
MUTED = (108, 122, 137)

FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
FONT_REG = r"C:\Windows\Fonts\msyh.ttc"

CENTER = (1200, 820)

BRANCHES = [
    {
        "side": "left", "y": 330, "color": (46, 134, 222),
        "title": "① 输入与配置",
        "leaves": ["config.ini：主机 / 端口 / 账号", "库名（如 your_database）", "表筛选：单表 / 批量 / 前缀 / 排除", "字符集 utf8mb4"],
    },
    {
        "side": "left", "y": 820, "color": (22, 160, 133),
        "title": "② 主统计流程",
        "leaves": [
            "先按筛选规则定参与表清单",
            "主程序独立读一次表目录",
            "逐表 COUNT(*) 取精确条数",
            "按业务/明细/附件/日志分类",
            "汇总数据总条数与附件文件数",
            "附件按单元格解析，单行多文件逐个算",
        ],
    },
    {
        "side": "left", "y": 1310, "color": (142, 68, 173),
        "title": "③ 输出产物",
        "leaves": ["CSV：明细 + 汇总", "Excel：明细/汇总/核验差异", "控制台分类汇总打印"],
    },
    {
        "side": "right", "y": 439, "color": (230, 126, 34),
        "title": "④ 核验模块（v3 新增）",
        "leaves": [
            "每统计完一张表 → 立即独立复算",
            "走 COUNT(1) 子查询，另一条 SQL 路径",
            "独立分类函数再判一次表类型",
            "附件数用另一份解析实现复算",
            "目录差集查遗漏 + 查重复统计",
            "总数比对：不一致则重算（≤3 轮）",
            "仍不相等 → 判「未通过」不输出错数",
        ],
    },
    {
        "side": "right", "y": 924, "color": (30, 132, 73),
        "title": "⑤ 只读防线（核心红线）",
        "leaves": [
            "全部 SQL 先过白名单：SELECT/SHOW",
            "写关键字命中 → 客户端直接拦截",
            "游标级 GuardedCursor，绕不过去",
            "逐条审计 + 日志第七节留证",
            "只读测试 29 项：库文件哈希不变",
        ],
    },
    {
        "side": "right", "y": 1343, "color": (192, 57, 43),
        "title": "⑥ 工作日志（每次必生成）",
        "leaves": [
            "工作日志/工作日志_时间戳.md",
            "记录日期、库名、表数与条数",
            "记录核验过程与差异明细",
            "留人工确认栏（统计人/复核）",
        ],
    },
]

HEADER_W, HEADER_H = 380, 64
LEAF_W, LEAF_H, LEAF_GAP = 400, 52, 14
CENTER_W, CENTER_H = 470, 210


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def rounded(draw, box, radius, fill, outline=None, width=2):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def bezier(p0, p1, p2, p3, steps=90):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        x = (1 - t) ** 3 * p0[0] + 3 * (1 - t) ** 2 * t * p1[0] + 3 * (1 - t) * t ** 2 * p2[0] + t ** 3 * p3[0]
        y = (1 - t) ** 3 * p0[1] + 3 * (1 - t) ** 2 * t * p1[1] + 3 * (1 - t) * t ** 2 * p2[1] + t ** 3 * p3[1]
        pts.append((x, y))
    return pts


def main() -> None:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # 背景淡网格，提升印刷观感
    for x in range(0, W, 60):
        d.line([(x, 0), (x, H)], fill=(238, 242, 247), width=1)
    for y in range(0, H, 60):
        d.line([(0, y), (W, y)], fill=(238, 242, 247), width=1)

    f_center = font(FONT_BOLD, 46)
    f_center_sub = font(FONT_REG, 25)
    f_head = font(FONT_BOLD, 29)
    f_leaf = font(FONT_REG, 22)
    f_foot = font(FONT_REG, 20)

    # ---------------- 中心节点 ----------------
    cx, cy = CENTER
    box = [cx - CENTER_W // 2, cy - CENTER_H // 2, cx + CENTER_W // 2, cy + CENTER_H // 2]
    d.rounded_rectangle([box[0] + 6, box[1] + 8, box[2] + 6, box[3] + 8], radius=26, fill=(214, 221, 231))
    rounded(d, box, 26, (31, 58, 95))
    d.text((cx, cy - 34), "SQLCheck v3.4", font=f_center, fill=(255, 255, 255), anchor="mm")
    d.text((cx, cy + 22), "数据库条数 + 附件数量统计", font=f_center_sub, fill=(206, 222, 245), anchor="mm")
    d.text((cx, cy + 62), "统计 · 核验 · 只读 · 留痕", font=f_center_sub, fill=(160, 186, 220), anchor="mm")

    # ---------------- 各分支 ----------------
    for b in BRANCHES:
        color = b["color"]
        leaves = b["leaves"]
        n = len(leaves)
        block_h = HEADER_H + 12 + n * LEAF_H + (n - 1) * LEAF_GAP
        top = b["y"] - block_h // 2

        if b["side"] == "left":
            hx1, hx2 = 460, 840
            lx1, lx2 = 450, 850
        else:
            hx1, hx2 = 1560, 1940
            lx1, lx2 = 1550, 1950

        header_box = [hx1, top, hx2, top + HEADER_H]

        # 连线：中心节点内侧 -> 分支标题内侧，两端藏在色块下面，不留毛边
        if b["side"] == "left":
            start = (cx - CENTER_W // 2 + 26, cy)
            end = (hx2 - 26, top + HEADER_H // 2)
        else:
            start = (cx + CENTER_W // 2 - 26, cy)
            end = (hx1 + 26, top + HEADER_H // 2)
        midx = (start[0] + end[0]) / 2
        c1 = (midx, start[1])
        c2 = (midx, end[1])
        d.line(bezier(start, c1, c2, end), fill=color, width=7, joint="curve")

        # 标题胶囊
        rounded(d, header_box, 16, color)
        d.text(((hx1 + hx2) // 2, (header_box[1] + header_box[3]) // 2),
               b["title"], font=f_head, fill=(255, 255, 255), anchor="mm")

        # 叶子节点
        y = top + HEADER_H + 12
        for leaf in leaves:
            lbox = [lx1, y, lx2, y + LEAF_H]
            rounded(d, lbox, 12, (255, 255, 255), outline=(222, 228, 236), width=2)
            # 左侧色条
            rounded(d, [lx1, y, lx1 + 8, y + LEAF_H], 4, color)
            d.text((lx1 + 24, y + LEAF_H // 2), leaf, font=f_leaf, fill=INK, anchor="lm")
            y += LEAF_H + LEAF_GAP

    # ---------------- 页脚 ----------------
    d.line([(120, H - 92), (W - 120, H - 92)], fill=(222, 228, 236), width=2)
    d.text((120, H - 58),
           "流程要点：先定表范围（单表 / 批量 / 前缀 / 排除）→ 主程序统计 → 核验模块复算比对 → "
           "只读防线拦截审计 → 通过才输出 → 落地工作日志",
           font=f_foot, fill=MUTED, anchor="lm")
    d.text((W - 120, H - 58), "SQLCheck v3.4 · 工作流程思维导图",
           font=f_foot, fill=MUTED, anchor="rm")

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    img.save(OUT, "PNG")
    print(f"已生成：{OUT}")


if __name__ == "__main__":
    main()

