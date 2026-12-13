# Despliegue en un VPS con HTTPS real y medición de carga

Guía para quien tome el ítem "Desplegar en un VPS real con certificado HTTPS real y repetir la carga contra ese servidor". Cierra parte de A3 (certificado real, cifrado del disco) y deja la medición de los requisitos 1 y 2 a través de internet.

Lo que ya está preparado y probado en Docker local (15/11/2026, con `NEVVERA_DOMINIO=localhost`, que hace que Caddy use su CA interna en vez de Let's Encrypt):

| Archivo | Qué hace |
|---|---|
| `servidor/docker-compose.produccion.yml` | Quita el modo demo, no publica el puerto 8000 (solo se entra por Caddy), toma la clave de la base de `.env`, abre 80 y 443 |
| `servidor/Caddyfile.produccion` | Certificado de Let's Encrypt para el dominio, encabezados de seguridad, registro de accesos rotado a los 30 días |
| `servidor/.env.ejemplo` | Las tres variables a completar |
| `mediciones/carga/prueba_carga.py` | Nuevo modo `--servidor https://...` que mide un servidor desplegado, y `--solo-sembrar` para preparar su base |

Lo que se comprobó localmente con esa configuración: HTTP redirige a HTTPS, TLS 1.1 se rechaza y 1.2 y 1.3 funcionan, los encabezados HSTS, nosniff y Referrer-Policy están puestos, las claves demo y las rutas `/api/dev` no existen, el dueño queda obligado a activar la verificación en dos pasos, el respaldo diario corre, y la prueba de carga remota cumple las metas pasando por Caddy y TLS. Falta hacerlo con un VPS y un certificado real.

## 0. Lo que hay que conseguir antes

- Un VPS Ubuntu 24.04 con 2 GiB de RAM (el E1 presupuesta unos US$12 al mes, por ejemplo DigitalOcean). Anotar el costo real para el "costo ejecutado" del informe.
- Acceso por SSH con llave, no con contraseña.
- Un dominio que apunte a la IP del VPS. Sin dominio propio sirve `nevvera.<IP>.sslip.io` (gratis, no hay que configurar nada, Let's Encrypt lo acepta).
- Un correo del equipo para los avisos de Let's Encrypt.

## 1. Preparar el VPS

```bash
ssh root@IP
apt update && apt upgrade -y
# Usuario sin privilegios para operar
adduser nevvera && usermod -aG sudo nevvera
# Firewall: solo SSH, HTTP y HTTPS
ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw allow 443/udp && ufw enable
# Docker
curl -fsSL https://get.docker.com | sh && usermod -aG docker nevvera
# SSH solo con llave: en /etc/ssh/sshd_config dejar PasswordAuthentication no y PermitRootLogin no
systemctl restart ssh
```

Hora del servidor: Ubuntu sincroniza con NTP por defecto (`timedatectl` debe decir `System clock synchronized: yes`). Importa porque la API rechaza lecturas con más de 5 min de adelanto.

**Cifrado del disco (A3):** en DigitalOcean los discos y volúmenes ya van cifrados por el proveedor. Si el proveedor no lo hace, crear un volumen con LUKS y montar ahí `/var/lib/docker`. Anotar en el informe cuál de las dos opciones se usó.

## 2. Desplegar

```bash
ssh nevvera@IP
git clone <url-del-repositorio> nevvera && cd nevvera/servidor
cp .env.ejemplo .env
nano .env        # NEVVERA_DB_CLAVE=$(openssl rand -hex 24), NEVVERA_DOMINIO, NEVVERA_CORREO_ACME
chmod 600 .env

# Clave de los respaldos. Copiarla también FUERA del VPS (ver docs/respaldos.md)
# (crearla ANTES del primer "up": si no existe, Docker crea una carpeta con ese nombre y el respaldo falla)
docker compose run --rm --no-deps -v "$PWD/secretos:/secretos" app python -m nevvera.respaldo clave /secretos/respaldo.key
# Queda con dueño root y permiso 600. Para copiarla fuera: sudo cat secretos/respaldo.key

alias nv='docker compose -f docker-compose.yml -f docker-compose.produccion.yml --profile respaldo'
nv up -d --build
nv ps                      # los 4 servicios arriba
nv logs proxy | grep -i certificate     # debe decir que obtuvo el certificado
```

Comprobar desde el PC:

```bash
curl -I http://DOMINIO/                 # 308 hacia https
curl https://DOMINIO/api/salud          # {"ok":true,"demo":false,...}, sin -k: el certificado es real
```

Escaneo de TLS para RNF-S-3: https://www.ssllabs.com/ssltest/ con el dominio. Guardar la nota y una captura para el informe.

## 3. Medir la carga contra el VPS

La medición **borra la base del servidor**. Hacerla antes de cargar datos reales, o en un VPS que todavía no se usa.

```bash
# En el VPS: detener la app, sembrar la base de medición y volver a arrancar
nv stop app
nv run --rm --no-deps -v "$PWD/../mediciones:/mediciones:ro" -e PYTHONPATH=/app app \
  sh -c 'python /mediciones/carga/prueba_carga.py --solo-sembrar --url-postgres "$DATABASE_URL" --si-borrar'
nv start app
```

```bash
# En el PC, desde la raíz del repo (con el entorno de servidor/ instalado)
python mediciones/carga/prueba_carga.py --servidor https://DOMINIO --salida mediciones/carga/resultados_carga_vps
```

Deja `resultados_carga_vps.txt` y `.json` para el repositorio. A diferencia de las mediciones anteriores, esta incluye internet y TLS. Anotar en el informe desde dónde se midió (ciudad, tipo de conexión) y la región del VPS.

Referencia de la misma prueba contra Caddy y PostgreSQL en Docker local (sin internet, con TLS): ráfaga de 57.600 lecturas en 6,5 s (8.819 por segundo), régimen normal p95 0,32 s, alerta p95 0,09 s. En el VPS se espera más lento por la red y los 2 GiB de RAM. Las metas son 200 lecturas por segundo, vaciado en 300 s o menos y alerta p95 de 60 s o menos.

Si interesa medir también el respaldo en el VPS: `mediciones/respaldo/medir_respaldo.py` necesita `pg_dump` y acceso a la base, se puede correr dentro del contenedor `respaldo` con el mismo truco de montar `mediciones/`.

## 4. Dejarlo listo para usar

```bash
nv stop app
nv exec -T db psql -U nevvera -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
nv start app                    # migra la base vacía
nv exec app python -m nevvera.seed       # imprime UNA vez las claves de las personas y los tokens de los nodos
```

Las claves impresas no se pueden volver a ver (solo se guarda su hash). Entregarlas en persona y guardar los tokens de los nodos para el firmware. El dueño debe activar la verificación en dos pasos en su primer inicio de sesión: sin eso no ve el panel.

Los avisos siguen en modo simulado. Para mandar WhatsApp y correo reales hay que definir `NEVVERA_CANALES=real` y sus credenciales, que es el pendiente A2.

## 5. Operación

- Actualizar a una versión nueva: automático con cada push a `main` (sección 6). A mano: `git pull && nv up -d --build`. Las migraciones se aplican solas. Antes, un respaldo manual: `nv exec respaldo python3 /app/respaldo.py crear`.
- Respaldos: un archivo diario en el volumen `respaldos`. Falta copiarlos fuera del VPS (A3, ver `docs/respaldos.md`).
- Dueño que perdió el celular con el autenticador: después de confirmar en persona que es el dueño, `nv exec app python -m nevvera.recuperar listar` para ver su número de persona y `nv exec app python -m nevvera.recuperar dueno N`. Anula su verificación en dos pasos, cierra sus sesiones e imprime UNA vez una clave nueva (la anterior deja de servir). Queda registrado en la bitácora del local y al entrar debe activar otra vez la verificación.
- Registros: `nv logs app`, y los accesos HTTPS en `/data/acceso.log` dentro del contenedor `proxy`, que se borran a los 30 días. La aplicación no registra accesos ni IP, y los registros de cada contenedor se cortan en 3 archivos de 10 MB. Los cambios de `logging` en `docker-compose.yml` se aplican al recrear los contenedores (`nv up -d`).
- El certificado se renueva solo. Let's Encrypt avisa al correo de `NEVVERA_CORREO_ACME` si algo falla.

## 6. Despliegue automático desde GitHub

Con cada push a `main`, si pasan todas las pruebas, el job `desplegar` del CI envía `main` al repositorio del VPS (`~/nevvera.git`) y ejecuta `servidor/despliegue/desplegar.sh`. Ese script reconstruye con `nv up -d --build`, espera a que `https://DOMINIO/api/salud` responda y, si no responde, vuelve a la versión anterior y deja el CI en rojo.

La llave del CI solo puede hacer esas dos cosas: `servidor/despliegue/solo_despliegue.sh` es su comando forzado en `authorized_keys`, así que no abre una consola. Mientras falten los secrets, el job se salta con un aviso y el CI sigue en verde.

Puesta en marcha, una sola vez:

```bash
# En la VM (usuario nevvera), con ~/nevvera ya en una versión que traiga servidor/despliegue/
mkdir -p ~/bin && cp ~/nevvera/servidor/despliegue/solo_despliegue.sh ~/bin/ && chmod 755 ~/bin/solo_despliegue.sh
ssh-keygen -t ed25519 -N "" -C ci-despliegue -f ~/llave-ci
echo "command=\"$HOME/bin/solo_despliegue.sh\",restrict $(cat ~/llave-ci.pub)" >> ~/.ssh/authorized_keys
cat ~/llave-ci                      # privada: va al secret VPS_SSH_KEY
ssh-keyscan -t ed25519 DOMINIO      # va al secret VPS_KNOWN_HOSTS (ejecutarlo desde el PC, no desde la VM)
rm ~/llave-ci ~/llave-ci.pub        # una vez copiada a GitHub, no se guarda en la VM
```

En GitHub, el dueño del repositorio (solo él puede): *Settings → Secrets and variables → Actions → New repository secret*, con `VPS_SSH_KEY` (el contenido completo de la llave privada, incluidas las líneas BEGIN y END) y `VPS_KNOWN_HOSTS` (la línea que imprimió `ssh-keyscan`).

Para revocar el acceso del CI: borrar su línea de `~/.ssh/authorized_keys` en la VM.

Tiempos de despliegue y reversa (RNF-P-3): `mediciones/despliegue/`. Los del CI salen de `tiempos_ci.py`; la reversa se mide en la VM con `medir_reversa.sh`, que deja el panel 2 a 4 minutos sin responder. Comparte con `solo_despliegue.sh` el candado `~/despliegue.lock`; cada vez que cambie `solo_despliegue.sh` hay que volver a copiarlo a `~/bin`.

## Qué anotar para el informe (E4)

- Proveedor, plan, región y costo mensual real del VPS.
- Resultado de SSL Labs.
- `mediciones/carga/resultados_carga_vps.txt` comparado con las mediciones locales.
- Cómo quedó cifrado el disco.
- Tiempo que tomó el despliegue desde cero (sirve para el plan de continuidad y el MTTR del modelo de disponibilidad).
