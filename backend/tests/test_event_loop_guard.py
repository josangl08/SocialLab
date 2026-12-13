# ABOUTME: AST-based guard test verifying async route functions do not execute synchronous Supabase queries in the event loop.

import ast
from pathlib import Path

HTTP_METHODS = {"get", "post", "put", "delete", "patch", "options", "head", "api_route"}


def _is_route_decorator(dec: ast.AST) -> bool:
    """Check if decorator matches @router.<method> or @app.<method>."""
    func = dec.func if isinstance(dec, ast.Call) else dec
    if isinstance(func, ast.Attribute):
        if func.attr.lower() in HTTP_METHODS:
            if isinstance(func.value, ast.Name) and func.value.id in {"router", "app"}:
                return True
            if isinstance(func.value, ast.Attribute) and func.value.attr in {"router", "app"}:
                return True
    return False


def _is_to_thread_call(call_node: ast.Call) -> bool:
    """Check if a call is asyncio.to_thread, anyio.to_thread.run_sync, or to_thread."""
    func = call_node.func
    if isinstance(func, ast.Attribute) and func.attr in {"to_thread", "run_sync"}:
        return True
    if isinstance(func, ast.Name) and func.id == "to_thread":
        return True
    return False


def _is_execute_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "execute"
    )


def _blocking_helper_names(tree: ast.Module) -> set[str]:
    """Module-level sync functions that run .execute() themselves (e.g. ownership checks)."""
    return {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and any(_is_execute_call(sub) for sub in ast.walk(node))
    }


def _find_blocking_execute_calls(routes_dir: Path) -> list[dict]:
    """Find .execute() calls, or calls to sync helpers of the same file that run them,
    in async def route handlers outside to_thread."""
    violations = []

    for file_path in sorted(routes_dir.glob("*.py")):
        if file_path.name.startswith("__"):
            continue

        with open(file_path, "r", encoding="utf-8") as f:
            try:
                tree = ast.parse(f.read(), filename=str(file_path))
            except SyntaxError:
                continue

        blocking_helpers = _blocking_helper_names(tree)

        for node in tree.body:
            if not isinstance(node, ast.AsyncFunctionDef):
                continue

            if not any(_is_route_decorator(dec) for dec in node.decorator_list):
                continue

            # Build parent mapping to traverse up from any child node
            parent_map = {}
            for parent in ast.walk(node):
                for child in ast.iter_child_nodes(parent):
                    parent_map[child] = parent

            safe_scopes = set()
            safe_func_names = set()

            # Detect functions or lambdas passed to asyncio.to_thread(...)
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and _is_to_thread_call(sub) and sub.args:
                    arg0 = sub.args[0]
                    if isinstance(arg0, ast.Lambda):
                        safe_scopes.add(arg0)
                    elif isinstance(arg0, ast.Name):
                        safe_func_names.add(arg0.id)

            # Local functions whose names are passed to to_thread
            for sub in ast.walk(node):
                if (
                    isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and sub.name in safe_func_names
                ):
                    safe_scopes.add(sub)

            # Look for .execute(...) or blocking-helper calls that are not in safe_scopes
            for sub in ast.walk(node):
                is_helper_call = (
                    isinstance(sub, ast.Call)
                    and isinstance(sub.func, ast.Name)
                    and sub.func.id in blocking_helpers
                )
                if _is_execute_call(sub) or is_helper_call:
                    curr = sub
                    safe = False
                    while curr in parent_map:
                        curr = parent_map[curr]
                        if curr in safe_scopes:
                            safe = True
                            break
                    if not safe:
                        violations.append(
                            {
                                "file": file_path.name,
                                "function": node.name,
                                "line": sub.lineno,
                            }
                        )

    return violations


def test_no_synchronous_supabase_execute_in_async_routes():
    """Verify that no async route function executes synchronous Supabase queries in the event loop.

    Routes performing synchronous I/O (.execute()) must either:
    1. Be declared as sync 'def' so FastAPI executes them in the worker threadpool.
    2. Wrap the synchronous execution inside 'asyncio.to_thread(...)'.
    """
    routes_dir = Path(__file__).resolve().parent.parent / "routes"
    assert routes_dir.exists(), f"Routes directory not found: {routes_dir}"

    violations = _find_blocking_execute_calls(routes_dir)

    if violations:
        details = "\n".join(f"  - {v['file']}:{v['line']} in '{v['function']}'" for v in violations)
        msg = (
            f"Found {len(violations)} synchronous .execute() call(s) inside async def routes.\n"
            f"Either convert the route to 'def' (if it has no real await) or wrap the call with asyncio.to_thread:\n"
            f"{details}"
        )
        assert not violations, msg
