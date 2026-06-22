import json
from pathlib import Path


def load_json(path: Path):
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def ok(rs):
    return [r for r in rs if r.get("status") == "ok"]


def err(rs):
    return [r for r in rs if r.get("status") != "ok"]


def rec(rs):
    return [
        r
        for r in ok(rs)
        if "推荐" in r.get("conclusion", "") and "不" not in r.get("conclusion", "")
    ]


def pend(rs):
    return [r for r in ok(rs) if "待定" in r.get("conclusion", "")]


def rej(rs):
    return [r for r in ok(rs) if "不推荐" in r.get("conclusion", "")]


def sort_rs(rs):
    return sorted(ok(rs), key=lambda x: x.get("total_score", 0), reverse=True)


def dims(r):
    d = r.get("dims", {})
    parts = [
        d.get("match", "?"),
        d.get("authenticity", "?"),
        d.get("depth", "?"),
        d.get("credibility", "?"),
        d.get("education", "?"),
        d.get("formality", "?"),
        d.get("cost_performance", "?"),
    ]
    return "/".join(map(str, parts))


def make_report(rs, title, note):
    oks, errs = ok(rs), err(rs)
    lines = []
    lines.append(f"# {title}")
    lines.append("")
    lines.append(note)
    lines.append("")
    lines.append("## 一、批次结论")
    lines.append("")
    lines.append(f"- 总简历数：{len(rs)} 份")
    lines.append(f"- 成功审查：{len(oks)} 份")
    lines.append(f"- 处理失败：{len(errs)} 份")
    lines.append(f"- 推荐：{len(rec(rs))} 人")
    lines.append(f"- 待定：{len(pend(rs))} 人")
    lines.append(f"- 不推荐：{len(rej(rs))} 人")
    lines.append("")
    if rec(rs):
        top = sort_rs(rec(rs))[0]
        lines.append(
            f"- 本批最值得优先看的候选人：{top.get('name')}（{top.get('total_score')}分，{top.get('conclusion')}）"
        )
    else:
        lines.append("- 本批没有明确推荐候选人。")
    lines.append("")
    lines.append("## 二、总排名")
    lines.append("")
    lines.append(
        "| 排名 | 候选人 | 分数 | 结论 | 七维分数（匹配/真实/深度/可信/学历/正式/性价比） | 核心判断 |"
    )
    lines.append("|---:|---|---:|---|---|---|")
    for i, r in enumerate(sort_rs(rs), 1):
        summary = (r.get("summary") or "").replace("|", "/").replace("\n", " ")[:90]
        lines.append(
            f"| {i} | {r.get('name', '?')} | {r.get('total_score', '?')} | {r.get('conclusion', '?')} | {dims(r)} | {summary} |"
        )
    lines.append("")
    lines.append("## 三、推荐候选人")
    lines.append("")
    if rec(rs):
        for r in sort_rs(rec(rs)):
            lines.append(
                f"### {r.get('name')}：{r.get('total_score')}分 / {r.get('conclusion')}"
            )
            lines.append(f"- 总评：{r.get('summary', '')}")
            if r.get("highlights"):
                lines.append(
                    f"- 亮点：{'；'.join(map(str, r.get('highlights', [])[:4]))}"
                )
            if r.get("red_flags"):
                lines.append(
                    f"- 风险：{'；'.join(map(str, r.get('red_flags', [])[:4]))}"
                )
            lines.append(f"- 建议：{r.get('suggestion', '')}")
            lines.append("")
    else:
        lines.append("无。")
        lines.append("")
    lines.append("## 四、待定候选人")
    lines.append("")
    if pend(rs):
        for r in sort_rs(pend(rs)):
            lines.append(
                f"- {r.get('name')}：{r.get('total_score')}分。{r.get('summary', '')[:120]}"
            )
    else:
        lines.append("无。")
    lines.append("")
    lines.append("## 五、不推荐候选人")
    lines.append("")
    if rej(rs):
        for r in sort_rs(rej(rs)):
            flags = "；".join(map(str, r.get("red_flags", [])[:3])) or r.get(
                "summary", ""
            )
            lines.append(
                f"- {r.get('name')}：{r.get('total_score')}分。主要问题：{flags[:180]}"
            )
    else:
        lines.append("无。")
    lines.append("")
    if errs:
        lines.append("## 六、处理失败")
        lines.append("")
        for r in errs:
            lines.append(
                f"- `{Path(r.get('file', '')).name}`：{r.get('error', '')[:160]}"
            )
        lines.append("")
    return "\n".join(lines)


def main():
    latest = load_json(Path("output/review_results.json"))

    latest_report = make_report(
        latest,
        "QQ 邮箱简历审查完整报告",
        "本报告基于 resumes/ 目录下的真实 PDF 简历，完整走 parser.parse -> 两轮审查 -> scorer.score -> build_report。",
    )
    latest_path = Path("output/完整审查报告.md")
    latest_path.write_text(latest_report, encoding="utf-8")

    print(f"报告: {latest_path}")
    print(f"审查数量: {len(latest)}")


if __name__ == "__main__":
    main()
