"""OpenAPI Generator command construction and execution."""

from __future__ import annotations
import json
import os
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
from .config import Configuration, Generator
from .sync import verify_contract

class GenerationError(RuntimeError):
    """Raised when OpenAPI source generation cannot complete."""


def template_directory(definition: Generator) -> Path | None:
    """Resolve the template directory selected for a generator definition.

    Built-in profiles make generator fixes reusable across projects. A project
    can still opt into its own ``template-dir`` when it needs unrelated
    customization.
    """
    if definition.template_dir:
        return definition.template_dir
    if definition.template_profile == "python-fastapi-http":
        return Path(__file__).parent / "templates" / "python-fastapi-http"
    return None

def _value(value: object) -> str:
    """Convert a generator property value to its command-line representation.

    Args:
        value: Generator property value to serialize.

    Returns:
        The string representation expected by OpenAPI Generator.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)

def build_command(
    config: Configuration,
    definition: Generator,
    wrapper_config: Path | None = None,
) -> list[str]:
    """Build and validate the OpenAPI Generator command for a definition.

    Args:
        config: Resolved toolkit configuration.
        definition: Generator definition to invoke.
        wrapper_config: Pinned ``openapitools.json`` passed to the Node wrapper.

    Returns:
        Command arguments suitable for ``subprocess.run``.

    Raises:
        ContractSyncError: If the local contract is absent or has an invalid checksum.
        GenerationError: If the generator command is empty.
    """
    contract = config.contracts[definition.contract]
    verify_contract(contract)
    command = generator_command(config)
    if not command:
        raise GenerationError("OPENAPI_GENERATOR_CMD is empty")
    if wrapper_config:
        command += ["--openapitools", str(wrapper_config)]
    command += [
        "generate", "-i", str(contract.output),
        "-g", definition.generator_name,
        "-o", str(definition.output),
    ]
    if template_dir := template_directory(definition):
        command += ["-t", str(template_dir)]
    properties = dict(definition.additional_properties)
    if definition.package_name:
        properties["packageName"] = definition.package_name
    if properties:
        command += [
            "--additional-properties",
            ",".join(f"{k}={_value(v)}" for k, v in properties.items()),
        ]
    return command


_WRAPPER = re.compile(r"(^|/)openapi-generator-cli(@[^/]+)?$")


def generator_command(config: Configuration) -> list[str]:
    """Resolve the generator command, honouring ``OPENAPI_GENERATOR_CMD``."""
    return shlex.split(os.environ.get("OPENAPI_GENERATOR_CMD", config.generator_command))


def generator_version(config: Configuration) -> str | None:
    """Resolve the generator version, honouring ``OPENAPI_GENERATOR_VERSION``."""
    return os.environ.get("OPENAPI_GENERATOR_VERSION") or config.generator_version


def needs_wrapper_config(command: list[str]) -> bool:
    """Tell whether the version must be pinned through the Node wrapper config.

    The wrapper ignores environment variables and only reads
    ``generator-cli.version`` from its configuration file. Direct JAR or
    Docker commands select their version themselves and are left untouched.
    """
    return "--openapitools" not in command and any(
        _WRAPPER.search(part) for part in command
    )


def write_wrapper_config(config: Configuration, version: str, directory: Path) -> Path:
    """Write a wrapper configuration pinned to ``version``.

    Settings from the project ``openapitools.json`` are preserved so options
    such as ``storageDir`` keep working, while the project file itself is
    never modified.
    """
    project_file = config.root / "openapitools.json"
    try:
        settings = json.loads(project_file.read_text()) if project_file.is_file() else {}
    except json.JSONDecodeError as e:
        raise GenerationError(f"Invalid JSON in {project_file}: {e}") from e
    if not isinstance(settings, dict):
        raise GenerationError(f"{project_file} must contain a JSON object")
    cli = settings.setdefault("generator-cli", {})
    if not isinstance(cli, dict):
        raise GenerationError(f"'generator-cli' in {project_file} must be an object")
    cli["version"] = version
    pinned = directory / "openapitools.json"
    pinned.write_text(json.dumps(settings, indent=2) + "\n")
    return pinned

def generate(config: Configuration, definition: Generator, dry_run: bool = False) -> None:
    """Generate source code for a configured contract definition.

    Args:
        config: Resolved toolkit configuration.
        definition: Generator definition to invoke.
        dry_run: Whether to print the command without executing it.

    Raises:
        ContractSyncError: If the local contract is absent or has an invalid checksum.
        GenerationError: If the generator executable cannot run successfully.
    """
    version = generator_version(config)
    with tempfile.TemporaryDirectory(prefix="openapi-contracts-") as directory:
        wrapper_config = None
        if version and needs_wrapper_config(generator_command(config)):
            wrapper_config = write_wrapper_config(config, version, Path(directory))
        command = build_command(config, definition, wrapper_config)
        print(" ".join(shlex.quote(p) for p in command))
        if dry_run:
            return
        definition.output.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(command, cwd=config.root, check=True)
        except FileNotFoundError as e:
            raise GenerationError(f"Generator executable not found: {command[0]}") from e
        except subprocess.CalledProcessError as e:
            raise GenerationError(f"Generator failed with exit code {e.returncode}") from e
