"""
Code-level fingerprint detector for resume authenticity analysis.
Does NOT depend on LLM — uses regex/pattern matching to detect the 5 fingerprints
of real work experience that are very hard to fake.

Fingerprints:
  FA: Tech params (model names, embedding dims, chunk sizes, version numbers, FPS/QPS/mAP)
  FB: Trade-off reasoning ("chose X over Y because...")
  FC: Meaningful numbers (scene + before + after, e.g. "from 65% to 92%")
  FD: Diverse duties (responsibilities are NOT template-copied across projects)
  FE: Diverse tech stacks (different projects use different tech)
"""

import re
from collections import Counter
from datetime import datetime

# ── Pattern libraries ──────────────────────────────────────────

# FA: Specific technical parameters
_TECH_PARAM_PATTERNS = [
    r"\d+B\b",  # Model sizes: 7B, 13B, 70B
    r"(?:Qwen|GPT|BERT|Llama|ChatGLM|Baichuan|Yi|DeepSeek|Mistral|Gemini|Claude)\S*[-]?\d",  # Model names with version
    r"(?:YOLO|RT-DETR|DETR|ResNet|VGG|EfficientNet|ViT|Swin|Mask ?Rcnn)\S*",  # CV models
    r"(?:embedding|向量|维度)\s*[:：]?\s*\d{2,}",  # Embedding dims
    r"(?:chunk|切片|分块)\s*[:：]?\s*\d+",  # Chunk sizes
    r"(?:batch[_ ]?size|批次)\s*[:：]?\s*\d+",  # Batch sizes
    r"(?:top[_-]?k|topk)\s*[:：=]?\s*\d+",  # top-k
    r"\bFP\d+\b|\bINT\d+\b|\bBF16\b|\bFP16\b",  # Quantization formats
    r"PGVector|pgvector|Milvus|FAISS|Chroma|Weaviate|Pinecone|Qdrant",  # Vector DBs with specificity
    r"\bRAGAS\b|\bMRR\b|\bNDCG\b|\bHit\b.*(?:率|率)",  # Eval frameworks/metrics
    r"\bmAP\b|\bIoU\b|\bFPS\b|\bQPS\b|\bTPS\b",  # Performance metrics
    r"BM25|TF-?IDF",  # Specific algorithms
    r"(?:Jetson|AGX|Orin|KA200|Ascend|A100|H100|V100|T4)",  # Hardware specifics
    r"(?:参数量|参数)\s*[:：]?\s*[\d.]+\s*[万千亿MK]?",  # Parameter counts
    r"(?:召回率|准确率|精确率|precision|recall)\s*[:：]?\s*\d+%",  # Metric values
]

# FB: Trade-off reasoning
_TRADE_OFF_PATTERNS = [
    r"因为.*?(?:所以|选择|采用|使用)",
    r"由于.*?(?:选择|采用|使用|改用)",
    r"为了.*?(?:采用|选择|使用|引入)",
    r"(?:选择|对比|权衡|比较).{0,20}(?:而非|代替|替代|优于|vs\.?|VS\.?|对比)",
    r"(?:为何|为什么).*?(?:选|用|不)",
    r"相比.*?(?:更|选|用)",
    r"(?:优势|缺点|不足).*?(?:在于|是)",
    r"(?:权衡|trade.?off)",
    r"解决.*?(?:难题|困难|问题|痛点).*?(?:通过|采用|基于|利用)",
    r"针对.*?(?:问题|场景|挑战).*?(?:设计|采用|提出|自研)",
]

# FC: Meaningful numbers (before → after pattern)
_MEANINGFUL_NUM_PATTERNS = [
    r"从\s*\d+[%％]?\s*(?:提升|提高|增加|升至|增长)\s*(?:到|至)?\s*\d+[%％]?",  # 从65%提升到92%
    r"\d+[%％]\s*(?:提升|提高|增加|升至|增长|降低|减少|降至)\s*(?:至|到)?\s*\d+[%％]?",  # 65%→92%
    r"\d+\s*(?:→|->|=>|到|至)\s*\d+\s*[%％ms]?",  # X→Y format
    r"(?:降低|减少|缩短|下降)\s*(?:至|到)?\s*[\d.]+\s*[秒分钟%％倍xX倍]?",  # 降低至X
    r"(?:提升|提高|增加|提升至)\s*[\d.]+\s*(?:倍|x|X|FPS|QPS|%)",  # 提升X倍
    r"(?:压缩|减少|节省)\s*(?:约|近)?\s*[\d.]+\s*[%％]",  # 压缩15%
    r"(?:支撑|支持|承载)\s*\d+\s*[万wW]\+?\s*(?:并发|用户|会话|请求)",  # 支撑10w+并发
    r"(?:响应|延迟|耗时)\s*[≤<]\s*\d+\s*[mms秒分钟]",  # 响应≤10ms
    r"(?:触发率|通过率|准确率|成功率)\s*(?:达|为|至)?\s*[\d.]+\s*[%％]",  # 触发率99.9%
]

# FD: Template detection — common "responsibility template" phrases
_TEMPLATE_PHRASES = [
    "负责AI",
    "负责安全",
    "负责设备",
    "负责信息化",
    "负责电教",
    "基于LangChain封装大模型",
    "结合向量检索",
    "基于异步编程实现",
    "基于.*?ORM实现",
    "输出标准化接口文档",
    "配合团队完成项目",
    "负责所属.*?模块",
    "接口联调",
    "Bug修复",
    "功能迭代",
]


def detect_fingerprints(resume_text: str) -> dict:
    """
    Analyze resume text and detect the 5 fingerprints of real work experience.
    Returns dict with boolean flags and detailed evidence.
    """
    text = resume_text
    findings = {}

    # ── FA: Tech Params ────────────────────────────────────
    fa_hits = []
    for pat in _TECH_PARAM_PATTERNS:
        matches = re.findall(pat, text, re.IGNORECASE)
        if matches:
            unique = list(set(matches))[:5]
            fa_hits.extend(unique)
    fa_found = len(fa_hits) >= 2  # Need at least 2 distinct tech params
    findings["FA"] = {
        "found": fa_found,
        "count": len(fa_hits),
        "evidence": fa_hits[:5],
        "desc": "具体技术参数（模型名/维度/chunk/FPS/mAP等）",
    }

    # ── FB: Trade-off Reasoning ───────────────────────────
    fb_hits = []
    for pat in _TRADE_OFF_PATTERNS:
        matches = re.findall(pat, text)
        if matches:
            fb_hits.extend(matches[:2])
    fb_found = len(fb_hits) >= 1
    findings["FB"] = {
        "found": fb_found,
        "count": len(fb_hits),
        "evidence": [h[:80] for h in fb_hits[:3]],
        "desc": "技术选型理由（为什么选X不选Y）",
    }

    # ── FC: Meaningful Numbers ────────────────────────────
    fc_hits = []
    for pat in _MEANINGFUL_NUM_PATTERNS:
        matches = re.findall(pat, text)
        if matches:
            fc_hits.extend(matches[:3])
    fc_found = len(fc_hits) >= 2  # Need at least 2 data points
    findings["FC"] = {
        "found": fc_found,
        "count": len(fc_hits),
        "evidence": fc_hits[:5],
        "desc": "有出处感的数字（场景+前值+后值）",
    }

    # ── FD: Diverse Duties ────────────────────────────────
    fd_analysis = _analyze_duty_diversity(text)
    findings["FD"] = fd_analysis

    # ── FE: Diverse Tech Stacks ──────────────────────────
    fe_analysis = _analyze_stack_diversity(text)
    findings["FE"] = fe_analysis

    # ── Summary ───────────────────────────────────────────
    flags = {
        "has_tech_params": fa_found,
        "has_trade_offs": fb_found,
        "has_meaningful_numbers": fc_found,
        "has_diverse_duties": fd_analysis["found"],
        "has_diverse_stacks": fe_analysis["found"],
    }
    missing = sum(1 for v in flags.values() if not v)

    return {
        "flags": flags,
        "missing_count": missing,
        "details": findings,
        "suggested_depth_score": max(1, 10 - missing * 2),
    }


