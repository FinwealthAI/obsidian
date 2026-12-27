"""MCPServer báo lỗi khi tham số sai tên.

Thư viện MCP bỏ qua tham số không có trong tool: LLM gõ sai tên bộ lọc thì vẫn ra kết quả của mọi người, gõ sai tên trường cần ghi
thì vẫn nhận ok. Ở đây tool không chạy, lỗi nêu tên đúng để LLM tự gọi lại. Xét cả đối tượng lồng nhau có khai trường.
Không khai `additionalProperties` trong lược đồ: Gemini từng từ chối khai báo hàm có từ khoá này.
Lỗi và log chỉ có TÊN tham số, không có giá trị. comm-radar có lớp tương tự (mcp_guard.py)."""

from __future__ import annotations

import difflib
import logging
import re
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

log = logging.getLogger(__name__)
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,39}")


def _shown(name: str) -> str:
    return name if _NAME.fullmatch(name) else "(tên không hợp lệ)"


def unknown(schema: dict[str, Any], value: Any, defs: dict[str, Any], at: str = "") -> list[tuple[str, str, list[str]]]:
    """Mỗi tham số lạ: (đường dẫn chỗ chứa, tên, các tên đúng ở chỗ đó). Đối tượng không khai trường (dict tự do) thì bỏ qua."""
    if "$ref" in schema:
        schema = defs.get(schema["$ref"].rsplit("/", 1)[-1], {})
    if "anyOf" in schema:   # khớp một kiểu là đủ; «hoặc null» và kiểu đơn không nói gì về tên trường
        shaped = [o for o in schema["anyOf"] if "$ref" in o or "properties" in o or "items" in o]
        return min((unknown(o, value, defs, at) for o in shaped), key=len, default=[])
    if isinstance(value, list):
        return [f for i, v in enumerate(value) for f in unknown(schema.get("items") or {}, v, defs, f"{at}[{i}]")]
    props = schema.get("properties")
    if not isinstance(value, dict) or props is None:
        return []
    out = [(at, str(k), list(props)) for k in value if k not in props]
    for k, v in value.items():
        if k in props:
            out += unknown(props[k], v, defs, f"{at}.{k}" if at else k)
    return out


class StrictMCP(MCPServer):
    async def call_tool(self, name: str, arguments: dict[str, Any], context: Any = None) -> Any:
        schema = self._tool_input_schema(name)
        odd = unknown({"properties": {}, **schema}, arguments, schema.get("$defs", {})) if schema is not None else []
        if odd:
            parts = []
            for at, key, known in odd[:5]:
                near = difflib.get_close_matches(key, known, 1) if _NAME.fullmatch(key) else []
                parts.append(f"không có tham số {_shown(key)}" + (f" trong {at}" if at else "") + (f" (có phải {near[0]}?)" if near else "")
                             + (f"; dùng được: {', '.join(known)}" if known else "; tool này không nhận tham số"))
            log.info("mcp %s: sai tên tham số %s", name, ", ".join(_shown(k) for _, k, _ in odd[:5]))
            raise ToolError(f"{name} CHƯA chạy: {'. '.join(parts)}. Gọi lại với tên đúng, đừng coi như đã làm.")
        return await super().call_tool(name, arguments, context)
