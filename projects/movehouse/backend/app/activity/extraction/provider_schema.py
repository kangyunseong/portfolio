"""Small provider schema; strict Pydantic validation remains local.

Gemini JSON Schema forbids non-$ siblings next to $ref. Pydantic emits these
for Field(description=...). Inline local refs and avoid nested grammar bounds;
keep the actual size/range constraints in the response models instead.
"""

from copy import deepcopy
import base64
import binascii
import struct


def validate_payload(body, model):
    """Validate our REST request subset offline; not a promise of Google acceptance."""
    if set(body) != {"contents", "generationConfig"}:
        raise ValueError("request_fields")
    config = body["generationConfig"]
    allowed = {
        "maxOutputTokens",
        "thinkingConfig",
        "responseMimeType",
        "responseJsonSchema",
    }
    if set(config) - allowed or config.get("responseMimeType") != "application/json":
        raise ValueError("generation_config")
    if (
        type(config.get("maxOutputTokens")) is not int
        or not 1 <= config["maxOutputTokens"] <= 65536
    ):
        raise ValueError("output_tokens")
    if "thinkingConfig" in config:
        thinking = config["thinkingConfig"]
        if (
            not model.startswith(("gemini-3", "gemini-4"))
            or set(thinking) != {"thinkingLevel"}
            or thinking["thinkingLevel"] not in ("LOW", "MEDIUM", "HIGH")
        ):
            raise ValueError("thinking_config")

    def schema(node):
        if not isinstance(node, dict) or set(node) - {
            "type",
            "description",
            "enum",
            "items",
            "anyOf",
            "properties",
            "additionalProperties",
            "required",
        }:
            raise ValueError("response_schema")
        if set(node.get("required", [])) - set(node.get("properties", {})):
            raise ValueError("schema_required")
        for child in node.get("properties", {}).values():
            schema(child)
        for child in node.get("anyOf", []):
            schema(child)
        if "items" in node:
            schema(node["items"])

    schema(config.get("responseJsonSchema"))
    contents = body["contents"]
    if (
        not isinstance(contents, list)
        or len(contents) != 1
        or set(contents[0]) != {"role", "parts"}
        or contents[0]["role"] != "user"
    ):
        raise ValueError("contents")
    parts = contents[0]["parts"]
    # One full original plus at most six bounded review crops, and text.
    if (
        not isinstance(parts, list)
        or not 1 <= len(parts) <= 8
        or set(parts[0]) != {"text"}
        or not isinstance(parts[0]["text"], str)
        or not parts[0]["text"]
    ):
        raise ValueError("text_part")
    total_image_bytes = 0
    for part in parts[1:]:
        if set(part) != {"inlineData"}:
            raise ValueError("image_part")
        inline = part["inlineData"]
        if set(inline) != {"mimeType", "data"} or inline["mimeType"] != "image/png":
            raise ValueError("image_type")
        try:
            raw = base64.b64decode(inline["data"], validate=True)
        except (ValueError, TypeError, binascii.Error):
            raise ValueError("image_base64") from None
        if len(raw) > 8 * 1024 * 1024 or raw[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError("image_png")
        total_image_bytes += len(raw)
        if total_image_bytes > 12 * 1024 * 1024:
            raise ValueError("total_image_bytes")
        offset = 8
        kinds = []
        while offset + 12 <= len(raw):
            size = struct.unpack(">I", raw[offset : offset + 4])[0]
            chunk = raw[offset + 4 : offset + 8 + size]
            if (offset == 8 and (chunk[:4] != b"IHDR" or size != 13)) or (
                chunk[:4] == b"IEND" and size != 0
            ):
                raise ValueError("image_png_structure")
            if (
                offset + 12 + size > len(raw)
                or binascii.crc32(chunk)
                != struct.unpack(">I", raw[offset + 8 + size : offset + 12 + size])[0]
            ):
                raise ValueError("image_png_chunk")
            kinds.append(chunk[:4])
            offset += size + 12
        if (
            offset != len(raw)
            or not kinds
            or kinds[0] != b"IHDR"
            or kinds[-1] != b"IEND"
            or b"IDAT" not in kinds
            or not all(struct.unpack(">II", raw[16:24]))
        ):
            raise ValueError("image_png_structure")


def provider_schema(model):
    root = model.model_json_schema()
    definitions = root.get("$defs", {})
    allowed = {
        "type",
        "description",
        "enum",
        "items",
        "anyOf",
        "properties",
        "additionalProperties",
        "required",
    }

    def convert(node, seen=()):
        if isinstance(node, list):
            return [convert(item, seen) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            ref = node["$ref"]
            if not ref.startswith("#/$defs/") or ref in seen:
                raise ValueError("Unsupported schema reference")
            node = {
                **deepcopy(definitions[ref.removeprefix("#/$defs/")]),
                **{k: v for k, v in node.items() if k != "$ref"},
            }
            seen = (*seen, ref)
        output = {}
        for key, value in node.items():
            if key not in allowed:
                continue
            output[key] = (
                {k: convert(v, seen) for k, v in value.items()}
                if key == "properties"
                else convert(value, seen)
            )
        return output

    return convert(root)
