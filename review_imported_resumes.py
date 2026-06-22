"""Review resumes downloaded by qq_import_recent.py and build a consolidated report."""

import json
import os
import sys
import time
import traceback
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent.config import INSPECTION_DIMENSIONS
from agent.inspector import Inspector
from agent.llm import LLM
from agent.parser import Parser
from agent.scorer import Scorer
from agent.report import build_report


TARGET = "AI开发工程师（工业/电商方案落地方向）"
INPUT_DIR = "resumes"
OUTPUT_DIR = "output"
OUT_JSON = "output/review_results.json"
OUT_MD = "output/完整审查报告.md"
MAX_WORKERS = 7


def calc_weighted(results: dict) -> float:
    total = 0.0
    for key, cfg in INSPECTION_DIMENSIONS.items():
        r = results.get(key)
        if r and "score" in r:
            total += r["score"] * cfg["weight"]
    return round(total * 10, 1)


def conclusion_from_score(score: float) -> str:
    if score >= 50:
        return "推荐"
    if score >= 35:
        return "待定"
    return "不推荐"


def safe_read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def atomic_write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def get_candidate_name(parsed: dict, file_path: str) -> str:
    stem = Path(file_path).stem
    import re

    m = re.search(r"】(.+?)_(?:一年以内|\d+年)$", stem)
    if m:
        return m.group(1).strip()
    m = re.search(r"】(.+)$", stem)
    if m:
        return m.group(1).strip()

    name = parsed.get("basic_info", {}).get("name") if parsed else None
    if name and str(name).strip() and str(name).strip() != "未知":
        return str(name).strip()
    # Keep the most useful suffix when the downloaded filename contains sender/date noise.
    for marker in ["12-20K", "11-22K"]:
        if marker in stem:
            return stem.split(marker)[-1].strip("_ -") or stem[-30:]
    return stem[-40:]


def guess_name_from_text(raw_text: str, file_path: str) -> str:
    # Try common resume top-line patterns first.
    lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
    for line in lines[:12]:
        m = re_match_name(line)
        if m:
            return m
    return get_candidate_name({}, file_path)


def re_match_name(line: str) -> str | None:
    import re

    line = re.sub(r"[^\u4e00-\u9fffA-Za-z·\s-]", " ", line)
    line = re.sub(r"\s+", " ", line).strip()
    # Chinese names, 2-4 chars, often appear alone near the top.
    if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", line):
        return line
    m = re.search(r"(?:姓名|候选人)[:：\s]+([\u4e00-\u9fff]{2,4})", line)
    if m:
        return m.group(1)
    return None


def build_deterministic_report(name: str, inspection: dict, weighted: float) -> dict:
    low_dims = []
    high_dims = []
    for key, cfg in INSPECTION_DIMENSIONS.items():
        score = inspection.get(key, {}).get("score", 0)
        if isinstance(score, int) and score <= 3:
            low_dims.append(cfg["name"])
        if isinstance(score, int) and score >= 7:
            high_dims.append(cfg["name"])

    red_flags = []
    highlights = []
    for key, cfg in INSPECTION_DIMENSIONS.items():
        r = inspection.get(key, {})
        score = r.get("score", 0)
        findings = r.get("findings", [])
        if isinstance(score, int) and score <= 4:
            for f in findings[:2]:
                if len(red_flags) < 6:
                    red_flags.append(f"{cfg['name']}：{f}")
        elif isinstance(score, int) and score >= 6:
            for f in findings[:1]:
                if len(highlights) < 4:
                    highlights.append(f"{cfg['name']}：{f}")

    conclusion = conclusion_from_score(weighted)
    summary = f"{name} 加权分 {weighted}/100，结论为{conclusion}。"
    if low_dims:
        summary += f"主要短板集中在：{'、'.join(low_dims)}。"
    if high_dims:
        summary += f"相对优势为：{'、'.join(high_dims)}。"

    if conclusion == "推荐":
        suggestion = "建议进入技术面试，重点核实项目真实性、生产环境细节和AI落地深度。"
    elif conclusion == "待定":
        suggestion = "建议只在候选池不足时补充沟通，面试需重点追问红旗项。"
    else:
        suggestion = "不建议推进，除非有额外强背书或岗位要求显著降低。"

    return {
        "total_score": round(weighted),
        "weighted_base_score": weighted,
        "conclusion": conclusion,
        "summary": summary,
        "red_flags": red_flags[:6],
        "highlights": highlights[:4],
        "suggestion": suggestion,
    }


