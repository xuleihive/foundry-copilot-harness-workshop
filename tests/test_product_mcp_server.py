"""Focused tests; run with Python 3.11: python -m unittest test_product_mcp_server."""

import asyncio
import importlib.util
import json
import unittest
from pathlib import Path
from unittest.mock import mock_open, patch

from product_mcp_server import (
    DEFAULT_CATALOG,
    create_server,
    load_catalog,
    lookup_product_spec,
)


class ProductLookupTests(unittest.TestCase):
    def setUp(self):
        self.catalog = load_catalog(DEFAULT_CATALOG)

    def test_known_sku_is_normalized_and_returned_without_mutating_catalog(self):
        before = DEFAULT_CATALOG.read_bytes()
        result = lookup_product_spec(" demo-laptop-001 ", self.catalog)
        self.assertTrue(result["found"])
        self.assertTrue(result["synthetic"])
        self.assertEqual(result["sku"], "DEMO-LAPTOP-001")
        self.assertEqual(result["product"]["specs"]["memory_gb"], 16)
        result["product"]["specs"]["memory_gb"] = 0
        self.assertEqual(
            lookup_product_spec("DEMO-LAPTOP-001", self.catalog)["product"]["specs"]["memory_gb"],
            16,
        )
        self.assertEqual(DEFAULT_CATALOG.read_bytes(), before)

    def test_unknown_sku_does_not_invent_a_product(self):
        self.assertEqual(
            lookup_product_spec("unknown-sku", self.catalog),
            {"synthetic": True, "found": False, "sku": "UNKNOWN-SKU", "product": None,
             "source": "Synthetic workshop product catalog"},
        )

    def test_blank_sku_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "nonempty"):
            lookup_product_spec("  ", self.catalog)

    def test_invalid_schema_and_normalized_duplicate_are_rejected(self):
        product = {"sku": "DEMO-1", "name": "Synthetic", "specs": {"memory_gb": 16}}
        invalid_documents = [
            {"schema_version": 1, "synthetic": False, "products": [product]},
            {"schema_version": 1, "synthetic": True, "products": []},
            {
                "schema_version": 1,
                "synthetic": True,
                "products": [product, dict(product, sku=" demo-1 ")],
            },
        ]
        for document in invalid_documents:
            with self.subTest(document=document):
                with patch.object(Path, "open", mock_open(read_data=json.dumps(document))):
                    with self.assertRaises(ValueError):
                        load_catalog(Path("unused.json"))


@unittest.skipUnless(importlib.util.find_spec("mcp"), "install mcp>=1.12,<2 for SDK tests")
class MCPServerTests(unittest.TestCase):
    def test_only_one_tool_is_exposed_and_callable(self):
        async def check():
            server = create_server({})
            tools = await server.list_tools()
            self.assertEqual([tool.name for tool in tools], ["lookup_product_spec"])
            self.assertTrue(tools[0].annotations.readOnlyHint)
            self.assertFalse(tools[0].annotations.destructiveHint)
            self.assertEqual(await server.list_resources(), [])
            self.assertEqual(await server.list_prompts(), [])
            for sku, found in [("DEMO-LAPTOP-001", True), ("UNKNOWN", False)]:
                result = await server.call_tool("lookup_product_spec", {"sku": sku})
                content = result[0] if isinstance(result, tuple) else result
                self.assertEqual(json.loads(content[0].text)["found"], found)

        asyncio.run(check())

    def test_http_config_comes_from_environment(self):
        server = create_server(
            {
                "MCP_HOST": "0.0.0.0",
                "MCP_PORT": "8765",
                "MCP_PATH": "/products/mcp",
                "MCP_ALLOWED_HOSTS": "products.example.test",
                "MCP_ALLOWED_ORIGINS": "https://client.example.test",
                "MCP_CATALOG_PATH": str(DEFAULT_CATALOG),
            }
        )
        self.assertEqual(server.settings.host, "0.0.0.0")
        self.assertEqual(server.settings.port, 8765)
        self.assertEqual(server.settings.streamable_http_path, "/products/mcp")
        self.assertTrue(server.settings.stateless_http)
        self.assertTrue(server.settings.transport_security.enable_dns_rebinding_protection)
        self.assertEqual(
            server.settings.transport_security.allowed_hosts, ["products.example.test"]
        )
        self.assertTrue(callable(server.streamable_http_app()))

    def test_empty_or_wildcard_host_allowlist_is_rejected(self):
        for hosts in ["", "*"]:
            with self.subTest(hosts=hosts):
                with self.assertRaisesRegex(ValueError, "allowlist"):
                    create_server({"MCP_ALLOWED_HOSTS": hosts})


if __name__ == "__main__":
    unittest.main()
