import importlib
import inspect
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient


class FastApiBinaryMediaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        jar = os.environ.get("OPENAPI_GENERATOR_JAR")
        if not jar:
            raise unittest.SkipTest(
                "Set OPENAPI_GENERATOR_JAR to run real generation tests"
            )
        root = Path(__file__).resolve().parents[2]
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        result = subprocess.run(
            [
                "java",
                "-jar",
                jar,
                "generate",
                "-i",
                str(root / "tests/fixtures/fastapi-binary-media.yml"),
                "-g",
                "python-fastapi",
                "-t",
                str(root / "tools/openapi_contracts/templates/python-fastapi-http"),
                "-o",
                directory.name,
                "--additional-properties",
                "packageName=binary_media_contract,sourceFolder=",
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        sys.path.insert(0, directory.name)
        cls.addClassCleanup(sys.path.remove, directory.name)
        base = importlib.import_module(
            "binary_media_contract.apis.records_api_base"
        ).BaseRecordsApi
        cls.base = base
        summary = importlib.import_module(
            "binary_media_contract.models.import_summary"
        ).ImportSummary
        cls.imported_payloads = []

        class Controller(base):
            async def create_record(self, record):
                return record

            async def import_records(self, body):
                cls.imported_payloads.append(body)
                return summary(byte_count=len(body), media_type=type(body).__name__)

            async def export_records(self):
                return b'\xef\xbb\xbf{"name":"caf\xc3\xa9"}\r\n'

        cls.application = FastAPI()
        cls.application.include_router(
            importlib.import_module("binary_media_contract.apis.records_api").router
        )

    def test_when_jsonl_request_uses_declared_media_type_expect_exact_bytes(
        self,
    ) -> None:
        payload = '\ufeff{"name":"café"}\r\n{"name":"second"}\n'.encode("utf-8")
        self.imported_payloads.clear()

        with TestClient(self.application) as client:
            response = client.post(
                "/records/imports",
                content=payload,
                headers={"content-type": "Application/X-Ndjson; charset=utf-8"},
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.imported_payloads, [payload])
        self.assertEqual(
            response.json(), {"byteCount": len(payload), "mediaType": "bytes"}
        )

    def test_when_import_content_type_is_unsupported_or_missing_expect_415(
        self,
    ) -> None:
        payload = b'{"name":"record"}\n'
        requests = (
            {"headers": {"content-type": "application/octet-stream"}},
            {"headers": {"content-type": "application/json"}},
            {},
        )
        self.imported_payloads.clear()

        with TestClient(self.application) as client:
            for request in requests:
                with self.subTest(request=request):
                    response = client.post(
                        "/records/imports", content=payload, **request
                    )

                    self.assertEqual(response.status_code, 415)

        self.assertEqual(self.imported_payloads, [])

    def test_when_binary_export_returns_bytes_expect_declared_media_type_and_payload(
        self,
    ) -> None:
        payload = b'\xef\xbb\xbf{"name":"caf\xc3\xa9"}\r\n'

        with TestClient(self.application) as client:
            response = client.get("/records/exports")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, payload)
        self.assertEqual(response.headers["content-type"], "application/x-ndjson")

    def test_when_generated_openapi_is_requested_expect_binary_media_types(
        self,
    ) -> None:
        with TestClient(self.application) as client:
            schema = client.get("/openapi.json").json()

        import_content = schema["paths"]["/records/imports"]["post"]["requestBody"][
            "content"
        ]
        export_content = schema["paths"]["/records/exports"]["get"]["responses"]["200"][
            "content"
        ]
        self.assertEqual(list(import_content), ["application/x-ndjson"])
        self.assertEqual(list(export_content), ["application/x-ndjson"])

    def test_when_binary_operations_are_generated_expect_bytes_controller_types(
        self,
    ) -> None:
        import_type = (
            inspect.signature(self.base.import_records).parameters["body"].annotation
        )
        export_type = inspect.signature(self.base.export_records).return_annotation

        self.assertIs(import_type, bytes)
        self.assertIs(export_type, bytes)

    def test_when_json_endpoint_is_called_expect_existing_json_behavior(self) -> None:
        payload = {"name": "café"}

        with TestClient(self.application) as client:
            response = client.post("/records", json=payload)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), payload)
        self.assertEqual(response.headers["content-type"], "application/json")
