import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from uuid import UUID

import httpx
from fastapi import FastAPI


class FastApiUuidParametersTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        jar = os.environ.get("OPENAPI_GENERATOR_JAR")
        if not jar:
            raise unittest.SkipTest("Set OPENAPI_GENERATOR_JAR to run real generation tests")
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
                str(root / "tests/fixtures/fastapi-uuid-parameters.yml"),
                "-g",
                "python-fastapi",
                "-t",
                str(root / "tools/openapi_contracts/templates/python-fastapi-http"),
                "-o",
                directory.name,
                "--additional-properties",
                "packageName=uuid_parameters,sourceFolder=",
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
        base = importlib.import_module("uuid_parameters.apis.records_api_base").BaseRecordsApi
        record = importlib.import_module("uuid_parameters.models.wire_record").WireRecord

        class Controller(base):
            async def get_record(self, recordId, baseline_id, label):
                assert isinstance(recordId, UUID)
                assert baseline_id is None or isinstance(baseline_id, UUID)
                return record.model_validate({
                    "recordId": recordId, "baselineId": baseline_id, "label": label,
                    "score": None, "details": {"optionalId": None, "note": None},
                })

        cls.application = FastAPI()
        cls.application.include_router(importlib.import_module("uuid_parameters.apis.records_api").router)

    async def request(self, suffix="", identifier="11111111-1111-4111-8111-111111111111"):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.application), base_url="http://test"
        ) as client:
            return await client.get(f"/records/{identifier}{suffix}")

    async def test_when_uuid_query_is_supplied_expect_string_is_parsed(self) -> None:
        value = "22222222-2222-4222-8222-222222222222"
        response = await self.request(f"?baselineId={value}&label=valid")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["baselineId"], value)
        self.assertEqual(response.json()["label"], "valid")

    async def test_when_uuid_query_is_omitted_expect_none(self) -> None:
        response = await self.request()
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["baselineId"])

    async def test_when_optional_nonnullable_is_absent_expect_omission_but_nullable_preserved(self):
        response = await self.request()
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertNotIn("label", payload)
        self.assertIsNone(payload["score"])
        self.assertEqual(payload["details"], {"note": None})

    async def test_when_uuid_or_pattern_is_invalid_expect_422(self) -> None:
        for suffix in ("?baselineId=invalid", "?baselineId=", "?label=INVALID"):
            with self.subTest(suffix=suffix):
                self.assertEqual((await self.request(suffix)).status_code, 422)
        self.assertEqual((await self.request(identifier="invalid")).status_code, 422)