def _analyze_duty_diversity(text: str) -> dict:
    """Check if project responsibilities are template-copied."""
    # Extract "负责..." phrases and project-level responsibility blocks
    duty_lines = re.findall(
        r"(?:负责|主导|参与|完成|实现|开发|设计|构建|搭建|优化|部署)[^\n]{5,80}", text
    )

    if len(duty_lines) < 3:
        return {
            "found": True,  # Not enough data to detect template, assume diverse
            "count": len(duty_lines),
            "evidence": ["职责条目不足3条，无法判断模板化"],
            "desc": "独特职责描述（非模板复制）",
            "template_ratio": 0.0,
        }

    # Check for template phrases
    template_count = 0
    for line in duty_lines:
        for tpl in _TEMPLATE_PHRASES:
            if re.search(tpl, line):
                template_count += 1
                break

    template_ratio = template_count / len(duty_lines)

    # Also check similarity: how many duty lines start with the same 6 chars
    prefixes = [line[:6] for line in duty_lines]
    prefix_counts = Counter(prefixes)
    max_prefix_ratio = (
        max(prefix_counts.values()) / len(duty_lines) if duty_lines else 0
    )

    # If >60% lines are template or >50% share the same prefix → template detected
    is_template = template_ratio > 0.6 or max_prefix_ratio > 0.5

    # Find unique duties (non-template lines)
    unique_duties = [
        d for d in duty_lines if not any(re.search(t, d) for t in _TEMPLATE_PHRASES)
    ]

    return {
        "found": not is_template,
        "count": len(unique_duties),
        "evidence": unique_duties[:3] if unique_duties else ["所有职责均匹配模板短语"],
        "desc": "独特职责描述（非模板复制）",
        "template_ratio": round(template_ratio, 2),
        "max_prefix_overlap": round(max_prefix_ratio, 2),
    }


def _analyze_stack_diversity(text: str) -> dict:
    """Check if different projects use different tech stacks."""
    # Try to split by "技术栈" markers
    stack_sections = re.split(r"技术栈[:：]?\s*", text)
    stacks = []
    if len(stack_sections) > 1:
        for section in stack_sections[1:]:
            # Take first line or up to next project marker
            stack_line = re.split(r"[\n\r]|项目职责|项目描述|项目简介", section)[
                0
            ].strip()
            if stack_line and len(stack_line) > 5:
                stacks.append(stack_line[:100])

    if len(stacks) < 2:
        # Try to detect stacks from project blocks
        proj_blocks = re.split(r"项目(?:经历|经验)|[\d]{1,2}[\.、]", text)
        for block in proj_blocks:
            tech_in_block = re.findall(
                r"(?:Python|Java|Django|FastAPI|Spring|Vue|React|LangChain|Milvus|Redis|MySQL|Elasticsearch|PyTorch|TensorFlow|Docker|Kubernetes|Nginx)",
                block,
            )
            if tech_in_block:
                stacks.append(", ".join(set(tech_in_block)))

    if len(stacks) < 2:
        return {
            "found": True,  # Can't determine, assume diverse
            "count": len(stacks),
            "evidence": ["技术栈信息不足，无法判断多样性"],
            "desc": "独特技术栈（项目间有差异）",
            "unique_ratio": 1.0,
        }

    # Compare stacks for diversity
    all_techs = set()
    per_project_techs = []
    for s in stacks:
        techs = set(re.findall(r"[A-Za-z][A-Za-z0-9+#.]+", s))
        per_project_techs.append(techs)
        all_techs.update(techs)

    # Calculate how many techs are unique to individual projects
    shared = set()
    for i, t1 in enumerate(per_project_techs):
        for j, t2 in enumerate(per_project_techs):
            if i < j:
                shared.update(t1 & t2)

    unique_techs = all_techs - shared
    unique_ratio = len(unique_techs) / len(all_techs) if all_techs else 0

    # If >30% of techs are unique to individual projects → diverse
    is_diverse = unique_ratio > 0.3 or len(stacks) >= 3

    return {
        "found": is_diverse,
        "count": len(unique_techs),
        "evidence": list(unique_techs)[:5]
        if unique_techs
        else ["所有项目技术栈高度重复"],
        "desc": "独特技术栈（项目间有差异）",
        "unique_ratio": round(unique_ratio, 2),
        "total_stacks_found": len(stacks),
    }


def detect_student_status(resume_text: str) -> dict:
    """
    Detect if the candidate is currently a student based on dates.
    Enhanced: distinguishes 'returning student' (worked before master's)
    from 'fresh student' (no work experience before current studies).
    """
    text = resume_text
    now = datetime.now()
    CURRENT_YEAR = now.year

    # Extract all education periods
    edu_periods = re.findall(
        r"(\d{4})[./](0?[1-9]|1[0-2])\s*[-\u2014\u2013~\u81f3]+\s*(\d{4})[./](0?[1-9]|1[0-2])",
        text,
    )
    bachelor_end = None
    master_start = None
    master_end = None
    for m in edu_periods:
        sy, sm, ey, em = int(m[0]), int(m[1]), int(m[2]), int(m[3])
        if ey <= 2025 and (ey, em) > (2015, 1):
            if bachelor_end is None or (ey, em) > bachelor_end:
                bachelor_end = (ey, em)
        if sy >= 2023 and ey > CURRENT_YEAR:
            if master_start is None or (sy, sm) < master_start:
                master_start = (sy, sm)
                master_end = (ey, em)

    # Compute latest_grad from EDUCATION section only (not work dates)
    edu_section_match = re.search(
        r"教育(?:背景|经历|信息)(.+?)(?:工作|实习|项目|专业技|校园|荣誉|技能|自我|$)",
        text,
        re.DOTALL,
    )
    edu_text = edu_section_match.group(1) if edu_section_match else ""
    # Only use edu_section dates; if no edu section found, do NOT fall back to
    # full text — that would pick up work dates like "2026.5" as graduation year.
    edu_dates = re.findall(r"(\d{4})[./](?:0?[1-9]|1[0-2])", edu_text)
    latest_grad = max(int(y) for y in edu_dates) if edu_dates else None

    is_student = False
    if latest_grad and latest_grad > CURRENT_YEAR:
        is_student = True
    elif latest_grad and latest_grad >= CURRENT_YEAR:
        # Graduation in current year — check education markers
        grad_markers = ["硕士", "博士", "研究生", "在读", "本科", "master", "phd"]
        if any(m in text.lower() if m.isascii() else m in text for m in grad_markers):
            # Exclude working professionals with significant full-time experience
            work_section = re.search(
                r"(?:正式工作经验|工作经历|工作经验|工作经)(.+?)(?:项目经历|项目经验|教育|专业技能|校园|荣誉|自我|技能点|$)",
                text,
                re.DOTALL,
            )
            total_work_years = 0
            if work_section:
                work_text = work_section.group(1)
                work_ranges = re.findall(
                    r"(\d{4})[./]\d+\s*[-—~至]+\s*(\d{4})[./]\d+", work_text
                )
                total_work_years = sum(int(e) - int(s) for s, e in work_ranges)
            # Also check for explicit graduation + work experience markers
            bachelor_done = (
                bachelor_end is not None and bachelor_end[0] <= CURRENT_YEAR - 1
            )
            if bachelor_done and total_work_years < 3:
                # Look for work experience anywhere in resume
                all_work = re.findall(
                    r"(?:正式工作经验|工作经历|工作经验|在职|全职)(.{0,500})",
                    text,
                )
                for w in all_work:
                    wr = re.findall(r"(\d{4})[./]\d+\s*[-—~至]+\s*(\d{4})[./]\d+", w)
                    total_work_years = max(
                        total_work_years,
                        sum(int(e) - int(s) for s, e in wr),
                    )
            if total_work_years < 3:
                is_student = True

    student_markers = [
        "在读",
        "应届",
        "硕士在读",
        "博士在读",
        "尚未毕业",
        "2027",
        "2028",
    ]
    has_student_marker = any(m in text for m in student_markers)
    if has_student_marker:
        is_student = True

    # Returning student detection
    has_work_before_master = False
    work_gap_years = 0.0
    student_type = None

    if is_student and bachelor_end and master_start:
        gap = (master_start[0] + master_start[1] / 12) - (
            bachelor_end[0] + bachelor_end[1] / 12
        )
        if gap >= 0.5:
            work_dates = re.findall(
                r"(\d{4})[./](0?[1-9]|1[0-2])\s*[-\u2014\u2013~\u81f3]+\s*(\d{4})[./](0?[1-9]|1[0-2])",
                text,
            )
            for m in work_dates:
                ws_y, ws_m = int(m[0]), int(m[1])
                we_y, we_m = int(m[2]), int(m[3])
                if (ws_y, ws_m) >= bachelor_end and (ws_y, ws_m) <= (
                    master_start[0] + 1,
                    master_start[1],
                ):
                    has_work_before_master = True
                    work_dur = (we_y + we_m / 12) - (ws_y + ws_m / 12)
                    work_gap_years = max(work_gap_years, work_dur)

    if is_student:
        if has_work_before_master and work_gap_years >= 0.5:
            student_type = "returning"
        else:
            student_type = "fresh"

    return {
        "is_student": is_student,
        "student_type": student_type,
        "latest_date_found": latest_grad,
        "has_student_marker": has_student_marker,
        "bachelor_end": bachelor_end,
        "master_start": master_start,
        "master_end": master_end,
        "has_work_before_master": has_work_before_master,
        "work_gap_years": round(work_gap_years, 1),
        "current_ref": f"{CURRENT_YEAR}.{now.month:02d}",
    }


