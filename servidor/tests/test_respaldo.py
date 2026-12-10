"""Pruebas de los respaldos cifrados (pendiente A3): AES-256-GCM por bloques, detección de alteraciones y cortes,
rotación, y restauración completa con la bitácora íntegra en SQLite y, si hay pg_dump, en PostgreSQL."""
import io
import os
import shutil
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from nevvera import respaldo, servicio
from tests.conftest import Entorno, T0
from tests.test_alertas import crear_excursion

CLAVE = bytes(range(32))


def ida_y_vuelta(datos, clave=CLAVE):
    cifrado = io.BytesIO()
    respaldo.cifrar(io.BytesIO(datos), cifrado, clave)
    claro = io.BytesIO()
    respaldo.descifrar(io.BytesIO(cifrado.getvalue()), claro, clave)
    return cifrado.getvalue(), claro.getvalue()


@pytest.mark.parametrize("largo", [0, 1, respaldo.BLOQUE, respaldo.BLOQUE * 2 + 123])
def test_cifrar_y_descifrar_devuelve_lo_mismo(largo):
    datos = os.urandom(largo)
    cifrado, claro = ida_y_vuelta(datos)
    assert claro == datos and cifrado.startswith(respaldo.MAGIA)


def test_el_respaldo_no_contiene_el_texto_en_claro():
    cifrado, _ = ida_y_vuelta("Carnicería El Roble, Concepción ".encode() * 1000)
    assert "Carnicería".encode() not in cifrado


def test_dos_respaldos_iguales_no_se_ven_iguales():
    datos = b"misma base" * 100
    assert ida_y_vuelta(datos)[0] != ida_y_vuelta(datos)[0]        # nonce aleatorio en cada respaldo


def descifrar(cifrado, clave=CLAVE):
    respaldo.descifrar(io.BytesIO(cifrado), io.BytesIO(), clave)


def test_detecta_un_byte_alterado_en_cualquier_bloque():
    cifrado, _ = ida_y_vuelta(os.urandom(respaldo.BLOQUE * 2 + 10))
    for pos in (len(respaldo.MAGIA) + 7 + 10, respaldo.BLOQUE + 100, len(cifrado) - 1):
        malo = bytearray(cifrado)
        malo[pos] ^= 1
        with pytest.raises(respaldo.RespaldoInvalido):
            descifrar(bytes(malo))


def test_detecta_un_respaldo_cortado_justo_entre_bloques():
    cifrado, _ = ida_y_vuelta(os.urandom(respaldo.BLOQUE * 2 + 10))
    primer_bloque = len(respaldo.MAGIA) + 7 + 4 + respaldo.BLOQUE + 16
    with pytest.raises(respaldo.RespaldoInvalido, match="cortado"):
        descifrar(cifrado[:primer_bloque])


def test_detecta_bloques_cambiados_de_orden():
    cifrado, _ = ida_y_vuelta(os.urandom(respaldo.BLOQUE * 3))
    cab, n = len(respaldo.MAGIA) + 7, 4 + respaldo.BLOQUE + 16
    b0, b1 = cifrado[cab:cab + n], cifrado[cab + n:cab + 2 * n]
    with pytest.raises(respaldo.RespaldoInvalido):
        descifrar(cifrado[:cab] + b1 + b0 + cifrado[cab + 2 * n:])


def test_con_otra_clave_no_se_abre():
    cifrado, _ = ida_y_vuelta(b"datos")
    with pytest.raises(respaldo.RespaldoInvalido):
        descifrar(cifrado, bytes(32))


def test_rechaza_un_archivo_que_no_es_respaldo():
    with pytest.raises(respaldo.RespaldoInvalido, match="No es un respaldo"):
        descifrar(b"PGDMP esto es un volcado sin cifrar")


def test_la_clave_se_crea_una_vez_y_tiene_256_bits(tmp_path):
    ruta = tmp_path / "secretos" / "respaldo.key"
    respaldo.generar_clave(ruta)
    assert len(respaldo.leer_clave(ruta)) == 32
    with pytest.raises(FileExistsError):                # nunca pisa una clave: perderla es perder los respaldos
        respaldo.generar_clave(ruta)


