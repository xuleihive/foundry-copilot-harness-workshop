# 部署案例 04 的遠端產品目錄 MCP Server（Azure Container Apps）

本目錄提供 `mcp.Dockerfile`，將 `src/product_mcp_server.py` 與合成目錄 `data/mcp_catalog.json` 打包成唯讀 MCP Streamable HTTP 服務（僅暴露 `lookup_product_spec` 工具），供 `notebooks/use_cases/04_mcp_product_lookup.ipynb` 連接。

若與講師共用同一個 Foundry 專案，無需重新部署，可直接跳回 Notebook 執行。若在自己的 Azure 訂閱獨立演練，請依以下 4 步操作。

## 前置需求

- 已安裝並登入 Azure CLI（`az login`），並確認訂閱正確（`az account show`）。
- 具目標資源群組的 Container Apps／ACR 建立權限、Entra App 註冊權限，以及 Foundry 專案的連線建立權限。

先設定本機 Shell 變數（請替換為你的實際值）：

```bash
RG="<your-resource-group>"
LOCATION="eastus2"
ACR_NAME="<unique-acr-name>"                 # 僅小寫英數，全域唯一
ACA_ENV="mcp-workshop-env"
APP_NAME="foundry-product-mcp"
IMAGE="${ACR_NAME}.azurecr.io/product-mcp:v1"
```

## 步驟 1｜建置映像並部署到 Azure Container Apps

在專案根目錄執行：

```bash
# 1. 建立 ACR 並透過雲端建置容器映像（本機無需 Docker）
az acr create -g "$RG" -n "$ACR_NAME" --sku Basic --admin-enabled false
az acr build -r "$ACR_NAME" -t product-mcp:v1 -f deploy/mcp.Dockerfile .

# 2. 建立 Container Apps 環境與容器應用（對外 HTTPS，Target Port 8000）
az containerapp env create -g "$RG" -n "$ACA_ENV" -l "$LOCATION"
az containerapp create \
  -g "$RG" -n "$APP_NAME" \
  --environment "$ACA_ENV" \
  --image "$IMAGE" \
  --registry-server "${ACR_NAME}.azurecr.io" \
  --registry-identity system \
  --target-port 8000 \
  --ingress external \
  --min-replicas 1 --max-replicas 2

# 3. 取得公網 FQDN 並寫入 MCP_ALLOWED_HOSTS（通過內建 DNS rebinding 保護）
MCP_FQDN=$(az containerapp show -g "$RG" -n "$APP_NAME" --query "properties.configuration.ingress.fqdn" -o tsv)
az containerapp update -g "$RG" -n "$APP_NAME" --set-env-vars "MCP_ALLOWED_HOSTS=${MCP_FQDN}"

echo "MCP Endpoint: https://${MCP_FQDN}/mcp"
```

> 若使用 `system` managed identity 拉取 ACR，請確認該 Container App 身分具備 ACR 的 `AcrPull` 角色，或改用 `az containerapp up` 互動精靈完成授權。

## 步驟 2｜為 Container App 開啟 Microsoft Entra ID 認證

保護 `/mcp` 端點，拒絕未驗證請求（回傳 `401`）：

```bash
TENANT_ID=$(az account show --query tenantId -o tsv)

# 1. 建立 Entra App 註冊並設定 Application ID URI（api://<APP_CLIENT_ID>）
APP_CLIENT_ID=$(az ad app create --display-name "$APP_NAME" --query appId -o tsv)
az ad app update --id "$APP_CLIENT_ID" --identifier-uris "api://${APP_CLIENT_ID}"
az ad sp create --id "$APP_CLIENT_ID"

# 2. 在 Container App 啟用 Entra Easy Auth，未認證直接回 401
az containerapp auth microsoft update \
  -g "$RG" -n "$APP_NAME" \
  --client-id "$APP_CLIENT_ID" \
  --issuer "https://sts.windows.net/${TENANT_ID}/v2.0" \
  --allowed-audiences "api://${APP_CLIENT_ID}" \
  --yes

az containerapp auth update \
  -g "$RG" -n "$APP_NAME" \
  --unauthenticated-client-action Return401
```

## 步驟 3｜在 Foundry 專案建立 `RemoteTool` 連線

```bash
PROJECT_ID="<your-foundry-project-arm-resource-id>"
# 格式：/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<account>/projects/<project>
CONN_NAME="product-catalog-mcp"

az rest --method put \
  --url "https://management.azure.com${PROJECT_ID}/connections/${CONN_NAME}?api-version=2025-04-01-preview" \
  --body "{
    \"properties\": {
      \"authType\": \"AgenticIdentityToken\",
      \"category\": \"RemoteTool\",
      \"target\": \"https://${MCP_FQDN}/mcp\",
      \"audience\": \"api://${APP_CLIENT_ID}\",
      \"isSharedToAll\": true,
      \"metadata\": {\"ApiType\": \"Azure\"}
    }
  }"
```

## 步驟 4｜填入 `.env` 並授權新建的 Harness Agent

1. 在專案根目錄 `.env` 填入：
   ```dotenv
   FOUNDRY_MCP_CONNECTION="product-catalog-mcp"
   ```
2. 依序執行 `notebooks/use_cases/04_mcp_product_lookup.ipynb` 的「準備 1–3」，Notebook 會自動新建綁定此連線的 Harness Agent，並印出該 Agent 的 `instance_identity.client_id`。
3. 若你在 Entra Easy Auth 設定了 `allowed-client-applications` 白名單，將該 `client_id` 加入允許清單後，即可在 Notebook 執行查詢與人工審批實驗。

> 若想在零雲端部署的前提下先體驗 MCP 工具白名單與人工審批，可直接執行使用官方 Microsoft Learn 公開端點的 `notebooks/fundamentals/03_mcp_approval.ipynb`。
