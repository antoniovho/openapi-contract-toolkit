import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient


class FastApiUuidParametersTest(unittest.TestCase):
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

        class Controller(base):
            async def get_record(self, recordId, baseline_id, label):
                return {"recordId": recordId, "baselineId": baseline_id, "label": label}

        cls.application = FastAPI()
        cls.application.include_router(importlib.import_module("uuid_parameters.apis.records_api").router)

    def test_when_uuid_query_is_supplied_expect_string_is_parsed(self) -> None:
        record_id = "00000000-0000-0000-0000-000000000001"
        baseline_id = "00000000-0000-0000-0000-000000000002"
        with TestClient(self.application) as client:
            response = client.get(
                f"/records/{record_id}", params={"baselineId": baseline_id, "label": "valid"}
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["recordId"], record_id)
        self.assertEqual(response.json()["baselineId"], baseline_id)

    def test_when_uuid_query_is_omitted_expect_none(self) -> None:
        with TestClient(self.application) as client:
            response = client.get("/records/00000000-0000-0000-0000-000000000001")

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["baselineId"])

    def test_when_uuid_or_pattern_is_invalid_expect_422(self) -> None:
        with TestClient(self.application) as client:
            for params in ({"baselineId": "invalid"}, {"label": "Invalid"}):
                with self.subTest(params=params):
                    response = client.get(
                        "/records/00000000-0000-0000-0000-000000000001", params=params
                    )
                    self.assertEqual(response.status_code, 422)
