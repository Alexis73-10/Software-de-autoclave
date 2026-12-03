"""Servidor HTTP falso del Software de laboratorio (LAB, 2-dic), solo en
127.0.0.1 y puerto 0. Responde según `respuestas[(método, ruta)]` =
(status, cuerpo dict) o una función (método, ruta, cuerpo) → (status, cuerpo);
`demora_s` simula un servidor lento. Registra cada petición en `peticiones`
(método, ruta, cabeceras, cuerpo)."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class ServidorLaboratorioFalso:
    def __init__(self):
        self.respuestas: dict = {}
        self.peticiones: list = []
        self.demora_s = 0.0
        falso = self

        class Manejador(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _atender(self, metodo):
                largo = int(self.headers.get("Content-Length") or 0)
                crudo = self.rfile.read(largo) if largo else b""
                cuerpo = json.loads(crudo) if crudo else None
                falso.peticiones.append({"metodo": metodo, "ruta": self.path,
                                         "cabeceras": dict(self.headers), "cuerpo": cuerpo})
                if falso.demora_s:
                    time.sleep(falso.demora_s)
                r = falso.respuestas.get((metodo, self.path))
                if r is None:
                    r = falso.respuestas.get((metodo, "*"), (404, {"detail": "no"}))
                if callable(r):
                    r = r(metodo, self.path, cuerpo)
                status, datos = r
                bruto = datos if isinstance(datos, bytes) else json.dumps(datos).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(bruto)))
                    self.end_headers()
                    self.wfile.write(bruto)
                except OSError:
                    pass

            def do_GET(self):
                self._atender("GET")

            def do_POST(self):
                self._atender("POST")

            def do_PUT(self):
                self._atender("PUT")

        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self._srv.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._srv.server_address[1]}"
        self._hilo = threading.Thread(target=self._srv.serve_forever, daemon=True)
        self._hilo.start()

    def cerrar(self):
        self._srv.shutdown()
        self._srv.server_close()


def puerto_cerrado() -> str:
    """URL a un puerto local sin servidor (conexión rechazada)."""
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    puerto = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{puerto}"
