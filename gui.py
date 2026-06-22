import os
import sys
import json
import re
import shutil
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent.llm import LLM, FatalAPIError
from agent.parser import Parser
from agent.inspector import Inspector
from agent.scorer import Scorer
from agent.report import build_report
from agent.config import INSPECTION_DIMENSIONS
from agent.storage import (
    save_config,
    load_config,
    save_results,
    load_results,
    save_batch_state,
)


FONT = "Microsoft YaHei UI"
BG = "#f5f6fa"
BG_DARK = "#2c3e50"
BG_CARD = "#ffffff"


def score_color(s, max_s=10):
    r = s / max_s
    if r >= 0.7:
        return "#27ae60"
    if r >= 0.4:
        return "#f39c12"
    return "#c0392b"


def total_color(t):
    if t >= 70:
        return "#27ae60"
    if t >= 45:
        return "#f39c12"
    return "#c0392b"


class SingleReviewTab:
    """单份审查"""

    def __init__(self, parent, llm):
        self.llm = llm
        self.parser = Parser(llm)
        self.inspector = Inspector(llm)
        self.scorer = Scorer(llm)
        self.target_position = ""
        self.loaded_file = ""
        self.pdf_path = ""
        self.frame = ttk.Frame(parent)
        self._build()

    def _build(self):
        f = self.frame
        f.configure(style="TFrame")

        cfg = ttk.LabelFrame(f, text=" API 配置 ", padding=8)
        cfg.pack(fill=tk.X, padx=12, pady=(8, 4))

        r1 = ttk.Frame(cfg)
        r1.pack(fill=tk.X, pady=2)
        ttk.Label(r1, text="API Key:", width=10).pack(side=tk.LEFT)
        self.api_key_var = tk.StringVar()
        self.api_key_entry = ttk.Entry(
            r1, textvariable=self.api_key_var, show="*", width=35
        )
        self.api_key_entry.pack(side=tk.LEFT, padx=4, fill=tk.X, expand=True)
        self.show_key_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            r1, text="显示", variable=self.show_key_var, command=self._toggle_key
        ).pack(side=tk.LEFT)

        r2 = ttk.Frame(cfg)
        r2.pack(fill=tk.X, pady=2)
        ttk.Label(r2, text="Base URL:", width=10).pack(side=tk.LEFT)
        self.base_url_var = tk.StringVar(
            value="https://open.bigmodel.cn/api/coding/paas/v4"
        )
        ttk.Entry(r2, textvariable=self.base_url_var).pack(
            side=tk.LEFT, padx=4, fill=tk.X, expand=True
        )

        r3 = ttk.Frame(cfg)
        r3.pack(fill=tk.X, pady=2)
        ttk.Label(r3, text="模型:", width=10).pack(side=tk.LEFT)
        self.model_var = tk.StringVar(value="GLM-5")
        ttk.Entry(r3, textvariable=self.model_var, width=18).pack(side=tk.LEFT, padx=4)
        ttk.Label(r3, text="视觉模型:").pack(side=tk.LEFT, padx=(12, 0))
        self.vision_var = tk.StringVar(value="GLM-5")
        ttk.Entry(r3, textvariable=self.vision_var, width=18).pack(side=tk.LEFT, padx=4)

        r3b = ttk.Frame(cfg)
        r3b.pack(fill=tk.X, pady=2)
        ttk.Label(r3b, text="推理模式:", width=10).pack(side=tk.LEFT)
        self.thinking_var = tk.BooleanVar(value=False)
        ttk.Radiobutton(
            r3b, text="快速模式", variable=self.thinking_var, value=False
        ).pack(side=tk.LEFT, padx=4)
        ttk.Radiobutton(
            r3b, text="思考模式", variable=self.thinking_var, value=True
        ).pack(side=tk.LEFT, padx=4)
        ttk.Label(r3b, text="(快速~1.5min/份, 思考~4min/份)", foreground="gray").pack(
            side=tk.LEFT, padx=4
        )
        btn_row = ttk.Frame(cfg)
        btn_row.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(btn_row, text="测试连接", command=self._test_conn).pack(side=tk.LEFT)
        ttk.Button(btn_row, text="应用配置", command=self._apply_config).pack(
            side=tk.RIGHT
        )

        ff = ttk.LabelFrame(f, text=" 简历文件 ", padding=8)
        ff.pack(fill=tk.X, padx=12, pady=4)
        fr = ttk.Frame(ff)
        fr.pack(fill=tk.X)
        self.file_var = tk.StringVar(value="点击选择文件...")
        ttk.Entry(fr, textvariable=self.file_var, state="readonly").pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6)
        )
        ttk.Button(fr, text="选择", command=self._pick).pack(side=tk.LEFT)
        self.load_btn = ttk.Button(fr, text="加载", command=self._load)
        self.load_btn.pack(side=tk.LEFT, padx=4)

        pr = ttk.Frame(ff)
        pr.pack(fill=tk.X, pady=(4, 0))
        ttk.Label(pr, text="应聘岗位:").pack(side=tk.LEFT)
        self.position_var = tk.StringVar()
        ttk.Entry(pr, textvariable=self.position_var).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=4
        )
        ttk.Label(pr, text="预期薪资:").pack(side=tk.LEFT, padx=(8, 0))
        self.salary_var = tk.StringVar()
        ttk.Entry(pr, textvariable=self.salary_var, width=14).pack(side=tk.LEFT, padx=4)

        act = ttk.Frame(f)
        act.pack(fill=tk.X, padx=12, pady=4)
        self.review_btn = ttk.Button(act, text="开始审查", command=self._start)
        self.review_btn.pack(side=tk.LEFT, ipadx=16, ipady=3)
        self.open_btn = ttk.Button(
            act, text="打开PDF", command=self._open, state=tk.DISABLED
        )
        self.open_btn.pack(side=tk.LEFT, padx=8)
        self.progress = ttk.Progressbar(act, mode="indeterminate", length=150)
        self.progress.pack(side=tk.RIGHT)
        self.status_var = tk.StringVar(value="就绪")
        ttk.Label(
            act, textvariable=self.status_var, font=(FONT, 9), foreground="#555"
        ).pack(side=tk.RIGHT, padx=4)

        sf = tk.Frame(f, bg="#ecf0f1", height=70)
        sf.pack(fill=tk.X, padx=12, pady=4)
        sf.pack_propagate(False)
        self.score_lbl = tk.Label(
            sf, text="--", font=(FONT, 30, "bold"), bg="#ecf0f1", fg="#bdc3c7"
        )
        self.score_lbl.pack(side=tk.LEFT, padx=16)
        tk.Label(sf, text="/ 100", font=(FONT, 11), bg="#ecf0f1", fg="#95a5a6").place(
            x=16, y=38
        )
        self.conc_lbl = tk.Label(
            sf, text="等待审查", font=(FONT, 13, "bold"), bg="#ecf0f1", fg="#95a5a6"
        )
        self.conc_lbl.pack(side=tk.LEFT, anchor=tk.W, padx=8)
        self.summ_lbl = tk.Label(
            sf,
            text="",
            font=(FONT, 9),
            bg="#ecf0f1",
            fg="#7f8c8d",
            wraplength=560,
            justify=tk.LEFT,
        )
        self.summ_lbl.pack(side=tk.LEFT, fill=tk.X, padx=8)

        df = tk.Frame(f, bg=BG)
        df.pack(fill=tk.X, padx=12)
        self.dim_widgets = {}
        for key, cfg_d in INSPECTION_DIMENSIONS.items():
            row = tk.Frame(df, bg=BG)
            row.pack(fill=tk.X, pady=1)
            tk.Label(
                row,
                text=cfg_d["name"],
                width=12,
                anchor="w",
                font=(FONT, 9),
                bg=BG,
                fg="#34495e",
            ).pack(side=tk.LEFT)
            bg_frame = tk.Frame(row, bg="#dcdde1", height=12, width=180)
            bg_frame.pack(side=tk.LEFT, padx=4)
            bg_frame.pack_propagate(False)
            fg_bar = tk.Frame(bg_frame, bg="#bdc3c7", height=12, width=0)
            fg_bar.place(x=0, y=0)
            sl = tk.Label(
                row, text="--/10", font=(FONT, 9), bg=BG, fg="#95a5a6", width=7
            )
            sl.pack(side=tk.LEFT)
            tk.Label(
                row, text=f"{cfg_d['weight']:.0%}", font=(FONT, 8), bg=BG, fg="#95a5a6"
            ).pack(side=tk.LEFT, padx=2)
            self.dim_widgets[key] = {"bar": fg_bar, "lbl": sl}

        lf = ttk.LabelFrame(f, text=" 日志 ", padding=4)
        lf.pack(fill=tk.BOTH, expand=True, padx=12, pady=4)
        self.log_text = tk.Text(
            lf,
            height=5,
            font=("Consolas", 9),
            bg=BG_DARK,
            fg="#ecf0f1",
            insertbackground="white",
            wrap=tk.WORD,
        )
        sb = ttk.Scrollbar(lf, orient=tk.VERTICAL, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text.pack(fill=tk.BOTH, expand=True)
        self.log("简历审查 Agent v1.0 已就绪。\n")

    def _toggle_key(self):
        self.api_key_entry.configure(show="" if self.show_key_var.get() else "*")

    def _apply_config(self):
        self.llm.client.api_key = self.api_key_var.get().strip()
        self.llm.client.base_url = self.base_url_var.get().strip()
        self.llm.model = self.model_var.get().strip()
        self.llm.vision_model = self.vision_var.get().strip()
        self.llm.enable_thinking = self.thinking_var.get()
        if hasattr(self, "_on_config_saved"):
            self._on_config_saved()
        self.log("配置已应用。")

    def _test_conn(self):
        self.llm.client.api_key = self.api_key_var.get().strip()
        self.llm.client.base_url = self.base_url_var.get().strip()
        self.llm.model = self.model_var.get().strip()
        self.llm.vision_model = self.vision_var.get().strip()
        self.llm.enable_thinking = self.thinking_var.get()
        if hasattr(self, "_on_config_saved"):
            self._on_config_saved()
        if (
            not self.llm.client.api_key
            or self.llm.client.api_key == "your_api_key_here"
        ):
            messagebox.showwarning("提示", "请先填写API Key")
            return
        self.log("正在测试连接...")

        def _run():
            ok, msg = self.llm.test_connection()
            self.frame.after(0, lambda: self._on_test_done(ok, msg))

        threading.Thread(target=_run, daemon=True).start()

    def _on_test_done(self, ok, msg):
        if ok:
            self.log("✅ " + msg)
            messagebox.showinfo("测试连接", "✅ 连接成功\n" + msg)
        else:
            self.log("❌ " + msg)
            messagebox.showerror("测试连接", "❌ 连接失败\n" + msg)

    def _pick(self):
        p = filedialog.askopenfilename(
            title="选择简历",
            filetypes=[
                ("简历", "*.pdf *.txt *.md *.png *.jpg *.jpeg"),
                ("全部", "*.*"),
            ],
        )
        if p:
            self.file_var.set(p)

    def _load(self):
        p = self.file_var.get().strip()
        if not p or p.startswith("点击"):
            messagebox.showwarning("提示", "请先选择文件")
            return
        try:
            self.log(f"加载: {os.path.basename(p)} ...")
            text = self.parser.load_file(p)
            self.loaded_file = p
            if self.parser.target_position:
                self.target_position = self.parser.target_position
                self.position_var.set(self.target_position)
            self.log(f"完成，{len(text)} 字符。")
        except Exception as e:
            self.log(f"失败: {e}")
            messagebox.showerror("错误", str(e))

    def _start(self):
        if not self.loaded_file:
            messagebox.showwarning("提示", "请先加载简历")
            return
        if (
            not self.api_key_var.get().strip()
            or self.api_key_var.get().strip() == "your_api_key_here"
        ):
            messagebox.showwarning("提示", "请先配置API Key")
            return
        self._apply_config()
        self.target_position = self.position_var.get().strip() or self.target_position
        self._salary_override = self.salary_var.get().strip()
        self.review_btn.configure(state=tk.DISABLED)
        self.progress.start(12)
        self.status_var.set("审查中...")
        self.log("=" * 40)
        threading.Thread(target=self._do, daemon=True).start()

    def _do(self):
        try:
            self.llm.enable_thinking = self.thinking_var.get()
            self._ui_log("[1/3] 解析...")
            parsed = self.parser.parse()
            if not self.salary_var.get().strip() and parsed.get("expected_salary"):
                self.salary_var.set(str(parsed["expected_salary"]))
            self._ui_log(f"解析完成: {parsed.get('basic_info', {}).get('name', '?')}")

            _sal = self.salary_var.get().strip()
            self._ui_log("[2/4] 第一轮审查(证据+评分)...")
            self.inspector.inspect_all_oneshot(
                self.parser.raw_text, self.target_position, "", _sal
            )
            self._ui_log("[3/4] 第二轮交叉验证...")
            self.inspector.inspect_round2(
                self.parser.raw_text, self.target_position, "", _sal
            )
            for key, cfg_d in INSPECTION_DIMENSIONS.items():
                _r = self.inspector.results.get(key, {})
                _sc = _r.get("score", "?")
                _failed = _r.get("_failed", False)
                if _failed:
                    self._ui_log(f"  {cfg_d['name']}: FAIL")
                else:
                    self._ui_log(f"  {cfg_d['name']}: {_sc}/10")

            self._ui_log("[4/4] 评分+PDF...")
            p = parsed or {}
            self.scorer._name = p.get("basic_info", {}).get("name", "未知")
            self.scorer._position = self.target_position
            self.scorer.score(p, self.inspector.results, _sal)
            report = self.scorer.report or {}
            name = p.get("basic_info", {}).get("name", "审查报告")
            reports_dir = os.path.join(os.getcwd(), "reports")
            os.makedirs(reports_dir, exist_ok=True)
            self.pdf_path = os.path.join(reports_dir, f"{name}_简历审查报告.pdf")
            build_report(
                parsed,
                self.inspector.results,
                report,
                self.target_position,
                self.pdf_path,
            )

            self.root_after(lambda: self._done(report))
        except Exception as e:
            self.root_after(lambda: self._err(str(e)))

    def _done(self, report):
        self.progress.stop()
        self.review_btn.configure(state=tk.NORMAL)
        self.open_btn.configure(state=tk.NORMAL)
        t = report.get("total_score", 0)
        c = report.get("conclusion", "")
        s = report.get("summary", "")
        self.score_lbl.configure(text=str(t), fg=total_color(t))
        self.conc_lbl.configure(text=c, fg=total_color(t))
        self.summ_lbl.configure(text=s)
        for key, cfg_d in INSPECTION_DIMENSIONS.items():
            r = self.inspector.results.get(key, {})
            sc = r.get("score", 0)
            w = self.dim_widgets[key]
            w["bar"].configure(width=max(int(180 * sc / 10), 1), bg=score_color(sc))
            w["lbl"].configure(text=f"{sc}/10", fg=score_color(sc))
        self.status_var.set(f"完成 | {os.path.basename(self.pdf_path)}")
        self.log(f"总分: {t}/100 结论: {c}\nPDF: {self.pdf_path}")

    def _err(self, msg):
        self.progress.stop()
        self.review_btn.configure(state=tk.NORMAL)
        self.status_var.set("失败")
        self.log(f"错误: {msg}")
        messagebox.showerror("失败", msg)

    def _open(self):
        if self.pdf_path and os.path.exists(self.pdf_path):
            os.startfile(self.pdf_path)

    def root_after(self, fn):
        self.frame.after(0, fn)

    def _ui_log(self, msg):
        self.frame.after(0, self.log, msg)

    def log(self, msg):
        self.log_text.insert(tk.END, f"\n{msg}")
        self.log_text.see(tk.END)


class BatchReviewTab:
    """批量审查 + 排名"""

    def __init__(self, parent, llm):
        self.llm = llm
        self.target_position = ""
        self.job_requirements = ""
        self.files = []
        self.results = []
        self.reviewing = False
        self.current_project = None
        # projects_dir：优先EXE所在目录(打包后稳定)，其次脚本所在目录，最后fallback到用户主目录
        if getattr(sys, "frozen", False):
            _base = os.path.dirname(sys.executable)
        else:
            _base = os.getcwd()
        if not os.access(_base, os.W_OK):
            _base = os.path.expanduser("~")
        self.projects_dir = os.path.join(_base, "projects")
        self.frame = ttk.Frame(parent)
        self._build()
        self._refresh_project_list()

    # ── 项目管理 ──

    def _get_project_dir(self):
        if not self.current_project:
            return None
        return os.path.join(self.projects_dir, self.current_project)

    def _get_resumes_dir(self):
        d = self._get_project_dir()
        if not d:
            return None
        return os.path.join(d, "resumes")

    def _get_output_dir(self):
        d = self._get_project_dir()
        if not d:
            return None
        return os.path.join(d, "output")

    def _get_reports_dir(self):
        d = self._get_output_dir()
        if not d:
            return None
        return os.path.join(d, "reports")

    def _refresh_project_list(self):
        """扫描 projects/ 目录，更新下拉列表"""
        if not hasattr(self, "project_var"):
            return
        projects = []
        if os.path.isdir(self.projects_dir):
            for name in sorted(os.listdir(self.projects_dir)):
                full = os.path.join(self.projects_dir, name)
                if os.path.isdir(full):
                    projects.append(name)
        self.project_combo["values"] = projects
        if self.current_project and self.current_project in projects:
            self.project_var.set(self.current_project)
        elif projects:
            self.project_var.set(projects[0])
        else:
            self.project_var.set("")

    def _new_project(self):
        """创建新项目"""
        # 不用simpledialog（PyInstaller打包后可能弹不出来），用自定义弹窗
        dialog = tk.Toplevel(self.frame)
        dialog.title("新建项目")
        dialog.geometry("400x150")
        dialog.transient(self.frame.winfo_toplevel())
        dialog.grab_set()
        dialog.resizable(False, False)

        ttk.Label(dialog, text="请输入项目名称：", font=(FONT, 11)).pack(pady=(20, 8))
        entry_var = tk.StringVar()
        entry = ttk.Entry(dialog, textvariable=entry_var, width=35, font=(FONT, 11))
        entry.pack(pady=4)
        entry.focus_set()

        result = {"name": None}

        def _confirm():
            result["name"] = entry_var.get().strip()
            dialog.destroy()

        def _cancel():
            dialog.destroy()

        btn_frame = ttk.Frame(dialog)
        btn_frame.pack(pady=12)
        ttk.Button(btn_frame, text="确定", command=_confirm).pack(side=tk.LEFT, padx=16)
        ttk.Button(btn_frame, text="取消", command=_cancel).pack(side=tk.LEFT, padx=16)
        dialog.bind("<Return>", lambda e: _confirm())

        # 等待对话框关闭
        self.frame.winfo_toplevel().wait_window(dialog)

        name = result["name"]
        if not name:
            return
        name = re.sub(r'[\/:*?"<>|]', "_", name).strip()
        if not name:
            return
        proj_dir = os.path.join(self.projects_dir, name)
        try:
            os.makedirs(os.path.join(proj_dir, "resumes"), exist_ok=True)
            os.makedirs(os.path.join(proj_dir, "output", "reports"), exist_ok=True)
        except PermissionError:
            # 当前目录无写权限（如从开始菜单启动EXE时cwd=system32），fallback到用户主目录
            self.projects_dir = os.path.join(
                os.path.expanduser("~"), "ResumeReviewProjects"
            )
            proj_dir = os.path.join(self.projects_dir, name)
            try:
                os.makedirs(os.path.join(proj_dir, "resumes"), exist_ok=True)
                os.makedirs(os.path.join(proj_dir, "output", "reports"), exist_ok=True)
            except Exception as e:
                messagebox.showerror(
                    "创建失败",
                    f"无法创建项目目录：\n{proj_dir}\n\n错误：{e}",
                )
                return
        except Exception as e:
            messagebox.showerror("创建失败", f"创建项目目录失败：\n{e}")
            return
        self.current_project = name
        self._refresh_project_list()
        # 清空当前文件列表和结果
        self.files.clear()
        self.results.clear()
        self.file_listbox.delete(0, tk.END)
        self._clear_tree()
        self._update_count()
        self.log(f"已创建项目: {name}")
        self.log(f"项目目录: {proj_dir}")
        self.log(f"  简历将存入: {os.path.join(proj_dir, 'resumes')}")
        self.log(f"  报告将存入: {os.path.join(proj_dir, 'output')}")

    def _clear_results(self):
        """清除当前项目的所有审查结果（保留简历文件）"""
        if not self.current_project:
            messagebox.showwarning("提示", "请先选择或创建项目")
            return
        if not self.results:
            messagebox.showinfo("提示", "当前项目没有审查结果可清除")
            return
        ok = messagebox.askyesno(
            "确认清除",
            f"将清除项目【{self.current_project}】的所有审查结果：\n\n"
            f"  · 内存中的 {len(self.results)} 份结果\n"
            f"  · output/review_results.json\n"
            f"  · output/reports/ 下的所有PDF报告\n"
            f"  · output/ 下的汇总报告(.md)\n\n"
            f"简历文件不会被删除。确定继续吗？",
        )
        if not ok:
            return
        # 清空内存
        self.results.clear()
        self._clear_tree()
        self._update_count()
        self.export_btn.configure(state=tk.DISABLED)
        if hasattr(self, "retry_btn"):
            self.retry_btn.configure(state=tk.DISABLED)
        # 清空磁盘
        out_dir = self._get_output_dir()
        cleared = 0
        if out_dir and os.path.isdir(out_dir):
            # review_results.json
            rp = os.path.join(out_dir, "review_results.json")
            if os.path.exists(rp):
                try:
                    os.remove(rp)
                    cleared += 1
                except Exception:
                    pass
            # reports/*.pdf
            rdir = self._get_reports_dir()
            if rdir and os.path.isdir(rdir):
                for fn in os.listdir(rdir):
                    if fn.lower().endswith(".pdf"):
                        try:
                            os.remove(os.path.join(rdir, fn))
                            cleared += 1
                        except Exception:
                            pass
            # 汇总报告 *.md
            for fn in os.listdir(out_dir):
                if fn.lower().endswith(".md"):
                    try:
                        os.remove(os.path.join(out_dir, fn))
                        cleared += 1
                    except Exception:
                        pass
        self.log(f"已清除项目【{self.current_project}】的审查结果（{cleared} 个文件）")
        messagebox.showinfo(
            "清除完成", f"已清除 {cleared} 个文件。\n简历文件保留，可重新审查。"
        )

    def _switch_project(self, event=None):
        """切换项目"""
        name = self.project_var.get().strip()
        if not name:
            return
        if self.current_project == name:
            return
        self.current_project = name
        self._load_project_state()
        self.log(f"已切换到项目: {name}")

    def _open_project_folder(self):
        """在文件管理器中打开项目目录"""
        d = self._get_project_dir()
        if d and os.path.isdir(d):
            os.startfile(d)
        else:
            messagebox.showwarning("提示", "请先选择或创建项目")

    def _load_project_state(self):
        """加载当前项目的简历和结果"""
        self.files.clear()
        self.results.clear()
        self.file_listbox.delete(0, tk.END)
        self._clear_tree()
        resumes_dir = self._get_resumes_dir()
        if resumes_dir and os.path.isdir(resumes_dir):
            for fname in sorted(os.listdir(resumes_dir)):
                if fname.lower().endswith((".pdf", ".txt", ".md")):
                    fpath = os.path.join(resumes_dir, fname)
                    self.files.append(fpath)
                    self.file_listbox.insert(tk.END, fname)
        self._update_count()
        # 加载已有结果
        out_dir = self._get_output_dir()
        if out_dir:
            results_path = os.path.join(out_dir, "review_results.json")
            if os.path.exists(results_path):
                try:
                    with open(results_path, "r", encoding="utf-8") as f:
                        self.results = json.load(f)
                    self._refresh_tree()
                    n_ok = sum(1 for r in self.results if r.get("total", 0) > 0)
                    n_fail = sum(1 for r in self.results if r.get("error"))
                    self.log(f"恢复项目结果: {n_ok}/{len(self.results)} 份")
                    self.export_btn.configure(state=tk.NORMAL)
                    if hasattr(self, "retry_btn"):
                        self.retry_btn.configure(
                            state=tk.NORMAL if n_fail > 0 else tk.DISABLED
                        )
                except Exception:
                    pass

    def _clear_tree(self):
        if hasattr(self, "tree"):
            for item in self.tree.get_children():
                self.tree.delete(item)

    def _build(self):
        f = self.frame

        # ── 项目管理栏 ──
        pf = ttk.LabelFrame(f, text=" 项目 ", padding=8)
        pf.pack(fill=tk.X, padx=12, pady=(8, 4))
        pr = ttk.Frame(pf)
        pr.pack(fill=tk.X)
        ttk.Label(pr, text="当前项目:", width=10).pack(side=tk.LEFT)
        self.project_var = tk.StringVar()
        self.project_combo = ttk.Combobox(
            pr, textvariable=self.project_var, state="readonly", width=25
        )
        self.project_combo.pack(side=tk.LEFT, padx=4)
        self.project_combo.bind("<<ComboboxSelected>>", self._switch_project)
        ttk.Button(pr, text="新建项目", command=self._new_project).pack(
            side=tk.LEFT, padx=4
        )
        ttk.Button(pr, text="打开目录", command=self._open_project_folder).pack(
            side=tk.LEFT, padx=4
        )
        ttk.Button(
            pr,
            text="清除结果",
            command=self._clear_results,
        ).pack(side=tk.LEFT, padx=4)

        cfg = ttk.LabelFrame(f, text=" 配置 ", padding=8)
        cfg.pack(fill=tk.X, padx=12, pady=(4, 4))

        r1 = ttk.Frame(cfg)
        r1.pack(fill=tk.X, pady=2)
        ttk.Label(r1, text="目标岗位:", width=10).pack(side=tk.LEFT)
        self.position_var = tk.StringVar()
        ttk.Entry(r1, textvariable=self.position_var).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=4
        )
        ttk.Label(r1, text="(所有简历按此岗位评估)").pack(side=tk.LEFT)

        r2 = ttk.Frame(cfg)
        r2.pack(fill=tk.X, pady=2)
        ttk.Label(r2, text="岗位要求:", width=10).pack(side=tk.LEFT)
        self.req_text = tk.Text(r2, height=3, font=(FONT, 9), wrap=tk.WORD)
        self.req_text.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)

        r3 = ttk.Frame(cfg)
        r3.pack(fill=tk.X, pady=2)
        ttk.Label(r3, text="Base URL:", width=10).pack(side=tk.LEFT)
        self.base_url_var = tk.StringVar(
            value="https://open.bigmodel.cn/api/coding/paas/v4"
        )
        ttk.Entry(r3, textvariable=self.base_url_var).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=4
        )

        r4 = ttk.Frame(cfg)
        r4.pack(fill=tk.X, pady=2)
        ttk.Label(r4, text="API Key:", width=10).pack(side=tk.LEFT)
        self.api_key_var = tk.StringVar()
        ttk.Entry(r4, textvariable=self.api_key_var, show="*").pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=4
        )
        ttk.Label(r4, text="模型:").pack(side=tk.LEFT, padx=(8, 0))
        self.model_var = tk.StringVar(value="GLM-5")
        ttk.Entry(r4, textvariable=self.model_var, width=16).pack(side=tk.LEFT, padx=4)

        r4b = ttk.Frame(cfg)
        r4b.pack(fill=tk.X, pady=2)
        ttk.Label(r4b, text="推理模式:", width=10).pack(side=tk.LEFT)
        self.thinking_var = tk.BooleanVar(value=False)
        ttk.Radiobutton(
            r4b, text="快速模式", variable=self.thinking_var, value=False
        ).pack(side=tk.LEFT, padx=4)
        ttk.Radiobutton(
            r4b, text="思考模式", variable=self.thinking_var, value=True
        ).pack(side=tk.LEFT, padx=4)
        ttk.Label(r4b, text="(快速~1.5min/份, 思考~4min/份)", foreground="gray").pack(
            side=tk.LEFT, padx=4
        )

        btn_row = ttk.Frame(cfg)
        btn_row.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(btn_row, text="测试连接", command=self._test_conn).pack(side=tk.LEFT)

        ff = ttk.LabelFrame(f, text=" 简历文件列表 ", padding=8)
        ff.pack(fill=tk.BOTH, expand=True, padx=12, pady=4)

        fr = ttk.Frame(ff)
        fr.pack(fill=tk.X, pady=(0, 4))
        ttk.Button(fr, text="添加文件", command=self._add_files).pack(
            side=tk.LEFT, padx=2
        )
        ttk.Button(fr, text="添加文件夹", command=self._add_folder).pack(
            side=tk.LEFT, padx=2
        )
        ttk.Button(fr, text="清空", command=self._clear_files).pack(
            side=tk.LEFT, padx=2
        )
        self.file_count_var = tk.StringVar(value="0 个文件")
        ttk.Label(
            fr, textvariable=self.file_count_var, font=(FONT, 9), foreground="#555"
        ).pack(side=tk.LEFT, padx=8)

        list_frame = ttk.Frame(ff)
        list_frame.pack(fill=tk.BOTH, expand=True)
        self.file_listbox = tk.Listbox(
            list_frame, height=6, font=(FONT, 9), selectmode=tk.EXTENDED
        )
        lb_sb = ttk.Scrollbar(
            list_frame, orient=tk.VERTICAL, command=self.file_listbox.yview
        )
        self.file_listbox.configure(yscrollcommand=lb_sb.set)
        lb_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.file_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        act = ttk.Frame(f)
        act.pack(fill=tk.X, padx=12, pady=4)
        self.start_btn = ttk.Button(act, text="开始批量审查", command=self._start_batch)
        self.start_btn.pack(side=tk.LEFT, ipadx=16, ipady=3)
        self.retry_btn = ttk.Button(
            act, text="重跑失败", command=self._start_retry_failed, state=tk.DISABLED
        )
        self.retry_btn.pack(side=tk.LEFT, padx=4)
        self.export_btn = ttk.Button(
            act, text="导出排名报告(JSON)", command=self._export, state=tk.DISABLED
        )
        self.export_btn.pack(side=tk.LEFT, padx=8)
        self.progress = ttk.Progressbar(act, mode="determinate", length=200)
        self.progress.pack(side=tk.RIGHT)
        self.status_var = tk.StringVar(value="就绪")
        ttk.Label(
            act, textvariable=self.status_var, font=(FONT, 9), foreground="#555"
        ).pack(side=tk.RIGHT, padx=4)

        rf = ttk.LabelFrame(f, text=" 排名结果 ", padding=4)
        rf.pack(fill=tk.BOTH, expand=True, padx=12, pady=4)

        cols = (
            "rank",
            "name",
            "total",
            "match",
            "auth",
            "depth",
            "cred",
            "edu",
            "formal",
            "cost",
            "salary",
            "conclusion",
        )
        headers = {
            "rank": "#",
            "name": "姓名",
            "total": "总分",
            "match": "匹配",
            "auth": "真实性",
            "depth": "深度",
            "cred": "可信",
            "edu": "学历",
            "formal": "正式",
            "cost": "性价比",
            "salary": "薪资",
            "conclusion": "结论",
        }
        widths = {
            "rank": 32,
            "name": 76,
            "total": 46,
            "match": 38,
            "auth": 38,
            "depth": 38,
            "cred": 38,
            "edu": 38,
            "formal": 38,
            "cost": 48,
            "salary": 56,
            "conclusion": 46,
        }

        self.tree = ttk.Treeview(rf, columns=cols, show="headings", height=8)
        for c in cols:
            self.tree.heading(c, text=headers[c])
            self.tree.column(
                c, width=widths[c], anchor=tk.CENTER if c != "name" else tk.W
            )
        tree_sb = ttk.Scrollbar(rf, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_sb.set)
        tree_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.pack(fill=tk.BOTH, expand=True)
        self.tree.bind("<Double-1>", self._on_double_click)

        self.tree.tag_configure("green", foreground="#27ae60")
        self.tree.tag_configure("orange", foreground="#e67e22")
        self.tree.tag_configure("red", foreground="#c0392b")
        self.tree.tag_configure("even", background="#f8f9fa")

        bf = ttk.Frame(f)
        bf.pack(fill=tk.X, padx=12, pady=(0, 8))
        self.log_text = tk.Text(
            bf,
            height=4,
            font=("Consolas", 9),
            bg=BG_DARK,
            fg="#ecf0f1",
            insertbackground="white",
            wrap=tk.WORD,
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)
        self.log("批量审查就绪。添加简历文件后点击「开始批量审查」。\n")

    def _test_conn(self):
        self.llm.client.api_key = self.api_key_var.get().strip()
        self.llm.client.base_url = self.base_url_var.get().strip()
        self.llm.model = self.model_var.get().strip()
        self.llm.enable_thinking = self.thinking_var.get()
        if hasattr(self, "_on_config_saved"):
            self._on_config_saved()
        if (
            not self.llm.client.api_key
            or self.llm.client.api_key == "your_api_key_here"
        ):
            messagebox.showwarning("提示", "请先填写API Key")
            return
        self.log("正在测试连接...")

        def _run():
            ok, msg = self.llm.test_connection()
            self.frame.after(0, lambda: self._on_test_done(ok, msg))

        threading.Thread(target=_run, daemon=True).start()

    def _on_test_done(self, ok, msg):
        if ok:
            self.log("✅ " + msg)
            messagebox.showinfo("测试连接", "✅ 连接成功\n" + msg)
        else:
            self.log("❌ " + msg)
            messagebox.showerror("测试连接", "❌ 连接失败\n" + msg)

    def _add_files(self):
        paths = filedialog.askopenfilenames(
            title="选择简历文件",
            filetypes=[
                ("简历", "*.pdf *.txt *.md *.png *.jpg *.jpeg"),
                ("全部", "*.*"),
            ],
        )
        if not paths:
            return
        resumes_dir = self._get_resumes_dir()
        for p in paths:
            if resumes_dir:
                dst = os.path.join(resumes_dir, os.path.basename(p))
                if os.path.abspath(p) != os.path.abspath(dst):
                    # 避免重名
                    base, ext = os.path.splitext(dst)
                    n = 1
                    while os.path.exists(dst):
                        dst = f"{base}_{n}{ext}"
                        n += 1
                    shutil.copy2(p, dst)
                    target = dst
                else:
                    target = p
            else:
                target = p
            if target not in self.files:
                self.files.append(target)
                self.file_listbox.insert(tk.END, os.path.basename(target))
        self._update_count()
        if hasattr(self, "_on_files_changed"):
            self._on_files_changed()

    def _add_folder(self):
        folder = filedialog.askdirectory(title="选择简历文件夹")
        if not folder:
            return
        resumes_dir = self._get_resumes_dir()
        import glob as _glob

        for ext in ("*.pdf", "*.txt", "*.md"):
            for p in _glob.glob(os.path.join(folder, ext)):
                if resumes_dir:
                    dst = os.path.join(resumes_dir, os.path.basename(p))
                    if os.path.abspath(p) != os.path.abspath(dst):
                        base, suffix = os.path.splitext(dst)
                        n = 1
                        while os.path.exists(dst):
                            dst = f"{base}_{n}{suffix}"
                            n += 1
                        shutil.copy2(p, dst)
                        target = dst
                    else:
                        target = p
                else:
                    target = p
                if target not in self.files:
                    self.files.append(target)
                    self.file_listbox.insert(tk.END, os.path.basename(target))
        self._update_count()
        if hasattr(self, "_on_files_changed"):
            self._on_files_changed()

    def _clear_files(self):
        self.files.clear()
        self.file_listbox.delete(0, tk.END)
        self._update_count()
        if hasattr(self, "_on_files_changed"):
            self._on_files_changed()

    def _update_count(self):
        self.file_count_var.set(f"{len(self.files)} 个文件")
        if hasattr(self, "_on_files_changed"):
            self._on_files_changed()

    def _start_batch(self):
        if not self.current_project:
            messagebox.showwarning(
                "提示", "请先创建或选择一个项目\n点击「新建项目」开始"
            )
            return
        if not self.files:
            messagebox.showwarning("提示", "请先添加简历文件")
            return
        if not self.position_var.get().strip():
            messagebox.showwarning("提示", "请填写目标岗位")
            return
        if (
            not self.api_key_var.get().strip()
            or self.api_key_var.get().strip() == "your_api_key_here"
        ):
            messagebox.showwarning("提示", "请填写API Key")
            return

        self.llm.client.api_key = self.api_key_var.get().strip()
        self.llm.client.base_url = self.base_url_var.get().strip()
        self.llm.model = self.model_var.get().strip()
        self.target_position = self.position_var.get().strip()
        self.job_requirements = self.req_text.get("1.0", tk.END).strip()
        if hasattr(self, "_on_files_changed"):
            self._on_files_changed()

        reviewed_set = {
            r.get("file", "")
            for r in self.results
            if r.get("file") and not r.get("error")
        }
        self._to_review = [f for f in self.files if f not in reviewed_set]
        if not self._to_review:
            messagebox.showinfo("提示", "所有文件已审查完成，无需重复。")
            return
        skipped = len(self.files) - len(self._to_review)

        self.reviewing = True
        self.start_btn.configure(state=tk.DISABLED)
        if hasattr(self, "retry_btn"):
            self.retry_btn.configure(state=tk.DISABLED)
        self.progress["maximum"] = len(self._to_review)
        self.progress["value"] = 0
        self.status_var.set(f"并行审查中 (0/{len(self._to_review)})...")
        self.log("=" * 40)
        self.log(f"目标岗位: {self.target_position}")
        self.log(
            f"需审查: {len(self._to_review)}/{len(self.files)} 份 (已有{skipped}份结果, 并行x3)"
        )

        self._results_lock = threading.Lock()
        threading.Thread(target=self._batch_run, daemon=True).start()

    def _start_retry_failed(self):
        """仅重跑之前失败的简历（有error标记的），成功的不动"""
        if self.reviewing:
            return
        if not self.files:
            messagebox.showwarning("提示", "没有简历文件")
            return
        if not self.position_var.get().strip():
            messagebox.showwarning("提示", "请填写目标岗位")
            return
        if (
            not self.api_key_var.get().strip()
            or self.api_key_var.get().strip() == "your_api_key_here"
        ):
            messagebox.showwarning("提示", "请填写API Key")
            return

        self.llm.client.api_key = self.api_key_var.get().strip()
        self.llm.client.base_url = self.base_url_var.get().strip()
        self.llm.model = self.model_var.get().strip()
        self.target_position = self.position_var.get().strip()
        self.job_requirements = self.req_text.get("1.0", tk.END).strip()

        # 找出失败的文件
        failed_files = {
            r.get("file", "") for r in self.results if r.get("file") and r.get("error")
        }
        self._to_review = [f for f in self.files if f in failed_files]
        if not self._to_review:
            messagebox.showinfo("提示", "没有失败的简历需要重跑。")
            return

        # 从结果中移除旧的失败记录，避免重复
        before = len(self.results)
        self.results = [r for r in self.results if not r.get("error")]
        removed = before - len(self.results)
        self._refresh_tree()

        self.reviewing = True
        self.start_btn.configure(state=tk.DISABLED)
        self.retry_btn.configure(state=tk.DISABLED)
        self.progress["maximum"] = len(self._to_review)
        self.progress["value"] = 0
        self.status_var.set(f"重跑失败项 (0/{len(self._to_review)})...")
        self.log("=" * 40)
        self.log(f"重跑失败项: {len(self._to_review)} 份 (已清除{removed}条旧失败记录)")

        self._results_lock = threading.Lock()
        threading.Thread(target=self._batch_run, daemon=True).start()

    def _batch_run(self):
        max_workers = min(3, len(self._to_review))
        # 输出到项目目录，如果没有项目则用当前目录
        output_dir = self._get_output_dir() or os.path.join(os.getcwd(), "output")
        reports_dir = os.path.join(output_dir, "reports")
        os.makedirs(reports_dir, exist_ok=True)

        import time as _time

        _heartbeat_counter = {"n": 0, "completed": 0}

        def _heartbeat():
            """Periodically log progress so user knows work is still running."""
            _heartbeat_counter["n"] += 1
            done = _heartbeat_counter["completed"]
            total = len(self._to_review)
            if done < total and self.reviewing:
                elapsed = _heartbeat_counter["n"] * 30
                self._ui_log(
                    f"  ... 后台审查中 ({done}/{total}完成, 已运行{elapsed}秒)"
                )
                self.frame.after(30000, _heartbeat)

        self.frame.after(30000, _heartbeat)

        fatal_error = None
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(self._review_one_resume, fp, reports_dir): fp
                for fp in self._to_review
            }
            completed = 0
            for future in as_completed(futures):
                filepath = futures[future]
                fname = os.path.basename(filepath)
                # 致命错误优先捕获：余额/配额/认证失败 → 立即中止剩余任务
                try:
                    entry = future.result()
                except FatalAPIError as fe:
                    entry = {
                        "file": filepath,
                        "filename": fname,
                        "name": fname,
                        "scores": {},
                        "total": 0,
                        "conclusion": "失败",
                        "error": f"[致命错误] {fe}",
                        "salary": "-",
                    }
                    with self._results_lock:
                        self.results.append(entry)
                    fatal_error = fe
                    completed += 1
                    _heartbeat_counter["completed"] = completed
                    self._ui_log(f"[致命错误] {fname} => {fe}\n中止剩余审查任务...")
                    self._ui_progress(completed)
                    self._ui_update_tree()
                    # 取消所有尚未开始的任务
                    for fut in futures:
                        fut.cancel()
                    break
                except Exception as e:
                    entry = {
                        "file": filepath,
                        "filename": fname,
                        "name": fname,
                        "scores": {},
                        "total": 0,
                        "conclusion": "失败",
                        "error": str(e),
                        "salary": "-",
                    }
                completed += 1
                _heartbeat_counter["completed"] = completed
                with self._results_lock:
                    self.results.append(entry)
                total = entry.get("total", 0)
                conc = entry.get("conclusion", "?")
                err = entry.get("error")
                if err:
                    self._ui_log(
                        f"[{completed}/{len(self._to_review)}] {fname} => 失败: {err}"
                    )
                else:
                    self._ui_log(
                        f"[{completed}/{len(self._to_review)}] {fname} => 总分:{total} {conc}"
                    )
                self._ui_progress(completed)
                self._ui_update_tree()
                # 每完成一份就保存到项目目录
                self._save_project_results()
                if hasattr(self, "_on_resume_done"):
                    self._on_resume_done()
        self._ui_done(fatal_error)

    def _review_one_resume(self, filepath, reports_dir):
        fname = os.path.basename(filepath)
        entry = {
            "file": filepath,
            "filename": fname,
            "name": fname,
            "scores": {},
            "total": 0,
            "conclusion": "失败",
            "error": None,
            "salary": "-",
        }
        worker_llm = LLM()
        worker_llm.client.api_key = self.llm.client.api_key
        worker_llm.client.base_url = self.llm.client.base_url
        worker_llm.model = self.llm.model
        worker_llm.vision_model = self.llm.vision_model
        worker_llm.enable_thinking = self.thinking_var.get()
        parser = Parser(worker_llm)
        text = parser.load_file(filepath)
        entry["raw_text"] = text
        parsed = parser.parse()
        # 如果LLM解析失败，用正则兜底提取姓名
        if (
            not parsed
            or "error" in parsed
            or not parsed.get("basic_info", {}).get("name")
        ):
            import re as _re

            _fallback_name = fname
            for line in text.split("\n")[:15]:
                line = line.strip()
                _m = _re.match(r"^([\u4e00-\u9fff]{2,4})\s*$", line)
                if _m:
                    _fallback_name = _m.group(1)
                    break
                _m2 = _re.search(r"(?:姓名|名字)[:：\s]+([\u4e00-\u9fff]{2,4})", line)
                if _m2:
                    _fallback_name = _m2.group(1)
                    break
            parsed = (
                parsed if isinstance(parsed, dict) and "error" not in parsed else {}
            )
            parsed.setdefault("basic_info", {})
            if not parsed["basic_info"].get("name"):
                parsed["basic_info"]["name"] = _fallback_name
        entry["parsed"] = parsed
        _p = entry["parsed"] or {}
        _salary = str(_p.get("expected_salary") or "")
        if _salary and _salary != "None":
            entry["salary"] = _salary
            entry["salary_raw"] = _salary
        else:
            entry["salary"] = "-"
            entry["salary_raw"] = ""
        inspector = Inspector(worker_llm)
        inspector.inspect_two_round(
            text,
            self.target_position,
            self.job_requirements,
            entry.get("salary_raw", ""),
        )
        scorer = Scorer(worker_llm)
        p = entry["parsed"] or {}
        scorer._name = p.get("basic_info", {}).get("name", fname)
        scorer._position = self.target_position
        scorer.score(p, inspector.results, entry.get("salary_raw", ""))
        report = scorer.report or {}
        entry["name"] = p.get("basic_info", {}).get("name", fname)
        entry["scores"] = {
            k: inspector.results.get(k, {}).get("score", 0)
            for k in INSPECTION_DIMENSIONS
        }
        entry["failed_dims"] = [
            k
            for k in INSPECTION_DIMENSIONS
            if inspector.results.get(k, {}).get("_failed")
        ]
        entry["total"] = report.get("total_score", 0)
        entry["conclusion"] = report.get("conclusion", "?")
        entry["summary"] = report.get("summary", "")
        entry["red_flags"] = report.get("red_flags", [])
        entry["highlights"] = report.get("highlights", [])
        entry["suggestion"] = report.get("suggestion", "")
        entry["inspection"] = dict(inspector.results)
        name = entry.get("name", fname)
        ts = str(int(time.time()))[-6:]
        pdf_path = os.path.join(reports_dir, f"{name}_{ts}_简历审查报告.pdf")
        build_report(
            entry["parsed"], inspector.results, report, self.target_position, pdf_path
        )
        entry["pdf"] = pdf_path
        return entry

    def _on_double_click(self, event):
        sel = self.tree.selection()
        if not sel:
            return
        item = self.tree.item(sel[0])
        rank = int(item["text"]) - 1
        sorted_list = getattr(
            self,
            "_sorted_results",
            sorted(self.results, key=lambda x: x.get("total", 0), reverse=True),
        )
        if 0 <= rank < len(sorted_list):
            entry = sorted_list[rank]
            self._show_detail(entry)

    def _show_detail(self, entry):
        win = tk.Toplevel(self.frame)
        win.title(f"详情 - {entry.get('name', '?')}")
        win.geometry("700x600")

        ttk.Label(
            win, text=f"候选人: {entry.get('name', '?')}", font=(FONT, 14, "bold")
        ).pack(anchor=tk.W, padx=16, pady=(12, 4))
        _sv = entry.get("total", 0)
        _st = (
            "总分: "
            + str(entry.get("total", "?"))
            + "/100  |  结论: "
            + str(entry.get("conclusion", "?"))
        )
        ttk.Label(
            win, text=_st, font=(FONT, 12, "bold"), foreground=total_color(_sv)
        ).pack(anchor=tk.W, padx=16)

        nb = ttk.Notebook(win)

        tab_scores = ttk.Frame(nb, padding=12)
        nb.add(tab_scores, text="维度评分")
        for key, cfg in INSPECTION_DIMENSIONS.items():
            sc = entry.get("scores", {}).get(key, 0)
            row = ttk.Frame(tab_scores)
            row.pack(fill=tk.X, pady=2)
            ttk.Label(row, text=cfg["name"], width=12).pack(side=tk.LEFT)
            bar_bg = tk.Frame(row, bg="#dcdde1", height=14, width=200)
            bar_bg.pack(side=tk.LEFT, padx=4)
            bar_bg.pack_propagate(False)
            bar = tk.Frame(
                bar_bg, bg=score_color(sc), height=14, width=max(int(200 * sc / 10), 1)
            )
            bar.place(x=0, y=0)
            ttk.Label(
                row, text=f"{sc}/10  ({cfg['weight']:.0%})", foreground=score_color(sc)
            ).pack(side=tk.LEFT, padx=4)

            findings = entry.get("inspection", {}).get(key, {}).get("findings", [])
            if findings:
                for fd in findings[:3]:
                    ttk.Label(
                        tab_scores,
                        text=f"  - {fd}",
                        font=(FONT, 8),
                        wraplength=620,
                        foreground="#666",
                    ).pack(anchor=tk.W, padx=16)

        tab_flags = ttk.Frame(nb, padding=12)
        nb.add(tab_flags, text="红旗 & 亮点")
        rf = entry.get("red_flags", [])
        hl = entry.get("highlights", [])
        if rf:
            tk.Label(
                tab_flags, text="红旗警告", font=(FONT, 11, "bold"), fg="#c0392b"
            ).pack(anchor=tk.W)
            for r in rf:
                tk.Label(
                    tab_flags,
                    text=f"  ! {r}",
                    font=(FONT, 9),
                    wraplength=620,
                    fg="#666",
                    justify=tk.LEFT,
                ).pack(anchor=tk.W, pady=1)
            tk.Label(tab_flags, text="").pack()
        if hl:
            tk.Label(
                tab_flags, text="亮点", font=(FONT, 11, "bold"), fg="#27ae60"
            ).pack(anchor=tk.W)
            for h in hl:
                tk.Label(
                    tab_flags,
                    text=f"  + {h}",
                    font=(FONT, 9),
                    wraplength=620,
                    fg="#666",
                    justify=tk.LEFT,
                ).pack(anchor=tk.W, pady=1)

        tab_sugg = ttk.Frame(nb, padding=12)
        nb.add(tab_sugg, text="招聘建议")
        sugg = entry.get("suggestion", "")
        tk.Label(
            tab_sugg, text=sugg, font=(FONT, 9), wraplength=620, justify=tk.LEFT
        ).pack(anchor=tk.W)

        nb.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        btns = ttk.Frame(win)
        btns.pack(fill=tk.X, padx=16, pady=(0, 12))
        if entry.get("pdf"):
            ttk.Button(
                btns, text="打开PDF报告", command=lambda: os.startfile(entry["pdf"])
            ).pack(side=tk.LEFT)

    def _save_project_results(self):
        """保存当前项目的审查结果到 output/review_results.json"""
        out_dir = self._get_output_dir()
        if not out_dir:
            return
        os.makedirs(out_dir, exist_ok=True)
        results_path = os.path.join(out_dir, "review_results.json")
        try:
            with open(results_path, "w", encoding="utf-8") as f:
                json.dump(self.results, f, ensure_ascii=False, indent=2, default=str)
        except Exception:
            pass

    def _generate_project_report(self):
        """生成项目汇总报告到 output/完整审查报告.md"""
        out_dir = self._get_output_dir()
        if not out_dir:
            return
        os.makedirs(out_dir, exist_ok=True)
        report_path = os.path.join(out_dir, "完整审查报告.md")
        ok = sorted(
            [r for r in self.results if r.get("total", 0) > 0],
            key=lambda x: x.get("total", 0),
            reverse=True,
        )
        if not ok:
            return
        rec = [
            x
            for x in ok
            if "推荐" in x.get("conclusion", "") and "不" not in x.get("conclusion", "")
        ]
        pend = [x for x in ok if "待定" in x.get("conclusion", "")]
        rej = [x for x in ok if "不推荐" in x.get("conclusion", "")]
        lines = []
        lines.append(f"# {self.current_project} - 完整审查报告")
        lines.append("")
        lines.append(f"- 目标岗位: {self.target_position}")
        lines.append(f"- 成功审查: {len(ok)} 份")
        lines.append(f"- 推荐: {len(rec)} | 待定: {len(pend)} | 不推荐: {len(rej)}")
        lines.append("")
        lines.append("## 总排名")
        lines.append("")
        lines.append("| 排名 | 候选人 | 分数 | 结论 |")
        lines.append("|---:|---|---:|---|")
        for i, x in enumerate(ok, 1):
            lines.append(
                f"| {i} | {x.get('name', '?')} | {x.get('total', '?')} | {x.get('conclusion', '?')} |"
            )
        lines.append("")
        for section, items, label in [
            ("推荐", rec, "## 推荐候选人"),
            ("待定", pend, "## 待定候选人"),
            ("不推荐", rej, "## 不推荐候选人"),
        ]:
            if not items:
                continue
            lines.append(label)
            lines.append("")
            for x in items:
                lines.append(f"### {x.get('name', '?')}: {x.get('total', '?')}分")
                if x.get("summary"):
                    lines.append(f"- {x.get('summary', '')[:200]}")
                if x.get("red_flags"):
                    lines.append(
                        f"- 风险: {'; '.join(str(f) for f in x.get('red_flags', [])[:3])}"
                    )
                lines.append("")
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(chr(10).join(lines))
        self.log(f"汇总报告已保存: {report_path}")

    def _export(self):
        if not self.results:
            return
        path = filedialog.asksaveasfilename(
            title="保存排名报告",
            defaultextension=".json",
            filetypes=[("JSON", "*.json"), ("全部", "*.*")],
            initialfile=f"批量审查排名_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
        )
        if not path:
            return
        export_data = {
            "target_position": self.target_position,
            "job_requirements": self.job_requirements,
            "review_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "total_resumes": len(self.results),
            "rankings": [],
        }
        # 按总分降序排序后再导出，确保"排名"名副其实（失败的排最后）
        sorted_for_export = sorted(
            self.results,
            key=lambda x: (x.get("total", 0) if not x.get("error") else -1),
            reverse=True,
        )
        for i, entry in enumerate(sorted_for_export, 1):
            export_data["rankings"].append(
                {
                    "rank": i,
                    "name": entry.get("name", "?"),
                    "filename": entry.get("filename", "?"),
                    "total_score": entry.get("total", 0),
                    "conclusion": entry.get("conclusion", "?"),
                    "salary": entry.get("salary", "-"),
                    "scores": entry.get("scores", {}),
                    "summary": entry.get("summary", ""),
                    "red_flags": entry.get("red_flags", []),
                    "highlights": entry.get("highlights", []),
                    "suggestion": entry.get("suggestion", ""),
                    "pdf": entry.get("pdf", ""),
                }
            )
        with open(path, "w", encoding="utf-8") as f:
            json.dump(export_data, f, ensure_ascii=False, indent=2)
        self.log(f"排名报告已保存: {path}")
        messagebox.showinfo("成功", f"排名报告已保存:\n{path}")

    def _ui_progress(self, val):
        self.frame.after(0, lambda: self.progress.configure(value=val))

    def _ui_log(self, msg):
        self.frame.after(0, self.log, msg)

    def _ui_status(self, msg):
        self.frame.after(0, self.status_var.set, msg)

    def _ui_update_tree(self):
        self.frame.after(0, self._refresh_tree)

    def _refresh_tree(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        sorted_results = sorted(
            self.results, key=lambda x: x.get("total", 0), reverse=True
        )
        self._sorted_results = sorted_results
        for rank, entry in enumerate(sorted_results, 1):
            sc = entry.get("scores") or {}
            fd = entry.get("failed_dims") or []
            total = entry.get("total", 0) or 0
            conc = entry.get("conclusion") or "?"
            tag = "green" if total >= 70 else ("orange" if total >= 45 else "red")
            if rank % 2 == 0:
                tag = (tag + " even") if "even" not in tag else tag
            _dim_keys = [
                "match",
                "authenticity",
                "depth",
                "credibility",
                "education",
                "formality",
            ]
            _dim_vals = []
            for _dk in _dim_keys:
                if _dk in fd:
                    _dim_vals.append("ERR")
                else:
                    _dim_vals.append(str(sc.get(_dk, "-")))
            _cost = (
                "ERR"
                if "cost_performance" in fd
                else str(sc.get("cost_performance", "-"))
            )
            values = (
                str(rank),
                str(entry.get("name", "?"))[:10],
                str(total),
                *_dim_vals,
                _cost,
                entry.get("salary", "-"),
                conc,
            )
            self.tree.insert("", tk.END, text=str(rank), values=values, tags=(tag,))

    def _ui_done(self, fatal_error=None):
        self.frame.after(0, lambda: self._batch_done(fatal_error))

    def _batch_done(self, fatal_error=None):
        self.reviewing = False
        self.start_btn.configure(state=tk.NORMAL)
        self.progress["value"] = self.progress["maximum"]
        self.export_btn.configure(state=tk.NORMAL)
        n_fail = sum(1 for r in self.results if r.get("error"))
        self.retry_btn.configure(state=tk.NORMAL if n_fail > 0 else tk.DISABLED)
        self._save_project_results()
        self._generate_project_report()
        n_ok = sum(1 for r in self.results if r.get("total", 0) > 0)
        n_fail = sum(1 for r in self.results if r.get("error"))
        if fatal_error:
            self.status_var.set(f"已中止: {n_ok} 份成功, {n_fail} 份失败")
            self.log(f"\n[已中止] 因致命错误停止: {fatal_error}")
            self.log(f"已完成: {n_ok} 份成功, {n_fail} 份失败。")
            self.log("请检查API余额/配额后，点击「重跑失败」继续。")
            messagebox.showerror(
                "审查已中止",
                f"因致命API错误，批量审查已中止：\n\n{fatal_error}\n\n"
                f"已完成 {n_ok} 份成功 / {n_fail} 份失败。\n"
                f"请检查API余额/配额/认证后重试。",
            )
        else:
            self.status_var.set(f"完成: {n_ok}/{len(self.files)} 份成功")
            self.log(f"\n批量审查完成! {n_ok}/{len(self.files)} 份成功。")
            self.log("双击排名列表中的行可查看详情。")
            self.log("结果已自动保存。")

    def log(self, msg):
        self.log_text.insert(tk.END, f"\n{msg}")
        self.log_text.see(tk.END)


class ResumeReviewApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Resume Review Agent v2.8")
        self.root.geometry("1020x780")
        self.root.minsize(860, 660)
        self.llm = LLM()

        nb = ttk.Notebook(root)
        nb.pack(fill=tk.BOTH, expand=True)

        self.single_tab = SingleReviewTab(nb, self.llm)
        nb.add(self.single_tab.frame, text="  单份审查  ")

        self.batch_tab = BatchReviewTab(nb, self.llm)
        nb.add(self.batch_tab.frame, text="  批量审查 + 排名  ")

        self._load_saved_state()
        self._sync_config()
        self.single_tab._on_config_saved = self._save_current_config
        self.batch_tab._on_config_saved = self._save_current_config
        nb.bind("<<NotebookTabChanged>>", self._on_tab_change)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._setup_autosave()

    def _load_saved_state(self):
        cfg = load_config()
        s = self.single_tab
        b = self.batch_tab

        # 如果没有保存过任何配置，用当前代码默认值写一次
        has_saved = cfg.get("base_url") or cfg.get("api_key") or cfg.get("model")
        if not has_saved:
            self._save_all_state()
            cfg = load_config()

        # 直接应用保存的值，有就覆盖（用户设置优先于代码默认值）
        _api_key = cfg.get("api_key", "")
        _base_url = cfg.get("base_url", "")
        _model = cfg.get("model", "")
        _vision = cfg.get("vision_model", "")
        _thinking = cfg.get("thinking")

        if _api_key:
            s.api_key_var.set(_api_key)
            b.api_key_var.set(_api_key)
            s.llm.client.api_key = _api_key
            b.llm.client.api_key = _api_key
            self.llm.client.api_key = _api_key
        if _base_url:
            s.base_url_var.set(_base_url)
            b.base_url_var.set(_base_url)
            s.llm.client.base_url = _base_url
            b.llm.client.base_url = _base_url
            self.llm.client.base_url = _base_url
        if _model:
            s.model_var.set(_model)
            b.model_var.set(_model)
            s.llm.model = _model
            b.llm.model = _model
            self.llm.model = _model
        if _vision:
            s.vision_var.set(_vision)
            self.llm.vision_model = _vision
        if _thinking is not None:
            s.thinking_var.set(_thinking)
            b.thinking_var.set(_thinking)
            s.llm.enable_thinking = _thinking
            b.llm.enable_thinking = _thinking
            self.llm.enable_thinking = _thinking
        if cfg.get("position"):
            s.position_var.set(cfg["position"])
        if cfg.get("salary"):
            s.salary_var.set(cfg["salary"])
        if cfg.get("current_project"):
            b.current_project = cfg["current_project"]
            b._refresh_project_list()
            b._load_project_state()

        # 全局 batch_results.json 仅用于配置回退（岗位/要求/API Key/模型），
        # 文件列表和审查结果在【项目模式】下必须由项目目录提供，绝不被旧全局状态覆盖。
        data = load_results()
        if data:
            # 配置回退（仅当 config.json 没有提供时）
            if data.get("api_key") and not _api_key:
                s.api_key_var.set(data["api_key"])
                b.api_key_var.set(data["api_key"])
            if data.get("base_url") and not _base_url:
                s.base_url_var.set(data["base_url"])
                b.base_url_var.set(data["base_url"])
            if data.get("model") and not _model:
                s.model_var.set(data["model"])
                b.model_var.set(data["model"])
            # 岗位/要求：仅当项目模式没有设置时，从全局状态回退
            if data.get("target_position") and not b.position_var.get().strip():
                b.position_var.set(data["target_position"])
            if (
                data.get("job_requirements")
                and not b.req_text.get("1.0", tk.END).strip()
            ):
                b.req_text.insert("1.0", data["job_requirements"])
            # 文件列表和结果：仅在【无项目】时从全局状态恢复
            if not b.current_project:
                saved_files = data.get("files", [])
                if saved_files:
                    b.files = [f for f in saved_files if os.path.exists(f)]
                elif data.get("results"):
                    b.files = [
                        r.get("file", "")
                        for r in data["results"]
                        if r.get("file") and os.path.exists(r.get("file", ""))
                    ]
                for fp in b.files:
                    b.file_listbox.insert(tk.END, os.path.basename(fp))
                b._update_count()
                if data.get("results"):
                    b.results = data["results"]
                    b._refresh_tree()
                    ts = data.get("saved_at", "?")
                    n_ok = sum(1 for r in b.results if r.get("total", 0) > 0)
                    b.log(f"恢复上次结果: {n_ok}/{len(b.results)} 份 ({ts})")
                    b.export_btn.configure(state=tk.NORMAL)

    def _save_current_config(self):
        self._save_all_state()

    def _setup_autosave(self):
        s = self.single_tab
        b = self.batch_tab
        for var in [
            s.api_key_var,
            s.base_url_var,
            s.model_var,
            s.vision_var,
            s.thinking_var,
            s.position_var,
            s.salary_var,
            b.api_key_var,
            b.base_url_var,
            b.model_var,
            b.thinking_var,
            b.position_var,
        ]:
            var.trace_add("write", lambda *a: self._debounced_save())
        b.req_text.bind("<KeyRelease>", lambda e: self._debounced_save())
        b._on_files_changed = self._debounced_save
        b._on_resume_done = self._save_all_state

    def _debounced_save(self):
        if hasattr(self, "_save_after_id"):
            try:
                self.root.after_cancel(self._save_after_id)
            except Exception:
                pass
        self._save_after_id = self.root.after(500, self._save_all_state)

    def _save_all_state(self):
        s = self.single_tab
        b = self.batch_tab
        save_config(
            {
                "api_key": s.api_key_var.get().strip(),
                "base_url": s.base_url_var.get().strip(),
                "model": s.model_var.get().strip(),
                "vision_model": s.vision_var.get().strip(),
                "thinking": s.thinking_var.get(),
                "position": s.position_var.get().strip(),
                "salary": s.salary_var.get().strip(),
                "current_project": b.current_project or "",
            }
        )
        save_batch_state(
            files=b.files,
            position=b.position_var.get().strip(),
            requirements=b.req_text.get("1.0", tk.END).strip(),
            results=b.results,
            api_key=s.api_key_var.get().strip(),
            base_url=s.base_url_var.get().strip(),
            model=s.model_var.get().strip(),
        )

    def _sync_config(self):
        s = self.single_tab
        b = self.batch_tab
        b.api_key_var.set(s.api_key_var.get())
        b.base_url_var.set(s.base_url_var.get())
        b.model_var.set(s.model_var.get())
        b.thinking_var.set(s.thinking_var.get())
        self._save_current_config()

    def _on_tab_change(self, event):
        s = self.single_tab
        b = self.batch_tab
        changed = False
        if b.api_key_var.get() != s.api_key_var.get():
            b.api_key_var.set(s.api_key_var.get())
            changed = True
        if b.base_url_var.get() != s.base_url_var.get():
            b.base_url_var.set(s.base_url_var.get())
            changed = True
        if b.model_var.get() != s.model_var.get():
            b.model_var.set(s.model_var.get())
            changed = True
        if b.thinking_var.get() != s.thinking_var.get():
            b.thinking_var.set(s.thinking_var.get())
            changed = True
        if changed:
            self._save_current_config()

    def _on_close(self):
        self._save_all_state()
        self.root.destroy()


def main():
    root = tk.Tk()
    app = ResumeReviewApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