def detect_template_clones(resume_text: str) -> dict:
    """
    Detect template-cloned resumes using n-gram repetition counting.
    Real resumes rarely repeat long phrases verbatim across projects.
    Fabricated/template resumes copy-paste boilerplate ("负责所属模块的接口联调...输出接口文档...配合团队完成...").

    Method: count how many 6-character Chinese substrings appear 3+ times.
    """
    # Extract only the Chinese text (skip dates, phone numbers, etc.)
    chinese_text = re.sub(r'[^\u4e00-\u9fff，。；：、（）《"]+', " ", resume_text)

    # Split into project blocks to detect CROSS-PROJECT repetition
    proj_splits = re.split(
        r"项目(?:描述|简介|经历|经验)|技术栈|项目职责|核心功能", chinese_text
    )
    if len(proj_splits) < 3:
        proj_splits = [chinese_text]

    # Remove section headers and common boilerplate before counting
    _BOILERPLATE = [
        "项目简介",
        "项目描述",
        "项目职责",
        "技术栈",
        "核心功能",
        "工作经历",
        "项目经历",
        "教育经历",
        "教育背景",
        "专业技能",
        "校园经历",
        "荣誉奖项",
        "专业证书",
        "基本信息",
        "个人简历",
        "太原理工大学",
        "北京大学",
        "清华大学",
        "浙江大学",
    ]
    cleaned = chinese_text
    for bp in _BOILERPLATE:
        cleaned = cleaned.replace(bp, "")

    # Build n-gram frequency map
    N = 6
    all_ngrams = {}
    for i in range(len(cleaned) - N + 1):
        gram = cleaned[i : i + N]
        han_chars = sum(1 for c in gram if "\u4e00" <= c <= "\u9fff")
        if han_chars < 4:
            continue
        all_ngrams[gram] = all_ngrams.get(gram, 0) + 1

    # Count n-grams appearing 3+ times (strong copy-paste signal)
    repeated_3plus = {g: c for g, c in all_ngrams.items() if c >= 3}
    repeated_2plus = {g: c for g, c in all_ngrams.items() if c >= 2}

    # Find the most repeated n-grams for evidence
    top_repeated = sorted(repeated_3plus.items(), key=lambda x: -x[1])[:5]

    # Calculate a "template score" = sum of (count-1) for all repeated n-grams
    template_score = sum(c - 1 for c in repeated_2plus.values())

    # Template detection logic (calibrated on real resumes):
    # - High threshold to avoid false positives from legitimate repetition
    is_template = template_score >= 80 or len(repeated_3plus) >= 8

    return {
        "is_template": is_template,
        "repeat_3plus_count": len(repeated_3plus),
        "repeat_2plus_count": len(repeated_2plus),
        "template_score": template_score,
        "top_repeated": [(g, c) for g, c in top_repeated],
        "evidence": [f'"{g}" x{c}' for g, c in top_repeated]
        if top_repeated
        else ["未检测到明显的重复短语"],
    }


def detect_future_dates(resume_text: str) -> dict:
    """Detect if work experience dates extend into the future."""
    now = datetime.now()
    CURRENT = (now.year, now.month)

    # Find all date ranges in format YYYY.MM - YYYY.MM or YYYY.MM - 至今
    date_ranges = re.findall(
        r"(\d{4})[./](0?[1-9]|1[0-2])\s*[-—~至]+\s*(\d{4})[./](0?[1-9]|1[0-2]|至今|现在|present|now)",
        resume_text,
    )

    future_ends = []
    for m in date_ranges:
        try:
            end_year = int(m[2])
            end_month = int(m[3]) if m[3].isdigit() else 12
            if (end_year, end_month) > CURRENT:
                future_ends.append(f"{m[2]}.{m[3]}")
        except (ValueError, IndexError):
            pass

    return {
        "has_future_dates": len(future_ends) > 0,
        "future_dates": future_ends,
        "current_ref": f"{CURRENT[0]}.{CURRENT[1]:02d}",
    }


def detect_skill_stuffing(resume_text: str) -> dict:
    """Detect keyword stuffing: too many skills for too little experience."""
    # Count distinct skills in "专业技能" section
    skill_section = re.search(
        r"专业技能(.+?)(?:工作经历|实习经历|项目经历|教育|校园|$)",
        resume_text,
        re.DOTALL,
    )
    if not skill_section:
        return {"skill_count": 0, "years": 0, "is_stuffing": False, "ratio": 0}

    skill_text = skill_section.group(1)
    # Count numbered skill items
    skill_items = re.findall(r"\d+\s*[\.、]\s*(.{5,100})", skill_text)
    # Also count bullet items
    bullet_items = re.findall(r"[•∙\-]\s*(.{5,100})", skill_text)
    all_skills = skill_items + bullet_items
    skill_count = len(all_skills)

    if skill_count == 0:
        # Try counting lines in skill section
        skill_count = len(
            [l for l in skill_text.strip().split("\n") if len(l.strip()) > 5]
        )

    # Estimate years of experience from work AND internship history
    years = 0
    for section_name in ("工作经历", "实习经历"):
        work_section = re.search(
            section_name + r"(.+?)(?:项目经历|教育|专业技能|校园|$)",
            resume_text,
            re.DOTALL,
        )
        if work_section:
            work_text = work_section.group(1)
            date_ranges = re.findall(
                r"(\d{4})[./]\d+\s*[-—~至]+\s*(\d{4})[./]\d+", work_text
            )
            for start, end in date_ranges:
                years += int(end) - int(start)

    # Skills per year of experience
    ratio = skill_count / max(years, 0.5) if years > 0 else skill_count / 0.5

    # If >10 skills and <3 years experience → stuffing
    is_stuffing = skill_count >= 12 and years <= 3

    # "精通" or "熟练" count - if too many "精通" for a junior, that's suspicious
    mastery_count = len(re.findall(r"精通", skill_text))

    return {
        "skill_count": skill_count,
        "years": years,
        "mastery_count": mastery_count,
        "is_stuffing": is_stuffing,
        "ratio": round(ratio, 1),
    }


# ──────────────────────────────────────────────────────────────────
# NEW DETECTORS (v2.5)
# ──────────────────────────────────────────────────────────────────


def detect_identity_role_contradiction(resume_text: str, student_info: dict) -> dict:
    """
    Detect identity-role contradiction: student/intern claiming senior-level
    responsibilities like 'led architecture design', 'core implementation', etc.
    """
    text = resume_text
    is_student = student_info.get("is_student", False)
    student_type = student_info.get("student_type")

    senior_keywords = [
        "主导",
        "核心实现",
        "架构设计",
        "项目主开发",
        "总负责",
        "独立负责",
        "主笔设计",
        "技术负责人",
    ]

    hits = []
    for kw in senior_keywords:
        if kw in text:
            idx = text.index(kw)
            raw = text[max(0, idx - 20) : idx + 40]
            context = (
                re.sub(
                    r"[^\u4e00-\u9fff\u3400-\u4dbfa-zA-Z0-9\s\-\.\,\(\)\[\]\{\}:/_]",
                    "",
                    raw,
                )
                .replace("\n", " ")
                .strip()
            )
            if len(context) < 4:
                context = kw
            hits.append(context)

    has_contradiction = False
    severity = 0

    if is_student and hits:
        if student_type == "fresh":
            has_contradiction = True
            severity = min(len(hits), 3)
        elif student_type == "returning":
            if len(hits) >= 3:
                has_contradiction = True
                severity = 1

    return {
        "has_contradiction": has_contradiction,
        "severity": severity,
        "senior_keyword_hits": hits[:5],
        "student_type": student_type,
    }


def detect_timeline_overlap(resume_text: str) -> dict:
    """
    Detect if multiple projects have severely overlapping time periods.
    """
    text = resume_text

    date_ranges = re.findall(
        r"(\d{4})[./](0?[1-9]|1[0-2])\s*[-\u2014\u2013~\u81f3]+\s*(\d{4})[./](0?[1-9]|1[0-2])",
        text,
    )

    if len(date_ranges) < 2:
        return {
            "has_severe_overlap": False,
            "overlap_ratio": 0.0,
            "max_concurrent": 0,
            "evidence": [],
        }

    periods = []
    for m in date_ranges:
        sy, sm = int(m[0]), int(m[1])
        ey, em = int(m[2]), int(m[3])
        start = sy * 12 + sm
        end = ey * 12 + em
        if end >= start:
            periods.append((start, end))

    if len(periods) < 2:
        return {
            "has_severe_overlap": False,
            "overlap_ratio": 0.0,
            "max_concurrent": 0,
            "evidence": [],
        }

    max_concurrent = 0
    max_concurrent_time = None
    all_points = sorted(set([p[0] for p in periods] + [p[1] for p in periods]))
    for point in all_points:
        concurrent = sum(1 for s, e in periods if s <= point <= e)
        if concurrent > max_concurrent:
            max_concurrent = concurrent
            max_concurrent_time = point

    overlap_ratios = []
    for i, (s1, e1) in enumerate(periods):
        for j, (s2, e2) in enumerate(periods):
            if i < j:
                overlap_start = max(s1, s2)
                overlap_end = min(e1, e2)
                if overlap_end > overlap_start:
                    overlap = overlap_end - overlap_start
                    shorter = min(e1 - s1, e2 - s2)
                    if shorter > 0:
                        overlap_ratios.append(overlap / shorter)

    avg_overlap = sum(overlap_ratios) / len(overlap_ratios) if overlap_ratios else 0

    has_severe = max_concurrent >= 4 or avg_overlap > 0.7

    evidence = []
    if max_concurrent >= 4:
        yr = max_concurrent_time // 12 if max_concurrent_time else 0
        mo = max_concurrent_time % 12 if max_concurrent_time else 0
        evidence.append(f"{max_concurrent}个项目同时进行(约{yr}.{mo:02d})")

    return {
        "has_severe_overlap": has_severe,
        "overlap_ratio": round(avg_overlap, 2),
        "max_concurrent": max_concurrent,
        "evidence": evidence,
    }


