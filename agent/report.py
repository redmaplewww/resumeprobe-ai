import os
import json
from datetime import datetime
from fpdf import FPDF

FONT_DIR = r"C:\Windows\Fonts"
FONT_SIMHEI = os.path.join(FONT_DIR, "simhei.ttf")
FONT_SIMSUN = os.path.join(FONT_DIR, "simsun.ttc")

COLOR_TITLE = (30, 60, 114)
COLOR_HEADING = (44, 62, 80)
COLOR_ACCENT = (41, 128, 185)
COLOR_RED = (192, 57, 43)
COLOR_GREEN = (39, 174, 96)
COLOR_ORANGE = (243, 156, 18)
COLOR_GRAY = (127, 140, 141)
COLOR_LIGHT_BG = (236, 240, 241)
COLOR_WHITE = (255, 255, 255)
COLOR_BLACK = (33, 33, 33)
COLOR_DARK = (52, 73, 94)


def _score_color(score: int, max_score: int = 10):
    ratio = score / max_score
    if ratio >= 0.7:
        return COLOR_GREEN
    elif ratio >= 0.4:
        return COLOR_ORANGE
    return COLOR_RED


def _conclusion_color(conclusion: str):
    if "推荐" in conclusion and "不" not in conclusion:
        return COLOR_GREEN
    if "待定" in conclusion:
        return COLOR_ORANGE
    return COLOR_RED


class ReportPDF(FPDF):
    def __init__(self):
        super().__init__()
        self.add_font("SimHei", "", FONT_SIMHEI)
        self.add_font("SimHei", "B", FONT_SIMHEI)
        self.set_auto_page_break(auto=True, margin=20)

    def header(self):
        if self.page_no() > 1:
            self.set_font("SimHei", "", 8)
            self.set_text_color(*COLOR_GRAY)
            self.cell(0, 6, "简历审查报告 - Resume Review Agent", align="R")
            self.ln(8)

    def footer(self):
        self.set_y(-15)
        self.set_font("SimHei", "", 8)
        self.set_text_color(*COLOR_GRAY)
        self.cell(0, 10, f"第 {self.page_no()}/{{nb}} 页", align="C")

    def section_title(self, title: str):
        self.set_font("SimHei", "B", 14)
        self.set_text_color(*COLOR_TITLE)
        self.set_fill_color(*COLOR_TITLE)
        self.cell(4, 10, "", fill=True)
        self.cell(0, 10, f"  {title}", new_x="LMARGIN", new_y="NEXT")
        self.ln(2)

    def sub_title(self, title: str):
        self.set_font("SimHei", "B", 11)
        self.set_text_color(*COLOR_HEADING)
        self.cell(0, 8, title, new_x="LMARGIN", new_y="NEXT")

    def body_text(self, text: str):
        self.set_font("SimHei", "", 10)
        self.set_text_color(*COLOR_BLACK)
        self.multi_cell(0, 6, text)
        self.ln(1)

    def key_value(self, key: str, value: str, key_w: float = 40):
        self.set_font("SimHei", "", 10)
        self.set_text_color(*COLOR_GRAY)
        self.cell(key_w, 6, key)
        self.set_text_color(*COLOR_BLACK)
        self.cell(0, 6, str(value), new_x="LMARGIN", new_y="NEXT")

    def kv_table(self, data: dict, col_widths: tuple = (50, 130)):
        for k, v in data.items():
            if not v:
                v = "-"
            self.set_font("SimHei", "", 10)
            self.set_fill_color(*COLOR_LIGHT_BG)
            self.set_text_color(*COLOR_DARK)
            self.cell(col_widths[0], 7, f"  {k}", fill=True, border=1)
            self.set_text_color(*COLOR_BLACK)
            self.cell(col_widths[1], 7, f"  {v}", border=1, new_x="LMARGIN", new_y="NEXT")

    def score_bar(self, label: str, score: int, max_score: int, weight: float):
        bar_w = 80
        filled = bar_w * (score / max_score)
        color = _score_color(score, max_score)

        self.set_font("SimHei", "", 10)
        self.set_text_color(*COLOR_DARK)
        self.cell(45, 7, label)

        self.set_fill_color(220, 220, 220)
        self.cell(bar_w, 7, "", fill=True)
        self.set_fill_color(*color)
        if filled > 0:
            x = self.get_x() - bar_w
            self.rect(x, self.get_y(), filled, 7, "F")

        self.set_font("SimHei", "B", 10)
        self.set_text_color(*color)
        self.cell(25, 7, f"  {score}/{max_score}")
        self.set_font("SimHei", "", 9)
        self.set_text_color(*COLOR_GRAY)
        pct = f"{weight:.0%}"
        self.cell(0, 7, f"  权重 {pct}", new_x="LMARGIN", new_y="NEXT")

    def bullet_list(self, items: list, indent: float = 10, bullet: str = "  - "):
        self.set_font("SimHei", "", 10)
        self.set_text_color(*COLOR_BLACK)
        for item in items:
            self.set_x(self.l_margin + indent)
            self.multi_cell(0, 6, f"{bullet}{item}")
        self.ln(1)

    def highlight_box(self, title: str, items: list, color: tuple, icon: str):
        self.set_fill_color(*color)
        self.set_draw_color(*color)
        self.rect(self.l_margin, self.get_y(), 190, 0.8, "F")
        self.ln(3)
        self.set_font("SimHei", "B", 11)
        self.set_text_color(*color)
        self.cell(0, 8, f"  {icon} {title}", new_x="LMARGIN", new_y="NEXT")
        self.bullet_list(items, indent=5)
        self.ln(1)

    def conclusion_badge(self, conclusion: str, total_score: int):
        color = _conclusion_color(conclusion)
        self.set_fill_color(*color)
        self.set_text_color(*COLOR_WHITE)
        self.set_font("SimHei", "B", 16)
        badge_text = f"  {conclusion}  |  {total_score}/100  "
        badge_w = self.get_string_width(badge_text) + 20
        x = (210 - badge_w) / 2
        self.set_x(x)
        self.cell(badge_w, 14, badge_text, align="C", fill=True, new_x="LMARGIN", new_y="NEXT")
        self.ln(4)


