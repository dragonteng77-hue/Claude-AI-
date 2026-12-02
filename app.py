# ═══ AI 對話助手 ═══  Streamlit 版
# 像一般 AI 對話：可在對話框附上任何檔案（PDF / Word / Excel / PowerPoint / CSV / 文字 / 程式碼 / 圖片），有對話記憶與語音朗讀
import io

import streamlit as st

import chat_core as C

st.set_page_config(page_title="AI 對話助手", page_icon="💬", layout="centered")
st.markdown("""
<style>
.src{color:#6b7280;font-size:.8rem}
</style>
""", unsafe_allow_html=True)

ss = st.session_state
for k, v in {"messages": [], "chat_docs": [], "chat_images": [], "models": C.DEFAULT_MODELS,
             "vision_models": [C.VISION_DEFAULT], "prompt": C.DEFAULT_PROMPT, "tts_key": None}.items():
    ss.setdefault(k, v)


def secret_key():
    try: return st.secrets.get("GROQ_API_KEY", "")
    except Exception: return ""


@st.cache_resource(show_spinner="讀取檔案中…", max_entries=30)
def read_cached(name, data):
    return C.read_file(name, data)


@st.cache_data(show_spinner=False, max_entries=60)
def tts_cached(text, voice, rate):
    return C.tts_mp3(text, voice, rate)


def speak_button(text, key):
    """「🔊 朗讀」按鈕：按下後合成語音並顯示播放器（同一時間只保留一個）。"""
    clicked = st.button("🔊 朗讀", key=f"spk_{key}")
    if clicked: ss.tts_key = key
    if ss.get("tts_key") == key:
        try:
            with st.spinner("語音生成中…"):
                audio = tts_cached(text, C.VOICES[voice_name], C.RATES[rate_name])
            try: st.audio(audio, format="audio/mp3", autoplay=clicked)
            except TypeError: st.audio(audio, format="audio/mp3")
        except Exception as e:
            st.caption(f"朗讀失敗：{type(e).__name__}（需要連網；若持續失敗，可能是雲端主機被語音服務拒絕）")


# ───────── 側邊欄 ─────────
sb = st.sidebar
sb.title("💬 AI 對話助手")
key = sb.text_input("Groq API Key", type="password", value=secret_key(), help="可改放在 Streamlit 的 Secrets（GROQ_API_KEY）")
if sb.button("驗證並載入模型清單", disabled=not key):
    try:
        ss.models = C.LLM(key).list_models() or C.DEFAULT_MODELS
        vis = [m for m in ss.models if C.is_vision_model(m)]
        ss.vision_models = vis or [C.VISION_DEFAULT]
        sb.caption(f"✓ Key 有效 · {len(ss.models)} 個模型，其中 {len(vis)} 個可讀圖")
    except Exception as e:
        sb.caption(f"✗ 驗證失敗：{type(e).__name__}")
chat_model = sb.selectbox("對話模型", ss.models)
vision_model = sb.selectbox("讀圖模型（有圖片時使用）", ss.vision_models)
budget = sb.slider("每次帶入的資料量（字）", 2000, 30000, 8000, 1000,
                   help="檔案很長時，只會帶入和問題最相關的部分。免費額度較少時請調低。")

sb.divider()
voice_name = sb.selectbox("🔊 朗讀聲音", list(C.VOICES))
rate_name = sb.selectbox("朗讀語速", list(C.RATES), index=1)

sb.divider()
sb.subheader("📎 資料")
files = sb.file_uploader("上傳資料（會一直保留，可多份）", accept_multiple_files=True,
                         help="PDF、Word、Excel、PowerPoint、CSV、文字、程式碼、圖片都可以。也可以直接在對話框附檔。")
up_docs, up_images = [], []
for f in files or []:
    r = read_cached(f.name, f.getvalue())
    up_docs.append({"name": f.name, **r, "src": "upload"})
    up_images += [C.prep_image(b) for b in r["images"]]

library = up_docs + ss.chat_docs
for d in library:
    c1, c2 = sb.columns([5, 1])
    desc = (f"{d['chars']} 字" if d["segments"] else (f"{len(d['images'])} 張圖" if d["images"] else "未讀取"))
    c1.caption(f"{'📷' if d['kind'] == 'image' else '📄'} {d['name']}（{desc}）" + (f"\n\n{d['note']}" if d["note"] else ""))
    if d.get("src") == "chat" and c2.button("✕", key=f"rm_{d['name']}"):
        ss.chat_docs = [x for x in ss.chat_docs if x["name"] != d["name"]]
        st.rerun()
if ss.chat_images and sb.button(f"清除對話中的 {len(ss.chat_images)} 張附圖"):
    ss.chat_images = []
    st.rerun()

