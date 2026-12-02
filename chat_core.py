"""通用 AI 對話助手的核心邏輯（不依賴 Streamlit，方便測試）：
讀檔（PDF / Word / Excel / PowerPoint / CSV / 文字 / 圖片）、資料檢索、Groq 呼叫、語音。"""
import base64
import csv
import io
import re

DEFAULT_MODELS = ["openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"]
VISION_DEFAULT = "meta-llama/llama-4-scout-17b-16e-instruct"
VISION_HINTS = ("scout", "maverick", "vision", "llama-4", "llava", "pixtral", "-vl")

IMG_EXT = {"png", "jpg", "jpeg", "webp", "gif", "bmp"}
MAX_STORE_CHARS = 600_000        # 單一檔案最多保留的文字量
MAX_IMAGES = 4                   # 每次最多送給視覺模型的圖片數

DEFAULT_PROMPT = """你是一位友善、博學、細心的 AI 助手。使用繁體中文（台灣用語），像朋友一樣自然對話，回答清楚、有條理，需要時舉例說明。
我可能會附上文件、表格、程式碼或圖片：請認真閱讀，回答時指出依據來自哪個檔案（以及頁碼或段落）；資料裡沒寫的內容要誠實說「資料中沒有」，不要編造。與附件無關的一般問題，可以直接用你的知識回答。不確定的事就說不確定。"""


def is_vision_model(name):
    return any(h in name.lower() for h in VISION_HINTS)


# ───────── 讀檔 ─────────
def decode_bytes(data):
    for enc in ("utf-8-sig", "utf-8", "cp950", "big5", "utf-16"):
        try: return data.decode(enc)
        except Exception: pass
    return data.decode("latin-1", errors="replace")


def _result(kind, segments=None, images=None, note=""):
    segments = [(lab, t[:MAX_STORE_CHARS]) for lab, t in (segments or []) if t and t.strip()]
    return {"kind": kind, "segments": segments, "images": images or [], "note": note,
            "chars": sum(len(t) for _, t in segments)}


def read_pdf(data):
    import pdfplumber
    segs, pages = [], 0
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = len(pdf.pages)
        for i, p in enumerate(pdf.pages, 1):
            segs.append((f"第 {i} 頁", p.extract_text() or ""))
        if sum(len(t.strip()) for _, t in segs) < 30:        # 掃描型 PDF：轉成圖片交給視覺模型
            imgs = []
            for p in pdf.pages[:MAX_IMAGES]:
                buf = io.BytesIO(); p.to_image(resolution=110).original.convert("RGB").save(buf, "JPEG", quality=85)
                imgs.append(buf.getvalue())
            return _result("pdf", [], imgs, f"沒有可擷取的文字（掃描檔？），已把前 {len(imgs)} 頁轉成圖片，需要視覺模型才讀得懂。")
    return _result("pdf", segs, note=f"{pages} 頁")


def read_docx(data):
    from docx import Document
    doc = Document(io.BytesIO(data))
    paras = [p.text for p in doc.paragraphs if p.text.strip()]
    segs = [("內文", "\n".join(paras))]
    for n, t in enumerate(doc.tables, 1):
        rows = [" | ".join(c.text.strip().replace("\n", " ") for c in r.cells) for r in t.rows]
        segs.append((f"表格 {n}", "\n".join(rows)))
    return _result("docx", segs)


def read_xlsx(data, max_rows=300, max_cols=30):
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    segs, cut = [], False
    for ws in wb.worksheets:
        lines = []
        for r, row in enumerate(ws.iter_rows(values_only=True), 1):
            if r > max_rows: cut = True; break
            cells = ["" if v is None else str(v) for v in row[:max_cols]]
            if any(cells): lines.append("\t".join(cells))
        segs.append((f"工作表「{ws.title}」", "\n".join(lines)))
    return _result("xlsx", segs, note=f"每個工作表只讀前 {max_rows} 列" if cut else "")


def read_pptx(data):
    from pptx import Presentation
    segs = []
    for i, s in enumerate(Presentation(io.BytesIO(data)).slides, 1):
        texts = [sh.text_frame.text for sh in s.shapes if getattr(sh, "has_text_frame", False) and sh.text_frame.text.strip()]
        segs.append((f"投影片 {i}", "\n".join(texts)))
    return _result("pptx", segs)


def read_csv(data, delim=",", max_rows=300):
    text = decode_bytes(data)
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    body = "\n".join(delim.join(r) for r in rows[:max_rows + 1])
    return _result("csv", [("表格", body)], note=f"共 {len(rows)} 列，只讀前 {max_rows} 列" if len(rows) > max_rows + 1 else f"共 {len(rows)} 列")


