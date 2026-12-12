"""Tablas del MVP. Todas las horas son segundos Unix en UTC.

Sale del modelo de datos de la lámina 6 de E2: Local, Equipo, Nodo, Lectura, Usuario, Membresía, Alerta,
Notificación, Evento de auditoría, Consentimiento y Solicitud de derecho. Línea base y Regla viven como columnas
del Equipo. Disponibilidad y Reporte quedan para después.

Usuario guarda a la persona (nombre, contacto, credenciales). Membresía guarda en qué local trabaja, con qué rol y
en qué horario: Usuario 1:N Membresía N:1 Local. Así una persona puede estar en más de un local y perder el acceso a
uno sin borrar su historial en la bitácora.

El esquema de la base lo crean y cambian las migraciones de nevvera/migraciones (Alembic). Si se cambia una tabla
aquí hay que agregar una migración, ver docs/migraciones.md.
"""
from sqlalchemy import BigInteger, Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, true
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Local(Base):
    __tablename__ = "local"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nombre: Mapped[str] = mapped_column(String(80))


class Equipo(Base):
    __tablename__ = "equipo"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    local_id: Mapped[int] = mapped_column(ForeignKey("local.id"))
    nombre: Mapped[str] = mapped_column(String(80))
    tipo: Mapped[str] = mapped_column(String(30))
    limite_c: Mapped[float] = mapped_column(Float)
    tolerancia_min: Mapped[int] = mapped_column(Integer, default=15)
    cusum_desde: Mapped[int] = mapped_column(BigInteger, default=0)   # hora desde la que se reinicia la suma
    pausado_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)      # en pausa desde: guarda lecturas, no alerta
    vigilar_desde: Mapped[int] = mapped_column(BigInteger, nullable=True)   # última vez que se reanudó
    baja_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)         # eliminado del panel, la historia se conserva


class Nodo(Base):
    __tablename__ = "nodo"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    equipo_id: Mapped[int] = mapped_column(ForeignKey("equipo.id"), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    ultima_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)        # hora de la lectura más nueva
    ultimo_contacto: Mapped[int] = mapped_column(BigInteger, nullable=True)  # última vez que el nodo envió algo
    activo: Mapped[bool] = mapped_column(Boolean, default=True)


class Lectura(Base):
    __tablename__ = "lectura"
    nodo_id: Mapped[int] = mapped_column(ForeignKey("nodo.id"), primary_key=True)
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)   # idempotencia por (nodo, seq)
    ts: Mapped[int] = mapped_column(BigInteger)
    temp: Mapped[float] = mapped_column(Float)
    __table_args__ = (Index("ix_lectura_nodo_ts", "nodo_id", "ts"),)


class MediaHoraria(Base):
    __tablename__ = "media_horaria"
    equipo_id: Mapped[int] = mapped_column(ForeignKey("equipo.id"), primary_key=True)
    hora: Mapped[int] = mapped_column(BigInteger, primary_key=True)   # ts // 3600
    suma: Mapped[float] = mapped_column(Float)
    n: Mapped[int] = mapped_column(Integer)


class Usuario(Base):
    __tablename__ = "usuario"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nombre: Mapped[str] = mapped_column(String(60))
    correo: Mapped[str] = mapped_column(String(120), nullable=True)
    telefono: Mapped[str] = mapped_column(String(20), nullable=True)
    consent_wa: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_sms: Mapped[bool] = mapped_column(Boolean, default=False)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    totp_secret: Mapped[str] = mapped_column(Text, nullable=True)
    totp_pending: Mapped[str] = mapped_column(Text, nullable=True)
    totp_pending_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)
    totp_ultimo: Mapped[int] = mapped_column(BigInteger, nullable=True)
    auth_fallos: Mapped[int] = mapped_column(Integer, nullable=True)
    auth_bloqueo: Mapped[int] = mapped_column(BigInteger, nullable=True)
    privacidad_aceptada_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)
    privacidad_version: Mapped[str] = mapped_column(String(20), nullable=True)
    seudonimizado_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)   # baja cumplida: ya no identifica a nadie


class Membresia(Base):
    """Rol de un usuario en un local. Revocar el acceso la marca inactiva, no la borra (la bitácora la sigue citando)."""
    __tablename__ = "membresia"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"), index=True)
    local_id: Mapped[int] = mapped_column(ForeignKey("local.id"), index=True)
    rol: Mapped[str] = mapped_column(String(12))            # dueno, encargado o lectura
    # Horario del encargado en minutos desde la medianoche, hora local. Si desde > hasta cruza la medianoche
    # (por ejemplo 20:00 a 08:00). Recibe los avisos iniciales en su horario y los escalamientos fuera de él.
    horario_desde: Mapped[int] = mapped_column(Integer, nullable=True)
    horario_hasta: Mapped[int] = mapped_column(Integer, nullable=True)
    activa: Mapped[bool] = mapped_column(Boolean, default=True)
    desde: Mapped[int] = mapped_column(BigInteger)
    hasta: Mapped[int] = mapped_column(BigInteger, nullable=True)
    # Falso cuando el dueño acoge una oposición a los avisos por correo de este local (ver nevvera/derechos.py)
    avisos_correo: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    __table_args__ = (UniqueConstraint("usuario_id", "local_id", name="uq_membresia_usuario_local"),)