def build_report(
    parsed: dict,
    inspection_results: dict,
    score_report: dict,
    target_position: str,
    output_path: str,
):
    from .config import INSPECTION_DIMENSIONS

    pdf = ReportPDF()
    pdf.alias_nb_pages()
    pdf.add_page()

    basic = parsed.get("basic_info", {}) if parsed else {}
    name = basic.get("name", "未知")

    # ── 封面区 ──
    pdf.ln(10)
    pdf.set_font("SimHei", "B", 24)
    pdf.set_text_color(*COLOR_TITLE)
    pdf.cell(0, 14, "简历审查报告", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("SimHei", "", 12)
    pdf.set_text_color(*COLOR_GRAY)
    pdf.cell(0, 8, "Resume Review Agent v1.0", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)

    pdf.set_draw_color(*COLOR_ACCENT)
    pdf.set_line_width(0.5)
    pdf.line(30, pdf.get_y(), 180, pdf.get_y())
    pdf.ln(6)

    info_data = {
        "候选人": name,
        "应聘岗位": target_position,
        "简历声称岗位": parsed.get("target_position", "-") if parsed else "-",
        "预期薪资": parsed.get("expected_salary") or "未提供" if parsed else "未提供",
        "学历": f"{basic.get('education', '-')} | {basic.get('major', '-')}" if basic else "-",
        "年龄": str(basic.get("age", "-")) if basic else "-",
        "审查时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    pdf.kv_table(info_data)
    pdf.ln(4)

    total_score = score_report.get("total_score", 0) if score_report else 0
    conclusion = score_report.get("conclusion", "未评估") if score_report else "未评估"
    pdf.conclusion_badge(conclusion, total_score)

    summary = score_report.get("summary", "") if score_report else ""
    if summary:
        pdf.set_font("SimHei", "", 11)
        pdf.set_text_color(*COLOR_DARK)
        pdf.multi_cell(0, 7, f"总评：{summary}", align="C")
    pdf.ln(4)

    # ── 一、解析概况 ──
    pdf.section_title("一、解析概况")
    if parsed:
        work = parsed.get("work_experiences", [])
        projects = parsed.get("projects", [])
        skills = parsed.get("skills", [])
        pdf.key_value("工作经历", f"{len(work)} 段")
        for w in work:
            pdf.key_value("", f"  {w.get('period', '?')} | {w.get('company', '?')} | {w.get('role', '?')}", key_w=10)
        pdf.ln(1)
        pdf.key_value("项目经历", f"{len(projects)} 个")
        for i, p in enumerate(projects, 1):
            pdf.key_value("", f"  {i}. {p.get('name', '?')}", key_w=10)
        pdf.ln(1)
        pdf.key_value("技能数量", f"{len(skills)} 项")
    else:
        pdf.body_text("未解析")
    pdf.ln(2)

    # ── 二、各维度评分 ──
    pdf.section_title("二、各维度评分")
    for key, cfg in INSPECTION_DIMENSIONS.items():
        r = inspection_results.get(key, {})
        score = r.get("score", 0)
        pdf.score_bar(cfg["name"], score, 10, cfg["weight"])
    pdf.ln(4)

    # ── 三、维度详细分析 ──
    pdf.add_page()
    pdf.section_title("三、维度详细分析")
    for key, cfg in INSPECTION_DIMENSIONS.items():
        r = inspection_results.get(key, {})
        score = r.get("score", "?")
        color = _score_color(score) if isinstance(score, int) else COLOR_GRAY

        pdf.set_fill_color(*COLOR_LIGHT_BG)
        pdf.set_draw_color(*color)
        pdf.rect(pdf.l_margin, pdf.get_y(), 190, 0.6, "F")
        pdf.ln(2)

        pdf.set_font("SimHei", "B", 12)
        pdf.set_text_color(*color)
        dim_title = f"  {cfg['name']}  {score}/10  (权重 {cfg['weight']:.0%})"
        pdf.cell(0, 9, dim_title, new_x="LMARGIN", new_y="NEXT")

        findings = r.get("findings", [])
        if findings:
            pdf.bullet_list(findings, indent=5)

        evidence = r.get("evidence", "")
        if evidence:
            pdf.set_font("SimHei", "", 9)
            pdf.set_text_color(*COLOR_GRAY)
            pdf.multi_cell(0, 5, f"  关键证据：{evidence}")
        pdf.ln(4)

        if pdf.get_y() > 250:
            pdf.add_page()

    # ── 四、红旗与亮点 ──
    if score_report:
        if pdf.get_y() > 200:
            pdf.add_page()
        pdf.section_title("四、红旗警告与亮点")

        red_flags = score_report.get("red_flags", [])
        if red_flags:
            pdf.highlight_box("红旗警告", red_flags, COLOR_RED, "!")

        highlights = score_report.get("highlights", [])
        if highlights:
            pdf.highlight_box("亮点", highlights, COLOR_GREEN, "+")

    # ── 五、招聘建议 ──
    if score_report:
        if pdf.get_y() > 220:
            pdf.add_page()
        pdf.section_title("五、招聘建议")
        suggestion = score_report.get("suggestion", "")
        if suggestion:
            pdf.set_fill_color(*COLOR_LIGHT_BG)
            pdf.set_font("SimHei", "", 10)
            pdf.set_text_color(*COLOR_DARK)
            y_start = pdf.get_y()
            pdf.set_x(pdf.l_margin + 5)
            pdf.multi_cell(180, 7, suggestion)
        pdf.ln(4)

    # ── 六、评分明细 ──
    if pdf.get_y() > 200:
        pdf.add_page()
    pdf.section_title("六、评分计算明细")
    weighted_total = 0.0
    for key, cfg in INSPECTION_DIMENSIONS.items():
        r = inspection_results.get(key, {})
        s = r.get("score", 0)
        w = cfg["weight"]
        ws = round(s * w * 10, 1)
        weighted_total += ws
        pdf.set_font("SimHei", "", 10)
        pdf.set_text_color(*COLOR_DARK)
        line = f"  {cfg['name']}  {s}/10 x {w:.0%} = {ws:.1f}分"
        pdf.cell(0, 7, line, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("SimHei", "B", 11)
    pdf.set_text_color(*COLOR_TITLE)
    pdf.cell(0, 8, f"  加权总分: {weighted_total:.1f} / 100", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    # ── 底部签名 ──
    pdf.set_font("SimHei", "", 8)
    pdf.set_text_color(*COLOR_GRAY)
    pdf.cell(0, 6, f"Generated by Resume Review Agent v1.0 | {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", align="C")

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    pdf.output(output_path)
    return output_path
