import os
from datetime import datetime, timezone
from functools import wraps
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
from sqlalchemy import create_engine, Column, Integer, String, DateTime, Text
from sqlalchemy.orm import declarative_base, sessionmaker

app = Flask(__name__, static_folder="static", static_url_path="")
CORS(app)

# En Render usa DATABASE_URL (Neon / Render PostgreSQL). En local usa SQLite si no hay variable.
DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///vacaciones.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

API_KEY = os.environ.get("API_KEY", "vacaciones-secret-key-2026")

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class Empleado(Base):
    __tablename__ = "dias_libres"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(150), nullable=False)
    email = Column(String(150), unique=True, nullable=False, index=True)
    department = Column(String(100), default="General")
    vacation_days = Column(Integer, nullable=False, default=12)
    sick_days = Column(Integer, nullable=False, default=5)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "full_name": self.full_name,
            "email": self.email,
            "department": self.department,
            "vacation_days": self.vacation_days,
            "sick_days": self.sick_days,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class MovimientoVacaciones(Base):
    __tablename__ = "movimientos_vacaciones"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(150), nullable=False, index=True)
    full_name = Column(String(150), nullable=False)
    tipo = Column(String(50), nullable=False)  # ALTA, DESCUENTO_APROBADO, AJUSTE_MANUAL
    dias_cambio = Column(Integer, nullable=False)
    saldo_resultante = Column(Integer, nullable=False)
    detalle = Column(Text, default="")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            "id": self.id,
            "email": self.email,
            "full_name": self.full_name,
            "tipo": self.tipo,
            "dias_cambio": self.dias_cambio,
            "saldo_resultante": self.saldo_resultante,
            "detalle": self.detalle,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


Base.metadata.create_all(bind=engine)


def seed_initial_data():
    db = SessionLocal()
    try:
        if db.query(Empleado).count() == 0:
            iniciales = [
                Empleado(
                    full_name="Ana Sofía Martínez",
                    email="ana.martinez@empresa.com",
                    department="Desarrollo",
                    vacation_days=14,
                    sick_days=5,
                ),
                Empleado(
                    full_name="Carlos Eduardo López",
                    email="carlos.lopez@empresa.com",
                    department="Infraestructura",
                    vacation_days=10,
                    sick_days=5,
                ),
                Empleado(
                    full_name="Mariana Torres Ruiz",
                    email="mariana.torres@empresa.com",
                    department="Recursos Humanos",
                    vacation_days=18,
                    sick_days=6,
                ),
            ]
            db.add_all(iniciales)
            db.commit()
    finally:
        db.close()


seed_initial_data()


