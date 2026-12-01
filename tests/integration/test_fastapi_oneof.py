import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError


class FastApiOneOfTest(unittest.TestCase):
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
                str(root / "tests/fixtures/fastapi-oneof.yml"),
                "-g",
                "python-fastapi",
                "-t",
                str(root / "tools/openapi_contracts/templates/python-fastapi-http"),
                "-o",
                directory.name,
                "--additional-properties",
                "packageName=oneof_contract,sourceFolder=",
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
        cls.envelope = importlib.import_module(
            "oneof_contract.models.choice_envelope"
        ).ChoiceEnvelope
        cls.choice = importlib.import_module("oneof_contract.models.target_choice").TargetChoice
        cls.ambiguous = importlib.import_module(
            "oneof_contract.models.ambiguous_choice"
        ).AmbiguousChoice
        cls.scalar = importlib.import_module("oneof_contract.models.scalar_choice").ScalarChoice
        cls.nullable = importlib.import_module(
            "oneof_contract.models.nullable_choice"
        ).NullableChoice
        base = importlib.import_module("oneof_contract.apis.choices_api_base").BaseChoicesApi
        presence = importlib.import_module("oneof_contract.models.patch_presence").PatchPresence

        class Controller(base):
            async def create_choice(self, choice_envelope):
                return choice_envelope

            async def patch_choice(self, patch_choice):
                return presence(fields=sorted(patch_choice.model_fields_set))

        cls.application = FastAPI()
        cls.application.include_router(
            importlib.import_module("oneof_contract.apis.choices_api").router
        )

    def test_when_nested_union_is_validated_expect_native_json_round_trip(self) -> None:
        payload = {"choice": {"kind": "HTTP", "profileName": "runtime"}, "displayName": "Example"}

        result = self.envelope.model_validate(payload)

        self.assertEqual(json.loads(result.model_dump_json(by_alias=True)), payload)
        self.assertEqual(result.choice.actual_instance.profile_name, "runtime")

    def test_when_generated_router_receives_union_expect_201_and_flat_wire_shape(self) -> None:
        payload = {"choice": {"kind": "HTTP", "profileName": "runtime"}, "displayName": "Example"}
        with TestClient(self.application) as client:
            response = client.post("/choices", json=payload)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), payload)

    def test_when_union_is_invalid_expect_422_before_controller(self) -> None:
        choices = [
            {"kind": "UNKNOWN", "profileName": "runtime"},
            {"kind": "HTTP"},
            {"actual_instance": {"kind": "HTTP", "profileName": "runtime"}},
            None,
        ]
        with TestClient(self.application) as client:
            for choice in choices:
                with self.subTest(choice=choice):
                    response = client.post(
                        "/choices", json={"choice": choice, "displayName": "Example"}
                    )

                    self.assertEqual(response.status_code, 422)

    def test_when_multiple_variants_match_expect_oneof_rejection(self) -> None:
        with self.assertRaisesRegex(ValidationError, "exactly one matching schema.*found 2"):
            self.ambiguous.model_validate({"value": "ambiguous"})

    def test_when_scalar_or_array_is_supplied_expect_json_types_preserved(self) -> None:
        for value in ("1", 1, True, ["one", "two"]):
            with self.subTest(value=value):
                result = self.scalar.model_validate(value)

                self.assertEqual(json.loads(result.model_dump_json()), value)
                self.assertIs(type(result.root), type(value))

    def test_when_nullable_union_is_null_expect_json_null(self) -> None:
        result = self.nullable.model_validate_json("null")

        self.assertIsNone(result.root)
        self.assertEqual(result.model_dump_json(), "null")

    def test_when_schema_is_exposed_expect_oneof_and_discriminator_references(self) -> None:
        schema = self.choice.model_json_schema()

        self.assertNotIn("anyOf", schema)
        self.assertEqual(
            schema["oneOf"],
            [
                {"$ref": "#/$defs/HttpTarget"},
                {"$ref": "#/$defs/ModelTarget"},
            ],
        )
        self.assertEqual(
            schema["discriminator"],
            {
                "propertyName": "kind",
                "mapping": {"HTTP": "#/$defs/HttpTarget", "MODEL": "#/$defs/ModelTarget"},
            },
        )
        self.assertEqual(set(schema["$defs"]), {"HttpTarget", "ModelTarget"})

    def test_when_patch_omits_fields_expect_null_and_absence_distinguished(self) -> None:
        with TestClient(self.application) as client:
            response = client.patch("/choices", json={"description": None})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"fields": ["description"]})

    def test_when_legacy_codecs_are_used_expect_flat_json_without_wrapper_fields(self) -> None:
        payload = {"kind": "HTTP", "profileName": "runtime"}

        result = self.choice.from_json(json.dumps(payload))

        self.assertEqual(result.to_dict(), payload)
        self.assertEqual(json.loads(result.to_json()), payload)

    def test_when_union_assignment_is_invalid_expect_validation_and_original_value(self) -> None:
        payload = {"kind": "HTTP", "profileName": "runtime"}
        result = self.choice.from_dict(payload)

        with self.assertRaises(ValidationError):
            result.actual_instance = {"kind": "UNKNOWN"}

        self.assertEqual(result.to_dict(), payload)

    def test_when_explicit_null_is_supplied_expect_legacy_codecs_preserve_it(self) -> None:
        payload = {"kind": "MODEL", "model": "test", "label": None}

        result = self.choice.from_dict(payload)

        self.assertEqual(result.to_dict(), payload)
        self.assertEqual(json.loads(result.to_json()), payload)

    def test_when_union_is_recursive_expect_nested_validation_and_serialization(self) -> None:
        recursive = importlib.import_module(
            "oneof_contract.models.recursive_choice"
        ).RecursiveChoice
        payload = {"kind": "BRANCH", "child": {"kind": "LEAF", "value": "example"}}

        result = recursive.model_validate(payload)
        schema = recursive.model_json_schema()

        self.assertEqual(json.loads(result.model_dump_json(by_alias=True)), payload)
        self.assertEqual(schema["$ref"], "#/$defs/RecursiveChoice")
        self.assertEqual(
            schema["$defs"]["RecursiveChoice"]["oneOf"],
            [{"$ref": "#/$defs/BranchNode"}, {"$ref": "#/$defs/LeafNode"}],
        )
        self.assertEqual(
            schema["$defs"]["BranchNode"]["properties"]["child"],
            {"$ref": "#/$defs/RecursiveChoice"},
        )