def read_text(data):
    text = decode_bytes(data)
    if "\x00" in text[:2000] or sum(c.isprintable() or c in "\n\r\t" for c in text[:2000]) < 0.9 * max(1, len(text[:2000])):
        return _result("binary", note="無法辨識的二進位格式，沒有讀取")
    return _result("text", [("內容", text)])


def read_file(name, data):
    """依副檔名讀取任何檔案。回傳 {kind, segments[(標籤, 文字)], images[bytes], note, chars}。讀取失敗不會丟例外。"""
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    try:
        if ext in IMG_EXT: return _result("image", images=[data])
        if ext == "pdf": return read_pdf(data)
        if ext == "docx": return read_docx(data)
        if ext in ("xlsx", "xlsm"): return read_xlsx(data)
        if ext == "pptx": return read_pptx(data)
        if ext == "csv": return read_csv(data)
        if ext == "tsv": return read_csv(data, "\t")
        if ext in ("doc", "xls", "ppt"): return _result("binary", note=f"舊版 .{ext} 格式不支援，請另存成 .{ext}x")
        return read_text(data)
    except Exception as e:
        return _result("error", note=f"讀取失敗：{type(e).__name__}: {str(e)[:120]}")


# ───────── 圖片 ─────────
def prep_image(data, max_side=1280):
    """縮小並轉成 JPEG（Groq 對圖片大小有限制），回傳 bytes。"""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    if getattr(im, "is_animated", False): im.seek(0)
    im = im.convert("RGB"); im.thumbnail((max_side, max_side))
    for q in (85, 70, 55):
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=q)
        if buf.tell() < 3_000_000: break
    return buf.getvalue()


def image_part(data):
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(data).decode()}}


# ───────── 檢索 / 組裝資料 ─────────
def split_chunks(text, size=800):
    parts = [p.strip() for p in re.split(r"(?<=[。！？!?；;])|\n+", text) if p and p.strip()]
    chunks, buf = [], ""
    for p in (x[i:i + size] for x in parts for i in range(0, len(x), size)):
        if buf and len(buf) + len(p) + 1 > size: chunks.append(buf); buf = ""
        buf = f"{buf}\n{p}" if buf else p
    return chunks + ([buf] if buf else [])


def build_context(docs, query, budget=8000):
    """docs: [{name, segments}]。資料不超過 budget 就全帶；超過就先挑和問題最相關的段落，再用各檔案的開頭補滿。
    回傳 (文字, 帶入段數, 總段數)。"""
    items = []                              # (doc序, 段序, 標籤, 文字)
    for di, d in enumerate(docs):
        k = 0
        for lab, t in d["segments"]:
            for c in split_chunks(t):
                items.append((di, k, f"{d['name']}・{lab}", c)); k += 1
    total = len(items)
    if not items: return "", 0, 0
    if sum(len(x[3]) for x in items) <= budget:
        chosen = list(range(total))
    else:
        chosen, used = [], 0
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer
            vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 3), sublinear_tf=True)
            mat = vec.fit_transform([x[3] for x in items])
            sc = (mat @ vec.transform([query or ""]).T).toarray().ravel()
            ranked = [int(i) for i in sc.argsort()[::-1] if sc[int(i)] > 0]
        except Exception:
            ranked = []
        for i in ranked:                    # 先放最相關的，最多佔 65%
            if used + len(items[i][3]) > budget * 0.65: break
            chosen.append(i); used += len(items[i][3])
        firsts = {}                         # 再由各檔案的開頭補滿
        for i, x in enumerate(items): firsts.setdefault(x[0], []).append(i)
        queue = [lst for lst in firsts.values()]
        while queue and used < budget:
            for lst in list(queue):
                if not lst: queue.remove(lst); continue
                i = lst.pop(0)
                if i in chosen: continue
                if used + len(items[i][3]) > budget: queue.remove(lst); continue
                chosen.append(i); used += len(items[i][3])
        chosen.sort()
    out, last = [], None
    for i in chosen:
        di, _, lab, text = items[i]
        out.append(f"[{lab}]\n{text}")
    return "\n\n".join(out), len(chosen), total


# ───────── Groq ─────────
def strip_think(chunks):
    """串流時濾掉 <think>…</think>。"""
    buf, inside = "", False
    for c in chunks:
        buf += c; out = ""
        while buf:
            if inside:
                j = buf.find("</think>")
                if j == -1:
                    buf = buf[-7:]; break
                buf, inside = buf[j + 8:], False
            else:
                i = buf.find("<think>")
                if i == -1:
                    cut = len(buf)
                    for k in range(min(6, len(buf)), 0, -1):
                        if "<think>".startswith(buf[-k:]): cut = len(buf) - k; break
                    out += buf[:cut]; buf = buf[cut:]; break
                out += buf[:i]; buf, inside = buf[i + 7:], True
        if out: yield out
    if buf and not inside: yield buf


