---
name: evidence-review
description: 檢查工作坊報告的結構化證據，將不確定性和來源清楚標示。
---

# 證據審查（工作坊）

只使用使用者提供的證據；不得捏造主張、來源、日期或數值。合成資料
要清楚標示，缺值標為「待確認」。回傳 JSON 物件，包含 `title`、
`summary`、`metrics`、`findings`、`recommendations`、`missing_information`。

`summary` 是含 `text` 與 `evidence_ids` 的物件；`metrics` 是含
`name`、`value`、`evidence_ids` 的物件陣列；`findings` 和
`recommendations` 和 `missing_information` 是含 `text`、`evidence_ids` 的物件陣列。每項引用
輸入中的證據 ID，指標值必須與引用證據的值一致。指出待補資料，
例如退貨原因；不要捏造來源。來源由呼叫者根據輸入證據套入報告。
結構驗證不代表事實已被獨立查證；正式發佈前需人工審核來源。
