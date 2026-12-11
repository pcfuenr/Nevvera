"""Verificador de reportes de Nevvera. Solo usa la biblioteca estándar, así lo puede correr cualquier fiscalizador.

El reporte CSV termina con una línea "sha256,<código>" que es el SHA-256 de todas las líneas anteriores.
Si alguien cambia una sola cifra del reporte, el código ya no coincide.

Ojo: este verificador fuera de línea solo comprueba que el código corresponde al contenido. Quien altere el archivo
puede recalcular el código. La verificación completa es la del servidor (POST /api/reporte/verificar), que además exige
que el código sea el de un reporte que el servidor emitió.

Uso: python -m nevvera.verificar_reporte nevvera_reporte.csv      (sale con código 0 si es íntegro, 1 si no)
"""
import hashlib
import sys


def verificar(texto):
    cuerpo, _, ultima = texto.rstrip("\n").rpartition("\n")
    if not ultima.startswith("sha256,"):
        return {"integro": False, "motivo": "El archivo no termina con una línea sha256"}
    esperado, calculado = ultima.split(",", 1)[1].strip(), hashlib.sha256(cuerpo.encode()).hexdigest()
    return {"integro": esperado == calculado, "esperado": esperado, "calculado": calculado}


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    r = verificar(open(argv[1], encoding="utf-8").read())
    print("Reporte ÍNTEGRO" if r["integro"] else "Reporte ALTERADO o inválido: " + r.get("motivo", "el código no coincide"))
    return 0 if r["integro"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