def detect_tech_anachronism(resume_text: str) -> dict:
    """
    Detect if old projects cite technologies that didn't exist at the time.
    Only checks tech mentions within project/work sections (not skills sections).
    """
    text = resume_text

    # Find where project/work sections start — only check tech mentions after this
    proj_markers = [
        "项目经历",
        "项目经验",
        "实习经历",
        "工作经历",
        "项目描述",
        "项目简介",
        "项目职责",
    ]
    proj_start = len(text)
    for marker in proj_markers:
        idx = text.find(marker)
        if 0 <= idx < proj_start:
            proj_start = idx

    tech_release = {
        "LangChain": (2022, 10),
        "LangGraph": (2024, 1),
        "LlamaIndex": (2022, 11),
        "ChatGPT": (2022, 11),
        "GPT-4": (2023, 3),
        "GPT-4o": (2024, 5),
        "Claude 3": (2024, 3),
        "Gemini": (2023, 12),
        "Dify": (2023, 5),
        "vLLM": (2023, 6),
        "FlagOS": (2024, 1),
        "FlagGems": (2024, 3),
        "PaddleOCR-VL": (2024, 9),
        "Qwen3": (2025, 4),
        "DeepSeek-R1": (2025, 1),
        "DeepSeek-V3": (2024, 12),
        "MCP": (2024, 11),
    }

    anachronisms = []

    date_range_pat = re.compile(
        r"(\d{4})[./](0?[1-9]|1[0-2])\s*[-\u2014\u2013~\u81f3]+\s*(\d{4})[./](0?[1-9]|1[0-2])"
    )

    for tech, (release_y, release_m) in tech_release.items():
        if tech not in text:
            continue

        for match in re.finditer(re.escape(tech), text):
            pos = match.start()
            # Skip tech mentions before project sections (skills/education areas)
            if pos < proj_start:
                continue

            # Search for nearest date range within 500 chars before this mention
            window_start = max(proj_start, pos - 500)
            before = text[window_start:pos]
            nearest_date = None
            for dr in date_range_pat.finditer(before):
                nearest_date = dr

            if nearest_date:
                sy, sm = int(nearest_date.group(1)), int(nearest_date.group(2))
                project_start = sy * 12 + sm
                release_month = release_y * 12 + release_m
                if project_start < release_month:
                    months_before = release_month - project_start
                    if months_before >= 3:
                        anachronisms.append(
                            f"{tech}首发{release_y}.{release_m:02d}, "
                            f"但项目始于{sy}.{sm:02d}({months_before}个月前)"
                        )

    return {
        "has_anachronism": len(anachronisms) > 0,
        "anachronism_count": len(anachronisms),
        "evidence": anachronisms[:5],
    }


# ──────────────────────────────────────────────────────────────────
# NEW DETECTORS (v2.6.2)
# ──────────────────────────────────────────────────────────────────


def _extract_project_text(resume_text: str) -> str:
    """Return the project/work-heavy part of the resume for pattern checks."""
    markers = ["项目经历", "项目经验", "工作经历", "实习经历", "项目描述", "项目简介"]
    start = len(resume_text)
    for marker in markers:
        idx = resume_text.find(marker)
        if 0 <= idx < start:
            start = idx
    return resume_text[start:] if start < len(resume_text) else resume_text


def _context_snippet(text: str, keyword: str, radius: int = 45) -> str:
    idx = text.find(keyword)
    if idx < 0:
        return keyword
    raw = text[max(0, idx - radius) : idx + len(keyword) + radius]
    cleaned = re.sub(
        r"[^\u4e00-\u9fffa-zA-Z0-9\s\-\.,，。；;：:/_()（）\[\]]",
        "",
        raw,
    )
    return re.sub(r"\s+", " ", cleaned).strip()[:120]


def detect_open_source_reskin(resume_text: str) -> dict:
    """Detect projects that look like common open-source/tutorial reskins.

    Signals are intentionally conservative: common project archetype + stock
    tech stack + lack of unique constraints/iteration/data/source evidence.
    This should not prove fraud by itself; it is evidence for the LLM reviewer.
    """
    text = _extract_project_text(resume_text)

    archetypes = {
        "rag_qa": ["RAG", "知识库", "问答", "文档解析", "向量检索", "智能客服"],
        "agent_toy": [
            "Agent",
            "智能体",
            "Tool Calling",
            "Function Calling",
            "MCP",
            "旅行",
            "规划",
        ],
        "resume_parser": ["简历解析", "简历筛选", "岗位匹配", "JD", "候选人"],
        "ecommerce_reco": ["电商推荐", "推荐系统", "用户画像", "召回", "排序", "CTR"],
        "common_admin": ["后台管理", "权限管理", "CRUD", "管理系统", "列表", "审核流"],
    }
    stock_stack = [
        "LangChain",
        "LangGraph",
        "Milvus",
        "FAISS",
        "FastAPI",
        "Streamlit",
        "Redis",
        "MinIO",
        "Elasticsearch",
        "Vue",
        "React",
        "SpringBoot",
        "Spring Boot",
    ]
    uniqueness_signals = [
        "自研",
        "线上",
        "灰度",
        "压测",
        "监控",
        "告警",
        "Prometheus",
        "Grafana",
        "排障",
        "回滚",
        "SLA",
        "调用链",
        "Trace",
        "日志",
        "AB测试",
        "A/B",
        "失败",
        "异常",
        "兜底",
        "踩坑",
        "迭代",
        "重试",
        "复盘",
        "校验",
        "审计",
        "数据来源",
        "标注",
        "清洗",
        "脱敏",
        "合规",
        "白名单",
        "限流",
        "原子",
        "多租户",
        "权限",
        "成本",
        "延迟",
        "吞吐",
    ]

    matched_archetypes = []
    for name, kws in archetypes.items():
        hits = [kw for kw in kws if kw.lower() in text.lower()]
        if len(hits) >= 2:
            matched_archetypes.append((name, hits[:4]))

    stack_hits = sorted({kw for kw in stock_stack if kw.lower() in text.lower()})
    unique_hits = sorted(
        {kw for kw in uniqueness_signals if kw.lower() in text.lower()}
    )

    fp = detect_fingerprints(resume_text)
    missing = fp.get("missing_count", 5)
    has_tradeoff = fp["flags"].get("has_trade_offs", False)
    has_numbers = fp["flags"].get("has_meaningful_numbers", False)

    project_count = len(
        re.findall(r"项目(?:名称|经历|经验|描述|简介)|\n\s*\d+[\.、]", text)
    )
    generic_phrases = re.findall(
        r"(?:基于|使用|利用).{0,18}(?:实现|构建|搭建).{0,20}(?:系统|平台|功能|模块)",
        text,
    )

    suspicion_score = 0
    if matched_archetypes:
        suspicion_score += 2
    if len(stack_hits) >= 4:
        suspicion_score += 2
    if len(unique_hits) <= 2:
        suspicion_score += 2
    if not has_tradeoff:
        suspicion_score += 1
    if not has_numbers:
        suspicion_score += 1
    if len(generic_phrases) >= 3:
        suspicion_score += 1
    if project_count >= 3 and missing >= 2:
        suspicion_score += 1

    # Strong production/governance signals reduce false positives for real
    # internships or engineering-heavy projects using common stacks.
    if len(unique_hits) >= 6:
        suspicion_score -= 2
    elif len(unique_hits) >= 4:
        suspicion_score -= 1

    reputable_context = re.search(
        r"快手|字节|腾讯|阿里|百度|美团|京东|网易|华为|小米|商汤|旷视|实习",
        resume_text,
    )
    if reputable_context and len(unique_hits) >= 4:
        suspicion_score -= 1

    suspicion_score = max(0, suspicion_score)

    is_reskin = suspicion_score >= 5
    risk = (
        "high"
        if suspicion_score >= 7
        else ("medium" if suspicion_score >= 5 else "low")
    )

    evidence = []
    for name, hits in matched_archetypes[:3]:
        evidence.append(f"常见项目套路:{name}({', '.join(hits)})")
    if stack_hits:
        evidence.append(f"常见套件:{', '.join(stack_hits[:6])}")
    if len(unique_hits) <= 2:
        evidence.append(
            f"独特约束/迭代信号少:{', '.join(unique_hits) if unique_hits else '未检测到'}"
        )
    for phrase in generic_phrases[:2]:
        evidence.append(f"泛化表述:{phrase[:60]}")

    return {
        "is_reskin_suspected": is_reskin,
        "risk": risk,
        "suspicion_score": suspicion_score,
        "matched_archetypes": matched_archetypes,
        "stock_stack_hits": stack_hits[:10],
        "unique_signal_count": len(unique_hits),
        "unique_signals": unique_hits[:8],
        "generic_phrase_count": len(generic_phrases),
        "missing_fingerprints": missing,
        "evidence": evidence[:6] if evidence else ["未检测到明显开源套皮模式"],
    }


