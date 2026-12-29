from unittest.mock import patch, MagicMock
from autoclave.installation import backend_guard


def test_write_and_read_backend_pid_roundtrip(tmp_path):
    path = tmp_path / "backend.pid"
    backend_guard.write_backend_pid(4242, path)
    assert backend_guard.read_backend_pid(path) == 4242


def test_read_backend_pid_missing_file_returns_none(tmp_path):
    path = tmp_path / "does_not_exist.pid"
    assert backend_guard.read_backend_pid(path) is None


def test_read_backend_pid_corrupt_content_returns_none(tmp_path):
    path = tmp_path / "backend.pid"
    path.write_text("not-a-pid", encoding="utf-8")
    assert backend_guard.read_backend_pid(path) is None


def test_write_backend_pid_no_lanza_si_falla_la_escritura(tmp_path):
    path = tmp_path / "sub" / "backend.pid"
    with patch("autoclave.installation.backend_guard.Path.write_text", side_effect=PermissionError("denegado")):
        backend_guard.write_backend_pid(4242, path)  # no debe lanzar


def test_is_stale_backend_running_true_when_cmdline_matches():
    with patch("autoclave.installation.backend_guard.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(
            stdout="C:\\Python\\python.exe -m autoclave.backend.main\r\n"
        )
        assert backend_guard.is_stale_backend_running(1234) is True


def test_is_stale_backend_running_false_when_cmdline_different():
    with patch("autoclave.installation.backend_guard.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(stdout="notepad.exe\r\n")
        assert backend_guard.is_stale_backend_running(1234) is False


def test_is_stale_backend_running_false_when_subprocess_raises():
    with patch("autoclave.installation.backend_guard.subprocess.run") as mock_run:
        mock_run.side_effect = Exception("powershell no disponible")
        assert backend_guard.is_stale_backend_running(1234) is False


def test_kill_stale_backend_calls_taskkill_con_pid():
    with patch("autoclave.installation.backend_guard.subprocess.run") as mock_run:
        backend_guard.kill_stale_backend(4321)
        mock_run.assert_called_once()
        args = mock_run.call_args[0][0]
        assert args == ["taskkill", "/PID", "4321", "/F"]


def test_kill_stale_backend_no_lanza_si_taskkill_falla():
    with patch("autoclave.installation.backend_guard.subprocess.run", side_effect=Exception("taskkill no disponible")):
        backend_guard.kill_stale_backend(4321)  # no debe lanzar


def test_cleanup_stale_backend_mata_proceso_huerfano(tmp_path):
    path = tmp_path / "backend.pid"
    backend_guard.write_backend_pid(9999, path)

    with patch("autoclave.installation.backend_guard.pid_existe", return_value=True), \
         patch("autoclave.installation.backend_guard.is_stale_backend_running", return_value=True) as mock_is_stale, \
         patch("autoclave.installation.backend_guard.kill_stale_backend") as mock_kill:
        backend_guard.cleanup_stale_backend(path)

        mock_is_stale.assert_called_once_with(9999)
        mock_kill.assert_called_once_with(9999)


def test_cleanup_stale_backend_no_mata_si_no_esta_huerfano(tmp_path):
    path = tmp_path / "backend.pid"
    backend_guard.write_backend_pid(9999, path)

    with patch("autoclave.installation.backend_guard.is_stale_backend_running", return_value=False), \
         patch("autoclave.installation.backend_guard.kill_stale_backend") as mock_kill:
        backend_guard.cleanup_stale_backend(path)

        mock_kill.assert_not_called()


def test_cleanup_stale_backend_no_abre_powershell_si_el_pid_no_existe(tmp_path):
    path = tmp_path / "backend.pid"
    backend_guard.write_backend_pid(9999, path)
    with patch("psutil.pid_exists", return_value=False), \
         patch("autoclave.installation.backend_guard.subprocess.run") as mock_run:
        backend_guard.cleanup_stale_backend(path)
        mock_run.assert_not_called()


def test_pid_existe_ante_un_error_deja_decidir_a_powershell():
    with patch("psutil.pid_exists", side_effect=OSError("negado")):
        assert backend_guard.pid_existe(9999) is True


def test_cleanup_stale_backend_no_hace_nada_sin_pid_file(tmp_path):
    path = tmp_path / "no_existe.pid"

    with patch("autoclave.installation.backend_guard.is_stale_backend_running") as mock_is_stale, \
         patch("autoclave.installation.backend_guard.kill_stale_backend") as mock_kill:
        backend_guard.cleanup_stale_backend(path)

        mock_is_stale.assert_not_called()
        mock_kill.assert_not_called()


# Arranque limpio (9-dic): Autoclave.exe no tiene consola; PowerShell y
# taskkill deben ir sin ventana o se ve una terminal al abrir el programa.
def test_is_stale_backend_running_sin_ventana_de_consola():
    with patch("autoclave.installation.backend_guard.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(stdout="")
        backend_guard.is_stale_backend_running(1234)
        assert mock_run.call_args.kwargs["creationflags"] == backend_guard._SIN_VENTANA


def test_kill_stale_backend_sin_ventana_de_consola():
    with patch("autoclave.installation.backend_guard.subprocess.run") as mock_run:
        backend_guard.kill_stale_backend(4321)
        assert mock_run.call_args.kwargs["creationflags"] == backend_guard._SIN_VENTANA


def test_programas_de_consola_del_producto_van_sin_ventana():
    """Toda llamada de subprocess del producto a un programa de consola de
    Windows lleva creationflags (CREATE_NO_WINDOW)."""
    import ast
    from pathlib import Path
    consola = {"powershell", "powershell.exe", "taskkill", "netsh", "icacls",
               "shutdown", "schtasks", "tasklist", "cmd"}
    raiz = Path(__file__).resolve().parents[1] / "src" / "autoclave"
    faltan = []
    for py in raiz.rglob("*.py"):
        arbol = ast.parse(py.read_text(encoding="utf-8"))
        for nodo in ast.walk(arbol):
            if not (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute)
                    and nodo.func.attr in {"run", "Popen", "call", "check_output", "check_call"}
                    and isinstance(nodo.func.value, ast.Name) and nodo.func.value.id == "subprocess"):
                continue
            if not nodo.args or not isinstance(nodo.args[0], ast.List) or not nodo.args[0].elts:
                continue
            primero = nodo.args[0].elts[0]
            if isinstance(primero, ast.Constant) and str(primero.value).lower() in consola:
                if not any(k.arg == "creationflags" for k in nodo.keywords):
                    faltan.append(f"{py.relative_to(raiz)}:{nodo.lineno}")
    assert not faltan, faltan
