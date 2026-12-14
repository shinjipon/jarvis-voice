import anthropic
import pyttsx3
import sounddevice as sd
import soundfile as sf
import speech_recognition as sr
import numpy as np
import winsound
import queue
import urllib.request
import json
import tkinter as tk
import threading
import time
import math
import os
import tempfile
import urllib.parse
import pythoncom
import socket
_orig_getaddrinfo = socket.getaddrinfo
def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    return _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)
socket.getaddrinfo = _ipv4_getaddrinfo


SAMPLE_RATE = 48000
DEVICE = 15
VOLUME_THRESHOLD = 1200
WAKE_WORDS = ("ジャービス", "ジャーヴィス", "経営者", "動物", "山岸", "エアビス")
WAV_PATH = os.path.join(tempfile.gettempdir(), "jarvis_voice.wav")

ui = {"state": "起動中", "heard": "", "reply": "", "done": False, "log": []}

# 聞き取りで化けやすい固有名詞の言い換え辞書（修正第1号）
# 左＝聞き取られがちな形、右＝正しい形。新しい化け方を見つけたらここに足す。
NAME_FIXES = {
    "真人": "正人", "まさと": "正人", "マサト": "正人",
    "雅人": "正人", "政人": "正人",
    "真司": "シンジ", "慎司": "シンジ", "新次": "シンジ", "しんじ": "シンジ",
    "シンジさん": "シンジ",
    "じゃーびす": "ジャービス", "ジャビス": "ジャービス",
    # 2026-12-14実測の化け方（修正第3号）：呼びかけが「ジャズ」「ジャーバス」に化けて反応しなかった
    "ジャーバス": "ジャービス", "ジャー バス": "ジャービス",
    "ジャズ": "ジャービス", "ジャビ": "ジャービス",
}

import re
# 「ジャービス」に聞こえる音の並びをまとめて本名に寄せる（修正第6号）
# 辞書で追いかける方式では新しい化け方に追いつかないため、音のパターンで拾う
JARVIS_PATTERN = re.compile(r"ジャ[ー]?[ヴビバ][ィァ]?[スズ]|ジャビ|ジャズ")

def fix_names(text):
    for wrong, right in NAME_FIXES.items():
        text = text.replace(wrong, right)
    return JARVIS_PATTERN.sub("ジャービス", text)

def add_log(who, text):
    # 吹き出し表示用。画面への反映は tick() が拾って行う（別スレッドから直接触らない）
    if text:
        ui["log"].append((who, text))

SPEAKER_ID = 13

def speak(text):
    ui["state"] = "お話し中"
    try:
        q_url = "http://127.0.0.1:50021/audio_query?speaker=" + str(SPEAKER_ID) + "&text=" + urllib.parse.quote(text)
        req = urllib.request.Request(q_url, method="POST")
        with urllib.request.urlopen(req, timeout=15) as res:
            query_json = res.read()
        req2 = urllib.request.Request(
            "http://127.0.0.1:50021/synthesis?speaker=" + str(SPEAKER_ID),
            data=query_json,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req2, timeout=30) as res:
            wav = res.read()
        with open(WAV_PATH, "wb") as f:
            f.write(wav)
        data, sr_out = sf.read(WAV_PATH, dtype="float32")
        peak = abs(data).max()
        if peak > 0:
            sf.write(WAV_PATH, data * (0.98 / peak), sr_out, subtype="PCM_16")
        winsound.PlaySound(WAV_PATH, winsound.SND_FILENAME)
    except Exception as e:
        print("読み上げに失敗:", e)

