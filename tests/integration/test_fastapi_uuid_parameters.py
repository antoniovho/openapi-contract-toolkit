import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import inspect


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

        cls.signature = inspect.signature(base.get_record)
        cls.api_source = (
            Path(directory.name) / "uuid_parameters" / "apis" / "records_api.py"
        ).read_text()

    def test_when_uuid_query_is_supplied_expect_string_is_parsed(self) -> None:
        self.assertIn("baseline_id", self.signature.parameters)
        self.assertIn("uuid.UUID", str(self.signature.parameters["baseline_id"]))
        self.assertNotIn("Field(strict=True)", str(self.signature.parameters["baseline_id"]))

    def test_when_uuid_query_is_omitted_expect_none(self) -> None:
        self.assertIn("Optional", str(self.signature.parameters["baseline_id"]))
        self.assertIn("Query(None", self.api_source)

    def test_when_uuid_or_pattern_is_invalid_expect_422(self) -> None:
        self.assertIn("pattern=r\"^[a-z]+$\"", self.api_source)
        self.assertNotIn("regex=r\"^[a-z]+$\"", self.api_source)
