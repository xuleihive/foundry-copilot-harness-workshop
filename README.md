# Microsoft Foundry Prompt Agent × Microsoft Copilot Harness｜技術工作坊

14 本實作導向的 Jupyter Notebook，涵蓋 **Microsoft Foundry Prompt Agent with Microsoft Copilot Harness** 從環境建置、雲端工作區工具、Toolbox／MCP／Skill／A2A 整合到完整業務產物的實戰流程。

所有 Agent 的工具、腳本與檔案處理皆在 Foundry 雲端執行；Notebook 負責 SDK 呼叫、人工審批、產物下載展示與獨立驗收。各節詳細步驟、概念說明與 Portal 回看指引均已直接寫入對應 Notebook。

## 課程目錄

### 基礎實驗（`notebooks/fundamentals/`）

| Notebook | 主題 |
|---|---|
| [01_environment_agent.ipynb](notebooks/fundamentals/01_environment_agent.ipynb) | 建立 Harness Agent，完成首次雲端工作區寫檔與續接 |
| [02a_harness_tools.ipynb](notebooks/fundamentals/02a_harness_tools.ipynb) | Shell 計算、工作區檔案操作、檔案回傳授權與錯誤恢復 |
| [02b_foundry_toolbox.ipynb](notebooks/fundamentals/02b_foundry_toolbox.ipynb) | 建立 Foundry Toolbox、多 Agent 共用與版本切換實驗 |
| [03_mcp_approval.ipynb](notebooks/fundamentals/03_mcp_approval.ipynb) | 連接官方 Microsoft Learn MCP，實作人工批准與拒絕 |
| [04a_skill.ipynb](notebooks/fundamentals/04a_skill.ipynb) | 發布、綁定、升級 Skill 版本並切換預設版本 |
| [04b_skill_scripts.ipynb](notebooks/fundamentals/04b_skill_scripts.ipynb) | 透過 Skill 隨包腳本在雲端沙盒驗證與生成產物 |
| [05_a2a_delegation.ipynb](notebooks/fundamentals/05_a2a_delegation.ipynb) | 從零建立審查子 Agent、Agent Card、Toolbox 與 A2A 1.0 委派鏈路 |

### 業務案例（`notebooks/use_cases/`）

| Notebook | 主題 |
|---|---|
| [01_csv_analysis.ipynb](notebooks/use_cases/01_csv_analysis.ipynb) | 上傳銷售 CSV、雲端彙總出圖並與本機獨立對帳 |
| [02_word_report.ipynb](notebooks/use_cases/02_word_report.ipynb) | 雲端驗證證據並套版產生 `.docx` 報告 |
| [03a_marketing_video.ipynb](notebooks/use_cases/03a_marketing_video.ipynb) | 行銷 Brief 生成分鏡、人工確認後雲端渲染 MP4 |
| [03b_keynote_explainer.ipynb](notebooks/use_cases/03b_keynote_explainer.ipynb) | 延伸案例：Azure Speech 雲端配音＋Harness Skill 渲染 720p 圖解影片 |
| [04_mcp_product_lookup.ipynb](notebooks/use_cases/04_mcp_product_lookup.ipynb) | 透過自訂遠端 MCP 查詢產品規格並處理審批與查無資料 |
| [05_a2a_brand_review.ipynb](notebooks/use_cases/05_a2a_brand_review.ipynb) | 透過 A2A 委派品牌文案審查與同會話複審 |
| [06_web_research.ipynb](notebooks/use_cases/06_web_research.ipynb) | 使用 Foundry Web Search 產生附來源與缺口標記的公開資料對比表 |

## 目錄結構

```text
notebooks/fundamentals/  基礎能力實驗（7 本）
notebooks/use_cases/     業務場景實驗（7 本）
src/                     SDK 呼叫封裝、驗證器、MCP Server 與課前建立腳本
data/                    合成輸入資料、Skill 套件與 Word 範本
config/requirements.txt  Python 相依套件
deploy/                  案例 04 唯讀產品目錄 MCP 的 Dockerfile
tests/                   自動化測試（pytest）
```

## 快速開始

需求：**Python 3.11**、**Azure CLI**（用戶端無需安裝 FFmpeg 或字型）。