def recognize(rec):
    try:
        # 前後の無音を切り取る（修正第6号）：単体の短い呼びかけが無音に埋もれて認識されない対策
        mono = rec[:, 0]
        peak0 = abs(mono).max()
        if peak0 > 0:
            step = 4800
            loud = [i for i in range(0, len(mono), step)
                    if abs(mono[i:i + step]).max() >= peak0 * 0.1]
            if loud:
                start = max(0, loud[0] - step)
                end = min(len(rec), loud[-1] + step * 2)
                rec = rec[start:end]
        peak = abs(rec).max()
        if peak > 0:
            rec = (rec * (30000 / peak)).astype("int16")
        sf.write(WAV_PATH, rec[:, :1], SAMPLE_RATE)
        r = sr.Recognizer()
        with sr.AudioFile(WAV_PATH) as source:
            audio = r.record(source)
        result = r.recognize_google(audio, language="ja-JP", show_all=True)
        if not result:
            return ""
        alts = [a["transcript"] for a in result.get("alternative", []) if a.get("transcript")]
        if not alts:
            return ""
        # 候補の中に呼びかけ・固有名詞らしい形があれば、それを優先する
        keys = list(WAKE_WORDS) + list(NAME_FIXES.keys()) + ["正人", "シンジ", "ジャービス"]
        for a in alts:
            if any(k in a for k in keys) or JARVIS_PATTERN.search(a.replace(" ", "")):
                return fix_names(a)
        return fix_names(alts[0])
    except Exception:
        return ""


def weather_text(code):
    table = {0: "晴れ", 1: "ほぼ晴れ", 2: "晴れ時々曇り", 3: "曇り", 45: "霧", 48: "霧", 51: "霧雨", 53: "霧雨", 55: "霧雨", 61: "弱い雨", 63: "雨", 65: "強い雨", 71: "雪", 73: "雪", 75: "雪", 80: "にわか雨", 81: "にわか雨", 82: "激しいにわか雨", 95: "雷雨", 96: "雷雨", 99: "雷雨"}
    return table.get(code, "不明")

""
def get_weather():
    url = ("https://api.open-meteo.com/v1/forecast?latitude=34.87&longitude=138.26"
           "&current=temperature_2m,weather_code,wind_speed_10m"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
           "&timezone=Asia%2FTokyo&forecast_days=7")
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=15) as res:
                data = json.load(res)
            cur = data["current"]
            daily = data["daily"]
            lines = []
            lines.append("現在：" + weather_text(cur["weather_code"]) + "、" + str(round(cur["temperature_2m"])) + "度、風速" + str(round(cur["wind_speed_10m"])) + "m/s")
            wd = "月火水木金土日"
            for i in range(len(daily["time"])):
                tm = time.strptime(daily["time"][i], "%Y-%m-%d")
                label = str(tm.tm_mon) + "/" + str(tm.tm_mday) + "(" + wd[tm.tm_wday] + ")"
                lines.append(label + " " + weather_text(daily["weather_code"][i]) + " 最高" + str(round(daily["temperature_2m_max"][i])) + "度 最低" + str(round(daily["temperature_2m_min"][i])) + "度 降水確率最大" + str(daily["precipitation_probability_max"][i]) + "%")
            return "藤枝の天気：" + "／".join(lines)
        except Exception as e:
            print("天気の取得に失敗:", e)
            time.sleep(1)
    return ""

messages = [
    {"role": "system", "content": "あなたは音声アシスタント「ジャービス」です。日本語で、丁寧に、2〜3文で短く答えてください。音声で読み上げられるので、記号や箇条書きは使わないでください。質問に参考データが付いている場合は、そのデータをもとに答えてください。"},
]

from anthropic import Anthropic
client = Anthropic()

SYSTEM_PROMPT = "あなたは音声アシスタント「ジャービス」です。話し相手の名前はシンジです。「正人」はシンジの相棒であるAIの名前です。日本語で、丁寧に短く答えてください。音声で読み上げられるので、記号や箇条書きは使わないでください。質問に参考データが付いている場合は、そのデータをもとに答えてください。ただし天気の1週間予報を聞かれたときは、1日分を1文にして7日分答えてください。"
messages = []

