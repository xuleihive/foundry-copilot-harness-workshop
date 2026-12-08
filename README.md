# Microsoft Foundry Prompt Agent × Microsoft Copilot Harness｜技術工作坊

14 本 **Microsoft Foundry Prompt Agent with Microsoft Copilot Harness** 實驗 Notebook。主線為：啟用 Harness → 雲端工作區與工具執行 → Toolbox／MCP／Skill／A2A 整合 → 業務產物。一般對話、提示詞 JSON 抽取及通用 API 排錯不單列核心實驗。

所有 Agent 的業務工具都在雲端執行，Notebook 僅負責 SDK 請求、輸入準備、本人審批、下載展示及獨立驗收。環境準備與客戶端驗收分別標為「準備」「驗收」，不當成 Harness 執行能力。禁止把宿主機的套版、影片渲染、命令執行或本地服務當作 Agent 能力。

## 目錄與實驗

同一編號下有兩本 Notebook 時，檔名與課程標題成對使用 `a/b`，例如 `02a/02b`。

| Notebook | 核心執行／整合能力 | 必須核對的實際證據 |
|---|---|---|
| [基礎 01：環境與 Agent](notebooks/fundamentals/01_environment_agent.ipynb) | 建立 Harness Agent；雲端寫檔、執行 Python、同工作區續接 | 已完成的 `shell_call`、對應成功程式輸出、更新前後的數值及檔案雜湊 |
| [基礎 02a：Harness Tools](notebooks/fundamentals/02a_harness_tools.ipynb) | Shell 計算、工作區檔案、同會話回傳／SDK 下載、執行錯誤與恢復 | 真實 Shell 事件、下載內容與雲端 SHA-256 一致、Foundry file ID；Portal 檔案內容預覽／下載入口尚未核實 |
| [基礎 02b：Foundry Toolbox](notebooks/fundamentals/02b_foundry_toolbox.ipynb) | 建立獨立 Web Search Toolbox；獨立任務與同會話追問對照、兩個 Agent 共用工具、固定／預設 endpoint 真正切換版本 | 各輪 conversation 與工具次數、共用 URL／連線、隔離 Toolbox 切換前後的實際 `version_search_v1`／`version_search_v2` 事件 |
| [基礎 03：MCP](notebooks/fundamentals/03_mcp_approval.ipynb) | 本課建立連接 Microsoft Learn 官方公開 MCP 的 Harness Agent，無需產品目錄或案例 04 Agent | 工具白名單、真正待審參數、同 conversation 本人批准／拒絕及實際工具結果 |
| [基礎 04a：Skill](notebooks/fundamentals/04a_skill.ipynb) | 發布 Skill、綁定不可變版本、在 Harness 載入並升級 | Agent 綁定版本、完成的指定 `skill` 呼叫及版本變更後結果 |
| [基礎 04b：Skill 隨包腳本](notebooks/fundamentals/04b_skill_scripts.ipynb) | Skill 攜帶腳本／模板，由雲端 Shell 執行 | Skill＋腳本事件、實際退出碼、腳本及下載產物雜湊；本輪 response.json 連結、pip 日誌及可展開的 Shell stdout／stderr |
| [基礎 05：A2A](notebooks/fundamentals/05_a2a_delegation.ipynb) | 從 Endpoint 自建審查 Agent／Card、連線、Toolbox 與 Harness 主 Agent | 完成的 A2A 1.0 委派與目標 task artifact，分開核對主 Agent 整理 |
| [案例 01：CSV](notebooks/use_cases/01_csv_analysis.ipynb) | 附件進入工作區、雲端分析與產物回傳 | 本次 response 的檔案引用、下載 CSV／PNG 及獨立對帳 |
| [案例 02：Word](notebooks/use_cases/02_word_report.ipynb) | Harness 載入 Skill 後執行驗證與套版腳本 | 雲端腳本及退出碼、DOCX、receipt 中的版本／模板／檔案雜湊 |
| [案例 03a：MP4](notebooks/use_cases/03a_marketing_video.ipynb) | Brief → Agent 分鏡表 → 本人確認 → 直接 SDK 上傳／雲端渲染 → 下載播放 | 主流程直接展示 conversations／Responses／input_file／files.content；核對實際 Skill／Shell 命令與本次 MP4，壞賣點測試移到預設跳過的可選附錄 |
| [延伸 03b：官方演講解讀影片](notebooks/use_cases/03b_keynote_explainer.ipynb) | 來源及原創旁白作為輸入；Azure Speech 遠端合成語音，Harness Skill 雲端渲染 720p 圖解影片 | 真實 Speech 請求、Skill／Shell 腳本、音軌／幀數／字幕及來源校驗 |
| [案例 04：MCP 產品查詢](notebooks/use_cases/04_mcp_product_lookup.ipynb) | 批准／拒絕／查無資料及兩款產品核實 | 每輪實際待審參數、本人決定與遠端工具結果 |
| [案例 05：品牌審查](notebooks/use_cases/05_a2a_brand_review.ipynb) | 真實委派與同主會話的修訂複審 | 每次重新委派的工具事件、目標產物及逐字問題引用 |
| [案例 06：公開研究](notebooks/use_cases/06_web_research.ipynb) | Harness Agent 整合 Foundry Web Search | 已完成搜尋事件、回應來源表與本人逐項核查結果 |