```bash
git clone https://github.com/xuleihive/foundry-copilot-harness-workshop.git
cd foundry-copilot-harness-workshop

python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r config/requirements.txt
python -m ipykernel install --prefix "$VIRTUAL_ENV" --name foundry-harness --display-name "Python (Foundry Harness)"

cp .env.example .env
# 編輯 .env，填入 FOUNDRY_PROJECT_ENDPOINT 與 FOUNDRY_MODEL_DEPLOYMENT（專案內既有模型部署名）
az login
jupyter lab notebooks/
```

開啟任意 Notebook 後，選擇 **Python (Foundry Harness)** kernel 並依序執行：

- 所有 Notebook 會直接讀取專案根目錄 `.env`（已被 `.gitignore` 排除），不須手動 `source` 或儲存 API Key／Token。
- 基礎課 `01`、`02b`、`03`、`04a`、`04b`、`05` 會自動建立對應的雲端資源並將非秘密名稱寫回 `.env`。
- 執行業務案例 `03a` 與 `06` 前，可先執行課前建立腳本：
  ```bash
  python src/prepare_agents.py --cases 03 06
  ```
- 人工審批（`03_mcp_approval`、`04_mcp_product_lookup`）與影片確認（`03a_marketing_video`）變數預設為 `None`／`False`，請檢視待審內容後由本人改值再續跑。

## Azure 前置需求與權限

- **專案與模型**：Foundry 專案須位於 [Harness 支援的區域](https://learn.microsoft.com/azure/foundry/agents/concepts/limits-quotas-regions#microsoft-copilot-harness-preview)，並具備可用的 chat 模型部署與 `azure-ai-projects>=2.9.0`。
- **使用者權限**：透過 Microsoft Entra ID（`az login`）認證，呼叫者需具專案 **Foundry User**；建立資源與授予 Agent 角色另需相應建立／授權權限。
- **Agent 檔案與 Toolbox 權限**：雲端檔案回傳與呼叫 Toolbox 需為 Agent 的 `instance_identity.principal_id` 指派同專案 **Foundry User**（`02a`、`02b`、`04b`、`05` 均有對應檢查或授權步驟）。
- **案例 04 遠端 MCP（選配）**：共用講師專案時直接沿用既有連線；在自有訂閱獨立部署請見 [deploy/README.md](deploy/README.md)（透過 `deploy/mcp.Dockerfile` 部署至 Azure Container Apps 並建立 `RemoteTool` 連線，填入 `.env` 的 `FOUNDRY_MCP_CONNECTION`）。
- **Portal Trace**：於 Foundry Portal 的 **Build → Observe → Traces**，依各格輸出的 Agent、UTC 時間與 response／conversation ID 核對同一次執行（需已連結 Application Insights 並具備讀取權限）。

## 常見問題排查

| 症狀 | 檢查方向 |
|---|---|
| `401`／`403` 或登入失敗 | 確認 `az login` 租戶／訂閱正確，且呼叫者具備目標專案 **Foundry User** |
| 檔案回傳失敗（`foundry_files_access_denied`） | 確認該 Agent 的 `instance_identity.principal_id` 已獲同專案 **Foundry User** 並已生效 |
| 案例 03a／06 找不到 Agent | 確認已執行 `python src/prepare_agents.py --cases 03 06` 且 `.env` 已寫入實際名稱 |
| 代理環境偶發 Azure CLI `SSLEOFError` | `az_json()` 內建暫時性 TLS 重試；持續失敗時檢查本機代理與 CA 憑證設定 |
| 套件或簽章不一致 | 確認使用 **Python (Foundry Harness)** kernel，修改程式後按 **Restart** 重新載入模組 |

## 自動化測試

```bash
PYTHONPATH=src python -m pytest -q tests
```

## 官方參考文件

- [Microsoft Copilot Harness](https://learn.microsoft.com/azure/foundry/agents/how-to/use-tools-skills-copilot-harness)
- [Foundry Skills](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/skills)
- [Foundry Toolbox](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/toolbox)
- [Model Context Protocol (MCP)](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/model-context-protocol)
- [Agent-to-Agent (A2A)](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/agent-to-agent)
- [Web Search Tool](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/web-search)