def chat(user):
    ui["heard"] = user
    add_log("あなた", user)
    ui["state"] = "考え中"
    if user == "exit" or (len(user) <= 8 and ("終了" in user or "おわり" in user or "バイバイ" in user)):
        speak("かしこまりました")
        return False
    send = user
    if "天気" in user or "気温" in user or "傘" in user:
        w = get_weather()
        if w:
            send = user + "（参考データ：" + w + "）"
            if "週間" in user:
                send += "（1週間分を1日ずつ、曜日と天気と最高気温と最低気温だけを短く答えてください）"
    messages.append({"role": "user", "content": send})
    reply = client.messages.create(
        model="claude-haiku-5-5",
        max_tokens=800,
        system=SYSTEM_PROMPT,
        messages=messages,
    )
    text = "".join(b.text for b in reply.content if b.type == "text")
    messages.append({"role": "assistant", "content": text})
    print("ジャービス:", text)
    ui["reply"] = text
    add_log("ジャービス", text)
    speak(text)
    return True

def find_mic():
    for i, d in enumerate(sd.query_devices()):
        api = sd.query_hostapis(d["hostapi"])["name"]
        if "USB Microphone" in d["name"] and d["max_input_channels"] > 0 and "WASAPI" in api:
            return i
    return None

def callback(indata, frames, time_info, status):
    q.put(indata.copy())
    ui["level"] = int(abs(indata).max())

def get_segment():
    pre = []
    while True:
        block = q.get()
        if abs(block).max() >= VOLUME_THRESHOLD:
            seg = pre + [block]
            silent = 0
            while silent < 8:
                b = q.get()
                seg.append(b)
                if abs(b).max() < VOLUME_THRESHOLD:
                    silent += 1
                else:
                    silent = 0
            return np.concatenate(seg)
        pre.append(block)
        if len(pre) > 5:
            pre.pop(0)

q = queue.Queue()

def drain():
    while not q.empty():
        try:
            q.get_nowait()
        except queue.Empty:
            break

def run_jarvis():
    pythoncom.CoInitialize()

    stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=2, dtype="int16", device=find_mic(), blocksize=4800, callback=callback)
    stream.start()
    print("ジャービス待機中...「ジャービス」と呼びかけてください")
    speak("ジャービス、待機中です")
    drain()
    while True:
        ui["state"] = "待機中"
        seg = get_segment()
        text = recognize(seg)
        if not text:
            print("（聞き取り失敗：声は届いたが言葉にできなかった）")
            continue
        print("（聞き取り）", text)
        hit = ""
        for w in WAKE_WORDS:
            if w in text:
                hit = w
                break
        if not hit:
            continue
        rest = text.split(hit, 1)[1].strip("、。 ")
        winsound.Beep(1200, 120)
        if rest:
            if not chat(rest):
                break
        else:
            speak("はい、なんでしょう")
            drain()
            ui["state"] = "聞き取り中"
            seg = get_segment()
            user = recognize(seg)
            print("あなた:", user)
            if user:
                if not chat(user):
                    break
        drain()
    stream.stop()
    stream.close()
    ui["state"] = "終了しました"
    ui["done"] = True
    print("ジャービスを終了しました")

COLORS = {"待機中": "#2e86ff", "聞き取り中": "#2eff8a", "考え中": "#ffb02e", "お話し中": "#2ed9ff", "起動中": "#2e86ff", "終了しました": "#888888"}
SPEEDS = {"待機中": 1.2, "聞き取り中": 3.0, "考え中": 5.0, "お話し中": 4.0, "起動中": 1.2, "終了しました": 0.5}
AMPS = {"待機中": 4, "聞き取り中": 7, "考え中": 5, "お話し中": 10, "起動中": 4, "終了しました": 2}
ROTS = {"待機中": 6, "聞き取り中": 14, "考え中": 26, "お話し中": 18, "起動中": 6, "終了しました": 2}
RING_TEXT = "J.A.R.V.I.S · SYSTEM ONLINE · "

root = tk.Tk()
root.title("ジャービス")
root.geometry("800x930")
root.configure(bg="#04070d")
root.resizable(False, False)

