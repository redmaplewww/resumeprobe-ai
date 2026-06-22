import os
import re
import tempfile

from .config import PARSER_PROMPT
from .llm import LLM

try:
    import fitz

    HAS_PYMUPDF = True
except ImportError:
    HAS_PYMUPDF = False


class Parser:
    OCR_PROMPT = (
        "你是一个高精度OCR工具。请逐字逐句识别图片中的中文简历内容，"
        "完整输出所有文字，不要遗漏、不要改写、不要总结。"
        "保持原始段落结构和换行。只输出识别到的文字，不要加任何说明。"
    )

    def __init__(self, llm: LLM):
        self.llm = llm
        self.raw_text = ""
        self.parsed = None
        self.target_position = ""
        self._image_dir = ""

    def load_file(self, filepath: str) -> str:
        ext = filepath.rsplit(".", 1)[-1].lower()
        if ext == "pdf":
            self.raw_text = self._extract_pdf(filepath)
        elif ext in ("txt", "md"):
            with open(filepath, "r", encoding="utf-8") as f:
                self.raw_text = f.read()
        elif ext in ("png", "jpg", "jpeg"):
            self._image_dir = os.path.dirname(filepath)
            self.raw_text = self._ocr_images([filepath])
        else:
            raise ValueError(f"不支持的文件格式: .{ext}")
        self.raw_text = self._clean_text(self.raw_text)
        self._guess_position_from_filename(filepath)
        return self.raw_text

    def _clean_text(self, text: str) -> str:
        lines = text.split("\n")
        cleaned = []
        for line in lines:
            s = line.strip()
            if not s:
                cleaned.append("")
                continue
            # 跳过纯哈希/水印行
            if re.match(r"^[a-fA-F0-9_\-~]{15,}$", s):
                continue
            if re.match(r"^~+[A-Za-z0-9_\-]{20,}", s):
                continue
            # 跳过短碎片：无中文且≤8字符（水印碎片如 "P", "o-", "9--", "1f", "ff", "o- o-", "9-- 9--", "Rll Rll"）
            if len(s) <= 8 and not re.search(r"[\u4e00-\u9fff]", s):
                continue
            cleaned.append(line)

        result = "\n".join(cleaned)

        # 去除行内水印碎片：很多PDF会在正文行两端插入短碎片
        # 模式如 "P 王奇 P" / "x 求职意向：大模型算法工程师 x" / "2 学历：本科 电话：15603955131 2"
        # 策略：去掉行首/行尾的孤立短碎片（1-4个非中文非数字字符）
        cleaned_lines = []
        for line in result.split("\n"):
            s = line.strip()
            if not s:
                cleaned_lines.append("")
                continue
            # 循环去除行首碎片
            changed = True
            while changed:
                changed = False
                # 行首碎片：1-4个非中文字符 + 空格 + 后面有中文内容
                m = re.match(r"^([a-zA-Z_\-~]{1,5})\s+(.+)$", s)
                if m and re.search(r"[\u4e00-\u9fff]", m.group(2)):
                    # 确认是碎片而不是正常英文前缀（碎片通常≤5字符且不是完整单词）
                    fragment = m.group(1)
                    if len(fragment) <= 5 and fragment.lower() not in (
                        "http",
                        "https",
                        "www",
                        "email",
                        "tel",
                        "phone",
                        "name",
                        "age",
                        "city",
                        "from",
                        "born",
                        "addr",
                    ):
                        s = m.group(2).strip()
                        changed = True
                # 行尾碎片：中文内容 + 空格 + 1-4个非中文字符
                m2 = re.match(r"^(.+?)\s+([a-zA-Z_\-~]{1,5})$", s)
                if m2 and re.search(r"[\u4e00-\u9fff]", m2.group(1)):
                    fragment = m2.group(2)
                    if len(fragment) <= 5 and fragment.lower() not in (
                        "http",
                        "https",
                        "www",
                        "com",
                        "cn",
                        "org",
                    ):
                        s = m2.group(1).strip()
                        changed = True
            cleaned_lines.append(s)

        result = "\n".join(cleaned_lines)
        result = re.sub(r"\n{3,}", "\n\n", result)
        return result.strip()

    def _extract_pdf(self, filepath: str) -> str:
        text = self._try_pdfplumber(filepath)
        if self._is_text_readable(text):
            return text
        if HAS_PYMUPDF:
            text = self._try_pymupdf(filepath)
            if self._is_text_readable(text):
                return text
            # Last resort: pymupdf got something but not enough Chinese.
            # Maybe it's a mixed-language resume. Accept if there's
            # meaningful content at all.
            cleaned = re.sub(r"\s+", "", text)
            if len(cleaned) >= 100:
                return text
        # Also try pdfplumber result as last resort
        cleaned_pp = re.sub(r"\s+", "", text) if text else ""
        if len(cleaned_pp) >= 100:
            return text
        raise ValueError("PDF文本不可读（扫描件需OCR，当前模型不支持图片），已跳过")

    def _try_pdfplumber(self, filepath: str) -> str:
        import pdfplumber

        pages = []
        with pdfplumber.open(filepath) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    pages.append(t)
        return "\n\n".join(pages)

    def _try_pymupdf(self, filepath: str) -> str:
        pages = []
        doc = fitz.open(filepath)
        for page in doc:
            t = page.get_text()
            if t.strip():
                pages.append(t)
        return "\n\n".join(pages)

    def _is_text_readable(self, text: str) -> bool:
        if not text or len(text.strip()) < 50:
            return False
        chinese = re.findall(r"[\u4e00-\u9fff]", text)
        ratio = len(chinese) / max(len(text), 1)
        return ratio > 0.15

    def _ocr_pdf(self, filepath: str) -> str:
        tmp_dir = tempfile.mkdtemp(prefix="resume_ocr_")
        doc = fitz.open(filepath)
        img_paths = []
        for i, page in enumerate(doc):
            pix = page.get_pixmap(dpi=200)
            path = os.path.join(tmp_dir, f"page_{i + 1}.png")
            pix.save(path)
            img_paths.append(path)
        self._image_dir = tmp_dir
        return self._ocr_images(img_paths)

    def _ocr_images(self, image_paths: list) -> str:
        print(f"[*] 正在OCR识别 {len(image_paths)} 页图片...")
        all_text = []
        for i, path in enumerate(image_paths):
            print(f"    页 {i + 1}/{len(image_paths)}...")
            text = self.llm.vision(
                self.OCR_PROMPT,
                f"请识别这张简历图片中的全部文字内容。",
                [path],
            )
            all_text.append(text)
        return "\n\n".join(all_text)

    def _guess_position_from_filename(self, filepath: str):
        basename = os.path.basename(filepath)
        m = re.match(r"【(.+?)】", basename)
        if m:
            self.target_position = m.group(1)
        else:
            self.target_position = ""

    def parse(self) -> dict:
        if not self.raw_text:
            raise ValueError("请先加载简历文件 (load)")
        prompt = PARSER_PROMPT.format(resume_text=self.raw_text)
        self.parsed = self.llm.chat_json("你是简历解析专家，只输出JSON。", prompt)
        if self.target_position and "target_position" in self.parsed:
            if not self.parsed.get("target_position"):
                self.parsed["target_position"] = self.target_position
        return self.parsed

    def summary(self) -> str:
        if not self.parsed:
            return "尚未解析，请先执行 parse"
        info = self.parsed.get("basic_info", {})
        lines = [
            f"姓名: {info.get('name', '?')}",
            f"年龄: {info.get('age', '?')}",
            f"学历: {info.get('education', '?')}",
            f"专业: {info.get('major', '?')}",
            f"预期薪资: {self.parsed.get('expected_salary') or '未提供'}",
            f"应聘岗位: {self.parsed.get('target_position', '?')}",
            f"工作经历: {len(self.parsed.get('work_experiences', []))}段",
            f"项目经历: {len(self.parsed.get('projects', []))}个",
            f"技能数量: {len(self.parsed.get('skills', []))}项",
        ]
        return "\n".join(lines)

    @staticmethod
    def detect_extraction_noise(text: str) -> list:
        """Detect likely PDF extraction artifacts (OCR garble, watermark fragments).

        Returns a list of noise patterns found, so the LLM can be told to ignore them.
        """
        noise = []
        # 1. Suspicious tech names: English words with digits mixed in unnaturally
        #    e.g. "Celerqy9", "Rll3AR", "ff04610d"
        for m in re.finditer(r"\b([A-Z][a-z]{2,8}\d{1,3})\b", text):
            word = m.group(1)
            # Filter out legitimate patterns like "GPT4", "BGE3", "YOLO8"
            prefix = word.rstrip("0123456789")
            if prefix.lower() in (
                "gpt",
                "bge",
                "yolo",
                "bert",
                "rag",
                "llm",
                "api",
                "cpu",
                "gpu",
                "qwen",
                "glm",
                "lora",
                "detr",
                "vit",
                "clip",
                "blip",
                "t5",
                "yi",
            ):
                continue
            noise.append(f'疑似OCR碎片: "{word}"')

        # 2. Hex/hash fragments in body text
        for m in re.finditer(r"[a-f0-9]{12,}", text):
            noise.append(f'哈希碎片: "{m.group()[:20]}"')

        # 3. Character repetition patterns (watermark)
        for m in re.finditer(r"([a-zA-Z_\-~]{1,4})\s+\1", text):
            frag = m.group(1)
            if len(frag) <= 4:
                noise.append(f'水印重复: "{frag} {frag}"')

        # 4. Interspersed single characters between Chinese text
        #    e.g. "P 王奇 P", "x 求职意向 x"
        count = len(re.findall(r"[a-zA-Z]\s+[\u4e00-\u9fff]+\s+[a-zA-Z]", text))
        if count > 3:
            noise.append(f"行内水印碎片: {count}处")

        # Deduplicate and limit
        seen = set()
        unique = []
        for n in noise:
            key = n.split('"')[1] if '"' in n else n
            if key not in seen:
                seen.add(key)
                unique.append(n)
        return unique[:10]
