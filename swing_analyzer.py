"""
AI 골프 스윙 분석기
필요: pip install google-generativeai opencv-python pillow
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import threading
import os
import tempfile
import time
import base64
import subprocess
import sys

# 패키지 자동 설치
def _ensure(pkg, import_name=None):
    try:
        __import__(import_name or pkg)
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", pkg])

_ensure("opencv-python", "cv2")
_ensure("pillow", "PIL")
_ensure("google-generativeai", "google.generativeai")

import cv2
from PIL import Image, ImageTk
import google.generativeai as genai

# ── 컬러 팔레트 ─────────────────────────────────────────────
C = dict(
    bg="#0a0f1e", panel="#111827", header="#0d1a35",
    accent="#4fc3f7", blu="#1565c0", grn="#00897b",
    gry="#1a2744", text="#e0e6f0", muted="#546e7a",
    warn="#ff7043", ok="#69f0ae",
)

PROMPT = """\
당신은 골프 전문 코치입니다. 제공된 골프 스윙 동영상을 면밀히 분석하고 한국어로 상세하게 평가해주세요.

다음 항목을 포함해 구조화된 분석을 제공해주세요:

1. 어드레스 & 셋업: 그립, 스탠스 너비, 볼 위치, 체중 분배
2. 백스윙: 클럽 경로, 몸통 회전, 팔 포지션, 탑 포지션
3. 다운스윙 & 임팩트: 다운스윙 경로, 임팩트 자세, 체중 이동
4. 폴로우스루 & 피니시: 피니시 자세, 밸런스
5. 잘된 점 (강점): 구체적인 장점 3가지 이상
6. 개선 포인트: 우선순위 순 2~4가지, 각 항목에 드릴/연습법 포함
7. 종합 평가: 100점 만점 점수 및 한 줄 코멘트