# 表示フォント：丸ゴシック（M PLUS Rounded 1c）が入っていればそれを使い、無ければ游ゴシックUI
import tkinter.font as tkfont
_families = set(tkfont.families(root))
UI_FONT = "M PLUS Rounded 1c" if "M PLUS Rounded 1c" in _families else "Yu Gothic UI"

canvas = tk.Canvas(root, width=780, height=470, bg="#04070d", highlightthickness=0)
canvas.pack(pady=8)

status_label = tk.Label(root, text="起動中", font=(UI_FONT, 24, "bold"), bg="#04070d", fg="#2e86ff")
status_label.pack()

# 会話ログ（吹き出し形式）：あなた＝右寄せ・青、ジャービス＝左寄せ・濃紺
chat_log = tk.Text(root, width=78, height=12, font=(UI_FONT, 13),
                   bg="#071120", fg="#e8f4ff", wrap="word",
                   relief="flat", padx=10, pady=8, state="disabled")
chat_log.pack(pady=6)
chat_log.tag_configure("you", justify="right", foreground="#d6ecff",
                       background="#14406b", spacing1=6, spacing3=6,
                       lmargin1=180, lmargin2=180, rmargin=8)
chat_log.tag_configure("jarvis", justify="left", foreground="#e8f4ff",
                       background="#0f3a5c", spacing1=6, spacing3=6,
                       lmargin1=8, lmargin2=8, rmargin=180)
chat_log.tag_configure("name_you", justify="right", foreground="#7fb6e8",
                       font=(UI_FONT, 10), rmargin=8)
chat_log.tag_configure("name_jarvis", justify="left", foreground="#7fb6e8",
                       font=(UI_FONT, 10), lmargin1=8)

def show_log(who, text):
    chat_log.config(state="normal")
    if who == "あなた":
        chat_log.insert("end", who + "\n", "name_you")
        chat_log.insert("end", " " + text + " \n", "you")
    else:
        chat_log.insert("end", who + "\n", "name_jarvis")
        chat_log.insert("end", " " + text + " \n", "jarvis")
    chat_log.config(state="disabled")
    chat_log.see("end")

closing = {"flag": False}
hist = {"wave": []}

