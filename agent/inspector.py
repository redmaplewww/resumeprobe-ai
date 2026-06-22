from .config import (
    INSPECTION_DIMENSIONS,
    SCORING_RUBRIC,
    MEGA_INSPECTION_PROMPT,
    ROUND2_PROMPT,
    CURRENT_DATE_CN,
)
from .llm import LLM
from .analyzer import (
    detect_fingerprints,
    detect_student_status,
    detect_template_clones,
    detect_future_dates,
    detect_skill_stuffing,
    detect_identity_role_contradiction,
    detect_timeline_overlap,
    detect_tech_anachronism,
    detect_open_source_reskin,
    detect_low_information_density,
    detect_skill_corroboration,
    detect_depth_density,
    detect_ai_professionalism,
    detect_responsibility_tenure,
    detect_buzzword_inflation,
)
from .parser import Parser


class Inspector:
    def __init__(self, llm: LLM):
        self.llm = llm
        self.results = {}
        self.dimensions = list(INSPECTION_DIMENSIONS.keys())
        self._resume_text = ""
        self._code_analysis = None

    def _ensure_code_analysis(self, resume_text: str):
        """Run code-level analysis once and cache results."""
        if self._code_analysis is None or resume_text != self._resume_text:
            self._resume_text = resume_text
            student = detect_student_status(resume_text)
            self._code_analysis = {
                "fingerprints": detect_fingerprints(resume_text),
                "student": student,
                "template": detect_template_clones(resume_text),
                "future_dates": detect_future_dates(resume_text),
                "skill_stuffing": detect_skill_stuffing(resume_text),
                "identity_role": detect_identity_role_contradiction(
                    resume_text, student
                ),
                "timeline": detect_timeline_overlap(resume_text),
                "anachronism": detect_tech_anachronism(resume_text),
                "open_source_reskin": detect_open_source_reskin(resume_text),
                "low_information_density": detect_low_information_density(resume_text),
                "skill_corroboration": detect_skill_corroboration(resume_text),
                "depth_density": detect_depth_density(resume_text),
                "ai_professionalism": detect_ai_professionalism(resume_text),
                "responsibility_tenure": detect_responsibility_tenure(resume_text),
                "buzzword_inflation": detect_buzzword_inflation(resume_text),
            }
        return self._code_analysis

    # ───────────────────────────────────────────────────────────
    # Plan A: Evidence Brief (replaces _apply_code_overrides)
    # ───────────────────────────────────────────────────────────

    def _build_evidence_brief(self) -> str:
        """Build a factual data brief from code analysis.

        Per user directive: detectors only report raw factual data extracted
        by regex/pattern matching. They do NOT make judgments, do NOT issue
        warnings, do NOT suggest how to score. The LLM must independently
        evaluate all evidence and reach its own conclusions.
        """
        ca = self._code_analysis
        if ca is None:
            return ""

        lines = ["\n=== 自动提取的数据（正则/模式匹配结果，仅供参考，请独立判断）==="]

        # ── 原始日期数据 ──
        student = ca["student"]
        bachelor_end = student.get("bachelor_end")
        if bachelor_end:
            lines.append(f"本科毕业时间: {bachelor_end[0]}年{bachelor_end[1]}月")
        master_start = student.get("master_start")
        master_end = student.get("master_end")
        if master_start:
            lines.append(
                f"研究生时间: {master_start[0]}年{master_start[1]}月 - "
                f"{master_end[0]}年{master_end[1]}月"
                if master_end
                else f"研究生入学: {master_start[0]}年{master_start[1]}月"
            )
        lines.append(
            "（以上教育日期仅供参考，不用于判断在读/在职等身份问题——"
            "身份不影响真实性评分）"
        )

        # ── 指纹计数（只报数据，不报缺失判断）──
        fp = ca["fingerprints"]
        flags = fp["flags"]
        fp_map = [
            ("FA", "具体技术参数", flags["has_tech_params"]),
            ("FB", "技术选型理由", flags["has_trade_offs"]),
            ("FC", "有出处感的数字", flags["has_meaningful_numbers"]),
            ("FD", "独特职责描述", flags["has_diverse_duties"]),
            ("FE", "独特技术栈", flags["has_diverse_stacks"]),
        ]
        detail = fp["details"]
        for code, desc, found in fp_map:
            d = detail.get(code, {})
            evidence_list = d.get("evidence", [])
            if found and evidence_list:
                lines.append(f"{code} {desc}: 有（例: {str(evidence_list[0])[:50]}）")
            elif found:
                lines.append(f"{code} {desc}: 有")
            else:
                lines.append(f"{code} {desc}: 未检测到")

        # ── 文本统计（只报数字，不下结论）──
        template = ca["template"]
        lines.append(
            f"短语重复统计: {template['repeat_3plus_count']}个短语出现3+次, "
            f"重复分={template['template_score']}"
        )
        top = template.get("top_repeated", [])[:2]
        if top:
            top_str = ", ".join(f'"{g}"x{c}' for g, c in top)
            lines.append(f"  高频重复: {top_str}")

        # ── 日期范围（只报事实）──
        future = ca["future_dates"]
        if future["has_future_dates"]:
            lines.append(
                f"日期范围: 包含 {', '.join(future['future_dates'])} "
                f"（参考当前: {future['current_ref']}）"
            )

        # ── 技能计数 ──
        ss = ca["skill_stuffing"]
        if ss.get("skill_count", 0) > 0:
            lines.append(f"技能数: {ss['skill_count']}项, 年限: {ss.get('years', 0)}年")

        # ── 时间线数据 ──
        tl = ca["timeline"]
        lines.append(
            f"项目时间线: 最大并发{tl.get('max_concurrent', 0)}个, "
            f"平均重叠率={tl.get('overlap_ratio', 0)}"
        )

        # ── 技术年代（客观事实）──
        anach = ca["anachronism"]
        if anach.get("has_anachronism"):
            lines.append(f"技术年代: 检测到{anach['anachronism_count']}处")
            for ev in anach.get("evidence", [])[:3]:
                lines.append(f"  - {ev}")

        # ── 文本特征统计（纯数字，无判断）──
        reskin = ca["open_source_reskin"]
        lines.append(
            f"常见项目类型匹配: {len(reskin.get('matched_archetypes', []))}类, "
            f"常见技术栈命中: {len(reskin.get('stock_stack_hits', []))}个"
        )

        density = ca["low_information_density"]
        lines.append(
            f"文本统计: 长度{density.get('length', 0)}字, "
            f"FA/FB/FC计数={density.get('effective_evidence_count', 0)}, "
            f"AI术语={density.get('ai_term_count', 0)}次, "
            f"AI评测证据={density.get('ai_eval_signal_count', 0)}次, "
            f"生产关键词={density.get('production_signal_count', 0)}次"
        )

        # ── 真实技能/技术深度检测（客观计数，请独立判断）──
        sc = ca["skill_corroboration"]
        if sc.get("claimed_skill_count", 0) > 0:
            lines.append(
                f"技能佐证: 声称{sc['claimed_skill_count']}项技能, "
                f"其中{sc['corroborated_count']}项有项目深度佐证词, "
                f"{sc['listed_only_count']}项仅列名无项目细节佐证"
            )
            listed = sc.get("listed_only_skills", [])
            if listed:
                lines.append(f"  仅列名无佐证的技能: {', '.join(listed[:8])}")
        if sc.get("weak_model_snippets"):
            lines.append(
                f"弱能力模型出现: {len(sc['weak_model_snippets'])}处"
                f"（例: {sc['weak_model_snippets'][0][:55]}）"
            )

        dd = ca["depth_density"]
        lines.append(
            f"深度词密度: 深度词{dd.get('depth_word_count', 0)}个 "
            f"(版本{dd.get('version_signal_count', 0)}/报错排障"
            f"{dd.get('error_handling_count', 0)}/调优{dd.get('tuning_count', 0)}"
            f"/选型对比{dd.get('tradeoff_count', 0)}), "
            f"表面动词{dd.get('surface_verb_count', 0)}个, "
            f"深度/表面比={dd.get('depth_surface_ratio')}, "
            f"深度密度={dd.get('depth_density_per_1000')}/千字"
        )

        ai = ca["ai_professionalism"]
        lines.append(
            f"AI项目深度: RAG={ai.get('rag_depth_count', 0)}, "
            f"微调={ai.get('finetune_depth_count', 0)}, "
            f"Agent={ai.get('agent_depth_count', 0)}, "
            f"部署工程={ai.get('deploy_depth_count', 0)}, "
            f"总深度信号={ai.get('total_ai_depth_count', 0)}"
        )
        if ai.get("pure_api_wrap_count", 0) > 0:
            lines.append(
                f"  纯API套用模式('基于X大模型实现Y'): {ai['pure_api_wrap_count']}处"
            )
        if ai.get("weak_model_reasoning_claim", 0) > 0:
            lines.append(
                f"  弱模型夸大推理能力描述(如称豆包推理严谨): {ai['weak_model_reasoning_claim']}处"
            )
        if ai.get("weak_model_core_dependency", 0) > 0:
            lines.append(
                f"  ⚠弱模型用于核心高难度任务(微调/Agent判断/复杂推理): "
                f"{ai['weak_model_core_dependency']}处"
            )
            for ex in ai.get("weak_model_core_examples", [])[:3]:
                lines.append(f"    例: {ex}")

        rt = ca["responsibility_tenure"]
        lines.append(
            f"职责与资历: 高阶动词(主导/架构/从零/核心)"
            f"{rt.get('senior_verb_count', 0)}个 vs "
            f"低阶动词(参与/协助){rt.get('junior_verb_count', 0)}个, "
            f"有日期项目{rt.get('project_count_dated', 0)}个"
            f"(≤2月{rt.get('short_tenure_project_count', 0)}个, "
            f"平均{rt.get('avg_project_tenure_months')}月)"
        )
        if rt.get("skills_per_year") is not None:
            lines.append(
                f"  工作年限{rt.get('total_work_years', 0)}年, "
                f"声称技能{rt.get('claimed_skill_count', 0)}项, "
                f"每年{rt.get('skills_per_year')}项, "
                f"精通/熟练自评{rt.get('mastery_self_rating_count', 0)}处"
            )

        # ── 术语浮夸检测（关键负面信号）──
        bi = ca["buzzword_inflation"]
        if bi.get("is_buzzword_inflated"):
            lines.append(
                f"⚠术语浮夸: 前沿工程热词{bi.get('hot_term_count', 0)}个"
                f"(密度{bi.get('hot_term_density_per_1000')}/千字), "
                f"表面动词{bi.get('surface_verb_absolute', 0)}个, "
                f"弱模型={'存在' if bi.get('weak_model_present') else '不存在'}"
            )
            lines.append(
                "  解读：热词密度畸高+弱模型依赖/表面动词过多 = "
                "用专业术语掩盖工具能力不足的浮夸风，不是真深度。"
                "这类简历depth和formality应明显降分。"
            )
            hot = bi.get("hot_terms_found", [])
            if hot:
                lines.append(f"  命中热词: {', '.join(hot[:6])}")

        # ── PDF提取噪音提示 ──
        noise = Parser.detect_extraction_noise(self._resume_text)
        if noise:
            lines.append(f"PDF提取噪音: 检测到{len(noise)}处疑似OCR碎片/水印")
            for n in noise[:5]:
                lines.append(f"  - {n}")
            lines.append(
                "注意：以上均为PDF提取过程中的噪音，不是简历内容错误，评分时必须忽略"
            )

        lines.append("=== 数据结束（以上为自动提取的原始数据，请独立判断）===\n")
        return "\n".join(lines)

    def _cap_score(self, result: dict, cap: int, reason: str) -> None:
        """Cap a dimension score and record the reason."""
        original = result.get("score", 5)
        if original > cap:
            result["score"] = cap
            result.setdefault("_code_findings", []).append(reason)

    def _apply_hard_overrides(self, result: dict) -> dict:
        """Apply ONLY objectively impossible facts as hard overrides.

        Per user directive: detectors must NEVER influence LLM judgment except
        for objectively impossible facts (a technology cannot predate its own
        release date). All subjective detectors (reskin, density, template,
        student status, etc.) are purely advisory evidence — the LLM retains
        full authority over scores.
        """
        ca = self._code_analysis
        if ca is None:
            return result
        dim_key = result.get("key", "")

        anach = ca.get("anachronism", {})
        if anach.get("has_anachronism") and dim_key in ("authenticity", "depth"):
            self._cap_score(
                result,
                3,
                f"[硬性规则]技术年代错误{anach['anachronism_count']}处"
                f"（客观不可能），{dim_key}分上限3分",
            )

        return result

    # ───────────────────────────────────────────────────────────
    # Inspection methods
    # ───────────────────────────────────────────────────────────

    def inspect_one(
        self,
        dim_key: str,
        resume_text: str,
        target_position: str,
        job_requirements: str = "",
        salary_info: str = "",
    ) -> dict:
        if dim_key not in INSPECTION_DIMENSIONS:
            raise ValueError(
                f"未知维度: {dim_key}\n可用维度: {', '.join(self.dimensions)}"
            )
        self._ensure_code_analysis(resume_text)
        evidence_brief = self._build_evidence_brief()
        cfg = INSPECTION_DIMENSIONS[dim_key]
        user_prompt = cfg["prompt"].format(
            resume_text=resume_text,
            target_position=target_position,
            job_requirements=job_requirements or "（未提供具体要求，按岗位名称评估）",
            salary_info=salary_info
            or "（简历未写明预期薪资，请按目标岗位市场行情评估）",
            rubric=SCORING_RUBRIC,
            current_date=CURRENT_DATE_CN,
        )
        if evidence_brief:
            user_prompt = evidence_brief + "\n" + user_prompt

        result = self.llm.chat_json(
            "你是简历审查专家，只输出JSON。", user_prompt, retries=2
        )

        if "error" in result or "score" not in result:
            result = {
                "score": 0,
                "findings": [
                    f"\u26a0 \u6b64\u7ef4\u5ea6\u8bc4\u4f30\u5931\u8d25: "
                    f"{result.get('error', '\u672a\u77e5')}"
                ],
                "evidence": result.get("raw", "")[:300],
                "_failed": True,
            }

        try:
            s = int(result["score"])
            result["score"] = max(1, min(10, s))
        except (TypeError, ValueError):
            result["score"] = 5

        result.setdefault("findings", [])
        result.setdefault("evidence", "")
        result["dimension"] = cfg["name"]
        result["weight"] = cfg["weight"]
        result["key"] = dim_key
        self._apply_hard_overrides(result)
        self.results[dim_key] = result
        return result

    def inspect_all(
        self,
        resume_text: str,
        target_position: str,
        job_requirements: str = "",
        salary_info: str = "",
    ) -> dict:
        self._code_analysis = None
        self._ensure_code_analysis(resume_text)
        self.results = {}
        for dim_key in self.dimensions:
            self.inspect_one(
                dim_key, resume_text, target_position, job_requirements, salary_info
            )
        return self.results

    def inspect_all_oneshot(
        self,
        resume_text: str,
        target_position: str,
        job_requirements: str = "",
        salary_info: str = "",
    ) -> dict:
        """Round 1: Single-call inspection with evidence brief injection."""
        self._code_analysis = None
        self._ensure_code_analysis(resume_text)
        evidence_brief = self._build_evidence_brief()
        user_prompt = MEGA_INSPECTION_PROMPT.format(
            resume_text=resume_text,
            target_position=target_position,
            job_requirements=job_requirements or "（未提供具体要求，按岗位名称评估）",
            salary_info=salary_info
            or "（简历未写明预期薪资，请按目标岗位市场行情评估）",
            rubric=SCORING_RUBRIC,
            evidence_brief=evidence_brief,
            current_date=CURRENT_DATE_CN,
        )
        result = self.llm.chat_json(
            "你是简历审查专家，只输出JSON。", user_prompt, retries=3
        )

        if "error" in result:
            return self.inspect_all(
                resume_text, target_position, job_requirements, salary_info
            )

        self.results = {}
        for dim_key, cfg in INSPECTION_DIMENSIONS.items():
            dim_result = result.get(dim_key, {})
            if not isinstance(dim_result, dict) or "score" not in dim_result:
                self.inspect_one(
                    dim_key,
                    resume_text,
                    target_position,
                    job_requirements,
                    salary_info,
                )
                continue
            try:
                s = int(dim_result["score"])
                dim_result["score"] = max(1, min(10, s))
            except (TypeError, ValueError):
                dim_result["score"] = 5
            dim_result.setdefault("findings", [])
            dim_result.setdefault("evidence", "")
            dim_result["dimension"] = cfg["name"]
            dim_result["weight"] = cfg["weight"]
            dim_result["key"] = dim_key
            self._apply_hard_overrides(dim_result)
            self.results[dim_key] = dim_result
        return self.results

    # ───────────────────────────────────────────────────────────
    # Plan B: Two-round inspection
    # ───────────────────────────────────────────────────────────

    def inspect_round2(
        self,
        resume_text: str,
        target_position: str,
        job_requirements: str = "",
        salary_info: str = "",
    ) -> dict:
        """Round 2: Cross-validation of Round 1 results.

        Takes the resume + Round 1 scores + code evidence brief and asks
        the LLM to cross-validate. The LLM can confirm or adjust each score
        with reasoning. This simulates a human reviewer re-reading the resume
        after an initial pass.
        """
        self._ensure_code_analysis(resume_text)
        evidence_brief = self._build_evidence_brief()

        # Format round 1 results for the prompt
        round1_lines = []
        for dim_key, cfg in INSPECTION_DIMENSIONS.items():
            r = self.results.get(dim_key, {})
            score = r.get("score", "?")
            findings = r.get("findings", [])
            findings_str = "; ".join(str(f) for f in findings[:3])
            round1_lines.append(
                f"  {cfg['name']}({dim_key}): {score}/10 -- {findings_str}"
            )
        round1_text = "\n".join(round1_lines)

        user_prompt = ROUND2_PROMPT.format(
            resume_text=resume_text,
            target_position=target_position,
            job_requirements=job_requirements or "（未提供具体要求）",
            salary_info=salary_info or "（未提供）",
            evidence_brief=evidence_brief,
            round1_results=round1_text,
        )

        result = self.llm.chat_json(
            "你是简历审查终审专家，只输出JSON。", user_prompt, retries=3
        )

        if "error" in result:
            return self.results

        for dim_key, cfg in INSPECTION_DIMENSIONS.items():
            dim_result = result.get(dim_key, {})
            if not isinstance(dim_result, dict) or "score" not in dim_result:
                continue
            try:
                s = int(dim_result["score"])
                dim_result["score"] = max(1, min(10, s))
            except (TypeError, ValueError):
                continue

            # Preserve round 1 findings, append round 2 notes
            original_findings = list(self.results.get(dim_key, {}).get("findings", []))
            new_findings = dim_result.get("findings", [])
            if new_findings:
                original_findings.extend(f"[R2] {f}" for f in new_findings[:3])
            dim_result["findings"] = original_findings

            # If adjusted, note the reason
            if dim_result.get("adjusted"):
                reason = dim_result.get("reason", "")
                dim_result["findings"].append(f"[终审调整] {reason}")

            dim_result.setdefault("evidence", "")
            dim_result["dimension"] = cfg["name"]
            dim_result["weight"] = cfg["weight"]
            dim_result["key"] = dim_key

            # Keep hard overrides
            self._apply_hard_overrides(dim_result)
            self.results[dim_key] = dim_result

        return self.results

    def inspect_two_round(
        self,
        resume_text: str,
        target_position: str,
        job_requirements: str = "",
        salary_info: str = "",
    ) -> dict:
        """Two-round inspection pipeline.

        Round 1: Evidence-informed single-call inspection (preliminary).
        Round 2: Cross-validation with code evidence (final).

        Cost: 2 LLM calls instead of 1. Significantly more accurate.
        """
        self.inspect_all_oneshot(
            resume_text, target_position, job_requirements, salary_info
        )
        self.inspect_round2(resume_text, target_position, job_requirements, salary_info)
        return self.results

    # ───────────────────────────────────────────────────────────
    # Display
    # ───────────────────────────────────────────────────────────

    def summary(self) -> str:
        if not self.results:
            return "尚未审查，请先执行 inspect"
        lines = []
        for key, cfg in INSPECTION_DIMENSIONS.items():
            r = self.results.get(key)
            if r:
                score = r.get("score", "?")
                lines.append(f"  {cfg['name']}: {score}/10  (权重{cfg['weight']:.0%})")
            else:
                lines.append(f"  {cfg['name']}: 未审查")
        return "\n".join(lines)

    def detail(self, dim_key: str | None = None) -> str:
        if dim_key:
            r = self.results.get(dim_key)
            if not r:
                return f"维度 {dim_key} 尚未审查"
            return self._format_detail(r)
        parts = []
        for key in self.dimensions:
            r = self.results.get(key)
            if r:
                parts.append(self._format_detail(r))
        return "\n\n".join(parts) if parts else "尚未审查"

    def _format_detail(self, r: dict) -> str:
        lines = [
            f"{'=' * 40}",
            f"维度: {r.get('dimension', '?')} ({r.get('key', '?')})",
            f"评分: {r.get('score', '?')}/10",
            f"权重: {r.get('weight', 0):.0%}",
            f"{'─' * 40}",
            "发现:",
        ]
        for f in r.get("findings", []):
            lines.append(f"  - {f}")
        for f in r.get("_code_findings", []):
            lines.append(f"  - {f}")
        lines.append(f"关键证据: {r.get('evidence', '无')}")
        return "\n".join(lines)
