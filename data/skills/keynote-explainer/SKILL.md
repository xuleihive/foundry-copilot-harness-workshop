---
name: foundry-keynote-explainer
description: 依已核實的公開演講資料與原創中文旁白，在 Harness 雲端執行隨包腳本，製作有聲、字幕及原創圖解的解讀影片。
---

# 公開演講解讀影片

使用者已要求製作這份公開講稿的原創解讀影片。不要模仿 Satya 的聲音，不使用原始演講影音。旁白檔由 Azure Speech 遠端服務合成，無憑證放在附件中。

1. 載入本 Skill，找出實際 `scripts/render_explainer.py` 路徑。
2. 附件包括 `request.json` 與 `keynote-assets.zip`。在目前允許的可寫工作區，將 ZIP 解開到 `keynote-assets/`；不要到 `/tmp` 或 Skill 唯讀目錄寫入。
3. 不改寫旁白、音訊、腳本、來源、manifest 或檔案雜湊。腳本自行驗證來源、音訊及素材，再於雲端安裝相依套件、渲染、解碼並核對影片。
4. 實際執行：

   ```text
   python <實際 Skill 路徑>/scripts/render_explainer.py --input request.json --assets keynote-assets --output satya_explainer.mp4 --receipt receipt.json
   ```

5. 只上傳腳本產生的 `satya_explainer.zip` 及 `receipt.json` 到 Foundry Files。不要只回覆工作區路徑，不捏造 file ID，不修改 receipt。
6. 最終列出實際的檔名及 Download ID。相依下載、驗證或渲染失敗時保留實際錯誤，禁止回退使用者宿主機執行。

影片含中性合成旁白、繁體中文字幕及原創圖解。畫面區分「官方觀點」與「本片延伸」，並列出演講日期、來源與合成旁白揭露。