sb.divider()
with sb.expander("📝 系統 Prompt（可修改、可下載）"):
    st.text_area("系統 Prompt", key="prompt", height=220)
    st.download_button("下載 Prompt", ss.prompt, file_name="AI對話助手_prompt.txt")
    if st.button("還原預設 Prompt"):
        ss.prompt = C.DEFAULT_PROMPT
        st.rerun()
if ss.messages:
    sb.download_button("下載對話紀錄（Markdown）", C.export_markdown(ss.messages), file_name="對話紀錄.md")
    if sb.button("🗑 清除對話"):
        ss.messages, ss.chat_images, ss.tts_key = [], [], None
        st.rerun()

# ───────── 主畫面 ─────────
st.title("AI 對話助手")
if not ss.messages:
    st.caption("直接在下方輸入並附上檔案，像和我對話一樣：可以問檔案內容、請它整理摘要、解釋程式碼、看圖說明，或單純聊天。")

for idx, m in enumerate(ss.messages):
    with st.chat_message(m["role"], avatar="🤖" if m["role"] == "assistant" else "🧑"):
        for im in m.get("imgs", []): st.image(im, width=240)
        if m.get("files"): st.caption("📎 " + "、".join(m["files"]))
        st.markdown(m["content"])
        if m.get("note"): st.caption(m["note"])
        if m["role"] == "assistant": speak_button(m["content"], f"m{idx}")


def unpack(v):
    if v is None: return None, []
    if isinstance(v, str): return v, []
    try: return (v["text"] or ""), list(v["files"] or [])
    except Exception: return (getattr(v, "text", "") or ""), list(getattr(v, "files", []) or [])


try:
    raw = st.chat_input("輸入訊息，或按迴紋針附上檔案…", accept_file="multiple")
except TypeError:                                   # 舊版 Streamlit 不支援對話框附檔
    raw = st.chat_input("輸入訊息…")
text, attached = unpack(raw)

if text is not None and (text.strip() or attached):
    if not key:
        st.info("請先在左側輸入 Groq API Key。")
        st.stop()
    # 1) 處理這次附上的檔案
    new_names, new_thumbs, notes = [], [], []
    new_images = []
    for f in attached:
        r = read_cached(f.name, f.getvalue())
        new_names.append(f.name)
        if r["images"]:
            new_images += [C.prep_image(b) for b in r["images"]]
        if r["segments"]:
            ss.chat_docs = [x for x in ss.chat_docs if x["name"] != f.name] + [{"name": f.name, **r, "src": "chat"}]
        if r["note"] and r["kind"] in ("error", "binary", "pdf"): notes.append(f"{f.name}：{r['note']}")
    if new_images: ss.chat_images = new_images[:C.MAX_IMAGES]
    user_text = text.strip() or "請閱讀我附上的內容，簡要說明重點。"
    with st.chat_message("user", avatar="🧑"):
        for im in new_images[:C.MAX_IMAGES]: st.image(im, width=240)
        if new_names: st.caption("📎 " + "、".join(new_names))
        st.markdown(user_text)
    ss.messages.append({"role": "user", "content": user_text, "files": new_names, "imgs": new_images[:C.MAX_IMAGES]})

    # 2) 組合要送給 AI 的內容
    llm = C.LLM(key)
    docs = up_docs + ss.chat_docs
    ctx, used, total = C.build_context(docs, user_text, budget)
    system = ss.prompt + (("\n\n【使用者提供的資料】\n" + ctx) if ctx else "")
    history = [{"role": m["role"], "content": m["content"]} for m in ss.messages[-13:-1]]
    images = (up_images + ss.chat_images)[-C.MAX_IMAGES:]
    if images:                                   # 讀圖：系統提示併入使用者訊息（部分視覺模型不支援 system 搭配圖片）
        content = [{"type": "text", "text": f"{system}\n\n---\n使用者訊息：{user_text}"}] + [C.image_part(b) for b in images]
        msgs, model = history + [{"role": "user", "content": content}], vision_model
    else:
        msgs, model = [{"role": "system", "content": system}] + history + [{"role": "user", "content": user_text}], chat_model
    note = f"（資料較長，本次帶入 {used}/{total} 段最相關的內容）" if ctx and used < total else ""
    if notes: note = ("；".join(notes) + "　" + note).strip()
    with st.chat_message("assistant", avatar="🤖"):
        try:
            reply = st.write_stream(llm.stream(model, msgs))
        except Exception as e:
            reply = None
            hint = "請確認左側「讀圖模型」是你的帳號可用的視覺模型。" if images else ""
            st.error(f"AI 回覆失敗：{type(e).__name__}: {str(e)[:200]}　{hint}")
    if reply:
        ss.messages.append({"role": "assistant", "content": reply, "note": note})
        st.rerun()          # 重新整理畫面，讓新回覆也出現「🔊 朗讀」按鈕