class LLM:
    def __init__(self, api_key="", client=None):
        if client is None:
            from groq import Groq
            client = Groq(api_key=api_key)
        self.client = client

    def _kw(self, model, messages, max_tokens, temp, stream):
        kw = dict(model=model, messages=messages, temperature=temp, max_completion_tokens=max_tokens, stream=stream)
        extras = {}
        if "gpt-oss" in model:
            kw["max_completion_tokens"] = max(max_tokens * 3, 1024)   # 推理 token 也計入上限
            extras["reasoning_effort"] = "low"
        elif "qwen" in model:
            extras["reasoning_format"] = "hidden"
        return kw, extras

    def _create(self, kw, extras):
        try:
            return self.client.chat.completions.create(**kw, **extras)
        except Exception:
            if not extras: raise
            return self.client.chat.completions.create(**kw)      # 不支援的參數就拿掉再試一次

    def complete(self, model, messages, max_tokens=1200, temp=0.4):
        kw, ex = self._kw(model, messages, max_tokens, temp, False)
        r = self._create(kw, ex)
        return re.sub(r"<think>.*?</think>", "", r.choices[0].message.content or "", flags=re.S).strip()

    def stream(self, model, messages, max_tokens=1800, temp=0.4):
        kw, ex = self._kw(model, messages, max_tokens, temp, True)

        def raw():
            for ch in self._create(kw, ex):
                if ch.choices and ch.choices[0].delta and ch.choices[0].delta.content: yield ch.choices[0].delta.content
        yield from strip_think(raw())

    def list_models(self):
        ids = [m.id for m in self.client.models.list().data if getattr(m, "active", True) is not False]
        return sorted(i for i in ids if not any(s in i.lower() for s in ("whisper", "tts", "orpheus", "guard", "playai")))


# ───────── 對話匯出 ─────────
def export_markdown(messages):
    out = ["# AI 對話紀錄\n"]
    for m in messages:
        who = "我" if m["role"] == "user" else "AI"
        files = f"（附件：{'、'.join(m['files'])}）" if m.get("files") else ""
        out.append(f"## {who}{files}\n\n{m['content']}\n")
    return "\n".join(out)


# ───────── 語音朗讀（edge-tts）─────────
VOICES = {"曉臻（台灣女聲）": "zh-TW-HsiaoChenNeural", "曉雨（台灣女聲）": "zh-TW-HsiaoYuNeural", "雲哲（台灣男聲）": "zh-TW-YunJheNeural"}
RATES = {"慢": "-20%", "正常": "+0%", "快": "+25%"}


def speech_text(t):
    """朗讀前清理：移除引用標記、Markdown 符號、程式碼區塊與表情符號。"""
    t = re.sub(r"```.*?```", "（程式碼省略）", t or "", flags=re.S)
    t = re.sub(r"\[[^\]]{1,60}・[^\]]{1,40}\]", "", t)                 # [檔名・第 3 頁] 這類引用標記
    t = re.sub(r"^\s*[-•·]\s+", "", t, flags=re.M)
    t = re.sub(r"[*#`>_~|]", "", t)
    t = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf\u2b50\ufe0f]", "", t)
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n{2,}", "\n", t).strip()


def split_speech(t, size=260):
    sents = [x.strip() for x in re.split(r"(?<=[。！？!?；;])|\n+", t) if x and x.strip()]
    segs, buf = [], ""
    for p in (x[i:i + size] for x in sents for i in range(0, len(x), size)):
        if buf and len(buf) + len(p) + 1 > size: segs.append(buf); buf = ""
        buf = f"{buf} {p}" if buf else p
    return segs + ([buf] if buf else [])


def tts_mp3(text, voice=None, rate="+0%", max_chars=3000):
    """把文字合成為 mp3 bytes。需要連網（使用 Microsoft Edge 的線上語音）。"""
    import asyncio
    import edge_tts
    from concurrent.futures import ThreadPoolExecutor
    voice = voice or list(VOICES.values())[0]
    segs = split_speech(speech_text(text)[:max_chars])
    if not segs: raise ValueError("沒有可朗讀的文字")

    async def one(seg):
        buf = bytearray()
        async for ch in edge_tts.Communicate(seg, voice, rate=rate).stream():
            if ch["type"] == "audio": buf += ch["data"]
        if not buf: raise RuntimeError("沒有收到語音資料")
        return bytes(buf)

    async def run():
        sem = asyncio.Semaphore(3)

        async def guarded(seg):
            async with sem: return await one(seg)
        return b"".join(await asyncio.gather(*[guarded(x) for x in segs]))

    with ThreadPoolExecutor(1) as ex:
        return ex.submit(lambda: asyncio.run(run())).result()