Toolbox、MCP、A2A 與 Web Search 是可整合的 Foundry 能力，不宣稱由 Harness 獨占提供。本課驗證它們在 Harness Prompt Agent 執行流程中的配置、呼叫與結果。

```text
notebooks/fundamentals/  能力實驗
notebooks/use_cases/     業務實驗
src/                    SDK 呼叫、驗證器、MCP 人工續接及課前準備
data/                   固定合成輸入、Skill、Word 範本
config/requirements.txt Python 相依套件
deploy/                 課程 MCP 容器定義
tests/                  程式與 Notebook 自動檢查
outputs/                執行產物（Git 忽略；不作為初始配置來源）
```

## 課前安裝

使用者端使用 Python 3.11 與 Azure CLI。**不需安裝本機 FFmpeg、ffprobe 或字型作為 Agent 工具。** 腳本相依套件由 Harness 在允許的雲端工作區準備，沙盒不是任意可寫主機；禁止寫入工作區以外路徑或繞過工具／網路政策。

```bash
cd foundry-copilot-harness-workshop
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r config/requirements.txt
python -m ipykernel install --prefix "$VIRTUAL_ENV" --name foundry-harness --display-name "Python (Foundry Harness)"
cp .env.example .env
# 在 .env 填入 Project Endpoint 與現有模型部署名稱，其餘名稱可沿用預設值。
az login
jupyter lab notebooks/
```

選擇 **Python (Foundry Harness)** kernel。所有 Notebook 的第一個程式碼單元格會明確顯示並載入**專案根目錄的 `.env`**，無需 `source` 或 `export`。缺少檔案、必要欄位未填或 Endpoint 無效時，會在呼叫 Azure 前停止。修改 `.env` 後重新執行初始化單元格。

`.env` 是工作坊資源設定的唯一來源；檔案值優先於啟動進程中的同名變數，檔案內未填的欄位不會偷偷沿用舊進程設定。不使用 `input()`、`onboarding.json` 或雲端 Agent JSON 快取作為配置回退。`.env.example` 是範本，實際 `.env` 已被 Git 忽略。

首次只需填入 `FOUNDRY_PROJECT_ENDPOINT` 與 `FOUNDRY_MODEL_DEPLOYMENT`（專案內實際存在的模型部署名稱）。Agent、Toolbox、Skill 名稱已預填，可直接沿用；實驗會依流程建立或核對重用，並寫回實際名稱。版本與套件指紋由程式回填，無需手填。產品案例 04 需要雲端產品目錄服務；本專案已有對應 Agent 時可自動找回 Agent／連線，尚無 Agent 時需填入既有 `FOUNDRY_MCP_CONNECTION` 後建立。

基礎 01 會核對並重用 `.env` 中已存在的 `FOUNDRY_AGENT_01` 或共用 Agent；名稱尚不存在時，以該名稱為前綴附加唯一後綴建立，避免共用專案時撞名。成功核對後寫回同一份 `.env`，其他 kernel 由該檔案讀取。切換專案前，請一併更新該檔案中的模型、Agent、Skill 及連線設定。