def detect_low_information_density(resume_text: str) -> dict:
    """Detect resumes that are long but lack concrete evidence/highlights."""
    text = resume_text
    project_text = _extract_project_text(text)
    length = len(re.sub(r"\s+", "", text))

    fp = detect_fingerprints(text)
    details = fp.get("details", {})
    fa_count = details.get("FA", {}).get("count", 0)
    fb_count = details.get("FB", {}).get("count", 0)
    fc_count = details.get("FC", {}).get("count", 0)

    production_hits = re.findall(
        r"测试|优化|部署|监控|运维|灰度|压测|排障|SLA|告警|日志|Trace|链路追踪|CI/CD|Docker|Kubernetes|上线|回滚",
        project_text,
        re.IGNORECASE,
    )
    decision_hits = re.findall(
        r"因为|由于|为了|针对|权衡|对比|选择|取舍|瓶颈|难点|问题|痛点|失败|复盘|迭代",
        project_text,
    )
    highlight_hits = re.findall(
        r"(?:从\s*\d+.*?(?:到|至)\s*\d+|\d+\s*(?:→|->)\s*\d+|提升\s*[\d.]+|降低\s*[\d.]+|缩短\s*[\d.]+|QPS|TPS|并发|准确率|召回率|延迟|吞吐)",
        project_text,
        re.IGNORECASE,
    )
    generic_hits = re.findall(
        r"(?:负责|参与|完成|实现|开发|搭建|构建|优化).{0,18}(?:功能|模块|系统|平台|接口|页面)",
        project_text,
    )
    generic_ai_hits = re.findall(
        r"(?:基于|使用|结合|集成).{0,20}(?:RAG|LangChain|LangGraph|Agent|大模型|向量|知识库).{0,30}(?:实现|构建|搭建|提升|优化|支持)",
        project_text,
        re.IGNORECASE,
    )
    ai_term_hits = re.findall(
        r"RAG|LangChain|LangGraph|Agent|大模型|LLM|Embedding|向量|Milvus|MCP|SpringAI|Ollama|Dify|Coze|Prompt|智能体",
        project_text,
        re.IGNORECASE,
    )
    ai_eval_hits = re.findall(
        r"RAGAS|MRR|NDCG|Hit|召回率|准确率|幻觉|评测|baseline|基线|A/B|人工评估|测试集|验证集",
        project_text,
        re.IGNORECASE,
    )

    skill_info = detect_skill_stuffing(text)
    skill_count = skill_info.get("skill_count", 0)
    project_count = len(
        re.findall(r"项目(?:名称|经历|经验|描述|简介)|\n\s*\d+[\.、]", project_text)
    )

    effective_evidence = (
        min(fa_count, 6)
        + min(fb_count * 2, 6)
        + min(fc_count * 2, 8)
        + min(len(production_hits), 8)
        + min(len(decision_hits), 8)
        + min(len(highlight_hits) * 2, 8)
    )
    density = effective_evidence / max(length / 1000, 1)
    generic_ratio = len(generic_hits) / max(project_count, 1)

    warnings = []
    if length >= 3000 and density < 8:
        warnings.append("简历较长但有效证据密度低")
    if skill_count >= 20 and fc_count < 2:
        warnings.append("技能项很多但量化成果少")
    if project_count >= 3 and len(highlight_hits) < 3:
        warnings.append("项目数量多但亮点/结果少")
    if generic_ratio >= 2.0:
        warnings.append("职责泛化表述密度高")
    if len(generic_ai_hits) >= 5 and fc_count < 3:
        warnings.append("AI术语泛化表述多但硬结果少")
    if len(ai_term_hits) >= 12 and fa_count < 2 and len(ai_eval_hits) < 2:
        warnings.append("AI术语很多但模型参数/评测证据不足")
    if skill_count >= 8 and "精通" in text and fc_count < 3:
        warnings.append("技能自评偏强但硬证据不足")
    if len(production_hits) < 2 and project_count >= 2:
        warnings.append("缺少生产环境证据")

    ai_specific_weak = (
        len(ai_term_hits) >= 30 and fa_count < 2 and len(ai_eval_hits) < 2
    )
    is_low = len(warnings) >= 2 or (length >= 3000 and density < 6) or ai_specific_weak
    risk = (
        "high" if len(warnings) >= 4 or density < 4 else ("medium" if is_low else "low")
    )

    evidence = []
    evidence.append(
        f"长度{length}字, 有效证据{effective_evidence}项, 密度{round(density, 1)}/千字"
    )
    evidence.append(
        f"FA/FB/FC计数={fa_count}/{fb_count}/{fc_count}, 生产关键词{len(production_hits)}个, 亮点指标{len(highlight_hits)}个"
    )
    if skill_count:
        evidence.append(f"技能项{skill_count}个, 项目标记{project_count}个")
    if generic_hits:
        evidence.append(f"泛化职责例:{generic_hits[0][:70]}")

    return {
        "is_low_density": is_low,
        "risk": risk,
        "length": length,
        "effective_evidence_count": effective_evidence,
        "density_per_1000_chars": round(density, 1),
        "skill_count": skill_count,
        "project_count": project_count,
        "production_signal_count": len(production_hits),
        "highlight_metric_count": len(highlight_hits),
        "generic_phrase_count": len(generic_hits),
        "generic_ai_phrase_count": len(generic_ai_hits),
        "ai_specific_weak": ai_specific_weak,
        "ai_term_count": len(ai_term_hits),
        "ai_eval_signal_count": len(ai_eval_hits),
        "warnings": warnings,
        "evidence": evidence,
    }


# ──────────────────────────────────────────────────────────────────
# REAL-SKILL DETECTORS (v2.8) — assess whether claimed skills are
# actually backed by project evidence, not just listed.
# All detectors report raw factual counts only; LLM retains scoring.
# ──────────────────────────────────────────────────────────────────


