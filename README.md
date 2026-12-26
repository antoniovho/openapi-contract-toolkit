# OpenAPI Contract Toolkit

Toolkit para proyectos Python con `uv` que consumen contratos OpenAPI publicados
como assets inmutables de GitHub Releases. Descarga cada contrato con su
checksum, y genera de forma reproducible código de servidor o cliente.

La configuración vive en el `pyproject.toml` del proyecto consumidor. Los
contratos descargados y el código generado deben poder recrearse, por lo que no
se editan manualmente.

## Requisitos

- Python >= 3.12
- `uv`
- Node.js >= 22
- `npm`/`npx` cuando se use el wrapper de OpenAPI Generator.
- Un contrato publicado como asset de una GitHub Release y su SHA-256.

Para una Release privada, configura `GITHUB_TOKEN` en el entorno antes de
sincronizar el contrato.

## Instalar En Un Proyecto Consumidor

Añade el wheel de una Release concreta al grupo que uses para desarrollo o
generación. La URL contiene una versión inmutable; después `uv lock` registra
el hash del wheel en `uv.lock`.

```toml
[project.optional-dependencies]
dev = [
  "openapi-contract-toolkit @ https://github.com/antoniovho/openapi-contract-toolkit/releases/download/v0.3.1/openapi_contract_toolkit-0.3.1-py3-none-any.whl",
]
```

Después actualiza e instala el entorno:

```bash
uv lock
uv sync --extra dev --locked
```

El paquete proporciona estos comandos:

```text
contract-sync
contract-update
generate-source
```

## Configurar Contratos Y Generadores

Añade esta configuración al `pyproject.toml` consumidor. Un contrato indica
qué asset de Release descargar; cada generador referencia uno de esos contratos.

```toml
[tool.openapi-contracts]
generator-command = "npx --yes @openapitools/openapi-generator-cli@2.41.0"
generator-version = "7.27.0"

[tool.openapi-contracts.contracts.test-service]
version = "0.1.1"
repository = "antoniovho/app-devtools"
tag = "test-service-api-v{version}"
artifact = "test-service-api-{version}.yml"
sha256 = "ac7d05caca3ad57a88be8892561c83f980ec81dbcc3db33748af45aa818c286c"
output = "contracts/open_api/test-service-api.yml"

[tool.openapi-contracts.contracts.catalog-service]
version = "1.4.2"
repository = "my-org/contracts"
tag = "catalog-service-api-v{version}"
artifact = "catalog-service-api-{version}.yml"
sha256 = "REPLACE_WITH_RELEASE_SHA256"
output = "contracts/open_api/catalog-service-api.yml"

[tool.openapi-contracts.generators.rest.server.test-service-server]
contract = "test-service"
generator = "python-fastapi"
output = "generated/test_service_server"
package-name = "test_service_server"
sourceFolder = ""
template-profile = "python-fastapi-http"

[tool.openapi-contracts.generators.rest.client.catalog-client]
contract = "catalog-service"
generator = "python"
output = "generated/catalog_client"
package-name = "catalog_client"
sourceFolder = ""
```

`repository`, `tag` y `artifact` forman la URL de descarga. Para el contrato
`test-service` anterior, el toolkit descarga:

```text
https://github.com/antoniovho/app-devtools/releases/download/test-service-api-v0.1.1/test-service-api-0.1.1.yml
```

`output` es una ruta relativa al directorio que contiene el `pyproject.toml`.
Los generadores pueden crear un proyecto completo en esa ruta, incluyendo su
propio `pyproject.toml`, pruebas y ficheros de contenedor. Por ello, usa un
directorio aislado dentro de `generated/`. `package-name` identifica el paquete
Python dentro de ese proyecto. Las propiedades no reservadas, como
`sourceFolder`, se reenvían a OpenAPI Generator; `sourceFolder = ""` evita una
carpeta fuente adicional.

## Generar Un Servidor

Desde la raíz del proyecto consumidor, primero descarga y verifica el contrato
fijado; después genera el servidor configurado:

```bash
uv run contract-sync test-service
uv run generate-source --rest-server --api test-service-server
```

El argumento de `--api` es el último componente de la sección TOML:
`[tool.openapi-contracts.generators.rest.server.test-service-server]`.
El proyecto generado queda en `generated/test_service_server`; consulta su
README y configuración para integrarlo o ejecutarlo.

El generador vuelve a comprobar el SHA-256 del contrato local. No descarga
implícitamente para que sincronización y generación puedan revisarse por
separado.

Para regenerar desde cero, elimina manualmente el directorio de salida solo si
has revisado que no contiene cambios que necesites conservar.

## Generar Un Cliente

Un cliente sigue el mismo flujo, pero selecciona el rol `client` y su nombre:

```bash
uv run contract-sync catalog-service
uv run generate-source --rest-client --api catalog-client
```

Puedes configurar varios servidores y clientes para el mismo contrato, cada
uno con su propio nombre, generador, paquete y directorio de salida.

## Perfil FastAPI Incluido

`template-profile = "python-fastapi-http"` aplica la plantilla genérica incluida
en el toolkit para que FastAPI convierta correctamente cualquier parámetro HTTP
que recibe como texto. Usa el tipo ya resuelto por OpenAPI Generator, por lo
que cubre enteros, números, booleanos, enums, UUID, fechas y listas sin una
tabla de tipos ni plantillas por proyecto. Mantiene la validación estricta de
los cuerpos JSON. También declara en el decorador de FastAPI el código de la
respuesta primaria `2xx` del contrato, evitando que respuestas `201` o `202`
se envíen erróneamente como `200`.