認證使用 `DefaultAzureCredential` 支援的 Microsoft Entra ID。官方 `AIProjectClient` 目前只支援 Entra ID；資源 API key 可用於部分模型推理接口，不能取代本課 Project／Agent／Skill 及 Harness 流程的認證。因此 `.env` 不提供無效的 API-key 模式，也不儲存 access token、密碼或連線密鑰。[官方 SDK 認證要求](https://learn.microsoft.com/en-us/python/api/overview/azure/ai-projects-readme?view=azure-python)

本機工作坊在 `.env` 設定 `AZURE_TOKEN_CREDENTIALS="AzureCliCredential"`，先執行 `az login`。這會將 `DefaultAzureCredential` 限定為 Azure CLI，避免在本機探測不可用的 Managed Identity。需要 `azure-identity>=1.24`；部署到 Azure 時應依實際身分調整該值，不把 Azure CLI 當作服務端登入方式。[官方 Credential chains 說明](https://learn.microsoft.com/en-us/azure/developer/python/sdk/authentication/credential-chains)

## Azure 資源與權限

- 專案位於 [Harness 支援的區域](https://learn.microsoft.com/azure/foundry/agents/concepts/limits-quotas-regions#microsoft-copilot-harness-preview)，並有支援 Harness 的模型部署。SDK 使用 `azure-ai-projects>=2.9.0`。
- 執行者需有專案 **Foundry User**；建立 Agent／Skill／連線需相應的資源建立權限。建立角色指派的管理者需另外具有授權權限。
- 呼叫 Toolbox 或將工作區產物回傳至 Foundry Files 時，Agent 的 `instance_identity.principal_id` 另需同專案 **Foundry User**；這與執行者的角色分開。請等待角色生效。
- 遠端 MCP／A2A 還需要各自的連線、身分、目標端授權和網路存取。A2A 目標須啟用 incoming A2A。
- Portal Trace 需要連接 Application Insights、保留遙測及相應讀取權限；通常包括 Log Analytics Reader，受保護資料表可能需要額外角色。

### Agent 檔案回傳角色：授權實作

完整操作位於 [基礎 02a 的實驗 3b](notebooks/fundamentals/02a_harness_tools.ipynb)：**辨識身分 → 產生授權命令 → 由有權限者執行 → 唯讀核對 → 真正回傳檔案**。授予的對象是 Agent 的 `instance_identity.principal_id`；scope 是該 Project 的完整 ARM resource ID，與 `https://…/api/projects/…` Endpoint 不同。

1. **登入及核對訂閱**。授權者先執行 `az login`，再以 `az account show --query "{subscription:id,tenant:tenantId}" -o table` 核對租戶／訂閱。必要時用 `az account set --subscription <正確的訂閱 ID>` 切換。新增角色需要目標範圍的 `Microsoft.Authorization/roleAssignments/write`；一般學員只有使用專案的權限時，交給講師／管理員完成。
2. **取得準確對象與 scope**。在實驗 3b 執行「身分」及「授權步驟 1」。程式透過 SDK 取得 Agent principal ID，再以 Azure 管理端查詢核實 Endpoint 與 Project ARM ID。它會印出可直接複製的完整命令，沒有學員需猜測的 resource ID，也不會在這一步修改角色。
3. **管理員執行授權**。可將輸出的 `az role assignment create` 整行命令交給已登入正確租戶／訂閱的管理員，在 Azure CLI／Bash 執行；或由有權限者核對後，把 Notebook「授權步驟 2」的 `ASSIGN_AGENT_FILE_ROLE` 改為 `True` 再執行。預設 `False` 不修改權限；已有角色時不重複建立，也不覆寫已有的授權條件。學員已由講師授權時保持預設值。
4. **查詢角色記錄**。執行「授權步驟 3」的唯讀檢查。缺少角色或帶有本例未審核的授權條件時會明確停止，不進入後續回傳。此課以官方指定的 Foundry User 角色 ID `53ca6127-db72-4b80-b1b0-d745d6d5456d` 為基準；自訂等效角色需由管理員另行核實。
5. **確認執行能力**。角色記錄存在不代表已立即生效。接著以同一 kernel、實驗 2／3 的 conversation 回傳及下載原檔案，核對內容與 SHA-256，才算檔案回傳成功。若另開 conversation，須在新會話重做實驗 2／3 的檔案，不搬用舊路徑。

命令的安全邊界：`--assignee-object-id` 使用 Agent principal ID，`--assignee-principal-type` 為 `ServicePrincipal`，`--role` 為上述固定角色 ID，`--scope` 僅限已核實的專案。不向學員本人授予 Owner，也不為了排錯擴大到整個訂閱。

| 遇到的錯誤 | 應處理的對象 |
|---|---|
| 無法解析 Project Endpoint／resource ID | 核對 Azure CLI 訂閱、Endpoint 及資源讀取權限；由講師確認真正的專案 |
| `AuthorizationFailed`／缺少 `roleAssignments/write` | 執行授權的人缺權限，將輸出的完整命令交給有權限的管理員 |
| 授權後找不到角色記錄 | 核對 principal ID 與 scope；查的是 Agent 身分，不是學員本人 |
| 角色含 `condition` | 請管理員審核，不覆寫條件或自動另外增加無條件權限 |
| 已有記錄，工具仍報 `foundry_files_access_denied` | 核對該次執行的 Agent／專案並等候角色生效後重試，保留原始錯誤；不承諾固定生效時間 |

依據：[Harness 檔案回傳權限](https://learn.microsoft.com/azure/foundry/agents/how-to/use-tools-skills-copilot-harness#return-generated-files) · [官方 Azure CLI 角色指派](https://learn.microsoft.com/azure/role-based-access-control/role-assignments-cli)。

課前可建立業務 Agent：

```bash
python src/prepare_agents.py
# 模型部署名稱填在 .env 的 FOUNDRY_MODEL_DEPLOYMENT。
# 只建立部分案例可加 --cases 01 02；建立結果會自動寫回同一份 .env。
```

此命令以 `.env` 中的 Agent／報告 Skill 名稱為前綴，附加唯一後綴後新增 Azure 資源並寫回，不修改既有 Agent。基礎 04a 的 Skill 實驗會另外建立唯一名稱的專用 Skill／Agent，並升級該專用 Agent，不替換業務案例 02 的設定。重跑會新增版本或新資源，課後由管理員依使用情形評估清理。

**基礎 02b 獨立啟動**：只需 `.env` 的 Project Endpoint、Entra 登入及可用模型部署；有多個模型時設定 `FOUNDRY_MODEL_DEPLOYMENT`。本課自行建立含公開 Web Search 的 Toolbox、RemoteTool connection 及 Harness Prompt Agent，並為該 Agent 授予專案級 Foundry User。首次需有建立資源及角色指派權限，講師可課前完成；學員呼叫時仍需專案權限。不需要先建立品牌審查、A2A 或 `FOUNDRY_AGENT_05`。

基礎 02b 新增實驗 5–7：同會話追問只觀察實際有無再次搜尋，不把零次工具呼叫說成工具已執行；兩個角色 Agent 使用同一版 Toolbox 和同一連線；版本實驗建立全新的教學 Toolbox，對照固定入口的 v1 與預設入口的 v2。本例改名作為版本標記，實測舊 Agent 版本曾保留舊工具名，因此另有明確的 Agent 新版本操作來更新工具契約，不能把新 conversation 當成必定刷新工具探索。入口 URL 不變，再以實際工具事件驗證。後兩組需額外建立專用 Agent／連線和專案級角色，可能產生成本；不修改原 Toolbox、Agent 或 `.env` 綁定，並列為課後延伸，不增加 90 分鐘主流程的必做範圍。

本課只將 `FOUNDRY_TOOLBOX_NAME`、`FOUNDRY_TOOLBOX_VERSION`、`FOUNDRY_TOOLBOX_AGENT_NAME` 三項非秘密設定寫回 `.env`。首次沿用預設名稱並將版本留空，Notebook 附加唯一後綴建立後回填；之後三項完整時核對並重用同一資源。缺少任一名稱或重用設定不符時明確停止，不自動改用其他案例的 Agent。角色指派可能需等待生效，配置檢查通過不代表雲端呼叫已成功。

基礎 04b、Word 與 MP4 案例使用 `prepare_cloud_agent()` 建立／重用專用雲端腳本 Agent，發布完整 Skill 套件，並給 Agent 同專案 Foundry User 以回傳檔案；首次需要資源建立及角色指派權限。初次沿用預設 Agent／Skill 名稱，將版本與套件指紋留空；建立後會將實際名稱、Skill 版本與指紋寫回 `.env`。重用時四項必須完整且與套件相符；套件變更需重建時，清空版本與指紋即可，不再讀寫其他 JSON 配置快取。原有 `FOUNDRY_AGENT_02` 不再作為 Notebook 本機 Word 套版的入口。

| 實驗 | 必要配置與成功訊號 |
|---|---|
| Agent／Tools | 啟用 `MicrosoftCopilotHarness`／Shell；完成雲端寫檔與執行，Shell 實際 stdout 及檔案雜湊符合預期，不能只以文字回覆驗收 |
| CSV | `FOUNDRY_AGENT_01`，Harness filesystem／shell，檔案交換角色；本次回傳 CSV／PNG 可下載，CSV 與本機獨立計算一致 |
| Skill／Word | 基礎 04a 示範指令式 Skill；04b／Word 由專用雲端 Agent 執行隨包驗證與 Word 腳本，回傳 DOCX 及含腳本／模板雜湊的 receipt |
| 分鏡／MP4 | `FOUNDRY_AGENT_03` 生成分鏡；專用腳本 Agent 在 Harness 驗證及渲染。本人批准與分鏡雜湊吻合後才提交，宿主機不執行 FFmpeg／ffprobe |
| MCP（基礎 03） | 本課建立並保存 `FOUNDRY_MCP_LEARN_AGENT_NAME`；官方公開 Learn MCP、僅允許 `microsoft_docs_search`、always 審批，無需自架服務或私有 project connection |
| MCP（產品案例 04） | 先找回／建立專用 Agent 再預檢；雲端目錄 MCP、只允許 `lookup_product_spec`（查規格）、每次本人批准及安全 RemoteTool connection；與基礎 03 分開 |
| Toolbox（基礎 02b） | 在該 Notebook 建立並保存三項 `FOUNDRY_TOOLBOX_*` 設定；要求已完成的本課 Toolbox MCP 呼叫，無案例 05／A2A 依賴 |
| A2A（基礎 05／案例 05） | 基礎 05 從 Endpoint 建立鏈路並保存 `FOUNDRY_AGENT_05`，案例 05 可重用；版本化 Toolbox 內含 A2A 1.0，驗收真正工具呼叫及目標 artifact |
| 研究 | `FOUNDRY_AGENT_06` 配置 Foundry Web Search；實際搜尋、欄位與來源格式通過，事實另由本人核查 |

### MCP 與 A2A 連線

**基礎 03 可從此獨立開始**：`.env` 填妥 Project Endpoint 與選用模型，Entra 身分具有讀取模型及建立 Agent 的權限即可執行建立步驟。首次沿用 `FOUNDRY_MCP_LEARN_AGENT_NAME` 的預設名稱，由本課附加唯一後綴建立並寫回；之後核對並重用。官方 Microsoft Learn MCP 端點為 `https://learn.microsoft.com/api/mcp`，公開、未驗證的讀取服務，由 Microsoft 提供，學員無需在宿主機或 Azure 部署它。此課不建立 project connection、不處理產品 SKU，也不讀取 `FOUNDRY_AGENT_04`。

基礎 03 的 `APPROVE_DECISION`／`DENY_DECISION` 預設 `None`。從乾淨 kernel 執行到最後，只表示建立 Agent、取得兩個真正的待審請求；**尚未本人決定時不算批准／拒絕驗收通過**。先檢視工具與完整 query，再明確填 True／False，沿原 conversation 續接；若新的待審請求出現，需重新檢視後再決定。提交結果不明時禁止重送；工具錯誤或結果不符時明確停止。

批准／拒絕後會顯示 **Agent 最終回應原文**，並將 Notebook 驗收結果另列。已執行的測試可單獨運行「查看｜Agent 最終回應（只讀）」讀取既有回應，無需重送審批。

組織若封鎖公開 MCP／對外連線，需由管理員核准該官方端點，不能靠填入其他案例的 Agent 名稱繞過。[官方 Learn MCP／Foundry 指南](https://learn.microsoft.com/training/support/mcp-get-started-foundry) · [官方工具協定與 schema 參考](https://learn.microsoft.com/training/support/mcp-developer-reference)。

**以下是產品案例 04 的獨立課前部署，基礎 03 不依賴這一段：**

課程唯讀 MCP 使用 `data/mcp_catalog.json`，只提供 `lookup_product_spec`。課前將 `src/product_mcp_server.py` 部署在 Azure 等雲端服務，置於組織批准的 HTTPS／身分驗證代理後，限制網路、授權及 `MCP_ALLOWED_HOSTS`，支援 MCP POST／GET／DELETE。**Notebook 不啟動本機 MCP，不透過隧道借用學員電腦服務，也不可公開無驗證後端。** 已有安全 RemoteTool connection 後：

```bash
# 先在 .env 填入 FOUNDRY_MCP_CONNECTION="<connection-name>"。
python src/prepare_agents.py --cases 04
```

產品案例 04 的準備格會先顯示本專案的目錄 Agent 候選，找回實際 Agent、連線名稱與 HTTPS 地址，再寫回 `.env`，最後才執行 `preflight("04")`。多個 Agent 指向同一目錄時重用服務按建立時間倒序返回的第一個，保留其目標服務身分；多個不同目錄時要求明確選擇連線，已指定但配置不符的 Agent 不會被替換。已有目錄連線而尚無 Agent 時，可在 Notebook 建立帶 Harness 的專用 Agent；目標服務仍需授權這個 Agent 的身分。

教材以「只允許查產品規格」說明 `allowed_tools=["lookup_product_spec"]`，並與 `require_approval="always"` 的「每次呼叫前仍要本人確認」分開。工具清單只控制該 Agent 在這個 MCP 連線上的工具範圍，不取代服務端授權。產品目錄服務本身尚無一鍵佈建；不存在時會列出雲端部署與連線前提，不能改用宿主機服務或合成回覆冒充成功。基礎 03 及以下基礎 05 不依賴這個目錄服務。

**基礎 05 從 Project Endpoint 開始**：學員填 `.env` 的 `FOUNDRY_PROJECT_ENDPOINT`，主 Agent 名稱 `FOUNDRY_AGENT_05` 可留空。Notebook 先檢查登入與模型；只有一個 chat deployment 時自動選，多個時列出名稱並由 `FOUNDRY_MODEL_DEPLOYMENT` 指定。接著依序建立獨立的雲端審查 Prompt Agent、Agent Card／incoming A2A、RemoteA2A connection、A2A 1.0 Toolbox、RemoteTool connection 及 Harness 主 Agent。不要求課前已有這些資源；Card 的 `skills` 是協定能力描述，與 Foundry Skill 套件不同。

本課只把非秘密的主 Agent 名稱保存至 `.env`。建立中斷後，以確定性名稱核對並重用已建立的資源；已有主 Agent 時從實際配置找回目標／Toolbox／連線。名稱已存在但配置不符時停止並說明，不覆寫原資源。完成後，案例 05 可直接使用同一個 `FOUNDRY_AGENT_05`。

建立單元格會核實 Project ARM ID、讀取主 Agent principal，缺少時只給該 Agent 專案級 Foundry User。呼叫者仍需 Entra 登入、專案模型與建立資源的實際權限；無法指派角色時，顯示完整 principal／scope／管理員命令，完成授權後可重跑該格。帶條件的現有角色不覆寫，角色存在不代表委派已成功。

目標 connection 指向 Agent 的 **A2A base path**，不填 Agent Card URL；Foundry 目標 audience 為 `https://ai.azure.com`。Toolbox 的 A2A 設定只填 `project_connection_id`，不另填 `base_url`。本課使用 User Entra Token，呼叫者需有目標專案權限；其他身分方式需另行驗證。這個唯讀合成文字審查的 Toolbox 入口採 `require_approval="never"`；本人逐次 MCP 審批保留在基礎 03。

A2A 實驗會驗證 JSON 格式並逐字核對引用。若主 Agent 加入前言或改錯原文，本課保留並顯示原始回應，最多在同一 conversation 回饋一次並重新委派；第二次仍不符就停止，不以本機截取／改字掩蓋錯誤。每次仍要有真正完成的目標 task artifact，工具失敗不走格式修復分支。

**基礎 05 的實際驗證邊界（2026-12-08）**：由只含 Project Endpoint 的初始 `.env` 建立整條雲端鏈路；保存自動產生的名稱後，以新 kernel 重跑並重用原 Agent／Toolbox v1，完成已知違規、中性對照及雙問題三次真實 A2A 委派，目標分別回傳 1、0、2 項問題。另以 Entra 讀取實際 A2A 1.0 Agent Card 成功。執行快照與記錄保存在本機 `outputs/a2a-onboarding/`；Portal Trace 尚待人工核對，SDK／目標結果驗證不替代 Portal 驗證。

## 執行與人工門檻

各本使用獨立 kernel，從上往下執行。獨立實驗建立新 conversation；同次多輪、工作區續接及 MCP 審批沿用原 conversation。SDK 呼叫使用 `project.get_openai_client(agent_name=...)`、`conversations.create()` 和 Agent 專屬 Responses API，不使用 project-level Responses 或 `previous_response_id`。

MCP 的 `APPROVE_DECISION`／`DENY_DECISION`／`MISSING_DECISION`／`SECOND_SKU_DECISION` 預設 `None`；必須先檢視工具與參數，再由本人填 `True`／`False`。新出現的審批請求需再決定，不會自動批准；提交狀態不確定時不能重送。影片的批准變數預設 `False`。研究表只有本人加入 `VERIFIED_PAIRS` 的欄位才顯示為已核實，其餘保持「待確認」。

**Run All 執行到最後不等於所有驗收完成。** 人工審批、MP4 渲染、來源核查及 Portal 回看需分開記錄；待審輸出不能冒充已完成結果。

## 90 分鐘帶跑順序

| 環節 | 分鐘 | 課堂範圍 |
|---|---:|---|
| 開場 | 7 | Notebook／Portal 分工與安全界線 |
| 基礎 01 | 7 | 環境與 Harness Agent，完成第一個雲端寫檔／Python 任務；工作區續接可課後重跑 |
| 基礎 02a、02b | 8 | Shell 計算與一次 Toolbox 真實呼叫 |
| 基礎 03 | 7 | 實際待審請求與本人決定 |
| 基礎 04a／04b | 5 | 載入 Skill 並執行一次雲端腳本；完整發布／版本升級作課前或延伸實驗 |
| 基礎 05 | 5 | 委派與目標產物 |
| 案例 01–04 | 36 | 各 9 分鐘，主流程及關鍵負向檢查 |
| 案例 05–06 | 12 | 講師各帶跑 6 分鐘 |
| 結語 | 3 | 對照產物與同次 Trace |

此預算假設安裝、登入、模型、權限及外部服務已於課前準備；所有延伸實驗不要求在 90 分鐘內完成。

## Portal 回看與執行輸出

**檔案查看的驗證邊界**：2026-12-08 本次環境中，Datasets 顯示 file ID 記錄，但內容預覽失敗；Data 的 Files 頁顯示 `No files available`。目前尚未核實可用的 Portal 檔案內容預覽／下載入口；教材不再將這些頁面或未核實的選單路徑列為已跑通的操作。這是本次環境的觀察，不推論所有 Portal 版本都不支援。

檔案回傳的已驗證路徑為 **Harness 雲端產物 → Foundry Files 真實檔案引用 → SDK 下載 → 內容及 SHA-256 核對 → Notebook 下載連結**。出現檔案記錄、SDK 可下載及 Portal 可預覽是不同的驗收項，不能互相代替。

設定預檢會明示課程、實際 Agent 與讀取到的設定版本，僅檢查配置。每次 Agent 回應只顯示一份「執行記錄」，分開列出課程、步驟、Agent、可取得的版本及 UTC；不再顯示內部配置鍵作為「案例」或重複的 `live` 模式。response／conversation ID 放在可展開的「Portal 識別值」，trace／correlation ID 僅在實際取得時記錄。到同一專案 **Build → Observe → Traces**，依 Agent、時間與 ID 定位同一 run，再核對相關配置。卡片中的「Agent 回應完成」只代表服務回應狀態，產物驗收需另看實驗檢查結果。

工作區檔案是 conversation 狀態，不是永久產物。新版 Word 套版與影片渲染由 Harness Shell 執行，可依實際可見的雲端工具事件核對；客戶端驗收沒有自動接入服務端 Trace。找不到 Trace 時，核對專案、UTC 範圍、遙測、讀取權限與處理延遲，並保持「Portal 待核對」。

Notebook 不附帶預先執行的輸出。請以 `.env` 中的配置重新執行；產物寫入 Git 忽略的 `outputs/`，可重用的非秘密資源設定只寫回 `.env`。分享前檢查工具參數及輸出中的非公開資訊；人工審批、渲染批准、來源核查及 Portal 回看需分別完成。

批次彩排使用新 kernel，預設只在 `outputs/live-runs/cloud/` 保存執行快照，不改寫教材；需要回存時再明確加上 `--in-place`：

```bash
python src/execute_notebooks.py fundamentals/04b_skill_scripts.ipynb use_cases/02_word_report.ipynb use_cases/03a_marketing_video.ipynb
```

### 有聲延伸案例：官方演講解讀影片

`03b_keynote_explainer.ipynb` 示範完整的雲端影音鏈路：輸入位於 `data/keynote_explainer/` 的公開來源與原創旁白，透過所選 Foundry 資源的 Azure Speech endpoint 與 Entra 認證在雲端合成中文語音，再由專用 Harness Skill 執行 `render_explainer.py` 在雲端編碼並驗證 720p MP4、音軌與逐段字幕；Noto CJK 字型來自釘選版本的官方倉庫並附授權。此例每次執行建立專用 Skill／Agent，不修改既有課程 Agent，所有產物寫入本機 `outputs/`（不預先提交二進位影片或執行回執）。

## 故障排查

| 症狀 | 檢查 |
|---|---|
| 套件缺少／版本不符 | 確認目前 kernel 的 Python 路徑，依 `config/requirements.txt` 安裝 |
| 401／403 | Entra 租戶、呼叫者專案角色、Agent identity、連線及目標授權 |
| Agent 404／Harness endpoint 錯誤 | 同專案 Agent 名稱、Harness 設定、模型與預覽支援 |
| 檔案無引用／無法下載 | 本次是否實際產出，Agent identity 的專案 Foundry User 與角色生效 |
| MCP 沒有待審／參數不符 | 白名單、always、server label、目標連線與工具結果；不跳過驗證 |
| 基礎 03 拒絕後出現 JSON 解析錯誤 | 已支援回應中的固定拒絕通知前綴；重新執行函式定義格，再執行「重新核對已有拒絕回應」，只驗收原回應，不重送審批決定 |
| A2A 沒有可核對產物 | Toolbox 版本、RemoteA2A、incoming A2A、身分與網路；標為未完成 |
| A2A 建立完成，呼叫出現 TLS／`APITimeoutError` | 保留已寫回的主 Agent 名稱，先檢查網路與原次請求狀態；可重跑建立步驟核對及重用資源，不清空名稱反覆建立，也不把逾時當成已審查 |
| 雲端依賴／渲染失敗 | 檢查 Harness Shell 的 pip／套件／FFmpeg 實際錯誤及工作區／網路限制；不回退宿主機安裝或渲染，沒有本人批准不提交 |
| 搜尋有來源但事實不符 | 核對原頁型號／市場／配置；摘要和 URL 存在不等於事實已核實 |

```bash
python -m pytest -q tests
```

自動測試只驗證程式與人工作業門檻；不替代 Azure 實際工具執行、來源核查或 Portal 回看。

## 官方依據

以下 Microsoft Learn 文件已於 2026-12-07 查閱；SDK 寫法另以本機安裝版本及 Live 執行核對。文件抓取遇到網路限制時以官方搜尋索引核對，不能據此聲稱已完整讀取原頁或已完成全部 Live 驗收。

- [Microsoft Copilot Harness：建立、Agent 專屬 client、conversation、檔案與身分](https://learn.microsoft.com/azure/foundry/agents/how-to/use-tools-skills-copilot-harness)
- [Skills：發布檔案、不可變版本與 Agent 引用](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/skills)
- [Foundry Toolbox：版本、工具與執行端審批責任](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/toolbox)
- [MCP：工具限制及同 conversation 的審批續接](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/model-context-protocol)
- [A2A：1.0 文字模式、project connection 與 Agent Card](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/agent-to-agent)
- [Web Search：公開檢索與來源](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/web-search)
