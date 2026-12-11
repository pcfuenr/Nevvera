import pytest
import pyotp
from sqlalchemy import select
from nevvera.modelos import Alerta, Membresia, Usuario, Nodo, Equipo
from nevvera import servicio
from tests.test_alertas import crear_excursion, tick


def test_contacto_no_convierte_historial_en_lectura_actual(env):
    env.enviar(1, env.t - 7200, env.t - 3600, lambda _: 3)
    e = env.estado()['equipos'][0]
    assert e['reportando'] is True and e['lectura_vigente'] is False
    assert e['ultima_hace_s'] == 3600


def test_avisos_cada_diez_minutos_y_se_detienen_al_recibir(env):
    aid = crear_excursion(env)
    inicial = len(env.outbox())
    for minuto in (10, 20, 30):
        env.t += 600
        env.mantener(3, lambda _: 7)
        tick(env)
        assert len(env.outbox()) == inicial + 4 * (minuto // 10)
        tick(env)
        assert len(env.outbox()) == inicial + 4 * (minuto // 10)
    env.c.post(f'/api/alertas/{aid}/recibir', headers=env.usuario())
    env.t += 600
    env.mantener(3, lambda _: 7)
    tick(env)
    assert len(env.outbox()) == inicial + 12


def test_deriva_no_se_borra_al_registrar_accion(env, monkeypatch):
    env.enviar(3, env.t, env.t, lambda _: 3)
    with env.db() as db:
        a = Alerta(equipo_id=3, tipo='deriva', creada=env.t-4*3600, mensaje='Deriva')
        db.add(a)
        db.commit()
        aid = a.id
    r = env.c.post(f'/api/alertas/{aid}/confirmar', headers=env.usuario(),
                   json={'causa':'Puerta mal cerrada', 'acciones':['Cerré la puerta']})
    assert r.json()['estado'] == 'abierta'
    hora = env.t//3600
    normal = ([hora-3, hora-2, hora-1], [3, 3, 3], {'S':[0, 0, 0], 'mu':3, 'sd':0.1})
    monkeypatch.setattr(servicio, 'cusum_equipo', lambda *args: normal)
    from nevvera.modelos import Lectura
    with env.db() as db:
        lectura = db.scalars(select(Lectura).where(Lectura.nodo_id == 3)).first()
        lectura.temp = 8
        db.commit()
    tick(env)
    with env.db() as db:
        assert db.get(Alerta, aid).estado == 'abierta'
        lectura = db.scalars(select(Lectura).where(Lectura.nodo_id == 3)).first()
        lectura.temp = 3
        db.commit()
    tick(env)
    with env.db() as db:
        a = db.get(Alerta, aid)
        assert a.estado == 'resuelta' and a.accion_ts is not None


def test_alta_y_limites_requieren_dueno_y_advertencia(env):
    datos = {'nombre':'Congelador nuevo', 'tipo':'congelador', 'limite_c':-15, 'tolerancia_min':15}
    assert env.c.post('/api/equipos',json=datos,headers=env.usuario()).status_code == 403
    assert env.c.post('/api/equipos',json=datos,headers=env.usuario('dueno')).status_code == 422
    datos['limite_c']=-18
    r=env.c.post('/api/equipos',json=datos,headers=env.usuario('dueno'))
    assert r.status_code == 201
    d=r.json()
    assert len(d['token_nodo']) >= 40
    with env.db() as db:
        nodo=db.scalars(select(Nodo).where(Nodo.equipo_id==d['id'])).one()
        assert nodo.token_hash == servicio.sha(d['token_nodo'])
    eventos=env.c.get('/api/bitacora',headers=env.usuario()).json()
    assert any(e['tipo']=='Acceso denegado' and 'Javiera' in e['actor'] for e in eventos)
    assert any(e['tipo']=='Configuración' and 'Pedro' in e['actor'] for e in eventos)
    assert env.c.get('/api/bitacora/verificar',headers=env.usuario()).json()['integra']


def preparar(env, tmp_path):
    env.cfg.secret_key_file=str(tmp_path/'secret.key')
    h=env.usuario('dueno')
    datos=env.c.post('/api/auth/totp/preparar',headers=h).json()
    secret=datos['secreto']
    # El QR del panel lleva la misma URI que el secreto que se activa
    assert datos['qr_svg'].startswith('<svg') and 'secret='+secret in datos['uri']
    codigo=pyotp.TOTP(secret).at(env.t)
    r=env.c.post('/api/auth/totp/activar',headers=h,json={'codigo':codigo})
    assert r.status_code==200
    return secret, {'x-api-key':r.json()['token']}


def test_dos_pasos_sesion_cierre_replay_y_secreto_cifrado(env,tmp_path):
    secret,h=preparar(env,tmp_path)
    assert env.c.get('/api/yo',headers=h).json()['dos_pasos']
    assert env.c.get('/api/yo',headers=env.usuario('dueno')).status_code==401
    with env.db() as db:
        u=db.scalars(select(Usuario).join(Membresia,Membresia.usuario_id==Usuario.id).where(Membresia.rol=='dueno')).one()
        assert secret not in u.totp_secret
    login={'clave':'dueno-demo','codigo':pyotp.TOTP(secret).at(env.t)}
    assert env.c.post('/api/auth/sesion',json=login).status_code==401  # no reutilizar activación
    env.t+=30
    login['codigo']=pyotp.TOTP(secret).at(env.t)
    r=env.c.post('/api/auth/sesion',json=login)
    assert r.status_code==200
    token={'x-api-key':r.json()['token']}
    assert env.c.post('/api/auth/salir',headers=token).status_code==200
    assert env.c.get('/api/yo',headers=token).status_code==401
    assert env.c.post('/api/auth/sesion',json=login).status_code==401
    env.t+=8*3600
    assert env.c.get('/api/yo',headers=h).status_code==401


def test_dos_pasos_bloqueo_y_no_activacion_por_otro_rol(env,tmp_path):
    assert env.c.post('/api/auth/totp/preparar',headers=env.usuario()).status_code==403
    secret,h=preparar(env,tmp_path)
    for _ in range(5):
        assert env.c.post('/api/auth/sesion',json={'clave':'dueno-demo','codigo':'xxxxxx'}).status_code==401
    assert env.c.post('/api/auth/sesion',json={'clave':'dueno-demo','codigo':pyotp.TOTP(secret).at(env.t+30)}).status_code==429


def test_produccion_exige_enrolamiento_del_dueno(env):
    env.cfg.dev=False
    assert env.c.get('/api/estado',headers=env.usuario('dueno')).status_code==403
    assert env.c.get('/api/yo',headers=env.usuario('dueno')).json()['requiere_dos_pasos']


def test_csv_preserva_comas_comillas_y_hash(env):
    import csv
    import io
    nombre = 'Vitrina, "principal"'
    env.enviar(3, env.t-3600, env.t-30, lambda _: 3)
    with env.db() as db:
        db.get(Equipo, 3).nombre = nombre
        db.commit()
        reporte = servicio.reporte_csv(db, env.cfg, 1, env.t)
    cuerpo, firma = reporte.rsplit('\nsha256,', 1)
    assert servicio.sha(cuerpo) == firma.strip()
    filas = list(csv.reader(io.StringIO(reporte)))
    assert any(len(f) == 4 and f[1] == nombre for f in filas)


def test_secreto_totp_cifrado_con_aes_256_gcm(env, tmp_path):
    from cryptography.exceptions import InvalidTag
    from nevvera import seguridad
    secret, _ = preparar(env, tmp_path)
    with env.db() as db:
        guardado = db.scalars(select(Usuario).where(Usuario.totp_secret.isnot(None))).one().totp_secret
    assert guardado.startswith('v2.') and seguridad.descifrar(env.cfg, guardado) == secret
    crudo = seguridad.material(env.cfg)
    assert len(crudo) == 32 and len(seguridad.clave_aes(crudo)) == 32          # AES-256
    # Cada cifrado usa un nonce nuevo, y un secreto alterado o con otra clave no se descifra
    assert seguridad.cifrar(env.cfg, secret) != seguridad.cifrar(env.cfg, secret)
    import base64
    datos = bytearray(base64.urlsafe_b64decode(guardado[3:]))
    datos[-1] ^= 1
    with pytest.raises(InvalidTag):
        seguridad.descifrar(env.cfg, 'v2.' + base64.urlsafe_b64encode(bytes(datos)).decode())
    with pytest.raises(InvalidTag):
        seguridad.descifrar_con(b'x' * 32, guardado)
    with pytest.raises(ValueError, match='0007'):
        seguridad.descifrar(env.cfg, 'gAAAAAformatoanterior')
