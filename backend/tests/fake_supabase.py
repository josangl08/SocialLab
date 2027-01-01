"""Supabase en memoria con filtros reales (eq, neq, gte, lte, in_, or_, not_) para tests."""

from datetime import datetime, timezone
import re
from typing import Any, Dict, List, Optional, Tuple


_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}|$)")


def _parse_instant(val: Any) -> Optional[datetime]:
    if isinstance(val, datetime):
        return val if val.tzinfo is not None else val.replace(tzinfo=timezone.utc)
    if isinstance(val, str) and _ISO_DATE_RE.match(val.strip()):
        try:
            dt = datetime.fromisoformat(val.strip())
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _comparable_pair(row_val: Any, target: Any) -> Tuple[Any, Any]:
    dt_row = _parse_instant(row_val)
    dt_target = _parse_instant(target)
    if dt_row is not None and dt_target is not None:
        return dt_row, dt_target
    if (
        isinstance(row_val, (int, float))
        and not isinstance(row_val, bool)
        and isinstance(target, (int, float))
        and not isinstance(target, bool)
    ):
        return row_val, target
    return str(row_val), str(target)


class _Response:
    __slots__ = ("data", "count", "error")

    def __init__(self, data: Any = None, count: Any = None, error: Any = None):
        self.data = data
        self.count = count
        self.error = error


class _NotProxy:
    def __init__(self, query: "_Query"):
        self._query = query

    def is_(self, col: str, val: Any) -> "_Query":
        if val != "null":
            raise NotImplementedError(f"Uso no soportado de not_.is_: {val!r}")
        self._query.filters.append(lambda r: r.get(col) is not None)
        return self._query

    def __getattr__(self, name: str):
        raise NotImplementedError(f"Uso no soportado de not_.{name}")


def _json_path(row: Dict[str, Any], col: str) -> Any:
    """Valor de una columna o de una ruta JSON (`a->b->0->>c`); None si no existe."""
    value: Any = row
    for key in col.replace("->>", "->").split("->"):
        if isinstance(value, list):
            value = value[int(key)] if int(key) < len(value) else None
        else:
            value = (value or {}).get(key)
    return value