def test_rotar_conserva_los_mas_nuevos(tmp_path):
    for dia in range(1, 6):
        (tmp_path / f"nevvera-2026110{dia}T030000Z.enc").write_bytes(b"x")
    (tmp_path / "otro-archivo.txt").write_bytes(b"x")
    borrados = respaldo.rotar(tmp_path, 3)
    assert [f.name for f in borrados] == ["nevvera-20261101T030000Z.enc", "nevvera-20261102T030000Z.enc"]
    assert sorted(f.name for f in tmp_path.iterdir()) == [
        "nevvera-20261103T030000Z.enc", "nevvera-20261104T030000Z.enc", "nevvera-20261105T030000Z.enc", "otro-archivo.txt"]


def app_con_datos(url, tmp_path):
    """Una aplicación con un local de demostración y una excursión confirmada, para tener bitácora que comparar."""
    ent = Entorno(tmp_path, url=url)
    aid = crear_excursion(ent)
    ent.c.post(f"/api/alertas/{aid}/confirmar", headers={"x-api-key": "encargado1-demo"},
               json={"causa": "Puerta mal cerrada", "acciones": ["Cerré la puerta"]})
    return ent


def resumen(url):
    e = create_engine(url)
    try:
        with Session(e) as db:
            lecturas = db.execute(text("SELECT count(*) FROM lectura")).scalar()
            return lecturas, servicio.verificar_bitacora(db)
    finally:
        e.dispose()


def test_respaldar_y_restaurar_sqlite_con_la_bitacora_integra(tmp_path):
    url = f"sqlite:///{tmp_path}/origen.db"
    ent = app_con_datos(url, tmp_path)
    archivo = respaldo.crear(url, CLAVE, tmp_path / "respaldos", ahora=T0)
    ent.app.state.engine.dispose()
    assert archivo.name == "nevvera-20241028T150000Z.enc" and not list((tmp_path / "respaldos").glob("*.parcial"))
    assert b"Carnicer" not in archivo.read_bytes() and b"SQLite format" not in archivo.read_bytes()
    assert respaldo.verificar(archivo, CLAVE) > 0

    destino = f"sqlite:///{tmp_path}/restaurada.db"
    respaldo.restaurar(archivo, CLAVE, destino)
    original, restaurado = resumen(url), resumen(destino)
    assert restaurado == original and restaurado[0] > 0 and restaurado[1]["integra"] and restaurado[1]["registros"] > 3


def test_restaurar_un_respaldo_alterado_no_toca_la_base(tmp_path):
    url = f"sqlite:///{tmp_path}/origen.db"
    app_con_datos(url, tmp_path).app.state.engine.dispose()
    archivo = respaldo.crear(url, CLAVE, tmp_path / "r")
    datos = bytearray(archivo.read_bytes())
    datos[-5] ^= 1
    archivo.write_bytes(bytes(datos))
    destino = tmp_path / "intacta.db"
    destino.write_bytes(b"")
    with pytest.raises(respaldo.RespaldoInvalido):
        respaldo.restaurar(archivo, CLAVE, f"sqlite:///{destino}")
    assert destino.read_bytes() == b""


def test_la_linea_de_comandos_crea_y_verifica(tmp_path):
    url = f"sqlite:///{tmp_path}/origen.db"
    app_con_datos(url, tmp_path).app.state.engine.dispose()
    clave = tmp_path / "respaldo.key"
    assert respaldo.principal(["clave", str(clave)]) == 0
    assert respaldo.principal(["crear", "--url", url, "--clave", str(clave), "--dir", str(tmp_path / "r")]) == 0
    archivos = sorted((tmp_path / "r").glob("*.enc"))
    assert len(archivos) == 1
    assert respaldo.principal(["verificar", "--archivo", str(archivos[-1]), "--clave", str(clave)]) == 0
    otra = tmp_path / "otra.key"
    respaldo.generar_clave(otra)
    assert respaldo.principal(["verificar", "--archivo", str(archivos[-1]), "--clave", str(otra)]) == 2


PG = os.getenv("NEVVERA_TEST_DB", "")


