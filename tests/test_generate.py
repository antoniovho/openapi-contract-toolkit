import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.openapi_contracts.config import Configuration, Contract, Generator
from tools.openapi_contracts.generate import build_command, generate, template_directory
from tools.openapi_contracts.sync import ContractSyncError


def _configuration(root, command="npx --yes @openapitools/openapi-generator-cli@2.41.0", version="7.27.0"):
    content = b"openapi: 3.0.0\n"
    contract = Contract("catalog", "1.0.0", "org/contracts", "v{version}", "catalog.yaml", hashlib.sha256(content).hexdigest(), root / "catalog.yaml")
    contract.output.write_bytes(content)
    definition = Generator("rest", "client", "catalog-client", "catalog", "python", root / "generated", None, {})
    return Configuration(root, {"catalog": contract}, {}, command, version), definition


def _run_capturing_wrapper_config(configuration, definition):
    captured = {}

    def run(command, **kwargs):
        captured["command"] = command
        if "--openapitools" in command:
            path = Path(command[command.index("--openapitools") + 1])
            if path.is_file():
                captured["config"] = json.loads(path.read_text())

    with patch("tools.openapi_contracts.generate.subprocess.run", side_effect=run):
        generate(configuration, definition)
    return captured


class GenerateTest(unittest.TestCase):
    def test_when_contract_is_valid_expect_generator_command_executed(self):
        content = b"openapi: 3.0.0\n"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            contract = Contract("catalog", "1.0.0", "org/contracts", "v{version}", "catalog.yaml", hashlib.sha256(content).hexdigest(), root / "catalog.yaml")
            contract.output.write_bytes(content)
            definition = Generator("rest", "client", "catalog-client", "catalog", "python", root / "generated", "catalog_client", {"library": "urllib3"}, root / "templates")
            configuration = Configuration(
                root,
                {"catalog": contract},
                {("rest", "client", "catalog-client"): definition},
                "configured-generator",
                "7.10.0",
            )

            with patch.dict(os.environ, {}, clear=True), patch(
                "tools.openapi_contracts.generate.subprocess.run"
            ) as run:
                generate(configuration, definition)

            self.assertEqual(run.call_args.args[0][0], "configured-generator")
            self.assertIn(
                "packageName=catalog_client",
                run.call_args.args[0][run.call_args.args[0].index("--additional-properties") + 1],
            )
            self.assertEqual(run.call_args.args[0][run.call_args.args[0].index("-t") + 1], str(root / "templates"))

    def test_when_environment_overrides_generator_expect_override_used(self):
        content = b"openapi: 3.0.0\n"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            contract = Contract("catalog", "1.0.0", "org/contracts", "v{version}", "catalog.yaml", hashlib.sha256(content).hexdigest(), root / "catalog.yaml")
            contract.output.write_bytes(content)
            definition = Generator("rest", "client", "catalog-client", "catalog", "python", root / "generated", None, {})
            configuration = Configuration(root, {"catalog": contract}, {}, "configured-generator", "7.10.0")

            with patch.dict(
                os.environ,
                {
                    "OPENAPI_GENERATOR_CMD": "override-generator",
                    "OPENAPI_GENERATOR_VERSION": "7.11.0",
                },
                clear=True,
            ), patch("tools.openapi_contracts.generate.subprocess.run") as run:
                generate(configuration, definition)

            self.assertEqual(run.call_args.args[0][0], "override-generator")

    def test_when_wrapper_command_expect_version_pinned_with_project_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project_file = root / "openapitools.json"
            project_file.write_text('{"generator-cli": {"version": "7.29.0", "storageDir": "~/gen"}}')
            configuration, definition = _configuration(root)

            with patch.dict(os.environ, {}, clear=True):
                captured = _run_capturing_wrapper_config(configuration, definition)

            self.assertEqual(captured["config"], {"generator-cli": {"version": "7.27.0", "storageDir": "~/gen"}})
            self.assertLess(captured["command"].index("--openapitools"), captured["command"].index("generate"))
            self.assertIn("7.29.0", project_file.read_text())

    def test_when_version_environment_override_expect_override_pinned(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            configuration, definition = _configuration(root)

            with patch.dict(os.environ, {"OPENAPI_GENERATOR_VERSION": "7.11.0"}, clear=True):
                captured = _run_capturing_wrapper_config(configuration, definition)

            self.assertEqual(captured["config"], {"generator-cli": {"version": "7.11.0"}})
            self.assertFalse((root / "openapitools.json").exists())

    def test_when_command_selects_version_itself_expect_no_wrapper_config(self):
        commands = [
            "java -jar /opt/openapi-generator-cli-7.27.0.jar",
            "openapi-generator-cli --openapitools custom.json",
        ]
        for command in commands:
            with self.subTest(command=command), tempfile.TemporaryDirectory() as directory:
                configuration, definition = _configuration(Path(directory), command)

                with patch.dict(os.environ, {}, clear=True):
                    captured = _run_capturing_wrapper_config(configuration, definition)

                self.assertNotIn("config", captured)
                self.assertEqual(captured["command"][: len(command.split()) + 1], command.split() + ["generate"])

    def test_when_python_fastapi_http_profile_expect_bundled_templates_used(self):
        definition = Generator(
            "rest", "server", "server", "catalog", "python-fastapi",
            Path("generated"), None, {}, template_profile="python-fastapi-http"
        )

        self.assertTrue(
            str(template_directory(definition)).endswith(
                "templates/python-fastapi-http"
            )
        )

    def test_when_python_fastapi_http_profile_expect_primary_success_status_code(self):
        definition = Generator(
            "rest", "server", "server", "catalog", "python-fastapi",
            Path("generated"), None, {}, template_profile="python-fastapi-http"
        )

        template = (template_directory(definition) / "api.mustache").read_text()

        self.assertIn("{{#responses}}\n    {{#-first}}\n    {{#is2xx}}", template)
        self.assertIn("{{#is2xx}}", template)
        self.assertIn("status_code={{code}},", template)

    def test_when_contract_is_missing_expect_no_generator_command(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            contract = Contract("catalog", "1.0.0", "org/contracts", "v{version}", "catalog.yaml", "a" * 64, root / "catalog.yaml")
            definition = Generator("rest", "client", "catalog-client", "catalog", "python", root / "generated", None, {})
            configuration = Configuration(root, {"catalog": contract}, {})

            with self.assertRaisesRegex(ContractSyncError, "Run contract-sync first"):
                build_command(configuration, definition)

    def test_when_contract_is_corrupt_expect_no_generator_command(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            contract = Contract("catalog", "1.0.0", "org/contracts", "v{version}", "catalog.yaml", "a" * 64, root / "catalog.yaml")
            contract.output.write_bytes(b"corrupt")
            definition = Generator("rest", "client", "catalog-client", "catalog", "python", root / "generated", None, {})
            configuration = Configuration(root, {"catalog": contract}, {})

            with self.assertRaisesRegex(ContractSyncError, "SHA-256 mismatch"):
                build_command(configuration, definition)
