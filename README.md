# AI 對話助手（Streamlit）

像一般 AI 對話：可在對話框附上任何檔案（PDF / Word / Excel / PowerPoint / CSV / 文字 / 程式碼 / 圖片），有對話記憶與語音朗讀。

## 本機執行
```
pip install -r requirements.txt
streamlit run app.py
```

## 部署到 Streamlit Community Cloud
1. 把本資料夾所有檔案放進 GitHub repo（`app.py`、`chat_core.py`、`requirements.txt`、`.streamlit/config.toml`）。
2. 到 share.streamlit.io → New app → 選這個 repo，Main file path 填 `app.py`。
3. Advanced settings → Secrets 貼上：
   ```
   GROQ_API_KEY = "gsk_你的金鑰"
   ```
4. Deploy。

## 使用
- 對話框左邊的迴紋針可附檔；左側「資料」區上傳的檔案會一直保留。
- 圖片需要左側選一個可讀圖的模型；檔案很長時，只會帶入和問題最相關的部分。
- 金鑰只放在 Secrets，不要寫進程式碼。
