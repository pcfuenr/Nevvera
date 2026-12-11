# Pruebas del panel en el navegador

Prueba de punta a punta con [Playwright](https://playwright.dev/python/): levanta el servidor real en modo demo
(SQLite temporal y avisos simulados, nunca a Gmail ni a Meta), abre el panel en Chromium sin ventana con tamaño de
celular y hace lo que haría el encargado: entra, abre la alerta, confirma la recepción y registra la acción correctiva.
También revisa que el rol de solo lectura no pueda confirmar. Falla si el panel tira un error de JavaScript.

```bash
cd pruebas_panel
pip install -r requirements.txt
python -m playwright install chromium        # en Linux: install --with-deps chromium
python -m pytest -q
```

Para ver el navegador mientras corre: `PANEL_VER=1 python -m pytest -q` (PowerShell: `$env:PANEL_VER="1"`).