@pytest.mark.skipif(not PG.startswith("postgresql") or not shutil.which("pg_dump"),
                    reason="requiere NEVVERA_TEST_DB con PostgreSQL y pg_dump en el PATH")
def test_respaldar_y_restaurar_postgresql_con_la_bitacora_integra(tmp_path):
    e = create_engine(PG)
    with e.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    e.dispose()
    ent = app_con_datos(PG, tmp_path)
    ent.app.state.engine.dispose()
    original = resumen(PG)
    archivo = respaldo.crear(PG, CLAVE, tmp_path / "r")
    assert b"PGDMP" not in archivo.read_bytes()[:64]      # el volcado de pg_dump no aparece en claro

    e = create_engine(PG)                                 # se pierde la base
    with e.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    e.dispose()
    respaldo.restaurar(archivo, CLAVE, PG)
    restaurado = resumen(PG)
    assert restaurado == original and restaurado[1]["integra"]


# Copia fuera del servidor (Azure Blob Storage con token SAS)

class Azure:
    """Imita un contenedor de Azure Blob Storage: guarda lo que llega por PUT y responde con los códigos dados."""
    def __init__(self, codigos=()):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        self.recibidos, self.codigos = [], list(codigos)
        azure = self

        class Manejador(BaseHTTPRequestHandler):
            def do_PUT(self):
                cuerpo = self.rfile.read(int(self.headers["Content-Length"]))
                azure.recibidos.append((self.path, {k.lower(): v for k, v in self.headers.items()}, cuerpo))
                codigo = azure.codigos.pop(0) if azure.codigos else 201
                self.send_response(codigo)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), Manejador)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/respaldos?sv=2023&sp=cw&sig=SECRETO"

    def cerrar(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def azure():
    a = Azure()
    yield a
    a.cerrar()


def test_subir_manda_el_respaldo_como_blob_con_su_md5(tmp_path, azure):
    import base64
    import hashlib
    archivo = tmp_path / "nevvera-20261210T030000Z.enc"
    archivo.write_bytes(os.urandom(respaldo.BLOQUE + 10))
    destino = respaldo.subir(archivo, azure.url)
    ruta, cabeceras, cuerpo = azure.recibidos[0]
    assert ruta == "/respaldos/nevvera-20261210T030000Z.enc?sv=2023&sp=cw&sig=SECRETO"
    assert cuerpo == archivo.read_bytes() and cabeceras["x-ms-blob-type"] == "BlockBlob"
    assert cabeceras["content-md5"] == base64.b64encode(hashlib.md5(cuerpo).digest()).decode()
    assert destino.endswith("/respaldos/nevvera-20261210T030000Z.enc") and "SECRETO" not in destino


def test_subir_reintenta_un_error_del_servidor_pero_no_uno_de_permiso(tmp_path):
    archivo = tmp_path / "nevvera-x.enc"
    archivo.write_bytes(b"cifrado")
    a = Azure([503, 201])
    try:
        respaldo.subir(archivo, a.url, espera_s=0)
        assert len(a.recibidos) == 2
    finally:
        a.cerrar()
    a = Azure([403, 201])
    try:
        with pytest.raises(RuntimeError) as e:
            respaldo.subir(archivo, a.url, espera_s=0)
        assert len(a.recibidos) == 1 and "HTTP 403" in str(e.value) and "SECRETO" not in str(e.value)
    finally:
        a.cerrar()


def test_crear_con_subir_deja_la_copia_afuera_y_no_muestra_el_token(tmp_path, azure, capsys):
    base = f"sqlite:///{tmp_path}/b.db"
    create_engine(base).dispose()
    with create_engine(base).begin() as c:
        c.execute(text("CREATE TABLE t (x INTEGER)"))
    clave = tmp_path / "r.key"
    respaldo.generar_clave(clave)
    assert respaldo.principal(["crear", "--url", base, "--clave", str(clave), "--dir", str(tmp_path / "r"),
                               "--subir", azure.url]) == 0
    local = next((tmp_path / "r").glob("nevvera-*.enc"))
    assert azure.recibidos[0][2] == local.read_bytes()
    salida = capsys.readouterr()
    assert "Subido a" in salida.out and "SECRETO" not in salida.out + salida.err
