"""Read-only synthetic product lookup over MCP Streamable HTTP (Python 3.11).

Runtime dependency: mcp>=1.12,<2. Run: python src/product_mcp_server.py.
Environment: MCP_CATALOG_PATH (default data/mcp_catalog.json in the workshop),
MCP_HOST (127.0.0.1), MCP_PORT (8000), MCP_PATH (/mcp),
MCP_ALLOWED_HOSTS and MCP_ALLOWED_ORIGINS (comma-separated allowlists).

Catalog schema: {"schema_version": 1, "synthetic": true, "products": [
{"sku": "DEMO-LAPTOP-001", "name": "...", "specs": {"memory_gb": 16}}]}.
SKUs are unique after trimming and uppercasing; specs is a nonempty JSON object.
The catalog is loaded once at startup; edits require a service restart.

For remote use, put an HTTPS reverse proxy with authentication in front of this
service, prevent direct backend access, preserve /mcp and the public Host, disable
response buffering, and allow MCP POST/GET/DELETE and long-lived responses.
Set MCP_ALLOWED_HOSTS to the public hostname (including port when applicable);
set MCP_ALLOWED_ORIGINS only to trusted browser origins. These checks are not
authentication. Keep credentials in the proxy/secret store, never in source.
The Foundry agent must reference its project MCP connection, allow only
lookup_product_spec, and require_approval="always"; that policy is client-side.
"""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


DEFAULT_CATALOG = Path(__file__).resolve().parent.parent / "data" / "mcp_catalog.json"


def _normalize_sku(sku: str) -> str:
    if not isinstance(sku, str) or not sku.strip():
        raise ValueError("sku must be a nonempty string")
    return sku.strip().upper()


def load_catalog(path: Path) -> dict[str, dict[str, Any]]:
    """Validate the explicit synthetic schema; fail closed on malformed data."""
    with path.open(encoding="utf-8") as source:
        document = json.load(source)
    if (
        not isinstance(document, dict)
        or type(document.get("schema_version")) is not int
        or document["schema_version"] != 1
        or document.get("synthetic") is not True
        or not isinstance(document.get("products"), list)
        or not document["products"]
    ):
        raise ValueError("catalog requires schema_version=1, synthetic=true, and products")
    products: dict[str, dict[str, Any]] = {}
    for product in document["products"]:
        if (
            not isinstance(product, dict)
            or not isinstance(product.get("name"), str)
            or not product["name"].strip()
            or not isinstance(product.get("specs"), dict)
            or not product["specs"]
        ):
            raise ValueError("each product requires sku, nonempty name, and nonempty specs")
        sku = _normalize_sku(product.get("sku"))
        if sku in products:
            raise ValueError(f"duplicate catalog SKU: {sku}")
        products[sku] = {
            "sku": sku,
            "name": product["name"],
            "specs": deepcopy(product["specs"]),
        }
    return products


def lookup_product_spec(
    sku: str, catalog: Mapping[str, dict[str, Any]]
) -> dict[str, Any]:
    """Return synthetic specs, or found=false without guessing unknown SKUs."""
    normalized = _normalize_sku(sku)
    product = catalog.get(normalized)
    return {
        "synthetic": True,
        "found": product is not None,
        "sku": normalized,
        "product": deepcopy(product),
        "source": "Synthetic workshop product catalog",
    }


def _allowlist(
    environ: Mapping[str, str], key: str, default: str
) -> list[str]:
    values = [value.strip() for value in environ.get(key, default).split(",") if value.strip()]
    if not values or "*" in values:
        raise ValueError(f"{key} must be a nonempty allowlist without a bare wildcard")
    return values


def create_server(environ: Mapping[str, str] | None = None) -> FastMCP:
    """Create exactly one read-only tool with no resource or prompt endpoints."""
    from mcp.server.fastmcp import FastMCP
    from mcp.server.transport_security import TransportSecuritySettings
    from mcp.types import ToolAnnotations

    env = os.environ if environ is None else environ
    catalog = load_catalog(Path(env.get("MCP_CATALOG_PATH", str(DEFAULT_CATALOG))))
    host = env.get("MCP_HOST", "127.0.0.1").strip()
    port = int(env.get("MCP_PORT", "8000"))
    path = env.get("MCP_PATH", "/mcp")
    if not host or not 1 <= port <= 65535:
        raise ValueError("MCP_HOST must be nonempty and MCP_PORT must be 1..65535")
    if not path.startswith("/") or any(char in path for char in "?#"):
        raise ValueError("MCP_PATH must be an absolute URL path without query or fragment")
    server = FastMCP(
        "synthetic-product-specs",
        instructions="Synthetic workshop data only. Read-only SKU lookup; no real product claims.",
        host=host,
        port=port,
        streamable_http_path=path,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=_allowlist(
                env, "MCP_ALLOWED_HOSTS", "127.0.0.1:*,localhost:*,[::1]:*"
            ),
            allowed_origins=_allowlist(
                env,
                "MCP_ALLOWED_ORIGINS",
                "http://127.0.0.1:*,http://localhost:*,http://[::1]:*",
            ),
        ),
    )

    @server.tool(
        name="lookup_product_spec",
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def product_spec(sku: str) -> dict[str, Any]:
        """Look up a synthetic SKU's product specifications; never invent missing specs."""
        return lookup_product_spec(sku, catalog)

    return server


def main() -> None:
    create_server().run(transport="streamable-http")


if __name__ == "__main__":
    main()