# Thought 1: skill → project-corroboration mapping.
# Key insight: a skill NAME appearing in a project is NOT corroboration
# (copy-paste). Only the skill name + its domain-specific detail terms
# co-occurring counts as real corroboration.
_SKILL_PROOF_MAP = {
    # ── 容器化/部署 ──
    r"(?:Kubernetes|k8s|K8s)": [
        r"pod",
        r"ingress",
        r"deployment",
        r"service\b",
        r"yaml",
        r"helm",
        r"kubectl",
        r"namespace",
        r"ConfigMap",
        r"DaemonSet",
    ],
    r"(?:Docker|容器化)": [r"Dockerfile", r"镜像", r"compose", r"容器编排", r"volume"],
    # ── RAG / 向量检索 ──
    r"(?:RAG|检索增强|知识库问答)": [
        r"chunk",
        r"切片|分块|分段",
        r"embedding",
        r"rerank|重排",
        r"混合检索|多路召回",
        r"召回率|Hit率|MRR|NDCG",
        r"query改写|查询改写",
        r"知识库更新|索引更新",
        r"top.?k",
    ],
    r"(?:向量数据库|Milvus|FAISS|Chroma|Pinecone|Weaviate|Qdrant|pgvector)": [
        r"HNSW|IVF|FLAT",
        r"索引类型",
        r"相似度|余弦|内积",
        r"ANN",
        r"nlist|nprobe|M",
    ],
    # ── 微调/训练 ──
    r"(?:微调|fine.?tun|LoRA|QLoRA|PEFT|模型训练|预训练)": [
        r"数据集|dataset|训练集",
        r"loss|损失",
        r"过拟合|欠拟合|正则",
        r"epoch|step|iteration",
        r"学习率|lr|warmup",
        r"梯度|optimizer|AdamW|优化器",
        r"评测指标|BLEU|ROUGE|困惑度|perplexity",
        r"显存|OOM|batch.?size|梯度累积",
    ],
    # ── Agent / 智能体 ──
    r"(?:Agent|智能体|LangGraph|LangChain)": [
        r"工具调用|function.?call|tool",
        r"规划|planning|ReAct",
        r"记忆|memory|长期记忆",
        r"反思|reflection|自我纠错",
        r"多轮|multi.?turn",
        r"错误重试|兜底|降级",
        r"workflow|编排|DAG",
    ],
    # ── 大模型应用 ──
    r"(?:大模型|LLM|GPT|ChatGPT|Prompt)": [
        r"prompt工程|提示词",
        r"few.?shot|zero.?shot",
        r"温度|temperature|top.?p",
        r"token|上下文窗口|context.?length",
        r"幻觉|hallucination",
        r"function.?call|工具调用",
        r"流式|stream",
        r"成本|费用|计费|调用次数",
    ],
    # ── 数据库 ──
    r"(?:MySQL|关系型数据库|SQL)": [
        r"索引|index",
        r"事务|transaction|ACID",
        r"查询优化|执行计划|explain",
        r"join|left.?join|联表",
        r"分库分表|读写分离",
        r"慢查询",
    ],
    r"(?:Redis|缓存)": [
        r"持久化|RDB|AOF",
        r"过期|淘汰策略|LRU",
        r"分布式锁",
        r"哨兵|cluster|集群",
        r"缓存穿透|击穿|雪崩",
    ],
    r"(?:Kafka|RabbitMQ|消息队列|MQ)": [
        r"消费者|consumer",
        r"生产者|producer",
        r"分区|partition",
        r"offset|位点",
        r"积压|背压",
        r"exactly.?once|at.?least.?once",
    ],
    # ── 后端框架 ──
    r"(?:Spring|SpringBoot|Spring Cloud)": [
        r"bean|IOC|DI",
        r"AOP|切面",
        r"注解|annotation",
        r"Eureka|Nacos|注册中心",
        r"网关|Gateway",
        r"配置中心",
    ],
    r"(?:FastAPI|Flask|Django)": [
        r"路由|router",
        r"中间件|middleware",
        r"ORM|SQLAlchemy|model",
        r"异步|async|await",
        r"依赖注入",
    ],
    # ── 前端 ──
    r"(?:Vue|Vue3|Vue\.js)": [
        r"组件|component",
        r"响应式|reactive|ref",
        r"路由|router|vuex|pinia",
        r"生命周期|lifecycle",
        r"虚拟DOM|diff",
    ],
    r"(?:React)": [
        r"hook|useState|useEffect",
        r"jsx|tsx",
        r"state|props|redux",
        r"虚拟DOM|fiber",
        r"组件|component",
    ],
    # ── 深度学习框架 ──
    r"(?:PyTorch|TensorFlow|PaddlePaddle|深度学习框架)": [
        r"tensor",
        r"optimizer|优化器",
        r"backward|反向传播|梯度",
        r"save|load|checkpoint",
        r"DataLoader|dataloader",
        r"cuda|gpu|显存",
    ],
    # ── CV ──
    r"(?:YOLO|目标检测|CV|计算机视觉)": [
        r"mAP|IoU|recall|precision",
        r"anchor|先验框",
        r"NMS|非极大值",
        r"标注|label|数据增强",
        r"backbone|neck|head",
    ],
    # ── NLP ──
    r"(?:NLP|自然语言处理|文本分类|命名实体)": [
        r"BERT|Transformer|attention",
        r"分词|tokeniz",
        r"embedding|词向量",
        r"F1|准确率|precision|recall",
        r"序列标注|CRF",
    ],
    # ── 数据处理 ──
    r"(?:Python|pandas|numpy|数据处理)": [
        r"pandas|DataFrame|Series",
        r"numpy|ndarray|向量化",
        r"多线程|多进程|asyncio",
        r"装饰器|decorator",
        r"生成器|yield",
    ],
    # ── DevOps/监控 ──
    r"(?:Prometheus|Grafana|监控|ELK|日志收集)": [
        r"metric|指标|counter|gauge",
        r"alert|告警|报警",
        r"dashboard|面板",
        r"日志聚合|采集",
        r"链路追踪|trace|jaeger|zipkin",
    ],
    # ── 搜索 ──
    r"(?:Elasticsearch|ES|搜索引擎)": [
        r"倒排索引",
        r"分词器|analyzer|tokenizer",
        r"DSL|query.?dsl",
        r"聚合|aggregation",
        r"打分|score|BM25",
    ],
}

# Terms that imply weak/entry-level model usage (for thought 1 + 3)
_WEAK_MODEL_TERMS = [
    r"豆包",
    r"Doubao",
    r"文心",
    r"ERNIE",
    r"Kimi",
    r"通义千问",
    r"千问",
    r"智谱",
    r"ChatGLM",
    r"讯飞",
    r"星火",
]


def detect_skill_corroboration(resume_text: str) -> dict:
    """Thought 1: claimed skills vs project corroboration gap.

    A skill is "corroborated" only if BOTH the skill name AND one of its
    domain-specific detail terms appear in the project/work section.
    A skill name alone in a project (likely copy-paste) does NOT count.
    """
    # Split skill section vs project section
    skill_section = ""
    m = re.search(
        r"专业技能(.+?)(?:工作经历|实习经历|项目经历|项目经验|教育|校园|$)",
        resume_text,
        re.DOTALL,
    )
    if m:
        skill_section = m.group(1)
    project_section = _extract_project_text(resume_text)

    mentioned_skills = []  # (label, in_skill_section)
    for pattern in _SKILL_PROOF_MAP:
        label = re.sub(r"[\\?(?:|]", "", pattern).split("|")[0][:18]
        in_skill = bool(re.search(pattern, skill_section, re.IGNORECASE))
        in_proj = bool(re.search(pattern, project_section, re.IGNORECASE))
        if in_skill:
            mentioned_skills.append((label, pattern, in_skill, in_proj))

    corroborated = []  # skill appears in skill section AND has detail terms in project
    listed_only = []  # skill in skill section but NO detail terms in project
    for label, pattern, in_skill, in_proj in mentioned_skills:
        detail_patterns = _SKILL_PROOF_MAP[pattern]
        detail_hits = sum(
            1 for dp in detail_patterns if re.search(dp, project_section, re.IGNORECASE)
        )
        if detail_hits > 0:
            corroborated.append(label)
        else:
            listed_only.append(label)

    mentioned_count = len(mentioned_skills)
    corroborated_count = len(corroborated)
    listed_only_count = len(listed_only)
    # corroboration ratio of those that have a mapping
    ratio = round(corroborated_count / mentioned_count, 2) if mentioned_count else None

    # Also detect weak-model terms used in "core reasoning" context (advisory only)
    weak_model_hits = []
    for w in _WEAK_MODEL_TERMS:
        if re.search(w, project_section):
            # capture up to 2 snippets around the weak model mention
            for mm in re.finditer(w, project_section):
                start = max(0, mm.start() - 25)
                end = min(len(project_section), mm.end() + 25)
                snippet = re.sub(r"\s+", " ", project_section[start:end]).strip()[:60]
                weak_model_hits.append(snippet)
                if len(weak_model_hits) >= 4:
                    break
            if len(weak_model_hits) >= 4:
                break

    return {
        "claimed_skill_count": mentioned_count,
        "corroborated_count": corroborated_count,
        "listed_only_count": listed_only_count,
        "corroboration_ratio": ratio,
        "listed_only_skills": listed_only[:12],
        "corroborated_skills": corroborated[:12],
        "weak_model_snippets": weak_model_hits,
        "evidence": [
            f"技能区提及且可映射的技能: {mentioned_count}项",
            f"项目正文有深度佐证词: {corroborated_count}项",
            f"仅列名无项目深度佐证: {listed_only_count}项",
            f"仅列名技能: {', '.join(listed_only[:8]) or '无'}",
        ],
    }


# Thought 2: depth-word density vs surface verbs.
# Real practitioners write: version numbers, error handling, tuning, trade-offs.
# Surface-only writers write: "使用/基于/集成/实现" with no depth.
_DEPTH_WORDS = [
    # version / params (specifics)
    r"v\d+\.\d+",
    r"版本\d",
    r"\d+\.\d+\.\d+",
    r"\d+B\b",
    # error / debugging (real experience signal)
    r"报错|异常|bug|踩坑|坑|排错|排查|定位|debug|故障",
    # tuning / optimization
    r"调优|调参|优化指标|性能优化|压测|负载|瓶颈|bottleneck|吞吐|latency|延迟",
    # trade-off / reasoning
    r"对比|vs\.?|VS\.?|权衡|取舍|选型|对比了|相较于|替代|迁移|降级|兜底",
    # from scratch / ownership
    r"从零|从0|自主设计|独立设计|主导设计|重构|重构为",
    # cost / production reality
    r"成本|费用|计费|token数|调用次数|灰度|AB测|A/B|回滚|上线|监控|告警",
    # data scale
    r"\d+[万千亿mwMW]\+?(?:条|行|条数据|样本|用户|并发|请求|QPS|TPS)",
]
_SURFACE_VERBS = [
    r"使用",
    r"基于",
    r"采用",
    r"集成",
    r"实现",
    r"结合",
    r"利用",
    r"依托",
    r"借助",
    r"搭载",
    r"运用",
    r"通过",
    r"借助",
    r"封装",
    r"对接",
    r"接入",
    r"调用",
    r"套用",
]