Los cuerpos binarios declarados con `format: binary` se entregan a los métodos
del controlador como `bytes`, sin decodificación JSON. El endpoint generado
acepta únicamente los media types declarados por el contrato (incluidos
parámetros como `charset`) y devuelve `415` si falta o no se admite
`Content-Type`. Las respuestas binarias se envían como bytes sin serializar y
con el media type declarado; el OpenAPI generado en runtime anuncia ese mismo
tipo de contenido. Las operaciones JSON conservan su validación y
serialización actuales.

Para este perfil, la primera respuesta declarada en `responses` debe ser la
respuesta primaria de éxito (`2xx`): el generador utiliza su código como
`status_code`. Las respuestas de error deben declararse después. Aunque los
ficheros YAML preservan ese orden, OpenAPI modela `responses` como un mapa; por
tanto, es una convención del perfil de generación y no una semántica del
estándar. El perfil es exclusivo con `template-dir`, que continúa disponible
para personalizaciones específicas y se resuelve respecto al `pyproject.toml`.

El perfil genera los modelos `oneOf` como `RootModel` de Pydantic v2: FastAPI
valida y serializa directamente el JSON del contrato, sin exponer
`actual_instance` ni metadatos internos. Se exige exactamente una variante,
incluidas uniones sin discriminador; el esquema conserva `oneOf` y sus
referencias de discriminador. Los métodos `from_dict`, `from_json`, `to_dict`
y `to_json`, y la propiedad `actual_instance`, siguen disponibles. Para
construcción directa se usa el valor posicional o `root=`, no
`actual_instance=`.

## Actualizar Un Contrato

Actualizar una dependencia es explícito. El comando descarga el asset de la
versión solicitada, calcula su SHA-256, actualiza únicamente `version` y
`sha256` en el `pyproject.toml`, y sustituye el contrato local solo si la
descarga es válida:

```bash
uv run contract-update test-service --version 0.1.2
uv run generate-source --rest-server --api test-service-server
```

Revisa y confirma el cambio en `pyproject.toml` antes de incorporarlo. Para
ensayar los comandos sin cambiar archivos:

```bash
uv run contract-sync test-service --dry-run
uv run contract-update test-service --version 0.1.2 --dry-run
uv run generate-source --rest-server --api test-service-server --dry-run
```

## Versiones Del Generador

`generator-command` fija el wrapper de Node y `generator-version` fija la
versión del motor de OpenAPI Generator:

```toml
[tool.openapi-contracts]
generator-command = "npx --yes @openapitools/openapi-generator-cli@2.41.0"
generator-version = "7.27.0"
```

El wrapper ignora las variables de entorno y solo lee `generator-cli.version`
de su fichero de configuración. Por eso, cuando el comando es el wrapper, el
toolkit escribe un `openapitools.json` temporal con esa versión y lo pasa con
`--openapitools`. Conserva el resto de ajustes del `openapitools.json` del
proyecto, si existe (por ejemplo `storageDir`), pero nunca lo modifica ni lo
crea, y su `generator-cli.version` deja de tener efecto.

Mantén estos valores en control de versiones. `OPENAPI_GENERATOR_CMD` y
`OPENAPI_GENERATOR_VERSION` permiten overrides temporales para diagnóstico o
CI; las variables de entorno tienen prioridad sobre la configuración del
proyecto. Los comandos que no son el wrapper, como
`java -jar openapi-generator-cli-7.27.0.jar`, o que ya pasan `--openapitools`,
se ejecutan sin cambios y eligen su propia versión.

## Desarrollo Del Toolkit

El repositorio fija Python `3.12.12` y `uv 0.10.6` en `.tool-versions`. Con
`asdf` configurado:

```bash
asdf install
uv sync --locked --extra test
uv run python -m unittest discover -s tests -v
```

Las regresiones de generación real requieren Java y el JAR de OpenAPI Generator
`7.27.0`. CI lo descarga de Maven Central y ejecuta estas pruebas sin mocks del
generador:

```bash
OPENAPI_GENERATOR_JAR=/ruta/openapi-generator-cli-7.27.0.jar \
  uv run --no-sync python -m unittest discover -s tests/integration -v
```

Verifican modelos y routers FastAPI generados: JSON `oneOf`, aliases,
discriminadores, rechazo de variantes inválidas o ambiguas, tipos escalares,
`null`, asignación validada, presencia de campos PATCH y transporte binario:
bytes exactos, media types, rechazo `415` y comportamiento JSON no afectado.
También verifican por HTTP UUID válidos, omitidos e inválidos y patrones de
query parameters, además de la omisión de propiedades opcionales no-nullable
sin perder los `null` permitidos o requeridos en modelos anidados.
CI ejecuta estas regresiones en Python 3.12 y 3.14.

Cada Release publica un wheel, un sdist y `SHA256SUMS`. Los proyectos
consumidores deben fijar una URL de wheel de Release concreta, actualizar el
lockfile y revisar el cambio de versión deliberadamente.
Durante la revisión de una corrección aún no publicada, se puede fijar una
dependencia Git a su SHA completo y versionar el lockfile. La generación acepta
el contrato local si coincide con el SHA-256 configurado; no requiere descargar
una release mediante `contract-sync`.
