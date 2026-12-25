"""ЛР 1. Статическая проверка зафиксированных версий Ticket System API.

Из корня репозитория: python check.py lab1-start baseline-attempt-1
Без аргументов проверяется HEAD. Файлы рабочей папки не изменяются.
Код возврата 0 означает, что измерение выполнено, 2 — ошибку проверки.
"""
import ast
import io
import subprocess
import sys
import zipfile
from collections import Counter

WRITES = {"post", "put", "patch", "delete"}
SESSIONS = {"db", "self.db", "session", "self.session", "Session"}
QUERIES = {"select", "insert", "update", "delete", "text"}
MODELS = {"Ticket", "User", "Comment", "Tag"}
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def calls(node):
    return [n for n in ast.walk(node) if isinstance(n, ast.Call)]


def local_nodes(node):
    """Тело одного метода без кода вложенных функций и классов."""
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, (*FUNCTIONS, ast.ClassDef, ast.Lambda)):
            yield child
            yield from local_nodes(child)


def missing_refresh(fn):
    # K4. В текущем проекте сервисы возвращают ORM-объект по имени.
    # Проверяем порядок строк, без моделирования всех ветвей исполнения.
    if not fn.returns or ast.unparse(fn.returns).split(".")[-1] not in MODELS:
        return
    last_commit = None
    refreshed = set()
    for node in sorted(local_nodes(fn), key=lambda n: getattr(n, "lineno", 0)):
        if isinstance(node, ast.Call):
            owner, _, method = ast.unparse(node.func).rpartition(".")
            if owner in SESSIONS and method == "commit":
                last_commit = owner
                refreshed.clear()
            elif owner == last_commit and method == "refresh" and node.args:
                refreshed.add(ast.unparse(node.args[0]))
        if last_commit and isinstance(node, ast.Return) and isinstance(node.value, ast.Name):
            if node.value.id not in refreshed:
                yield node


def protected_action(fn):
    # K5. В tickets.py изменяющие операции над существующей заявкой
    # требуют agent/admin. Создание заявки и чтение сюда не входят.
    for dec in fn.decorator_list:
        if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
            continue
        path = dec.args[0] if dec.args else next(
            (k.value for k in dec.keywords if k.arg == "path"), None)
        if (dec.func.attr in WRITES and isinstance(path, ast.Constant)
                and str(path.value).startswith("/{")):
            return True
    return False


def has_guard(fn):
    # Проверяем зависимости обработчика, а не случайные упоминания в теле.
    for part in [fn.args, *fn.decorator_list]:
        for call in calls(part):
            if ast.unparse(call.func).split(".")[-1] != "Depends":
                continue
            args = call.args or [k.value for k in call.keywords if k.arg == "dependency"]
            if args and ast.unparse(args[0]).split(".")[-1] == "require_agent_or_admin":
                return True
    return False


def check_file(path, source):
    """Одна находка = конкретный вызов, возврат или обработчик без защиты."""
    tree = ast.parse(source, filename=path)
    layer = path.split("/")[1] if path.startswith("app/") else "tests"
    if layer == "tests":
        # K7. Один assert может содержать несколько изменяющих запросов.
        for node in ast.walk(tree):
            if isinstance(node, ast.Assert):
                for call in calls(node):
                    owner, _, method = ast.unparse(call.func).rpartition(".")
                    if owner == "client" and method in WRITES:
                        yield 7, call.lineno, f"client.{method} inside assert"
        return

    for call in calls(tree):
        name = ast.unparse(call.func)
        owner, _, method = name.rpartition(".")
        sql = method in QUERIES and owner in {"", "sa", "sqlalchemy"}
        # K1–K3. Не путаем вызов репозитория с обращением к сессии.
        if layer == "routers" and (sql or owner in SESSIONS or method.endswith("Repository")):
            yield 1, call.lineno, f"direct data access in router: {name}"
        if layer == "services" and (sql or (owner in SESSIONS and method in {
                "execute", "query", "get", "scalar", "scalars", "get_one"})):
            yield 2, call.lineno, f"query in service: {name}"
        if layer == "repositories" and method in {"commit", "rollback"}:
            yield 3, call.lineno, f"transaction in repository: {name}"

        # K6. Временные метки моделей и их изменений.
        if layer in {"models", "repositories", "services"} and owner in {
                "datetime", "datetime.datetime", "dt.datetime"} and method in {"now", "utcnow"}:
            zones = call.args or [k.value for k in call.keywords if k.arg == "tz"]
            if method == "utcnow" or not zones or ast.unparse(zones[0]) not in {
                    "timezone.utc", "datetime.timezone.utc", "dt.timezone.utc",
                    "UTC", "datetime.UTC", "dt.UTC"}:
                yield 6, call.lineno, "timestamp without explicit UTC"

    for fn in ast.walk(tree):
        if not isinstance(fn, FUNCTIONS):
            continue
        if layer == "services":
            for ret in missing_refresh(fn):
                yield 4, ret.lineno, f"{fn.name}: missing refresh({ret.value.id}) after commit"
        if path == "app/routers/tickets.py" and protected_action(fn) and not has_guard(fn):
            yield 5, fn.lineno, f"{fn.name}: missing Depends(require_agent_or_admin)"


def measure(ref):
    # Читаем архив коммита в память. Код проекта не импортируем и не запускаем.
    raw = subprocess.check_output([
        "git", "archive", "--format=zip", "--", ref, "app", "tests"
    ])
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        paths = sorted(p for p in archive.namelist() if p.endswith(".py"))
        if not {"app/routers/tickets.py", "tests/test_tickets.py"}.issubset(paths):
            raise ValueError(f"{ref}: expected Ticket System API sources")
        findings = []
        for path in paths:
            for rule, line, msg in check_file(path, archive.read(path)):
                findings.append((rule, path, line, msg))
        print(f"\n{ref}  {archive.comment.decode('ascii')[:12]}  files={len(paths)}")
    counts = Counter()
    for rule, path, line, msg in sorted(findings):
        counts[rule] += 1
        print(f"K{rule}  {path}:{line}  {msg}")
    print("  ".join(f"K{i}={counts[i]}" for i in range(1, 8)))
    print(f"APP={len(findings) - counts[7]}  TESTS={counts[7]}  TOTAL={len(findings)}")


if __name__ == "__main__":
    try:
        for revision in sys.argv[1:] or ["HEAD"]:
            measure(revision)
    except (OSError, ValueError, SyntaxError, subprocess.CalledProcessError, zipfile.BadZipFile) as exc:
        print(f"Check failed: {exc}", file=sys.stderr)
        sys.exit(2)
