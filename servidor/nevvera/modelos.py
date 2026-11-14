"""Tablas del MVP. Todas las horas son segundos Unix en UTC.

Sale del modelo de datos de la lámina 6 de E2. Se dejaron solo las entidades que el MVP usa:
Local, Equipo, Nodo, Lectura, Usuario, Alerta, Notificación y Evento de auditoría. Línea base y
Regla viven como columnas del Equipo. Disponibilidad, Reporte y Solicitud de derecho quedan para después.
"""
from sqlalchemy import BigInteger, Boolean, Float, ForeignKey, Index, Integer, String, Text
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
    local_id: Mapped[int] = mapped_column(ForeignKey("local.id"))
    rol: Mapped[str] = mapped_column(String(12))            # dueno, encargado o lectura
    nombre: Mapped[str] = mapped_column(String(60))
    correo: Mapped[str] = mapped_column(String(120), nullable=True)
    telefono: Mapped[str] = mapped_column(String(20), nullable=True)
    consent_wa: Mapped[bool] = mapped_column(Boolean, default=False)
    turno: Mapped[int] = mapped_column(Integer, nullable=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    totp_secret: Mapped[str] = mapped_column(Text, nullable=True)
    totp_pending: Mapped[str] = mapped_column(Text, nullable=True)
    totp_pending_ts: Mapped[int] = mapped_column(BigInteger, nullable=True)
    totp_ultimo: Mapped[int] = mapped_column(BigInteger, nullable=True)
    auth_fallos: Mapped[int] = mapped_column(Integer, nullable=True)
    auth_bloqueo: Mapped[int] = mapped_column(BigInteger, nullable=True)


class SesionAcceso(Base):
    __tablename__ = "sesion_acceso"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"))
    expira: Mapped[int] = mapped_column(BigInteger)


class Consentimiento(Base):
    """Historial de consentimientos, para demostrar cuándo se otorgó y cuándo se retiró (Ley 21.719)."""
    __tablename__ = "consentimiento"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"), index=True)
    canal: Mapped[str] = mapped_column(String(12))
    otorgado: Mapped[bool] = mapped_column(Boolean)
    ts: Mapped[int] = mapped_column(BigInteger)


class SolicitudDerecho(Base):
    """Solicitudes de los titulares sobre sus datos personales (Ley 21.719)."""
    __tablename__ = "solicitud_derecho"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(16))          # acceso, rectificacion, supresion u oposicion
    ts: Mapped[int] = mapped_column(BigInteger)
    estado: Mapped[str] = mapped_column(String(12), default="recibida")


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