def detect_depth_density(resume_text: str) -> dict:
    """Thought 2: density of depth words vs surface verbs in project section."""
    project_text = _extract_project_text(resume_text)
    depth_hits = []
    for pat in _DEPTH_WORDS:
        depth_hits.extend(re.findall(pat, project_text, re.IGNORECASE))
    surface_hits = []
    for pat in _SURFACE_VERBS:
        surface_hits.extend(re.findall(pat, project_text))

    depth_count = len(depth_hits)
    surface_count = len(surface_hits)
    # ratio: depth per surface verb. >1 means more depth than surface (good).
    ratio = round(depth_count / surface_count, 2) if surface_count else None
    length = len(re.sub(r"\s+", "", project_text))
    # depth words per 1000 chars (density independent of length)
    density = round(depth_count / max(length / 1000, 1), 1)

    # categorize depth hits for the brief
    version_hits = len(re.findall(r"v\d+\.\d+|\d+\.\d+\.\d+|版本\d", project_text))
    error_hits = len(
        re.findall(r"报错|异常|bug|踩坑|坑|排错|排查|定位|debug|故障", project_text)
    )
    tuning_hits = len(
        re.findall(
            r"调优|调参|优化指标|性能优化|压测|负载|瓶颈|吞吐|latency|延迟",
            project_text,
        )
    )
    tradeoff_hits = len(
        re.findall(r"对比|vs\.?|VS\.?|权衡|取舍|选型|替代|迁移|降级|兜底", project_text)
    )

    return {
        "depth_word_count": depth_count,
        "surface_verb_count": surface_count,
        "depth_surface_ratio": ratio,
        "depth_density_per_1000": density,
        "version_signal_count": version_hits,
        "error_handling_count": error_hits,
        "tuning_count": tuning_hits,
        "tradeoff_count": tradeoff_hits,
        "evidence": [
            f"深度词(版本/报错/调优/对比/成本/规模): {depth_count}个",
            f"表面动词(使用/基于/集成/调用): {surface_count}个",
            f"深度/表面比: {ratio}, 深度密度: {density}/千字",
            f"细分-版本:{version_hits} 报错排障:{error_hits} 调优:{tuning_hits} 选型对比:{tradeoff_hits}",
        ],
    }


# ── Buzzword-inflation detection ────────────────────────────────
# High term density + weak model dependency = buzzword inflation,
# NOT real depth. A resume that throws 40+ AI terms around but builds
# everything on a weak base model is using jargon to mask limited
# real capability. This is the "浮夸风" signal.
_INFLATION_HOT_TERMS = [
    r"Prefix.?Caching|KV.?Cache|前缀缓存",
    r"状态持久化|Checkpointer|PostgreSQL.?Checkpoint",
    r"指数退避|exponential.?backoff",
    r"全链路追踪|LangSmith|Tracing",
    r"DAG|状态机|SubGraph|工作流编排",
    r"归因性|Faithfulness|Ragas",
    r"SSE|流式输出|Token级",
    r"多路召回|混合检索|Cross.?Encoder|dense_weight",
    r"降维|精简|Limit策略|base-rerank",
    r"热更新|reload排除|Swagger.?UI|Ngrok",
    r"Max.?Token分级|95%覆盖率|TTFT|首字延迟",
]


def detect_buzzword_inflation(resume_text: str) -> dict:
    """Detect buzzword inflation: high jargon density masking weak substance.

    Key insight: a resume packed with cutting-edge engineering jargon
    (Prefix Caching, Cross-Encoder, DAG orchestration, exponential
    backoff...) but built entirely on weak base models is NOT a sign of
    depth — it's a sign of using impressive-sounding terms to compensate.
    Real senior engineers write plainly; buzzword-heavy resumes from
    juniors signal over-packaging.
    """
    project_text = _extract_project_text(resume_text)
    full_text = resume_text

    hot_term_hits = []
    for pat in _INFLATION_HOT_TERMS:
        ms = re.findall(pat, project_text, re.IGNORECASE)
        hot_term_hits.extend(ms)
    hot_term_count = len(hot_term_hits)
    length = len(re.sub(r"\s+", "", full_text))
    hot_term_density = round(hot_term_count / max(length / 1000, 1), 1)

    # Absolute surface verb count (independent of ratio) — 30+ surface
    # verbs means the resume is overwhelmingly "used/based/integrated"
    # filler, a hallmark of packaging.
    surface_absolute = len(
        re.findall(
            r"使用|基于|采用|集成|实现|结合|利用|依托|借助|搭载|运用|封装|对接|接入|调用|套用",
            project_text,
        )
    )

    # weak model presence (reuse)
    weak_model_present = bool(
        re.search(
            r"豆包|Doubao|文心|ERNIE|Kimi|千问|智谱|ChatGLM|星火|讯飞",
            full_text,
        )
    )

    # Inflation flag: high jargon density (>=6 hot terms) AND weak model
    # dependency OR extreme surface verb count (>=30).
    is_inflated = hot_term_count >= 6 and (weak_model_present or surface_absolute >= 30)

    return {
        "hot_term_count": hot_term_count,
        "hot_term_density_per_1000": hot_term_density,
        "surface_verb_absolute": surface_absolute,
        "weak_model_present": weak_model_present,
        "is_buzzword_inflated": is_inflated,
        "hot_terms_found": list(dict.fromkeys(hot_term_hits))[:8],
        "evidence": [
            f"前沿工程热词(Prefix Caching/Cross-Encoder/DAG等): {hot_term_count}个, 密度{hot_term_density}/千字",
            f"表面动词绝对数(使用/基于/集成等): {surface_absolute}个",
            f"弱模型存在: {'是' if weak_model_present else '否'}",
            f"⚠术语浮夸判定: {'是(热词多+弱模型/表面动词多, 用术语掩盖能力不足)' if is_inflated else '否'}",
        ],
    }


# Thought 3: AI-role professionalism signals — differentiate real RAG/fine-tune
# from pure API wrapping. Categorized by AI sub-domain.
_AI_SIGNAL_CATEGORIES = {
    "rag_depth": {
        "desc": "RAG深度信号",
        "patterns": [
            r"chunk",
            r"切片|分块|分段",
            r"embedding选型|向量模型选型",
            r"rerank|重排",
            r"混合检索|多路召回|并行检索",
            r"召回率|Hit率|MRR|NDCG",
            r"query改写|查询改写|查询扩展",
            r"知识库更新|索引更新|增量更新",
            r"top.?k调参",
            r"长文档|文档解析|版面分析",
        ],
    },
    "finetune_depth": {
        "desc": "微调深度信号",
        "patterns": [
            r"数据集|dataset|训练集|标注数据|数据清洗|数据配比",
            r"loss曲线|loss下降|损失函数",
            r"过拟合|欠拟合|早停|正则",
            r"epoch|step|iteration|轮次",
            r"学习率|lr|warmup|衰减",
            r"显存|OOM|梯度累积|混合精度|fp16|bf16",
            r"评测指标|BLEU|ROUGE|困惑度|perplexity|MMLU|CEval",
            r"LoRA|QLoRA|PEFT|全参|冻结",
        ],
    },
    "agent_depth": {
        "desc": "Agent深度信号",
        "patterns": [
            r"工具调用|function.?call|tool.?call",
            r"规划|planning|ReAct|思维链",
            r"记忆|memory|长期记忆|向量记忆",
            r"反思|reflection|自我纠错|自检",
            r"多步|多轮|multi.?turn",
            r"错误重试|兜底|降级|容错",
            r"workflow|编排|DAG|状态机",
        ],
    },
    "deploy_depth": {
        "desc": "工程部署深度信号",
        "patterns": [
            r"token成本|调用费用|计费|成本优化",
            r"延迟|latency|响应时间|首字",
            r"并发|限流|熔断|队列",
            r"缓存|cache|KV.?cache",
            r"监控|告警|SLO|SLA",
            r"幻觉|hallucination|安全护栏|内容安全",
            r"流式|stream|SSE",
            r"压测|负载测试|性能测试",
        ],
    },
}
_PURE_API_WRAP_PATTERNS = [
    # "基于/使用/接入/对接 GPT/豆包/大模型 + 实现/构建/搭建" with NO depth
    r"(?:基于|使用|接入|对接|调用|集成)[^。；;,，\n]{0,15}(?:GPT|豆包|Doubao|文心|大模型|LLM|通义|千问|Kimi|智谱|ChatGPT)[^。；;,，\n]{0,25}(?:实现|构建|搭建|完成|开发|封装)",
]