실용적이고 구체적인 피드백을 제공해주세요."""

MIME = {
    "mp4": "video/mp4", "mov": "video/quicktime",
    "avi": "video/x-msvideo", "mkv": "video/x-matroska",
    "wmv": "video/x-ms-wmv", "m4v": "video/mp4",
    "webm": "video/webm",
}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("AI 스윙 분석기  ⛳")
        self.geometry("1150x720")
        self.minsize(900, 580)
        self.configure(bg=C["bg"])

        # 비디오 상태
        self.cap        = None
        self.video_path = None
        self.playing    = False
        self.speed      = 0.25
        self.total_frames = 0
        self._play_job  = None          # after() ID

        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ════════════════════════════════════════════════════
    # UI 구성
    # ════════════════════════════════════════════════════
    def _build(self):
        self._build_header()
        self._build_api_bar()

        body = tk.Frame(self, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=12, pady=8)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        self._build_video(body)
        self._build_analysis(body)

    def _build_header(self):
        h = tk.Frame(self, bg=C["header"], height=54)
        h.pack(fill="x")
        h.pack_propagate(False)
        tk.Label(h, text="⛳  AI 스윙 분석기", bg=C["header"],
                 fg=C["accent"], font=("Segoe UI", 15, "bold")).pack(side="left", padx=20)
        tk.Label(h, text=" Gemini Flash ", bg=C["blu"],
                 fg="#90caf9", font=("Segoe UI", 9, "bold")).pack(side="right", padx=16, pady=14)

    def _build_api_bar(self):
        bar = tk.Frame(self, bg=C["panel"])
        bar.pack(fill="x", padx=12, pady=(6, 0))
        tk.Label(bar, text="🔑  API Key:", bg=C["panel"],
                 fg=C["accent"], font=("Segoe UI", 10, "bold")).pack(side="left", padx=(12, 6))
        self.api_var = tk.StringVar()
        tk.Entry(bar, textvariable=self.api_var, show="•",
                 bg=C["header"], fg=C["text"], insertbackground=C["text"],
                 relief="flat", font=("Segoe UI", 10), width=50
                 ).pack(side="left", ipady=5)
        tk.Label(bar, text="  aistudio.google.com 에서 무료 발급",
                 bg=C["panel"], fg=C["muted"], font=("Segoe UI", 9)).pack(side="left")

    def _build_video(self, parent):
        f = tk.Frame(parent, bg=C["panel"])
        f.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        f.rowconfigure(1, weight=1)
        f.columnconfigure(0, weight=1)

        tk.Label(f, text="🎥  동영상", bg=C["header"], fg=C["accent"],
                 font=("Segoe UI", 10, "bold"), anchor="w",
                 padx=14, pady=8).grid(row=0, column=0, sticky="ew")

        # 캔버스
        self.canvas = tk.Canvas(f, bg="#000", highlightthickness=0)
        self.canvas.grid(row=1, column=0, sticky="nsew", padx=8, pady=(8, 4))
        self.canvas.bind("<Button-1>", self._toggle_play)
        self.canvas.bind("<Configure>", lambda e: self._redraw_current())

        # 시크바
        self.seek_var = tk.DoubleVar()
        self.seek_bar = ttk.Scale(f, from_=0, to=100, orient="horizontal",
                                   variable=self.seek_var, command=self._on_seek)
        self.seek_bar.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 2))
        self.seek_bar.state(["disabled"])

        # 재생 속도
        spd = tk.Frame(f, bg=C["panel"])
        spd.grid(row=3, column=0, sticky="ew", padx=8)
        tk.Label(spd, text="재생속도:", bg=C["panel"],
                 fg=C["muted"], font=("Segoe UI", 9)).pack(side="left")

        self.speed_btns = {}
        for s in [0.25, 0.5, 1.0, 1.5]:
            b = tk.Button(spd, text=f"{s}×",
                          bg=C["blu"] if s == 0.25 else C["gry"],
                          fg="white", relief="flat",
                          font=("Segoe UI", 9), padx=8,
                          command=lambda v=s: self._set_speed(v))
            b.pack(side="left", padx=2)
            self.speed_btns[s] = b

        # 파일 정보
        self.file_lbl = tk.Label(f, text="동영상을 업로드해주세요",
                                  bg=C["panel"], fg=C["muted"],
                                  font=("Segoe UI", 9), anchor="w")
        self.file_lbl.grid(row=4, column=0, sticky="ew", padx=10, pady=(4, 0))

        # 버튼
        br = tk.Frame(f, bg=C["panel"])
        br.grid(row=5, column=0, sticky="ew", padx=8, pady=8)
        tk.Button(br, text="📂  Upload", bg=C["blu"], fg="white",
                  relief="flat", font=("Segoe UI", 10, "bold"), pady=8,
                  command=self._upload).pack(side="left", fill="x", expand=True)
        tk.Button(br, text="초기화", bg=C["gry"], fg=C["muted"],
                  relief="flat", font=("Segoe UI", 10), pady=8,
                  command=self._clear).pack(side="left", padx=(6, 0), ipadx=10)

        self._draw_hint()

    def _build_analysis(self, parent):
        f = tk.Frame(parent, bg=C["panel"])
        f.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        f.rowconfigure(1, weight=1)
        f.columnconfigure(0, weight=1)

        tk.Label(f, text="🧠  분석 결과", bg=C["header"], fg=C["accent"],
                 font=("Segoe UI", 10, "bold"), anchor="w",
                 padx=14, pady=8).grid(row=0, column=0, sticky="ew")

        # 결과 텍스트
        self.result_box = scrolledtext.ScrolledText(
            f, bg=C["header"], fg=C["text"], insertbackground=C["text"],
            font=("Malgun Gothic", 10), relief="flat",
            wrap="word", state="disabled", padx=14, pady=12,
        )
        self.result_box.grid(row=1, column=0, sticky="nsew", padx=8, pady=(8, 4))

        # 진행 상태 레이블
        self.status_lbl = tk.Label(f, text="", bg=C["panel"],
                                    fg=C["accent"], font=("Segoe UI", 9))
        self.status_lbl.grid(row=2, column=0, sticky="ew", padx=10)

        self.progress = ttk.Progressbar(f, mode="indeterminate")
        # (처음엔 숨김 — grid_remove로 토글)
        self.progress.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 4))
        self.progress.grid_remove()

        # 버튼
        br = tk.Frame(f, bg=C["panel"])
        br.grid(row=4, column=0, sticky="ew", padx=8, pady=8)
        self.analyze_btn = tk.Button(
            br, text="🔍  Analysis", bg=C["grn"], fg="white",
            relief="flat", font=("Segoe UI", 10, "bold"), pady=8,
            state="disabled", command=self._analyze)
        self.analyze_btn.pack(side="left", fill="x", expand=True)

        self.print_btn = tk.Button(
            br, text="🖨️  Print", bg=C["gry"], fg=C["muted"],
            relief="flat", font=("Segoe UI", 10), pady=8,
            state="disabled", command=self._print)
        self.print_btn.pack(side="left", padx=(6, 0), ipadx=12)

        self._set_result("🏌️  동영상을 업로드한 후\nAnalysis 버튼을 눌러주세요.")

    # ════════════════════════════════════════════════════
    # 비디오 재생
    # ════════════════════════════════════════════════════
    def _draw_hint(self):
        self.canvas.delete("all")
        self.canvas.update_idletasks()
        w = self.canvas.winfo_width() or 460
        h = self.canvas.winfo_height() or 300
        self.canvas.create_text(
            w // 2, h // 2,
            text="📁  클릭하거나 Upload 버튼으로\n동영상을 불러오세요",
            fill=C["muted"], font=("Segoe UI", 12), justify="center",
        )

    def _upload(self):
        path = filedialog.askopenfilename(
            title="동영상 선택",
            filetypes=[
                ("동영상", "*.mp4 *.mov *.avi *.mkv *.wmv *.m4v *.webm"),
                ("모든 파일", "*.*"),
            ],
        )
        if path:
            self._load(path)

    def _load(self, path):
        self._stop()
        if self.cap:
            self.cap.release()

        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            messagebox.showerror("오류", f"동영상을 열 수 없습니다.\n{path}")
            return

        self.cap        = cap
        self.video_path = path
        self.total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1

        size_mb = os.path.getsize(path) / 1024 / 1024
        name    = os.path.basename(path)
        fps     = cap.get(cv2.CAP_PROP_FPS) or 30
        dur     = self.total_frames / fps
        self.file_lbl.config(
            text=f"{name}  |  {size_mb:.1f} MB  |  {dur:.1f}초  ▶ 클릭=재생/정지"
        )

        self.seek_bar.config(to=self.total_frames - 1)
        self.seek_bar.state(["!disabled"])
        self.analyze_btn.config(state="normal")

        # 첫 프레임 표시
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ret, frame = cap.read()
        if ret:
            self.after(50, self._draw_frame, frame)  # 50ms 후 (캔버스 렌더링 대기)

    def _draw_frame(self, frame):
        self._cur_frame = frame
        self.canvas.update_idletasks()
        cw = self.canvas.winfo_width()
        ch = self.canvas.winfo_height()
        if cw < 2 or ch < 2:
            return
        h, w = frame.shape[:2]
        scale = min(cw / w, ch / h)
        nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
        rgb = cv2.cvtColor(cv2.resize(frame, (nw, nh)), cv2.COLOR_BGR2RGB)
        img = ImageTk.PhotoImage(Image.fromarray(rgb))
        self.canvas.delete("all")
        self.canvas.create_image(cw // 2, ch // 2, image=img, anchor="center")
        self.canvas._img = img  # GC 방지

        # 시크바 업데이트 (재생 중일 때만)
        if self.playing and self.cap:
            pos = int(self.cap.get(cv2.CAP_PROP_POS_FRAMES))
            self.seek_var.set(pos)

    def _redraw_current(self):
        if hasattr(self, "_cur_frame") and self._cur_frame is not None:
            self._draw_frame(self._cur_frame)
        elif not self.cap:
            self._draw_hint()

    def _toggle_play(self, _=None):
        if not self.cap:
            self._upload()
            return
        if self.playing:
            self._stop()
        else:
            self._play()

    def _play(self):
        if not self.cap:
            return
        self.playing = True
        fps   = self.cap.get(cv2.CAP_PROP_FPS) or 30
        delay = max(1, int(1000 / (fps * self.speed)))  # ms
        self._schedule_frame(delay)

    def _schedule_frame(self, delay):
        if not self.playing or not self.cap:
            return
        ret, frame = self.cap.read()
        if not ret:
            # 끝에 도달 → 처음으로
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            self.playing = False
            return
        self._draw_frame(frame)
        fps   = self.cap.get(cv2.CAP_PROP_FPS) or 30
        delay = max(1, int(1000 / (fps * self.speed)))
        self._play_job = self.after(delay, self._schedule_frame, delay)

    def _stop(self):
        self.playing = False
        if self._play_job:
            self.after_cancel(self._play_job)
            self._play_job = None

    def _set_speed(self, s):
        self.speed = s
        for v, b in self.speed_btns.items():
            b.config(bg=C["blu"] if v == s else C["gry"])
        if self.playing:
            self._stop()
            self._play()

    def _on_seek(self, val):
        if self.cap:
            frame_no = int(float(val))
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, frame_no)
            ret, frame = self.cap.read()
            if ret:
                self._draw_frame(frame)

    def _clear(self):
        self._stop()
        if self.cap:
            self.cap.release()
            self.cap = None
        self.video_path = None
        self._cur_frame = None
        self.seek_var.set(0)
        self.seek_bar.state(["disabled"])
        self.file_lbl.config(text="동영상을 업로드해주세요")
        self.analyze_btn.config(state="disabled")
        self.print_btn.config(state="disabled")
        self._draw_hint()
        self._set_result("🏌️  동영상을 업로드한 후\nAnalysis 버튼을 눌러주세요.")

    # ════════════════════════════════════════════════════
    # 분석
    # ════════════════════════════════════════════════════
    def _set_result(self, text):
        self.result_box.config(state="normal")
        self.result_box.delete("1.0", "end")
        self.result_box.insert("end", text)
        self.result_box.config(state="disabled")

    def _set_status(self, msg, busy=False):
        self.status_lbl.config(text=msg)
        if busy:
            self.progress.grid()
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.grid_remove()

    def _analyze(self):
        api_key = self.api_var.get().strip()
        if not api_key:
            messagebox.showwarning("API Key 필요", "Gemini API Key를 입력해주세요.")
            return
        self.analyze_btn.config(state="disabled")
        self.print_btn.config(state="disabled")
        self._set_result("")
        self._set_status("준비 중...", busy=True)
        threading.Thread(target=self._run, args=(api_key,), daemon=True).start()

    def _run(self, api_key):
        try:
            genai.configure(api_key=api_key)
            size_mb = os.path.getsize(self.video_path) / 1024 / 1024
            ext  = os.path.splitext(self.video_path)[1].lower().lstrip(".")
            mime = MIME.get(ext, "video/mp4")

            if size_mb <= 18:
                self.after(0, self._set_status, "동영상 읽는 중...", True)
                with open(self.video_path, "rb") as f:
                    b64 = base64.b64encode(f.read()).decode()
                self.after(0, self._set_status, "Gemini 분석 중...", True)
                model    = genai.GenerativeModel("gemini-3-flash-preview")
                response = model.generate_content(
                    [{"mime_type": mime, "data": b64}, PROMPT]
                )
            else:
                self.after(0, self._set_status, f"업로드 중... ({size_mb:.0f} MB)", True)
                vfile = genai.upload_file(self.video_path)
                for _ in range(40):
                    vfile = genai.get_file(vfile.name)
                    if vfile.state.name == "ACTIVE":
                        break
                    self.after(0, self._set_status, f"파일 처리 중... ({vfile.state.name})", True)
                    time.sleep(3)
                self.after(0, self._set_status, "Gemini 분석 중...", True)
                model    = genai.GenerativeModel("gemini-3-flash-preview")
                response = model.generate_content([vfile, PROMPT])

            self.after(0, self._done, response.text)
        except Exception as e:
            self.after(0, self._error, str(e))

    def _done(self, text):
        self._set_status("")
        self._set_result(text)
        self.analyze_btn.config(state="normal")
        self.print_btn.config(state="normal")

    def _error(self, msg):
        self._set_status("")
        self._set_result(f"❌ 오류 발생\n\n{msg}")
        self.analyze_btn.config(state="normal")

    # ════════════════════════════════════════════════════
    # 프린트
    # ════════════════════════════════════════════════════
    def _print(self):
        text = self.result_box.get("1.0", "end").strip()
        if not text:
            return

        # **를 <b>로 변환, 줄바꿈 처리
        import re
        html_body = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        html_body = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html_body)
        html_body = html_body.replace("\n", "<br>")

        stamp = time.strftime("%Y-%m-%d %H:%M")
        fname = os.path.basename(self.video_path) if self.video_path else ""

        html = f"""<!DOCTYPE html>
