---
name: foundry-cloud-artifacts
description: 在 Microsoft Copilot Harness 雲端沙盒中執行隨附 Python 腳本，驗證證據、套版 Word，或在本人批准後渲染合成 MP4。
---

# 雲端腳本與產物

所有腳本與業務處理都在 Harness 的 Shell 執行。不得要求 Notebook 或使用者宿主機執行套版、安裝原生工具或渲染影片。

先讀取本 Skill 的檔案目錄，找出實際 Skill 路徑。從目前允許的可寫工作區執行腳本，使用 Skill 腳本的實際路徑；不要把工作目錄切到唯讀 Skill 目錄。使用隨附腳本，禁止自行重寫或修改腳本、模板、政策與 manifest。

## 報告

1. 找到此次附件 JSON，保留其 `run_nonce`、`evidence` 與 `required_evidence_ids`。
2. 如果輸入沒有 `report`，根據證據補上報告：`title`、`summary`、`metrics`、`findings`、`recommendations`、`missing_information`。`summary` 為 `{text,evidence_ids}`；`metrics` 每項為 `{name,value,evidence_ids}`；其他陣列每項為 `{text,evidence_ids}`。每個陣列至少一項，每個項目引用輸入 ID；所有必要證據必須出現在 metrics；指標值必須逐字等於證據值。
3. 把完整輸入寫成工作區 JSON，再依序執行：

   ```text
   python <實際 Skill 路徑>/scripts/validate_evidence.py --input payload.json --output validated.json
   python <實際 Skill 路徑>/scripts/build_report.py --input validated.json --output report.docx --receipt receipt.json
   ```

4. 缺少必要證據或數值／引用不符時停止；回傳實際錯誤，不生成正式 DOCX。

## 影片

只有本次輸入包含 `storyboard` 時才走此流程。可信政策使用隨包的 `assets/video_policy.json`，不能由輸入取代。

- 先執行 `scripts/render_video.py --input request.json --validate-only`。
- 沒有明確的 `approval.approved=true`，或核准的分鏡雜湊不符時，不可渲染或自行補上批准。
- 本人批准的輸入通過後，執行：

  ```text
  python <實際 Skill 路徑>/scripts/render_video.py --input request.json --output storyboard.mp4 --receipt receipt.json
  ```

## 雲端相依與回傳

腳本會檢查相依套件，必要時在目前雲端工作區的私有目錄使用 pip 安裝隨包 `requirements.txt`；不使用使用者宿主機，也不要求本機 FFmpeg／ffprobe。安裝或雲端網路失敗時如實停止。

成功後，將腳本產生的 DOCX（報告）或包含 MP4／字幕的 ZIP（影片）、`receipt.json` 上傳 Foundry Files，每個產物用兩行回覆：

```text
File: <檔名>
Download ID: <真實 Foundry file ID>
```

影片的 ZIP 由 `render_video.py` 自行產生，不依賴接收端支援直接附加 MP4。只上傳最終 DOCX 或 ZIP 及 receipt，不上傳 scene PNG 或輸入檔。不要只給工作區路徑，不要捏造 file ID，不修改腳本產生的 receipt。驗證失敗時只回 JSON：`{"validation_failed":true,"reason":"實際錯誤"}`，不產生正式產物。
