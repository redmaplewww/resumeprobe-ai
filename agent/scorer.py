from .config import INSPECTION_DIMENSIONS, SCORER_PROMPT
from .llm import LLM


class Scorer:
    def __init__(self, llm: LLM):
        self.llm = llm
        self.report = None

    def score(self, parsed: dict, inspection_results: dict, salary_info: str = "") -> dict:
        inspection_text = self._format_inspection(inspection_results)
        weighted = self._calc_weighted(inspection_results)

        prompt = SCORER_PROMPT.format(
            target_position=parsed.get("target_position", "未知"),
            name=parsed.get("basic_info", {}).get("name", "未知"),
            salary_info=salary_info or "（未提供）",
            weighted_score=round(weighted),
            inspection_results=inspection_text,
        )
        llm_result = self.llm.chat_json("你是资深招聘总监，只输出JSON。", prompt)
        llm_result["total_score"] = max(1, min(100, round(weighted)))
        llm_result["weighted_base_score"] = weighted
        self.report = llm_result
        return self.report

    def _calc_weighted(self, results: dict) -> float:
        total = 0.0
        for key, cfg in INSPECTION_DIMENSIONS.items():
            r = results.get(key)
            if r and "score" in r:
                total += r["score"] * cfg["weight"]
        return round(total * 10, 1)

    def _format_inspection(self, results: dict) -> str:
        parts = []
        for key, cfg in INSPECTION_DIMENSIONS.items():
            r = results.get(key, {})
            parts.append(
                f"【{cfg['name']}】评分: {r.get('score', '?')}/10\n"
                f"发现: {'; '.join(r.get('findings', []))}\n"
                f"证据: {r.get('evidence', '无')}"
            )
        return "\n\n".join(parts)

    def display(self) -> str:
        if not self.report:
            return "尚未打分，请先执行 score"

        r = self.report
        name = getattr(self, "_name", "")
        pos = getattr(self, "_position", "")

        lines = [
            "=" * 50,
            "          简历审查报告",
            "=" * 50,
            f"候选人: {name or '未知'}",
            f"应聘岗位: {pos or '未知'}",
            "-" * 50,
            f"加权基础分: {r.get('weighted_base_score', '?')}/100",
            f"综合评分: {r.get('total_score', '?')}/100",
            f"总评: {r.get('summary', '?')}",
            f"结论: 【{r.get('conclusion', '?')}】",
            "-" * 50,
            "红旗警告:",
        ]
        for rf in r.get("red_flags", []):
            lines.append(f"  ! {rf}")
        lines.append("-" * 50)
        lines.append("亮点:")
        for h in r.get("highlights", []):
            lines.append(f"  + {h}")
        lines.append("-" * 50)
        lines.append(f"招聘建议: {r.get('suggestion', '?')}")
        lines.append("=" * 50)
        return "\n".join(lines)
