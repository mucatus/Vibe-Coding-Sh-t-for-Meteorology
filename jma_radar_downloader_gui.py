"""
JMA Polar-Coordinates Radar (N5 / N6) Downloader  -  GUI 版
数据源 : https://pawr.nict.go.jp/jmadata/JMA-PolarCoordsRadar/
文件频率: 每 10 分钟一个时间戳
注  意 : 服务器仅保留最近约 60 天的数据
"""
import os
import datetime
import threading
import queue
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import requests
import urllib3
from concurrent.futures import ThreadPoolExecutor, as_completed

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BASE_URL     = 'https://pawr.nict.go.jp/jmadata/JMA-PolarCoordsRadar'
INTERVAL_MIN = 10     # JMA 原始频率 = 10 分钟
MAX_WORKERS  = 5      # 并发线程数
TIMEOUT      = 60


# ---------------------------- 下载核心 ----------------------------
def download_one(dt, dtype, save_dir, log_q):
    ts    = dt.strftime('%Y%m%d%H%M%S')
    fname = f'Z__C_RJTD_{ts}_RDR_JMAGPV_{dtype}_grib2.tar'
    url   = f'{BASE_URL}/{dt:%Y/%m/%d}/{fname}'

    out_dir  = os.path.join(save_dir, dt.strftime('%Y%m%d'), dtype)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, fname)

    if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
        log_q.put(('skip', f'[SKIP] {fname}'))
        return

    try:
        with requests.get(url, stream=True, timeout=TIMEOUT, verify=False) as r:
            r.raise_for_status()
            with open(out_path, 'wb') as f:
                for chunk in r.iter_content(1024 * 1024):
                    if chunk:
                        f.write(chunk)
        mb = os.path.getsize(out_path) / 1024 / 1024
        log_q.put(('ok', f'[OK]   {fname}  ({mb:.1f} MB)'))
    except Exception as e:
        if os.path.exists(out_path):
            os.remove(out_path)
        log_q.put(('fail', f'[FAIL] {fname}  ->  {e}'))


def run_download(t0, t1, types, save_dir, log_q, done_cb):
    step = datetime.timedelta(minutes=INTERVAL_MIN)
    tasks, t = [], t0
    while t <= t1:
        for d in types:
            tasks.append((t, d))
        t += step

    log_q.put(('info', f'共 {len(tasks)} 个文件待下载  (线程 {MAX_WORKERS})\n'))

    try:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            futs = [ex.submit(download_one, t, d, save_dir, log_q) for t, d in tasks]
            for _ in as_completed(futs):
                pass
    except Exception as e:
        log_q.put(('fail', f'[ERROR] {e}'))
    finally:
        done_cb()