<html lang="ko"><head>
<meta charset="UTF-8">
<title>AI 스윙 분석 결과</title>
<style>
  body  {{ font-family:'Malgun Gothic',sans-serif; max-width:780px;
           margin:36px auto; color:#111; line-height:1.9; }}
  h1    {{ color:#1565c0; border-bottom:2px solid #1565c0; padding-bottom:8px; }}
  .meta {{ color:#777; font-size:13px; margin-bottom:18px; }}
  .body {{ font-size:14px; }}
  strong{{ color:#1565c0; }}
  @media print {{
    body {{ margin:20px; }}
    a    {{ display:none; }}
  }}
</style>
</head><body>
<h1>⛳ AI 골프 스윙 분석 결과</h1>
<div class="meta">분석 일시: {stamp}　|　파일: {fname}</div>
<hr>
<div class="body">{html_body}</div>
</body></html>"""

        tmp = tempfile.NamedTemporaryFile(
            delete=False, suffix=".html", mode="w", encoding="utf-8"
        )
        tmp.write(html)
        tmp.close()

        # 브라우저로 열기 (Ctrl+P 로 프린트)
        import webbrowser
        webbrowser.open(f"file:///{tmp.name.replace(os.sep, '/')}")

    # ════════════════════════════════════════════════════
    def _on_close(self):
        self._stop()
        if self.cap:
            self.cap.release()
        self.destroy()


if __name__ == "__main__":
    app = App()
    app.mainloop()