def review_one(file_path: str) -> dict:
    started = time.time()
    llm = LLM()
    parser = Parser(llm)
    inspector = Inspector(llm)
    scorer = Scorer(llm)

    try:
        raw_text = parser.load_file(file_path)
    except Exception as exc:
        name = get_candidate_name({}, file_path)
        return {
            "file": file_path,
            "name": name,
            "status": "skip",
            "error": f"PDF文本不可读，已跳过: {str(exc)[:120]}",
            "total_score": 0,
            "conclusion": "跳过",
            "elapsed_sec": round(time.time() - started, 1),
        }

    parsed = parser.parse()
    parsed["target_position"] = TARGET

    parsed_name = parsed.get("basic_info", {}).get("name", "")
    if parsed_name and str(parsed_name).strip() and str(parsed_name).strip() != "未知":
        name = str(parsed_name).strip()
    else:
        name = get_candidate_name({}, file_path)

    salary = parsed.get("expected_salary") or "（简历未写明预期薪资）"

    inspection = inspector.inspect_two_round(raw_text, TARGET, "", salary)
    weighted = calc_weighted(inspection)
    report = scorer.score(parsed, inspection, salary)

    out_root = Path(os.environ.get("REVIEW_OUT_JSON", OUT_JSON)).resolve().parent
    report_dir = out_root / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    pdf_name = f"{name}_审查报告.pdf"
    pdf_path = report_dir / pdf_name
    try:
        build_report(parsed, inspection, report, TARGET, str(pdf_path))
    except Exception as exc:
        report["pdf_error"] = str(exc)

    dims = {key: inspection.get(key, {}).get("score") for key in INSPECTION_DIMENSIONS}
    red_flags = report.get("red_flags", [])
    highlights = report.get("highlights", [])
    conclusion = report.get("conclusion") or conclusion_from_score(weighted)

    return {
        "file": file_path,
        "name": name,
        "target_position": TARGET,
        "salary": salary,
        "weighted_score": weighted,
        "total_score": report.get("total_score", round(weighted)),
        "conclusion": report.get("conclusion", conclusion),
        "summary": report.get("summary", ""),
        "suggestion": report.get("suggestion", ""),
        "red_flags": red_flags,
        "highlights": highlights,
        "dims": dims,
        "inspection": inspection,
        "code_analysis": inspector._code_analysis,
        "parsed_basic_info": parsed.get("basic_info", {}),
        "pdf_report": str(pdf_path),
        "elapsed_sec": round(time.time() - started, 1),
        "status": "ok",
    }


