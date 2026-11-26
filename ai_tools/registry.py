"""Registry of read-only report tools the AI assistant may call.

Every tool wraps an existing report read function and that report's own permission check.
``execute`` re-checks permission on each call, validates arguments against the tool's
declared parameters, runs the query with read-only database credentials, and returns a
small, redacted result. Errors never carry database or customer details.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlencode

from db.connection import get_connection, read_only_connection_mode
from db.report_support import ReportInputError, can_view_menu, resolve_menu_id

from .redaction import compact

logger = logging.getLogger("ai_tools")

MAX_ROWS = 10
MAX_RESULT_CHARS = 3500  # keep tool results small so free-tier token/minute limits are not hit
_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,20}$")


class ToolArgumentError(ValueError):
    """The model sent arguments the tool does not accept."""


@dataclass(frozen=True)
class Param:
    name: str
    kind: str  # "string" | "id" | "date" | "integer" | "enum"
    description: str
    choices: Tuple[str, ...] = ()
    minimum: Optional[int] = None
    maximum: Optional[int] = None

    def schema(self) -> Dict[str, Any]:
        if self.kind == "integer":
            spec: Dict[str, Any] = {"type": "integer"}
            if self.minimum is not None:
                spec["minimum"] = self.minimum
            if self.maximum is not None:
                spec["maximum"] = self.maximum
        elif self.kind == "enum":
            spec = {"type": "string", "enum": list(self.choices)}
        else:
            spec = {"type": "string"}
            if self.kind == "date":
                spec["format"] = "date"
        spec["description"] = self.description
        return spec

    def clean(self, value: Any) -> Any:
        if self.kind == "integer":
            try:
                number = int(value)
            except (TypeError, ValueError):
                raise ToolArgumentError(f"{self.name} must be a whole number.") from None
            if (self.minimum is not None and number < self.minimum) or (self.maximum is not None and number > self.maximum):
                raise ToolArgumentError(f"{self.name} must be between {self.minimum} and {self.maximum}.")
            return number
        text = str(value if value is not None else "").strip()
        if self.kind == "enum":
            if text.lower() not in self.choices:
                raise ToolArgumentError(f"{self.name} must be one of: {', '.join(self.choices)}.")
            return text.lower()
        if self.kind == "date":
            try:
                return date.fromisoformat(text).isoformat()
            except ValueError:
                raise ToolArgumentError(f"{self.name} must be a date in YYYY-MM-DD format.") from None
        if self.kind == "id":
            if not _ID_RE.fullmatch(text):
                raise ToolArgumentError(f"{self.name} is not a valid ID.")
            return text
        if len(text) > 100:
            raise ToolArgumentError(f"{self.name} must be 100 characters or fewer.")
        return text


LIMIT = Param("limit", "integer", "Number of rows to return (1-20, default 10).", minimum=1, maximum=20)
SORT_ORDER = Param("sort_order", "enum", "Sort direction.", choices=("asc", "desc"))


@dataclass(frozen=True)
class ToolSpec:
    name: str
    report: str
    page_url: str
    description: str
    can_use: Callable[[Mapping[str, Any]], bool]
    run: Callable[[Dict[str, Any]], Any]
    params: Tuple[Param, ...] = ()
    link_keys: Mapping[str, str] = field(default_factory=dict)

    def schema(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": f"[{self.report} report] {self.description}",
                "parameters": {
                    "type": "object",
                    "properties": {param.name: param.schema() for param in self.params},
                    "additionalProperties": False,
                },
            },
        }

    def clean_args(self, raw: Any) -> Dict[str, Any]:
        if raw in (None, ""):
            raw = {}
        if not isinstance(raw, Mapping):
            raise ToolArgumentError("Arguments must be a JSON object.")
        allowed = {param.name: param for param in self.params}
        unknown = [key for key in raw if key not in allowed]
        if unknown:
            raise ToolArgumentError(f"Unknown argument(s): {', '.join(map(str, unknown))}. "
                                    f"Allowed: {', '.join(allowed) or 'none'}.")
        return {key: allowed[key].clean(value) for key, value in raw.items()
                if value is not None and value != ""}

    def link(self, args: Mapping[str, Any]) -> str:
        query = {target: args[source] for source, target in self.link_keys.items() if source in args}
        return f"{self.page_url}?{urlencode(query)}" if query else self.page_url


def menu_permission(title: str, slugs: Iterable[str], urls: Sequence[str]) -> Callable[[Mapping[str, Any]], bool]:
    """Permission for reports without their own check: Admin, '*', or a grant of the menu titled ``title``."""
    slug_set = set(slugs)

    def check(user: Mapping[str, Any]) -> bool:
        return can_view_menu(user, slug_set, lambda: resolve_menu_id(lambda: get_connection(), title, urls, -1))
    return check


def any_of(*checks: Callable[[Mapping[str, Any]], bool]) -> Callable[[Mapping[str, Any]], bool]:
    return lambda user: any(check(user) for check in checks)


def _allowed(spec: ToolSpec, user: Mapping[str, Any] | None) -> bool:
    if not user:
        return False
    try:
        return bool(spec.can_use(user))
    except Exception as exc:  # a failing permission check denies access
        logger.warning("Permission check for tool %s failed (%s)", spec.name, type(exc).__name__)
        return False


class ToolRegistry:
    def __init__(self, specs: Iterable[ToolSpec]):
        self._specs: Dict[str, ToolSpec] = {}
        for spec in specs:
            if spec.name in self._specs:
                raise ValueError(f"Duplicate tool name: {spec.name}")
            self._specs[spec.name] = spec

    @property
    def specs(self) -> List[ToolSpec]:
        return list(self._specs.values())

    def get(self, name: str) -> Optional[ToolSpec]:
        return self._specs.get(name)

    def tools_for(self, user: Mapping[str, Any] | None) -> List[ToolSpec]:
        return [spec for spec in self._specs.values() if _allowed(spec, user)]

    def execute(self, name: str, raw_args: Any, user: Mapping[str, Any] | None) -> Dict[str, Any]:
        """Run one tool for one user and return a small, redacted, JSON-safe result."""
        spec = self._specs.get(name)
        if spec is None:
            return {"ok": False, "error": f"Unknown tool '{str(name)[:40]}'."}
        if not _allowed(spec, user):
            return {"ok": False, "report": spec.report,
                    "error": f"The user does not have access to the {spec.report} report."}
        try:
            args = spec.clean_args(raw_args)
        except ToolArgumentError as exc:
            return {"ok": False, "report": spec.report, "error": str(exc)}
        try:
            with read_only_connection_mode():
                result = spec.run(args)
        except (ReportInputError, ToolArgumentError) as exc:
            return {"ok": False, "report": spec.report, "error": str(exc)[:200]}
        except LookupError:
            return {"ok": False, "report": spec.report, "error": "No matching record was found."}
        except Exception as exc:
            logger.error("AI tool %s failed (%s)", spec.name, type(exc).__name__)
            return {"ok": False, "report": spec.report, "error": "The report could not be read right now."}
        return {
            "ok": True,
            "report": spec.report,
            "url": spec.link(args),
            "arguments": args,
            "data": compact(result, MAX_ROWS if "limit" not in args else min(args["limit"], 20), MAX_RESULT_CHARS),
        }