def tick():
    state = ui["state"]
    color = COLORS.get(state, "#2e86ff")
    t = time.time()
    rot = t * ROTS.get(state, 6)
    pulse = math.sin(t * SPEEDS.get(state, 1.2)) * AMPS.get(state, 4)
    level = ui.get("level", 0)
    cx, cy = 390, 235
    canvas.delete("all")
    for gx in range(19, 780, 38):
        for gy in range(19, 470, 38):
            canvas.create_oval(gx, gy, gx + 1, gy + 1, fill="#0a1a29", outline="")
    canvas.create_rectangle(3, 3, 777, 467, outline="#0f3a5c")
    canvas.create_rectangle(8, 8, 772, 462, outline="#0a2438")
    for (bx, by, dx, dy) in [(6, 6, 1, 1), (774, 6, -1, 1), (6, 464, 1, -1), (774, 464, -1, -1)]:
        canvas.create_line(bx, by, bx + 22 * dx, by, fill="#3fa7d6", width=1)
        canvas.create_line(bx, by, bx, by + 22 * dy, fill="#3fa7d6", width=1)
    canvas.create_text(cx, 22, text="J . A . R . V . I . S", fill="#e8c832", font=(UI_FONT, 13, "bold"))
    canvas.create_line(cx - 205, cy, cx + 205, cy, fill="#0d2c44")
    canvas.create_line(cx, cy - 205, cx, cy + 205, fill="#0d2c44")
    for i in range(120):
        a = math.radians(i * 3 + rot * 0.5)
        r1 = 188
        r2 = 202 if i % 10 == 0 else (196 if i % 5 == 0 else 192)
        c = "#3fa7d6" if i % 10 == 0 else "#1e4d6e"
        canvas.create_line(cx + r1 * math.cos(a), cy + r1 * math.sin(a), cx + r2 * math.cos(a), cy + r2 * math.sin(a), fill=c, width=1)
    for deg in range(0, 360, 30):
        if deg == 270:
            continue
        a = math.radians(deg)
        canvas.create_text(cx + 214 * math.cos(a), cy + 214 * math.sin(a), text=str(deg), fill="#1e6d8f", font=("Consolas", 7))
    canvas.create_arc(cx - 180, cy - 180, cx + 180, cy + 180, start=rot * 1.5, extent=28, style="pieslice", fill=color, stipple="gray25", outline="")
    canvas.create_arc(cx - 180, cy - 180, cx + 180, cy + 180, start=rot, extent=100, style="arc", outline=color, width=1)
    canvas.create_arc(cx - 180, cy - 180, cx + 180, cy + 180, start=rot + 180, extent=60, style="arc", outline=color, width=1)
    for i in range(60):
        canvas.create_arc(cx - 166, cy - 166, cx + 166, cy + 166, start=i * 6 - rot * 0.8, extent=2.5, style="arc", outline="#14507a", width=2)
    for i in range(48):
        canvas.create_arc(cx - 154, cy - 154, cx + 154, cy + 154, start=i * 7.5 + 2 - rot * 0.6, extent=4, style="arc", outline="#1e6d8f", width=1)
    canvas.create_oval(cx - 140, cy - 140, cx + 140, cy + 140, outline="#0f3a5c", width=1)
    canvas.create_arc(cx - 140, cy - 140, cx + 140, cy + 140, start=rot * 2, extent=40, style="arc", outline="#2ed9ff", width=2)
    for i in range(36):
        canvas.create_arc(cx - 128, cy - 128, cx + 128, cy + 128, start=i * 10 + rot * 1.2, extent=4, style="arc", outline="#0f4a6e", width=1)
    n = len(RING_TEXT)
    for i, ch in enumerate(RING_TEXT):
        a = math.radians(i * 360 / n + rot * 0.4)
        canvas.create_text(cx + 112 * math.cos(a), cy + 112 * math.sin(a), text=ch, fill="#3fa7d6", font=("Consolas", 8, "bold"))
    rc = 72 + pulse
    canvas.create_oval(cx - rc - 8, cy - rc - 8, cx + rc + 8, cy + rc + 8, outline=color, width=1)
    canvas.create_oval(cx - rc, cy - rc, cx + rc, cy + rc, fill="#0a2a44", outline=color, width=1)
    shades = ["#7fd4ff", "#bfe9ff", "#3fa7d6", "#1e6d8f"]
    for i in range(900):
        ang = i * 2.39996 + t * 0.15 * (1 if i % 2 == 0 else -1)
        rad = rc * 0.92 * math.sqrt((i * 0.6180339887) % 1) * (0.96 + 0.04 * math.sin(t * 1.2 + i * 0.7))
        px = cx + rad * math.cos(ang)
        py = cy + rad * math.sin(ang)
        tw = math.sin(t * 2 + i * 1.7)
        if i % 25 == 0:
            canvas.create_oval(px - 1, py - 1, px + 1, py + 1, fill="#bfe9ff", outline="")
        elif tw > -0.6:
            canvas.create_oval(px - 0.5, py - 0.5, px + 0.5, py + 0.5, fill=shades[i % 4] if tw > 0.3 else "#14507a", outline="")
    core = rc * 0.32
    canvas.create_oval(cx - core, cy - core, cx + core, cy + core, fill=color, outline="")
    canvas.create_text(cx, cy, text="J", font=(UI_FONT, 28, "bold"), fill="#04070d")
    canvas.create_rectangle(14, 90, 186, 380, outline="#14507a")
    canvas.create_text(24, 104, anchor="w", text="STATUS", fill="#3fa7d6", font=("Consolas", 10, "bold"))
    canvas.create_text(24, 128, anchor="w", text="TIME", fill="#1e6d8f", font=("Consolas", 9))
    canvas.create_text(24, 150, anchor="w", text=time.strftime("%H:%M:%S"), fill="#bfe6ff", font=("Consolas", 18, "bold"))
    lt = time.localtime()
    canvas.create_text(24, 178, anchor="w", text=time.strftime("%Y/%m/%d") + " (" + "月火水木金土日"[lt.tm_wday] + ")", fill="#9fc3e8", font=("Consolas", 11))
    canvas.create_text(24, 214, anchor="w", text="MODE", fill="#1e6d8f", font=("Consolas", 9))
    canvas.create_text(24, 234, anchor="w", text=state, fill=color, font=(UI_FONT, 13, "bold"))
    canvas.create_text(24, 268, anchor="w", text="MIC LEVEL", fill="#1e6d8f", font=("Consolas", 9))
    canvas.create_rectangle(24, 284, 176, 298, outline="#14507a")
    lw = min(150, level / 32767 * 150)
    if lw > 1:
        canvas.create_rectangle(25, 285, 25 + lw, 297, fill="#2eff8a" if level < 20000 else "#ff5a5a", outline="")
    blink = int(t * 1.5) % 2 == 0
    canvas.create_oval(24, 330, 34, 340, fill="#2eff8a" if blink else "#0f3a2c", outline="")
    canvas.create_text(44, 335, anchor="w", text="LINK", fill="#9fc3e8", font=("Consolas", 10))
    canvas.create_text(24, 362, anchor="w", text="34.87N 138.26E", fill="#1e6d8f", font=("Consolas", 8))
    canvas.create_rectangle(594, 90, 766, 380, outline="#14507a")
    canvas.create_text(604, 104, anchor="w", text="AUDIO", fill="#3fa7d6", font=("Consolas", 10, "bold"))
    for i in range(10):
        bx = 606 + i * 16
        h = 6 + (level / 32767) * 64 * (0.5 + 0.5 * math.sin(t * 3 + i * 1.1)) + 3 * math.sin(t * 2 + i * 1.3)
        h = max(3, min(78, h))
        canvas.create_rectangle(bx, 208 - h, bx + 11, 208, fill="#ff5a5a" if h > 62 else "#2ed9ff", outline="")
    canvas.create_rectangle(604, 226, 756, 296, outline="#14507a")
    w = hist["wave"]
    w.append(level)
    while len(w) > 46:
        w.pop(0)
    if len(w) > 1:
        pts = []
        for i, v in enumerate(w):
            pts.append(606 + i * 3.3)
            pts.append(292 - min(62, v / 32767 * 62))
        canvas.create_line(pts, fill="#2e86ff", width=1)
    cpu = int(max(5, min(97, 48 + 30 * math.sin(t * 0.6) + 10 * math.sin(t * 1.7))))
    mem = int(max(5, min(97, 55 + 20 * math.sin(t * 0.23 + 2))))
    canvas.create_text(604, 322, anchor="w", text="CPU " + str(cpu) + "%", fill="#9fc3e8", font=("Consolas", 10))
    canvas.create_rectangle(660, 316, 756, 326, outline="#14507a")
    canvas.create_rectangle(661, 317, 661 + cpu * 0.94, 325, fill="#2e86ff", outline="")
    canvas.create_text(604, 348, anchor="w", text="MEM " + str(mem) + "%", fill="#9fc3e8", font=("Consolas", 10))
    canvas.create_rectangle(660, 342, 756, 352, outline="#14507a")
    canvas.create_rectangle(661, 343, 661 + mem * 0.94, 351, fill="#2e86ff", outline="")
    canvas.create_text(604, 368, anchor="w", text="VOICE: AOYAMA RYUSEI", fill="#1e6d8f", font=("Consolas", 8))
    status_label.config(text=state, fg=color)
    while ui["log"]:
        who, text = ui["log"].pop(0)
        show_log(who, text)
    if ui["done"] and not closing["flag"]:
        closing["flag"] = True
        root.after(1800, root.destroy)
    root.after(50, tick)

def on_close():
    os._exit(0)

root.protocol("WM_DELETE_WINDOW", on_close)
threading.Thread(target=run_jarvis, daemon=True).start()
tick()
root.mainloop()
