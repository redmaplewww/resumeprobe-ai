import cmd
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent.llm import LLM
from agent.parser import Parser
from agent.inspector import Inspector
from agent.scorer import Scorer
from agent.report import build_report
from agent.config import INSPECTION_DIMENSIONS


class ResumeAgentCLI(cmd.Cmd):
    intro = (
        "\n"
        "  ==============================================\n"
        "    Resume Review Agent v1.0\n"
        "    AI 简历审查 - 6维度评分 + PDF报告\n"
        "  ==============================================\n"
        "\n"
        "  流程: load -> review -> PDF自动生成\n"
        "  命令: load / parse / inspect / score / review / report\n"
        "  配置: config / set / position\n"
        "  其他: show / export / reset / help / quit\n"
    )
    prompt = "resume> "

    def __init__(self):
        super().__init__()
        self.llm = LLM()
        self.parser = Parser(self.llm)
        self.inspector = Inspector(self.llm)
        self.scorer = Scorer(self.llm)
        self._target_position = ""
        self._loaded_file = ""
        self._warn_api_key()

    def _warn_api_key(self):
        key = self.llm.client.api_key
        if not key or key in ("", "your_api_key_here"):
            print("  [!] API Key 未配置，请先设置：")
            print("      1. 复制 .env.example 为 .env")
            print("      2. 在 .env 中填入 LLM_API_KEY")
            print("      或在CLI中执行: set api_key <你的key>")
            print()

    def _check_loaded(self):
        if not self.parser.raw_text:
            print("[!] 请先加载简历: load <文件路径>")
            return False
        return True

    def _check_parsed(self):
        if not self.parser.parsed:
            print("[!] 请先解析简历: parse")
            return False
        return True

    def _default_pdf_path(self):
        if not self.scorer.report:
            return None
        name = "审查报告"
        parsed = self.parser.parsed or {}
        info = parsed.get("basic_info", {})
        candidate = info.get("name", "")
        if candidate:
            name = f"{candidate}_简历审查报告.pdf"
        elif self._loaded_file:
            base = os.path.splitext(os.path.basename(self._loaded_file))[0]
            name = f"{base}_审查报告.pdf"
        return os.path.join(os.path.dirname(self._loaded_file) or ".", name)

    def _generate_pdf(self, output_path: str = None):
        if not self.scorer.report:
            print("[!] 请先生成评分报告: score")
            return
        if not self.inspector.results:
            print("[!] 缺少审查结果")
            return
        path = output_path or self._default_pdf_path()
        if not path:
            print("[!] 请指定输出路径: report <路径>")
            return
        parsed = self.parser.parsed or {}
        try:
            build_report(
                parsed=parsed,
                inspection_results=self.inspector.results,
                score_report=self.scorer.report,
                target_position=self._target_position,
                output_path=path,
            )
            print(f"[+] PDF报告已生成: {path}")
            print(f"    大小: {os.path.getsize(path)} bytes")
        except Exception as e:
            print(f"[!] PDF生成失败: {e}")

    def do_config(self, arg):
        """查看当前LLM配置。用法: config"""
        print("-- LLM 配置 --")
        print(f"  BASE_URL : {self.llm.client.base_url}")
        key = self.llm.client.api_key
        masked = key[:8] + "..." + key[-4:] if len(key) > 12 else "(未设置)"
        print(f"  API_KEY  : {masked}")
        print(f"  MODEL    : {self.llm.model}")
        print(f"  VISION   : {self.llm.vision_model}")
        print(f"  TIMEOUT  : {self.llm.client.timeout}s")

    def do_set(self, arg):
        """设置配置项。用法: set <key> <value>
        可配置项: base_url, api_key, model, vision_model, timeout
        示例: set api_key sk-xxxxx
              set model gpt-4o"""
        parts = arg.strip().split(None, 1)
        if len(parts) < 2:
            print("[!] 用法: set <key> <value>")
            print("    可配置: base_url, api_key, model, vision_model, timeout")
            return
        key, val = parts[0].lower(), parts[1].strip().strip('"').strip("'")
        if key == "base_url":
            self.llm.client.base_url = val
            print(f"[+] base_url = {val}")
        elif key == "api_key":
            self.llm.client.api_key = val
            print(f"[+] api_key = {val[:6]}...{val[-4:]}")
        elif key == "model":
            self.llm.model = val
            print(f"[+] model = {val}")
        elif key == "vision_model":
            self.llm.vision_model = val
            print(f"[+] vision_model = {val}")
        elif key == "timeout":
            self.llm.client.timeout = int(val)
            print(f"[+] timeout = {val}s")
        else:
            print(f"[!] 未知配置项: {key}")

    def do_load(self, arg):
        """加载简历文件。用法: load <pdf/txt/md/png/jpg文件路径>"""
        path = arg.strip().strip('"').strip("'")
        if not path:
            print("[!] 请指定文件路径: load <文件路径>")
            return
        if not os.path.exists(path):
            print(f"[!] 文件不存在: {path}")
            return
        try:
            text = self.parser.load_file(path)
            self._loaded_file = os.path.abspath(path)
            print(f"[+] 已加载简历，共 {len(text)} 字符")
            if self.parser.target_position:
                print(f"[+] 从文件名识别应聘岗位: {self.parser.target_position}")
                self._target_position = self.parser.target_position
            self.parser.parsed = None
            self.inspector.results = {}
            self.scorer.report = None
        except Exception as e:
            print(f"[!] 加载失败: {e}")

    def do_raw(self, arg):
        """显示简历原始文本。用法: raw [行数]"""
        if not self._check_loaded():
            return
        lines = self.parser.raw_text.split("\n")
        n = int(arg.strip()) if arg.strip().isdigit() else len(lines)
        for line in lines[:n]:
            print(line)
        if n < len(lines):
            print(f"\n... 共 {len(lines)} 行，已显示前 {n} 行")

    def do_parse(self, arg):
        """解析简历为结构化数据。用法: parse"""
        if not self._check_loaded():
            return
        print("[*] 正在解析简历...")
        try:
            result = self.parser.parse()
            print("[+] 解析完成")
            print(self.parser.summary())
            pos = result.get("target_position", "")
            if pos:
                self._target_position = pos
        except Exception as e:
            print(f"[!] 解析失败: {e}")

    def do_show(self, arg):
        """显示当前状态。用法: show [parsed|inspect|score|all]"""
        sub = arg.strip().lower()

        if sub in ("", "status", "all"):
            print("-- 状态 --")
            print(f"  已加载 : {'是 (' + str(len(self.parser.raw_text)) + ' 字符)' if self.parser.raw_text else '否'}")
            print(f"  已解析 : {'是' if self.parser.parsed else '否'}")
            print(f"  已审查 : {len(self.inspector.results)}/{len(INSPECTION_DIMENSIONS)} 个维度")
            print(f"  已打分 : {'是' if self.scorer.report else '否'}")
            if self._target_position:
                print(f"  应聘岗位: {self._target_position}")

        if sub in ("parsed", "all") and self.parser.parsed:
            print("\n-- 结构化数据 --")
            print(json.dumps(self.parser.parsed, ensure_ascii=False, indent=2))

        if sub in ("inspect", "all") and self.inspector.results:
            print("\n-- 审查结果 --")
            print(self.inspector.summary())

        if sub in ("score", "all") and self.scorer.report:
            print("\n-- 评分报告 --")
            print(self.scorer.display())

    def do_inspect(self, arg):
        """审查简历。用法: inspect [维度名]
        不带参数则审查全部维度。
        可选维度: match, authenticity, depth, credibility, education, formality"""
        if not self._check_loaded():
            return
        dim = arg.strip().lower()
        target = self._target_position or "未知"
        try:
            if dim:
                if dim not in INSPECTION_DIMENSIONS:
                    print(f"[!] 未知维度: {dim}")
                    print(f"    可选: {', '.join(INSPECTION_DIMENSIONS.keys())}")
                    return
                print(f"[*] 正在审查: {INSPECTION_DIMENSIONS[dim]['name']}...")
                self.inspector.inspect_one(dim, self.parser.raw_text, target)
                print(f"[+] {INSPECTION_DIMENSIONS[dim]['name']} 审查完成")
                print(self.inspector.detail(dim))
            else:
                print(f"[*] 正在审查全部 {len(INSPECTION_DIMENSIONS)} 个维度...")
                self.inspector.inspect_all(self.parser.raw_text, target)
                print("[+] 全部维度审查完成")
                print(self.inspector.summary())
        except Exception as e:
            print(f"[!] 审查失败: {e}")

    def do_score(self, arg):
        """生成最终评分报告。用法: score"""
        if not self._check_loaded():
            return
        if not self.inspector.results:
            print("[!] 请先审查简历: inspect")
            return
        parsed = self.parser.parsed or {"target_position": self._target_position, "basic_info": {}}
        print("[*] 正在生成评分报告...")
        try:
            self.scorer._name = parsed.get("basic_info", {}).get("name", "未知")
            self.scorer._position = self._target_position
            self.scorer.score(parsed, self.inspector.results)
            print("[+] 评分报告生成完成")
            print(self.scorer.display())
        except Exception as e:
            print(f"[!] 打分失败: {e}")

    def do_report(self, arg):
        """生成PDF审查报告。用法: report [输出路径]
        不带路径则自动保存到简历同目录下。"""
        path = arg.strip().strip('"').strip("'")
        self._generate_pdf(path if path else None)

    def do_review(self, arg):
        """一键全流程审查+生成PDF: 解析→审查→打分→PDF。用法: review [PDF输出路径]"""
        if not self._check_loaded():
            return
        try:
            print("=" * 50)
            print("  开始全流程审查")
            print("=" * 50)

            print("\n[1/4] 解析简历...")
            self.do_parse("")

            print("\n[2/4] 审查全部维度...")
            self.do_inspect("")

            print("\n[3/4] 生成评分报告...")
            self.do_score("")

            print("\n[4/4] 生成PDF报告...")
            pdf_path = arg.strip().strip('"').strip("'") if arg.strip() else None
            self._generate_pdf(pdf_path)

        except KeyboardInterrupt:
            print("\n[!] 已中断")

    def do_position(self, arg):
        """设置/查看应聘岗位。用法: position [岗位名称]"""
        if arg.strip():
            self._target_position = arg.strip()
            print(f"[+] 应聘岗位已设置为: {self._target_position}")
        else:
            if self._target_position:
                print(f"当前应聘岗位: {self._target_position}")
            else:
                print("未设置应聘岗位。用法: position <岗位名称>")

    def do_detail(self, arg):
        """查看审查详情。用法: detail [维度名]  不带参数显示全部。"""
        if not self.inspector.results:
            print("[!] 尚无审查结果，请先执行 inspect")
            return
        dim = arg.strip().lower()
        print(self.inspector.detail(dim if dim else None))

    def do_export(self, arg):
        """导出原始数据为JSON。用法: export <文件路径>"""
        path = arg.strip().strip('"').strip("'")
        if not path:
            print("[!] 请指定输出路径: export <文件路径>")
            return
        data = {
            "target_position": self._target_position,
            "raw_text_length": len(self.parser.raw_text) if self.parser.raw_text else 0,
            "parsed": self.parser.parsed,
            "inspection": self.inspector.results,
            "score": self.scorer.report,
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print(f"[+] JSON数据已导出: {path}")
        except Exception as e:
            print(f"[!] 导出失败: {e}")

    def do_reset(self, arg):
        """重置所有状态。用法: reset"""
        self.parser = Parser(self.llm)
        self.inspector = Inspector(self.llm)
        self.scorer = Scorer(self.llm)
        self._target_position = ""
        self._loaded_file = ""
        self.llm.clear_history()
        print("[+] 已重置")

    def do_model(self, arg):
        """查看/切换LLM模型。用法: model [模型名]"""
        if arg.strip():
            self.llm.model = arg.strip()
            print(f"[+] 模型已切换为: {self.llm.model}")
        else:
            print(f"当前模型: {self.llm.model}")

    def do_quit(self, arg):
        """退出程序。用法: quit"""
        print("再见!")
        return True

    def do_exit(self, arg):
        """退出程序。用法: exit"""
        return self.do_quit(arg)

    def do_EOF(self, arg):
        print()
        return self.do_quit(arg)

    def emptyline(self):
        pass

    def default(self, line):
        print(f"[!] 未知命令: {line}  输入 help 查看可用命令")


def main():
    cli = ResumeAgentCLI()
    if len(sys.argv) > 1:
        path = sys.argv[1]
        if os.path.exists(path):
            cli.do_load(path)
            pdf_arg = sys.argv[2] if len(sys.argv) > 2 else ""
            cli.do_review(pdf_arg)
            return
        else:
            print(f"[!] 文件不存在: {path}")
            return
    try:
        cli.cmdloop()
    except KeyboardInterrupt:
        print("\n再见!")


if __name__ == "__main__":
    main()