def require_api_key(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        provided_key = request.headers.get("X-API-Key") or request.args.get("api_key")
        if provided_key != API_KEY:
            return jsonify({"ok": False, "message": "No autorizado: X-API-Key inválida o faltante."}), 401
        return f(*args, **kwargs)
    return decorated


# -------------------- FRONTEND / DASHBOARD --------------------
@app.route("/")
def serve_dashboard():
    return send_from_directory(app.static_folder, "index.html")


# -------------------- HEALTH CHECK --------------------
@app.route("/api/health", methods=["GET"])
def health_check():
    return jsonify({
        "ok": True,
        "service": "API Gestión de Vacaciones",
        "status": "online",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }), 200


# -------------------- ENDPOINTS DE EMPLEADOS Y DÍAS --------------------
@app.route("/api/empleados", methods=["GET"])
@require_api_key
def listar_empleados():
    db = SessionLocal()
    try:
        empleados = db.query(Empleado).order_by(Empleado.id.asc()).all()
        return jsonify({
            "ok": True,
            "total": len(empleados),
            "empleados": [e.to_dict() for e in empleados]
        }), 200
    finally:
        db.close()


@app.route("/api/empleados", methods=["POST"])
@require_api_key
def agregar_empleado():
    data = request.get_json(silent=True) or {}
    full_name = str(data.get("full_name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    department = str(data.get("department", "General")).strip() or "General"

    try:
        vacation_days = int(data.get("vacation_days", 12))
        sick_days = int(data.get("sick_days", 5))
    except (ValueError, TypeError):
        return jsonify({"ok": False, "message": "Los días deben ser valores numéricos enteros."}), 400

    if not full_name or not email:
        return jsonify({"ok": False, "message": "Los campos full_name y email son obligatorios."}), 400
    if vacation_days < 0 or sick_days < 0:
        return jsonify({"ok": False, "message": "Los días disponibles no pueden ser negativos."}), 400

    db = SessionLocal()
    try:
        existente = db.query(Empleado).filter(Empleado.email == email).first()
        if existente:
            return jsonify({"ok": False, "message": f"Ya existe un empleado registrado con el correo {email}."}), 409

        nuevo = Empleado(
            full_name=full_name,
            email=email,
            department=department,
            vacation_days=vacation_days,
            sick_days=sick_days,
        )
        db.add(nuevo)
        db.flush()

        mov = MovimientoVacaciones(
            email=email,
            full_name=full_name,
            tipo="ALTA",
            dias_cambio=vacation_days,
            saldo_resultante=vacation_days,
            detalle=f"Alta de empleado en departamento {department}"
        )
        db.add(mov)
        db.commit()
        db.refresh(nuevo)

        return jsonify({
            "ok": True,
            "message": "Empleado registrado correctamente.",
            "empleado": nuevo.to_dict()
        }), 201
    finally:
        db.close()


@app.route("/api/empleados/saldo", methods=["GET"])
@require_api_key
def consultar_saldo_por_email():
    """Consumido por n8n ('Obtener días libres')."""
    email = str(request.args.get("email", "")).strip().lower()
    if not email:
        return jsonify({"ok": False, "message": "El parámetro query 'email' es obligatorio.", "vacation_days": None}), 400

    db = SessionLocal()
    try:
        emp = db.query(Empleado).filter(Empleado.email == email).first()
        if not emp:
            return jsonify({
                "ok": False,
                "found": False,
                "email": email,
                "vacation_days": None,
                "sick_days": None,
                "message": "No se encontró un saldo de vacaciones para el correo registrado."
            }), 200

        return jsonify({
            "ok": True,
            "found": True,
            "id": emp.id,
            "full_name": emp.full_name,
            "email": emp.email,
            "department": emp.department,
            "vacation_days": emp.vacation_days,
            "sick_days": emp.sick_days
        }), 200
    finally:
        db.close()


@app.route("/api/empleados/descontar", methods=["PATCH", "POST"])
@require_api_key
def descontar_dias_vacaciones():
    """Consumido por n8n ('Restar días de vacaciones') tras aprobación de RR. HH."""
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    start_date = str(data.get("start_date", "")).strip()
    end_date = str(data.get("end_date", "")).strip()

    try:
        days_requested = int(data.get("days_requested", 0))
    except (ValueError, TypeError):
        return jsonify({"ok": False, "message": "days_requested debe ser un número entero válido."}), 400

    if not email or days_requested <= 0:
        return jsonify({"ok": False, "message": "Se requiere 'email' válido y 'days_requested' mayor a 0."}), 400

    db = SessionLocal()
    try:
        emp = db.query(Empleado).filter(Empleado.email == email).first()
        if not emp:
            return jsonify({"ok": False, "message": f"Empleado no encontrado: {email}"}), 404

        if emp.vacation_days < days_requested:
            return jsonify({
                "ok": False,
                "message": f"Saldo insuficiente. Disponibles: {emp.vacation_days}, solicitados: {days_requested}."
            }), 409

        saldo_anterior = emp.vacation_days
        emp.vacation_days = saldo_anterior - days_requested

        rango = f" ({start_date} a {end_date})" if start_date and end_date else ""
        mov = MovimientoVacaciones(
            email=emp.email,
            full_name=emp.full_name,
            tipo="DESCUENTO_APROBADO",
            dias_cambio=-days_requested,
            saldo_resultante=emp.vacation_days,
            detalle=f"Vacaciones aprobadas por RRHH{rango}"
        )
        db.add(mov)
        db.commit()
        db.refresh(emp)

        return jsonify({
            "ok": True,
            "message": "Días de vacaciones descontados correctamente.",
            "previous_vacation_days": saldo_anterior,
            "days_deducted": days_requested,
            "vacation_days": emp.vacation_days,
            "empleado": emp.to_dict()
        }), 200
    finally:
        db.close()


@app.route("/api/empleados/ajustar", methods=["PATCH"])
@require_api_key
def ajustar_dias_manual():
    """Consumido por el Dashboard para actualizar días manualmente."""
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    motivo = str(data.get("motivo", "Ajuste administrativo desde Dashboard")).strip()

    try:
        new_vacation_days = int(data.get("vacation_days"))
    except (ValueError, TypeError):
        return jsonify({"ok": False, "message": "vacation_days debe ser un número entero."}), 400

    if not email or new_vacation_days < 0:
        return jsonify({"ok": False, "message": "Correo inválido o días negativos."}), 400

    db = SessionLocal()
    try:
        emp = db.query(Empleado).filter(Empleado.email == email).first()
        if not emp:
            return jsonify({"ok": False, "message": "Empleado no encontrado."}), 404

        diferencia = new_vacation_days - emp.vacation_days
        emp.vacation_days = new_vacation_days

        mov = MovimientoVacaciones(
            email=emp.email,
            full_name=emp.full_name,
            tipo="AJUSTE_MANUAL",
            dias_cambio=diferencia,
            saldo_resultante=emp.vacation_days,
            detalle=motivo
        )
        db.add(mov)
        db.commit()
        db.refresh(emp)

        return jsonify({
            "ok": True,
            "message": "Saldo actualizado correctamente.",
            "empleado": emp.to_dict()
        }), 200
    finally:
        db.close()


@app.route("/api/movimientos", methods=["GET"])
@require_api_key
def listar_movimientos():
    db = SessionLocal()
    try:
        movs = db.query(MovimientoVacaciones).order_by(MovimientoVacaciones.id.desc()).limit(25).all()
        return jsonify({
            "ok": True,
            "movimientos": [m.to_dict() for m in movs]
        }), 200
    finally:
        db.close()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)