# ---------------------------- GUI ----------------------------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('JMA Radar Downloader  (N5 / N6)')
        self.geometry('720x520')
        self.minsize(640, 460)

        self.log_q  = queue.Queue()
        self.worker = None

        self._build_ui()
        self.after(100, self._drain_log)

    def _build_ui(self):
        pad = {'padx': 8, 'pady': 4}

        frm = ttk.LabelFrame(self, text='下载参数')
        frm.pack(fill='x', padx=10, pady=8)

        # Start time
        ttk.Label(frm, text='开始时间:').grid(row=0, column=0, sticky='e', **pad)
        self.start_var = tk.StringVar(value='2026/03/01 00:00:00')
        ttk.Entry(frm, textvariable=self.start_var, width=26).grid(row=0, column=1, sticky='w', **pad)
        ttk.Label(frm, text='格式  YYYY/MM/DD HH:MM:SS', foreground='#888').grid(row=0, column=2, sticky='w')

        # End time
        ttk.Label(frm, text='结束时间:').grid(row=1, column=0, sticky='e', **pad)
        self.end_var = tk.StringVar(value='2026/03/01 01:00:00')
        ttk.Entry(frm, textvariable=self.end_var, width=26).grid(row=1, column=1, sticky='w', **pad)
        ttk.Label(frm, text='(含, 步长 10 分钟)', foreground='#888').grid(row=1, column=2, sticky='w')

        # Save folder
        ttk.Label(frm, text='保存目录:').grid(row=2, column=0, sticky='e', **pad)
        self.dir_var = tk.StringVar(value=os.path.expanduser(r'~\Downloads\JMA_Radar'))
        ttk.Entry(frm, textvariable=self.dir_var, width=50).grid(row=2, column=1, sticky='we', **pad)
        ttk.Button(frm, text='选择...', command=self._pick_dir).grid(row=2, column=2, sticky='w', **pad)

        # Data type checkboxes
        ttk.Label(frm, text='数据类型:').grid(row=3, column=0, sticky='e', **pad)
        type_box = ttk.Frame(frm)
        type_box.grid(row=3, column=1, sticky='w', **pad)
        self.n5_var = tk.BooleanVar(value=True)
        self.n6_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(type_box, text='N5', variable=self.n5_var).pack(side='left', padx=4)
        ttk.Checkbutton(type_box, text='N6', variable=self.n6_var).pack(side='left', padx=4)

        frm.columnconfigure(1, weight=1)

        # Buttons
        btn_box = ttk.Frame(self)
        btn_box.pack(fill='x', padx=10)
        self.start_btn = ttk.Button(btn_box, text='开始下载', command=self._start)
        self.start_btn.pack(side='left', padx=4, pady=4)
        ttk.Button(btn_box, text='清空日志', command=self._clear_log).pack(side='left', padx=4)
        self.status_var = tk.StringVar(value='就绪')
        ttk.Label(btn_box, textvariable=self.status_var, foreground='#0066cc')\
            .pack(side='right', padx=8)

        # Log area
        log_frame = ttk.LabelFrame(self, text='日志')
        log_frame.pack(fill='both', expand=True, padx=10, pady=8)

        self.log = tk.Text(log_frame, height=14, wrap='none',
                           font=('Consolas', 9), background='#1e1e1e',
                           foreground='#e6e6e6', insertbackground='white')
        self.log.pack(side='left', fill='both', expand=True)
        sb = ttk.Scrollbar(log_frame, command=self.log.yview)
        sb.pack(side='right', fill='y')
        self.log.configure(yscrollcommand=sb.set)

        self.log.tag_config('ok',   foreground='#8fe38f')
        self.log.tag_config('skip', foreground='#c0c0c0')
        self.log.tag_config('fail', foreground='#ff8080')
        self.log.tag_config('info', foreground='#66ccff')

    # ---------- UI callbacks ----------
    def _pick_dir(self):
        d = filedialog.askdirectory(initialdir=self.dir_var.get() or os.path.expanduser('~'))
        if d:
            self.dir_var.set(d)

    def _clear_log(self):
        self.log.delete('1.0', 'end')

    def _start(self):
        if self.worker and self.worker.is_alive():
            return
        try:
            t0 = datetime.datetime.strptime(self.start_var.get().strip(), '%Y/%m/%d %H:%M:%S')
            t1 = datetime.datetime.strptime(self.end_var.get().strip(),   '%Y/%m/%d %H:%M:%S')
        except ValueError:
            messagebox.showerror('时间格式错误', '请使用格式  YYYY/MM/DD HH:MM:SS')
            return
        if t1 < t0:
            messagebox.showerror('时间错误', '结束时间必须晚于开始时间')
            return

        types = []
        if self.n5_var.get(): types.append('N5')
        if self.n6_var.get(): types.append('N6')
        if not types:
            messagebox.showerror('类型错误', '请至少选择 N5 或 N6')
            return

        save_dir = self.dir_var.get().strip()
        if not save_dir:
            messagebox.showerror('路径错误', '请选择保存目录')
            return
        os.makedirs(save_dir, exist_ok=True)

        self._clear_log()
        self.status_var.set('下载中...')
        self.start_btn.config(state='disabled')

        self.worker = threading.Thread(
            target=run_download,
            args=(t0, t1, types, save_dir, self.log_q, self._on_done),
            daemon=True,
        )
        self.worker.start()

    def _on_done(self):
        self.log_q.put(('info', '\n============= 全部任务结束 ============='))
        # 切回主线程启用按钮
        self.after(0, lambda: (self.start_btn.config(state='normal'),
                               self.status_var.set('完成')))

    def _drain_log(self):
        while True:
            try:
                tag, msg = self.log_q.get_nowait()
            except queue.Empty:
                break
            self.log.insert('end', msg + '\n', tag)
            self.log.see('end')
        self.after(100, self._drain_log)


if __name__ == '__main__':
    App().mainloop()