class SesionAcceso(Base):
    __tablename__ = "sesion_acceso"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"))
    expira: Mapped[int] = mapped_column(BigInteger)
    local_id: Mapped[int] = mapped_column(ForeignKey("local.id"), nullable=True)   # local elegido al iniciar sesión


class Consentimiento(Base):
    """Historial de consentimientos, para demostrar cuándo se otorgó y cuándo se retiró (Ley 21.719)."""
    __tablename__ = "consentimiento"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"), index=True)
    canal: Mapped[str] = mapped_column(String(12))
    otorgado: Mapped[bool] = mapped_column(Boolean)
    ts: Mapped[int] = mapped_column(BigInteger)


class SolicitudDerecho(Base):
    """Solicitudes de los titulares sobre sus datos personales (Ley 21.719). Flujo en nevvera/derechos.py."""
    __tablename__ = "solicitud_derecho"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"), index=True)
    local_id: Mapped[int] = mapped_column(ForeignKey("local.id"), nullable=True, index=True)
    tipo: Mapped[str] = mapped_column(String(16))          # acceso, rectificacion, supresion u oposicion
    ts: Mapped[int] = mapped_column(BigInteger)
    # recibida, en_revision, antecedentes (esperando al titular), atendida o rechazada
    estado: Mapped[str] = mapped_column(String(12), default="recibida")
    # Quién la atiende: "local" (los dueños del local) o "plataforma" (el operador de Nevvera)
    responsable: Mapped[str] = mapped_column(String(12), default="local", server_default="local")
    detalle: Mapped[str] = mapped_column(Text, nullable=True)                 # JSON con lo que pide el titular
    resolucion: Mapped[str] = mapped_column(String(1000), nullable=True)      # resultado al atenderla
    resuelta_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)
    resuelta_por_uid: Mapped[int] = mapped_column(ForeignKey("usuario.id"), nullable=True)
    motivo_rechazo: Mapped[str] = mapped_column(String(500), nullable=True)


class SolicitudEvento(Base):
    """Historial de cada solicitud: quién la movió a qué estado, cuándo y con qué texto."""
    __tablename__ = "solicitud_evento"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    solicitud_id: Mapped[int] = mapped_column(ForeignKey("solicitud_derecho.id"), index=True)
    ts: Mapped[int] = mapped_column(BigInteger)
    estado: Mapped[str] = mapped_column(String(12))
    actor: Mapped[str] = mapped_column(String(24))          # usuario:N, plataforma o Sistema
    texto: Mapped[str] = mapped_column(String(1000), nullable=True)


class Alerta(Base):
    __tablename__ = "alerta"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    equipo_id: Mapped[int] = mapped_column(ForeignKey("equipo.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(12))           # excursion, deriva o sin_datos
    estado: Mapped[str] = mapped_column(String(12), default="abierta")
    creada: Mapped[int] = mapped_column(BigInteger)
    mensaje: Mapped[str] = mapped_column(Text)
    escalada_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)
    ultimo_aviso_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)
    t_apertura: Mapped[int] = mapped_column(BigInteger, nullable=True)
    recibida_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)   # "Confirmar recepción": detiene el escalamiento
    recibida_uid: Mapped[int] = mapped_column(ForeignKey("usuario.id"), nullable=True)
    confirmada_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)
    accion_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)
    resuelta_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)
    persistencia_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)
    t_conf_s: Mapped[int] = mapped_column(Integer, nullable=True)
    causa: Mapped[str] = mapped_column(String(60), nullable=True)
    acciones: Mapped[str] = mapped_column(Text, nullable=True)
    nota: Mapped[str] = mapped_column(String(140), nullable=True)            # nota opcional y corta de RF-7
    rol_conf: Mapped[str] = mapped_column(String(12), nullable=True)


class Notificacion(Base):
    __tablename__ = "notificacion"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    alerta_id: Mapped[int] = mapped_column(ForeignKey("alerta.id"), index=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"))
    canal: Mapped[str] = mapped_column(String(12))
    tipo: Mapped[str] = mapped_column(String(12))           # inicial o escalamiento
    ts: Mapped[int] = mapped_column(BigInteger)
    estado: Mapped[str] = mapped_column(String(8))          # ok o error
    latencia_ms: Mapped[int] = mapped_column(Integer)


class ReporteEmitido(Base):
    """Cada reporte CSV que entregó el servidor, con su SHA-256. La verificación compara contra esta tabla: un
    reporte alterado con el hash recalculado no aparece aquí."""
    __tablename__ = "reporte_emitido"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    local_id: Mapped[int] = mapped_column(ForeignKey("local.id"))
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"))
    desde: Mapped[int] = mapped_column(BigInteger)          # período [desde, hasta), en segundos UTC
    hasta: Mapped[int] = mapped_column(BigInteger)
    hash: Mapped[str] = mapped_column(String(64), index=True)
    ts: Mapped[int] = mapped_column(BigInteger)


class Evento(Base):
    """Bitácora de solo agregar. Cada registro guarda el hash SHA-256 del anterior."""
    __tablename__ = "evento"
    n: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    ts: Mapped[int] = mapped_column(BigInteger)
    tipo: Mapped[str] = mapped_column(String(24))
    texto: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(24))
    local_id: Mapped[int] = mapped_column(Integer, nullable=True)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