def build_markdown(results: list[dict], out_path: Path) -> None:
    ok = [r for r in results if r.get("status") == "ok"]
    errors = [r for r in results if r.get("status") != "ok"]
    ok_sorted = sorted(ok, key=lambda r: r.get("total_score", 0), reverse=True)
    recommended = [
        r
        for r in ok_sorted
        if "推荐" in r.get("conclusion", "") and "不" not in r.get("conclusion", "")
    ]
    pending = [r for r in ok_sorted if "待定" in r.get("conclusion", "")]
    rejected = [r for r in ok_sorted if "不推荐" in r.get("conclusion", "")]

    lines = []
    lines.append("# 最近三天 QQ 邮箱简历完整审查报告")
    lines.append("")
    lines.append(f"- 目标岗位：{TARGET}")
    lines.append(f"- 成功审查：{len(ok)} 份")
    lines.append(f"- 失败/跳过：{len(errors)} 份")
    lines.append(
        f"- 推荐：{len(recommended)} 人；待定：{len(pending)} 人；不推荐：{len(rejected)} 人"
    )
    lines.append("")

    lines.append("## 总排名")
    lines.append("")
    lines.append(
        "| 排名 | 候选人 | 分数 | 结论 | 匹配 | 真实 | 深度 | 可信 | 学历 | 正式 | 性价比 |"
    )
    lines.append("|---:|---|---:|---|---:|---:|---:|---:|---:|---:|---:|")
    for i, r in enumerate(ok_sorted, 1):
        d = r.get("dims", {})
        lines.append(
            f"| {i} | {r.get('name', '?')} | {r.get('total_score', '?')} | {r.get('conclusion', '?')} | "
            f"{d.get('match', '?')} | {d.get('authenticity', '?')} | {d.get('depth', '?')} | "
            f"{d.get('credibility', '?')} | {d.get('education', '?')} | {d.get('formality', '?')} | {d.get('cost_performance', '?')} |"
        )
    lines.append("")

    lines.append("## 推荐优先级")
    lines.append("")
    if recommended:
        for r in recommended:
            lines.append(
                f"### {r.get('name')} — {r.get('total_score')}分 / {r.get('conclusion')}"
            )
            lines.append(f"- 总评：{r.get('summary', '')}")
            if r.get("highlights"):
                lines.append(
                    f"- 亮点：{'；'.join(map(str, r.get('highlights', [])[:3]))}"
                )
            if r.get("red_flags"):
                lines.append(
                    f"- 风险：{'；'.join(map(str, r.get('red_flags', [])[:3]))}"
                )
            lines.append(f"- 文件：`{r.get('file')}`")
            lines.append("")
    else:
        lines.append("无明确推荐候选人。")
        lines.append("")

    lines.append("## 待定候选人")
    lines.append("")
    for r in pending:
        lines.append(f"### {r.get('name')} — {r.get('total_score')}分")
        lines.append(f"- 总评：{r.get('summary', '')}")
        if r.get("red_flags"):
            lines.append(
                f"- 主要风险：{'；'.join(map(str, r.get('red_flags', [])[:4]))}"
            )
        lines.append(f"- 建议：{r.get('suggestion', '')}")
        lines.append(f"- 文件：`{r.get('file')}`")
        lines.append("")

    lines.append("## 不推荐候选人")
    lines.append("")
    for r in rejected:
        lines.append(f"### {r.get('name')} — {r.get('total_score')}分")
        if r.get("red_flags"):
            lines.append(f"- 红旗：{'；'.join(map(str, r.get('red_flags', [])[:4]))}")
        else:
            lines.append(f"- 总评：{r.get('summary', '')}")
        lines.append(f"- 文件：`{r.get('file')}`")
        lines.append("")

    if errors:
        lines.append("## 处理失败")
        lines.append("")
        for r in errors:
            lines.append(f"- `{r.get('file')}`：{r.get('error')}")
        lines.append("")

    out_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    input_dir = Path(os.environ.get("INPUT_DIR", INPUT_DIR)).resolve()
    out_json = Path(os.environ.get("REVIEW_OUT_JSON", OUT_JSON)).resolve()
    out_md = Path(os.environ.get("REVIEW_OUT_MD", OUT_MD)).resolve()
    (out_json.parent / "reports").mkdir(parents=True, exist_ok=True)

    files = sorted({str(f.resolve()) for f in input_dir.glob("*.[pP][dD][fF]")})
    print(f"待审查文件: {len(files)}（来源目录: {input_dir}）")

    results = safe_read_json(out_json, [])
    done = {r.get("file") for r in results if r.get("status") == "ok"}
    pending = [p for p in files if p not in done]
    print(f"已完成: {len(done)}；待处理: {len(pending)}")

    def wrapped(path: str) -> dict:
        try:
            return review_one(path)
        except Exception as exc:
            err_str = str(exc)
            if "致命错误" in err_str or "FatalAPIError" in type(exc).__name__:
                print(f"\n!!! 致命API错误，立即中止整个批次 !!!")
                print(f"!!! {err_str[:300]}")
                raise
            if "不可读" in err_str or "OCR" in err_str or "扫描件" in err_str:
                return {
                    "file": path,
                    "name": get_candidate_name({}, path),
                    "status": "skip",
                    "error": f"PDF文本不可读，已跳过: {err_str[:120]}",
                    "total_score": 0,
                    "conclusion": "跳过",
                }
            return {
                "file": path,
                "status": "error",
                "error": str(exc),
                "traceback": traceback.format_exc(),
            }

    if pending:
        try:
            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
                futures = {pool.submit(wrapped, p): p for p in pending}
                for idx, fut in enumerate(as_completed(futures), 1):
                    result = fut.result()
                    results.append(result)
                    atomic_write_json(out_json, results)
                    build_markdown(results, out_md)
                    status = result.get("status")
                    name = result.get("name") or Path(result.get("file", "")).name
                    score = result.get("total_score", "?")
                    conclusion = result.get("conclusion", status)
                    print(
                        f"[{idx}/{len(pending)}] {name} -> {score}分 / {conclusion} ({status})"
                    )
        except Exception as exc:
            print(f"\n!!! 批处理已中止: {str(exc)[:300]}")
            print(f"!!! 已完成 {len(results)} 份，结果已保存")
            atomic_write_json(out_json, results)
            build_markdown(results, out_md)
            return

    build_markdown(results, out_md)
    print("\n完成")
    print(f"JSON: {out_json}")
    print(f"MD: {out_md}")


if __name__ == "__main__":
    main()
