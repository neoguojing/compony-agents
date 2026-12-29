"""Generate docs/api/openapi.json and docs/api/fastapi.md from the FastAPI app.

Run via `make api-docs` from the repository root. No server or database is
required: the OpenAPI schema is read from the app object at import time.
"""

import json
from pathlib import Path
from typing import Any

from compony_agents.api import app

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = REPO_ROOT / "docs" / "api"

PREAMBLE = """# FastAPI 接口文档(自动生成)

> 本文与 `openapi.json` 由 `make api-docs` 从 `compony_agents.api:app` 导出,请勿手工编辑。
> 运行时交互文档见服务的 `/docs`(Swagger UI)端点;
> AG-UI 的 SSE 事件流不在 OpenAPI 中建模,说明见 [app.md](./app.md)。

"""


def ref_name(ref: str) -> str:
    return ref.rsplit("/", 1)[-1]


def type_label(schema: dict[str, Any]) -> str:
    if not schema:
        return "any"
    if "$ref" in schema:
        return f"[{ref_name(schema['$ref'])}](#data-models)"
    if "anyOf" in schema:
        parts = [type_label(item) for item in schema["anyOf"] if item.get("type") != "null"]
        suffix = " | null" if any(item.get("type") == "null" for item in schema["anyOf"]) else ""
        return " | ".join(parts) + suffix
    if schema.get("type") == "array":
        return f"array<{type_label(schema.get('items', {}))}>"
    base = schema.get("type", "any")
    if enum := schema.get("enum"):
        return f"{base} ({'|'.join(str(v) for v in enum)})"
    if fmt := schema.get("format"):
        return f"{base}<{fmt}>"
    return base


def constraint_notes(schema: dict[str, Any]) -> str:
    notes: list[str] = []
    for key in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "minLength"):
        if key in schema:
            notes.append(f"{key}={schema[key]}")
    if schema.get("maxLength") is not None:
        notes.append(f"maxLength={schema['maxLength']}")
    if "default" in schema:
        notes.append(f"default={json.dumps(schema['default'], ensure_ascii=False)}")
    return ", ".join(notes)


def render_fields(properties: dict[str, Any], required: list[str], out: list[str]) -> None:
    out.append("")
    out.append("| 字段 | 类型 | 必填 | 说明 |")
    out.append("| --- | --- | --- | --- |")
    for name, schema in properties.items():
        label = type_label(schema)
        req = "是" if name in required else "否"
        parts = [schema.get("description", "").strip(), constraint_notes(schema)]
        note = "; ".join(p for p in parts if p)
        out.append(f"| `{name}` | {label} | {req} | {note} |")


def render_operation(method: str, path: str, op: dict[str, Any], out: list[str]) -> None:
    out.append(f"### {method.upper()} `{path}`")
    out.append("")
    if summary := op.get("summary"):
        out.append(f"{summary}  ")
    if description := op.get("description"):
        out.append(f"{description}  ")
    if op_id := op.get("operationId"):
        out.append(f"operationId: `{op_id}`")
    if params := op.get("parameters"):
        out.append("")
        out.append("| 参数 | 位置 | 类型 | 必填 |")
        out.append("| --- | --- | --- | --- |")
        for param in params:
            req = "是" if param.get("required") else "否"
            out.append(
                f"| `{param['name']}` | {param['in']} | "
                f"{type_label(param.get('schema', {}))} | {req} |"
            )
    request_body = op.get("requestBody", {})
    content = request_body.get("content", {})
    required_suffix = "（必填）" if request_body.get("required") else "（可选）"
    for media in (
        "application/json",
        "multipart/form-data",
        "application/x-www-form-urlencoded",
    ):
        body_schema = content.get(media, {}).get("schema", {})
        if not body_schema:
            continue
        out.append("")
        out.append(f"请求体 `{media}`{required_suffix}:`{type_label(body_schema)}`")
        if "$ref" in body_schema:
            out.append("")
            out.append(f"(字段定义见 Data Models 中的 [{ref_name(body_schema['$ref'])}])")
    out.append("")
    out.append("| 响应 | 模型 |")
    out.append("| --- | --- |")
    for code, response in sorted(op.get("responses", {}).items()):
        content = response.get("content", {})
        labels = []
        for media, media_obj in content.items():
            labels.append(f"`{media}` → {type_label(media_obj.get('schema', {}))}")
        out.append(f"| {code} | {response.get('description', '')} {'; '.join(labels) or '—'} |")
    out.append("")


def main() -> None:
    schema = app.openapi()
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / "openapi.json").write_text(
        json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    out: list[str] = [PREAMBLE]
    info = schema.get("info", {})
    out.append(f"服务:`{info.get('title')}` · 版本:`{info.get('version')}`")
    out.append("")
    out.append("## Endpoints")
    out.append("")
    for path, item in sorted(schema.get("paths", {}).items()):
        for method in sorted(item):
            render_operation(method, path, item[method], out)

    out.append("## Data Models")
    out.append("")
    for name, model in sorted(schema.get("components", {}).get("schemas", {}).items()):
        out.append(f"### `{name}`")
        if description := model.get("description"):
            out.append(f"{description}")
        if properties := model.get("properties"):
            render_fields(properties, model.get("required", []), out)
        else:
            out.append("")
        out.append("")

    target = DOCS_DIR / "fastapi.md"
    target.write_text("\n".join(out), encoding="utf-8")
    print(f"generated: {DOCS_DIR / 'openapi.json'}")
    print(f"generated: {target}")


if __name__ == "__main__":
    main()