def detect_ai_professionalism(resume_text: str) -> dict:
    """Thought 3: AI-role depth signals by sub-domain + pure-API-wrap detection."""
    project_text = _extract_project_text(resume_text)
    results = {}
    total_depth = 0
    detail_lines = []
    for cat_key, cat in _AI_SIGNAL_CATEGORIES.items():
        hits = sum(
            1 for p in cat["patterns"] if re.search(p, project_text, re.IGNORECASE)
        )
        results[cat_key] = hits
        results[cat_key + "_desc"] = cat["desc"]
        total_depth += hits
        detail_lines.append(f"{cat['desc']}:{hits}")

    # pure API wrap: count "基于X大模型实现Y" patterns
    api_wrap_hits = len(
        re.findall("".join(_PURE_API_WRAP_PATTERNS), project_text, re.IGNORECASE)
    )

    # weak model detection: scan FULL resume (not just project section) because
    # weak-model mentions often appear in summary/objective sections too.
    # reasoning-claim: bidirectional — "豆包推理严谨" OR "逻辑严密的Doubao-pro"
    weak_model_count = sum(1 for w in _WEAK_MODEL_TERMS if re.search(w, resume_text))
    _weak_model_alt = (
        r"(?:豆包|Doubao|文心|ERNIE|Kimi|千问|智谱|ChatGLM|星火|讯飞|通义)"
    )
    _reasoning_adj = r"(?:严谨|严密|强大|强|出色|优秀|深度)"
    _reasoning_noun = r"(?:推理|逻辑|思考|理解|认知)"
    weak_reasoning_claim = len(
        re.findall(
            _weak_model_alt
            + r"[^。；;,，\n]{0,20}"
            + _reasoning_adj
            + r"{0,10}"
            + _reasoning_noun,
            resume_text,
        )
    ) + len(
        re.findall(
            _reasoning_adj
            + r"{0,6}"
            + _reasoning_noun
            + r"[^。；;,，\n的]{0,8}(?:的)?\s*"
            + _weak_model_alt,
            resume_text,
        )
    )

    # CRITICAL: weak model used for CORE HIGH-STAKES tasks (fine-tune / Agent judge /
    # complex reasoning). This is the strongest "poor tech judgment" signal —
    # building an entire system's intelligence on a weak base model.
    # Detect: weak-model name co-occurring within ~40 chars of a core-task verb.
    _WEAK_MODEL_RE = (
        r"(?:豆包|Doubao|文心|ERNIE|Kimi|千问|通义千问|智谱|ChatGLM|星火|讯飞)"
    )
    _CORE_TASK_CONTEXTS = {
        "微调核心": r"(?:微调|fine.?tun|LoRA|QLoRA|SFT|DPO|训练|微调方案)",
        "Agent判断": r"(?:Judge|裁判|审计|校验|判断|决策|审核|reason)",
        "复杂推理": r"(?:复杂推理|严谨推理|逻辑推理|复杂逻辑|推理能力|reasoning)",
        "核心架构": r"(?:核心|主模型|主控|主力|负责.*?生成|负责.*?推理|负责.*?理解)",
    }
    weak_model_core_dependency = 0
    weak_model_core_examples = []
    for ctx_label, ctx_pat in _CORE_TASK_CONTEXTS.items():
        # pattern: weak model ... within 40 chars ... core task, OR core task ... weak model
        pat_a = _WEAK_MODEL_RE + r"[^。；;,，\n]{0,40}" + ctx_pat
        pat_b = ctx_pat + r"[^。；;,，\n]{0,40}" + _WEAK_MODEL_RE
        for pat in (pat_a, pat_b):
            for mm in re.finditer(pat, resume_text, re.IGNORECASE):
                weak_model_core_dependency += 1
                snippet = re.sub(r"\s+", " ", mm.group()).strip()[:55]
                if snippet not in weak_model_core_examples:
                    weak_model_core_examples.append(f"[{ctx_label}] {snippet}")
                if len(weak_model_core_examples) >= 6:
                    break
            if len(weak_model_core_examples) >= 6:
                break
        if len(weak_model_core_examples) >= 6:
            break

    return {
        "rag_depth_count": results["rag_depth"],
        "finetune_depth_count": results["finetune_depth"],
        "agent_depth_count": results["agent_depth"],
        "deploy_depth_count": results["deploy_depth"],
        "total_ai_depth_count": total_depth,
        "pure_api_wrap_count": api_wrap_hits,
        "weak_model_count": weak_model_count,
        "weak_model_reasoning_claim": weak_reasoning_claim,
        "weak_model_core_dependency": weak_model_core_dependency,
        "weak_model_core_examples": weak_model_core_examples,
        "evidence": detail_lines
        + [
            f"纯API套用模式('基于X大模型实现Y'): {api_wrap_hits}处",
            f"弱能力模型出现: {weak_model_count}个",
            f"弱模型夸大推理能力描述: {weak_reasoning_claim}处",
            f"弱模型用于核心高难度任务(微调/Agent判断/复杂推理): {weak_model_core_dependency}处",
        ],
    }


# Thought 4: responsibility-tenure-years triangle check.
_SENIOR_VERBS = [
    r"主导",
    r"架构设计|架构",
    r"从零|从0|0到1|零到一",
    r"核心开发|核心成员|核心",
    r"带领|领导|管理",
    r"独立设计|独立完成|独立负责",
    r"全栈|全流程|端到端",
    r"整体设计|总体设计|顶层设计",
    r"技术选型|选型",
    r"从无到有|搭建团队|组建",
]
_JUNIOR_VERBS = [
    r"参与",
    r"协助",
    r"配合",
    r"了解",
    r"学习",
    r"熟悉",
    r"跟进",
    r"支持",
    r"维护",
    r"辅助",
    r"帮助下",
]
# "精通/熟练" self-rating terms
_MASTERY_TERMS = [r"精通", r"深入掌握", r"熟练掌握", r"专家"]


def detect_responsibility_tenure(resume_text: str) -> dict:
    """Thought 4: senior verbs vs project tenure & overall years."""
    project_text = _extract_project_text(resume_text)

    senior_hits = []
    for pat in _SENIOR_VERBS:
        senior_hits.extend(re.findall(pat, project_text))
    junior_hits = []
    for pat in _JUNIOR_VERBS:
        junior_hits.extend(re.findall(pat, project_text))

    # estimate per-project tenure in months from date ranges in project section
    # date range patterns: 2023.06-2023.12 / 2023/6-2023/12 / 2023.06—2024.01
    project_tenures = []  # months per project
    for m in re.finditer(
        r"(\d{4})[./年-](\d{1,2})[月.]?\s*[-—~至到]+\s*(\d{4})[./年-](\d{1,2})",
        project_text,
    ):
        y1, mo1, y2, mo2 = (
            int(m.group(1)),
            int(m.group(2)),
            int(m.group(3)),
            int(m.group(4)),
        )
        months = (y2 - y1) * 12 + (mo2 - mo1)
        if 0 < months <= 120:
            project_tenures.append(months)
    short_project_count = sum(1 for t in project_tenures if t <= 2)
    avg_tenure = (
        round(sum(project_tenures) / len(project_tenures), 1)
        if project_tenures
        else None
    )

    # overall years from skill_stuffing
    skill_info = detect_skill_stuffing(resume_text)
    years = skill_info.get("years", 0)
    skill_count = skill_info.get("skill_count", 0)

    # mastery self-rating count
    mastery_hits = []
    for pat in _MASTERY_TERMS:
        mastery_hits.extend(re.findall(pat, resume_text))

    # breadth vs years: skills per year
    skills_per_year = round(skill_count / max(years, 0.5), 1) if years > 0 else None

    return {
        "senior_verb_count": len(senior_hits),
        "junior_verb_count": len(junior_hits),
        "senior_junior_ratio": round(len(senior_hits) / max(len(junior_hits), 1), 2)
        if junior_hits
        else None,
        "project_count_dated": len(project_tenures),
        "short_tenure_project_count": short_project_count,
        "avg_project_tenure_months": avg_tenure,
        "total_work_years": years,
        "claimed_skill_count": skill_count,
        "mastery_self_rating_count": len(mastery_hits),
        "skills_per_year": skills_per_year,
        "senior_verb_examples": list(dict.fromkeys(senior_hits))[:6],
        "evidence": [
            f"高阶动词(主导/架构/从零/核心/全栈): {len(senior_hits)}个",
            f"低阶动词(参与/协助/了解): {len(junior_hits)}个",
            f"有日期的项目: {len(project_tenures)}个, 其中≤2个月的: {short_project_count}个",
            f"平均项目时长: {avg_tenure}个月"
            if avg_tenure
            else "平均项目时长: 未提取到日期",
            f"工作年限: {years}年, 声称技能: {skill_count}项, 每年{skills_per_year}项"
            if skills_per_year
            else f"工作年限: {years}年",
            f"精通/熟练掌握等自评: {len(mastery_hits)}处",
        ],
    }