class _Query:
    def __init__(self, store: Dict[str, List[Dict[str, Any]]], table: str):
        self.store, self.table = store, table
        self.filters: List = []
        self.op = "select"
        self.payload: Any = None
        self.on_conflict: str = ""

    def select(self, *_a, **_kw):
        self.op = "select"
        return self

    def insert(self, data):
        self.op, self.payload = "insert", data
        return self

    def update(self, data):
        self.op, self.payload = "update", data
        return self

    def delete(self):
        self.op = "delete"
        return self

    def upsert(self, data, on_conflict: str = ""):
        self.op, self.payload, self.on_conflict = "upsert", data, on_conflict
        return self

    def eq(self, col, val):
        if "->>" in col:
            # Campo JSON como texto (`metadata->>proposal_id`), como PostgREST
            self.filters.append(
                lambda r: _json_path(r, col) is not None and str(_json_path(r, col)) == str(val)
            )
        else:
            self.filters.append(lambda r: r.get(col) == val)
        return self

    def neq(self, col, val):
        self.filters.append(lambda r: r.get(col) is not None and r.get(col) != val)
        return self

    def is_(self, col, val):
        self.filters.append(
            lambda r: _json_path(r, col) is None if val == "null" else _json_path(r, col) == val
        )
        return self

    def gte(self, col, val):
        def _match(r: Dict[str, Any]) -> bool:
            rv = r.get(col)
            if rv is None or val is None:
                return False
            a, b = _comparable_pair(rv, val)
            return a >= b

        self.filters.append(_match)
        return self

    def lte(self, col, val):
        def _match(r: Dict[str, Any]) -> bool:
            rv = r.get(col)
            if rv is None or val is None:
                return False
            a, b = _comparable_pair(rv, val)
            return a <= b

        self.filters.append(_match)
        return self

    def in_(self, col, vals):
        self.filters.append(lambda r: r.get(col) in vals)
        return self

    def or_(self, expr: str):
        term_matchers = []
        for raw_term in expr.split(","):
            term = raw_term.strip()
            if not term:
                continue
            parts = term.split(".", 2)
            if len(parts) == 3 and parts[1] == "eq":
                col, _, raw_val = parts

                def _eq_match(r: Dict[str, Any], c: str = col, rv: str = raw_val) -> bool:
                    curr = r.get(c)
                    if curr is None:
                        return False
                    if isinstance(curr, bool):
                        return str(curr).lower() == rv.lower()
                    return str(curr) == rv

                term_matchers.append(_eq_match)
            elif len(parts) == 3 and parts[1] == "is" and parts[2] == "null":
                col = parts[0]
                term_matchers.append(lambda r, c=col: r.get(c) is None)
            else:
                raise NotImplementedError(f"Término no soportado en or_: {term}")
        self.filters.append(lambda r: any(m(r) for m in term_matchers))
        return self

    @property
    def not_(self) -> _NotProxy:
        return _NotProxy(self)

    def order(self, col, desc=False, *_a, **_kw):
        self._order_by = [*getattr(self, "_order_by", []), (col, desc)]
        return self

    def range(self, start, end):
        self._page = (start, end)
        return self

    def limit(self, n, *_a, **_kw):
        self._limit = n
        return self

    def single(self):
        self._single = True
        return self

    def _match(self, row):
        return all(f(row) for f in self.filters)

    def execute(self) -> _Response:
        rows = self.store.setdefault(self.table, [])
        if self.op == "insert":
            items = self.payload if isinstance(self.payload, list) else [self.payload]
            inserted = []
            for item in items:
                new = {"id": len(rows) + 1, **item}
                rows.append(new)
                inserted.append(dict(new))
            return _Response(data=inserted)
        if self.op == "upsert":
            items = self.payload if isinstance(self.payload, list) else [self.payload]
            explicit_keys = [k.strip() for k in self.on_conflict.split(",") if k.strip()]
            result_rows = []
            for item in items:
                keys = explicit_keys or (["id"] if item.get("id") is not None else [])
                matched_row = None
                if keys:
                    for row in rows:
                        if all(row.get(k) == item.get(k) for k in keys):
                            row.update(item)
                            matched_row = row
                            break
                if matched_row is not None:
                    result_rows.append(dict(matched_row))
                else:
                    new = {"id": len(rows) + 1, **item}
                    rows.append(new)
                    result_rows.append(dict(new))
            return _Response(data=result_rows)
        matched = [r for r in rows if self._match(r)]
        # Como PostgREST: el primer order() manda y los siguientes desempatan
        for col, desc in reversed(getattr(self, "_order_by", [])):

            def _sort_key(r, c=col, d=desc):
                val = r.get(c)
                if val is None:
                    return (1 if not d else -1, "")
                if isinstance(val, (int, float)):
                    return (0, val)
                return (0, str(val))

            try:
                matched.sort(key=_sort_key, reverse=desc)
            except Exception:
                pass
        if getattr(self, "_page", None) is not None:
            matched = matched[self._page[0] : self._page[1] + 1]
        if getattr(self, "_limit", None) is not None:
            matched = matched[: self._limit]
        if self.op == "update":
            for r in matched:
                r.update(self.payload)
        elif self.op == "delete":
            self.store[self.table] = [r for r in rows if not self._match(r)]
        if getattr(self, "_single", False):
            return _Response(data=dict(matched[0]) if matched else None)
        return _Response(data=[dict(r) for r in matched])


class FakeSupabase:
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        self.store = {k: [dict(r) for r in v] for k, v in tables.items()}

    def table(self, name: str) -> _Query:
        return _Query(self.store, name)
