from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import os
import secrets
import re
import unicodedata
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from openpyxl import Workbook
from pydantic import BaseModel, Field, model_validator

APP_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("SOLAR_PROCESSOS_DB", APP_DIR.parent / "solar_processos_internos.db"))
SECRET = os.getenv("SOLAR_PROCESSOS_SECRET", "troque-esta-chave-em-producao").encode()
TZ_OFFSET = timezone(timedelta(hours=-3))
LOCK = threading.RLock()

app = FastAPI(title="Solar Processos Internos API", version="0.2.0")
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def business_date() -> str:
    return datetime.now(TZ_OFFSET).date().isoformat()


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    salt, digest = stored.split("$", 1)
    return hmac.compare_digest(hash_password(password, salt).split("$", 1)[1], digest)


def sign_token(user_id: int, role: str, minutes: int = 30) -> str:
    payload = {
        "uid": user_id,
        "role": role,
        "exp": int((datetime.now(timezone.utc) + timedelta(minutes=minutes)).timestamp()),
        "nonce": secrets.token_hex(6),
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    sig = hmac.new(SECRET, raw, hashlib.sha256).hexdigest()
    return f"{raw.hex()}.{sig}"


def parse_token(token: str) -> dict[str, Any]:
    try:
        raw_hex, sig = token.split(".", 1)
        raw = bytes.fromhex(raw_hex)
        expected = hmac.new(SECRET, raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            raise ValueError
        payload = json.loads(raw)
        if payload["exp"] < int(datetime.now(timezone.utc).timestamp()):
            raise ValueError
        return payload
    except Exception as exc:
        raise HTTPException(401, "Token inválido ou expirado") from exc


def current_user(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Autenticação necessária")
    payload = parse_token(authorization[7:])
    with db() as conn:
        row = conn.execute("SELECT id,nome,email,papel,ativo FROM usuarios WHERE id=?", (payload["uid"],)).fetchone()
    if not row or not row["ativo"]:
        raise HTTPException(401, "Usuário inativo")
    return dict(row)


def require_role(*roles: str):
    def dependency(user: dict[str, Any] = Depends(current_user)):
        if user["papel"] not in roles:
            raise HTTPException(403, "Acesso negado")
        return user
    return dependency


def initialize_database() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    schema = (APP_DIR.parent / "schema_sqlite.sql").read_text(encoding="utf-8")
    with db() as conn:
        conn.executescript(schema)
        if not conn.execute("SELECT 1 FROM usuarios LIMIT 1").fetchone():
            conn.executemany(
                "INSERT INTO usuarios(nome,email,password_hash,papel,ativo) VALUES(?,?,?,?,1)",
                [
                    ("Gestor Demo", "gestor@solar.local", hash_password("Gestor123!"), "gestor"),
                    ("Operador Demo", "operador@solar.local", hash_password("Operador123!"), "operador"),
                    ("Reembalagem Demo", "reembalagem@solar.local", hash_password("Reembala123!"), "reembalagem"),
                ],
            )
        if not conn.execute("SELECT 1 FROM locais LIMIT 1").fetchone():
            locais = [
                "Início de Zero", "Lateral de Início", "Lona", "Galpão E", "Galpão F",
                "Pátio 1", "Pátio 2", "Pátio 0", "Retorno de Rota", "Final de Zero",
                "Picking", "Rampas de Pátio Interno", "Ruas de Estoque - Pátio 1",
                "Ruas de Estoque - Pátio 2", "Ruas de Estoque - Pátio 0", "Docas",
                "Estoque de Vasilhames LS", "Estoque de Vasilhames KS", "Trajeto entre Pátios",
            ]
            conn.executemany("INSERT INTO locais(nome,ativo,ordem,version) VALUES(?,1,?,1)", [(n, i) for i, n in enumerate(locais, 1)])
        if not conn.execute("SELECT 1 FROM causas LIMIT 1").fetchone():
            causas = [
                "Má manipulação do empilhador", "Buraco/depressão no trajeto", "Obstáculo no caminho",
                "Manobra brusca", "Palete mal filmado", "Base instável",
                "Palete quebrado não informado", "Outro",
            ]
            conn.executemany("INSERT INTO causas(nome,ativo,ordem,version) VALUES(?,1,?,1)", [(n, i) for i, n in enumerate(causas, 1)])
        if not conn.execute("SELECT 1 FROM skus LIMIT 1").fetchone():
            # Catálogo mínimo apenas para demonstrar queda/desabamento de produtos.
            # A operação real deve importar a planilha corporativa de KPIs/SKUs na tela Administração.
            conn.executemany(
                "INSERT INTO skus(codigo,codigo_barras,descricao,categoria,ativo,version) VALUES(?,?,?,?,1,1)",
                [
                    ("DEMO-001", None, "SKU DEMONSTRAÇÃO — importe a planilha da fábrica", "Demonstração"),
                ],
            )
        if not conn.execute("SELECT 1 FROM vasilhames LIMIT 1").fetchone():
            conn.executemany(
                "INSERT INTO vasilhames(codigo,descricao,categoria,ativo,ordem,version) VALUES(?,?,?,1,?,1)",
                [
                    ("KS-290", "Garrafas de KS 290 mL", "KS", 1),
                    ("LS-1L", "Garrafas de LS 1 L", "LS", 2),
                    ("CERV-600", "Garrafa Cerveja 600 mL", "Cerveja", 3),
                ],
            )


@app.on_event("startup")
def startup() -> None:
    initialize_database()


class LoginIn(BaseModel):
    email: str
    password: str


class IncidentCreate(BaseModel):
    operation_id: uuid.UUID
    incident_uuid: uuid.UUID
    evento_origem_uuid: uuid.UUID
    local_id: int
    tipo_evento: Literal["quebra_vasilhame", "queda_produtos"]
    sku_id: int | None = None
    vasilhame_id: int | None = None
    quantidade_boa: int = Field(ge=0)
    quantidade_descarte: int = Field(ge=0)
    quantidade_recuperavel: int = Field(ge=0)
    causa_id: int
    occurred_at_device: datetime
    created_at_device: datetime
    device_timezone: str = "America/Fortaleza"
    dispositivo_id: str | None = None
    catalog_versions: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_quantities(self):
        if self.quantidade_boa + self.quantidade_descarte + self.quantidade_recuperavel <= 0:
            raise ValueError("Ao menos uma quantidade deve ser maior que zero")
        if self.tipo_evento == "quebra_vasilhame":
            if self.vasilhame_id is None or self.sku_id is not None:
                raise ValueError("Quebra de vasilhame exige vasilhame_id e não aceita sku_id")
        if self.tipo_evento == "queda_produtos":
            if self.sku_id is None or self.vasilhame_id is not None:
                raise ValueError("Queda/desabamento de produtos exige sku_id e não aceita vasilhame_id")
        return self


class IncidentUpdate(BaseModel):
    operation_id: uuid.UUID
    base_version: int
    mode: Literal["status", "correct", "add"]
    status: str | None = None
    quantidade_boa: int | None = Field(default=None, ge=0)
    quantidade_descarte: int | None = Field(default=None, ge=0)
    quantidade_recuperavel: int | None = Field(default=None, ge=0)
    motivo: str | None = None


class RepackCreate(BaseModel):
    operation_id: uuid.UUID
    saida_uuid: uuid.UUID
    base_version: int
    quantidade: int = Field(gt=0)
    observacao: str | None = None


class MergeIn(BaseModel):
    operation_id: uuid.UUID
    secondary_uuid: uuid.UUID
    base_version_primary: int
    base_version_secondary: int
    mode: Literal["principal", "secundario", "sum", "manual"]
    quantidade_boa: int | None = Field(default=None, ge=0)
    quantidade_descarte: int | None = Field(default=None, ge=0)
    quantidade_recuperavel: int | None = Field(default=None, ge=0)
    motivo: str = Field(min_length=3)


class CatalogItem(BaseModel):
    nome: str = Field(min_length=2)
    ordem: int = 0


ALLOWED_STATUSES = {
    "aberto", "em_tratamento", "pendente_reembalagem", "em_reembalagem",
    "concluido", "cancelado", "fusionado",
}


def stored_operation(conn: sqlite3.Connection, operation_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT status,result,error_code FROM sync_operations WHERE operation_id=?", (operation_id,)).fetchone()
    if not row:
        return None
    if row["status"] == "processed":
        return json.loads(row["result"])
    if row["status"] == "conflict":
        raise HTTPException(409, json.loads(row["result"] or "{}"))
    if row["status"] == "rejected":
        raise HTTPException(422, row["error_code"] or "Operação rejeitada")
    return None


def create_operation(conn: sqlite3.Connection, operation_id: str, incident_uuid: str, operation_type: str, base_version: int | None, payload: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO sync_operations(operation_id,incident_uuid,operation_type,base_version,payload,status,created_at) VALUES(?,?,?,?,?,'received',?)",
        (operation_id, incident_uuid, operation_type, base_version, json.dumps(payload, default=str), now_utc()),
    )


def finish_operation(conn: sqlite3.Connection, operation_id: str, result: dict[str, Any], status: str = "processed", error_code: str | None = None) -> None:
    conn.execute(
        "UPDATE sync_operations SET status=?,processed_at=?,result=?,error_code=? WHERE operation_id=?",
        (status, now_utc(), json.dumps(result, default=str), error_code, operation_id),
    )


def next_r_code(conn: sqlite3.Connection) -> tuple[str, str]:
    day = business_date()
    with LOCK:
        row = conn.execute("SELECT ultimo_numero FROM codigo_diario WHERE data_codigo=?", (day,)).fetchone()
        if row:
            number = row["ultimo_numero"] + 1
            conn.execute("UPDATE codigo_diario SET ultimo_numero=? WHERE data_codigo=?", (number, day))
        else:
            number = 1
            conn.execute("INSERT INTO codigo_diario(data_codigo,ultimo_numero) VALUES(?,?)", (day, number))
    width = max(3, len(str(number)))
    return f"R-{number:0{width}d}", day


def incident_dict(conn: sqlite3.Connection, incident_uuid: str) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT i.*, l.nome local_nome, c.nome causa_nome,
               s.codigo sku_codigo, s.descricao sku_descricao,
               v.codigo vasilhame_codigo, v.descricao vasilhame_descricao,
               COALESCE(s.codigo, v.codigo) produto_codigo,
               COALESCE(s.descricao, v.descricao) produto_descricao,
               u.nome operador_nome,
               COALESCE((SELECT SUM(rs.quantidade) FROM reembalagem_saidas rs WHERE rs.incident_uuid=i.incident_uuid AND rs.status='active'),0) total_reembalado
        FROM incidentes i
        JOIN locais l ON l.id=i.local_id
        JOIN causas c ON c.id=i.causa_id
        LEFT JOIN skus s ON s.id=i.sku_id
        LEFT JOIN vasilhames v ON v.id=i.vasilhame_id
        JOIN usuarios u ON u.id=i.operador_id
        WHERE i.incident_uuid=?
        """,
        (incident_uuid,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Incidente não encontrado")
    result = dict(row)
    result["saldo_recuperavel"] = result["quantidade_recuperavel"] - result["total_reembalado"]
    return result


def audit(conn: sqlite3.Connection, incident_uuid: str, user_id: int, action: str, before: Any = None, after: Any = None, reason: str | None = None) -> None:
    conn.execute(
        "INSERT INTO auditoria(incident_uuid,usuario_id,acao,dados_anteriores,dados_novos,motivo,created_at) VALUES(?,?,?,?,?,?,?)",
        (incident_uuid, user_id, action, json.dumps(before, default=str) if before is not None else None,
         json.dumps(after, default=str) if after is not None else None, reason, now_utc()),
    )


@app.get("/", response_class=HTMLResponse)
def root():
    return FileResponse(APP_DIR / "static" / "index.html")


@app.post("/api/auth/login")
def login(data: LoginIn):
    with db() as conn:
        row = conn.execute("SELECT * FROM usuarios WHERE lower(email)=lower(?) AND ativo=1", (data.email,)).fetchone()
    if not row or not verify_password(data.password, row["password_hash"]):
        raise HTTPException(401, "Credenciais inválidas")
    return {"access_token": sign_token(row["id"], row["papel"]), "user": {"id": row["id"], "nome": row["nome"], "papel": row["papel"]}}


@app.get("/api/me")
def me(user=Depends(current_user)):
    return user


@app.get("/api/catalogos")
def catalogs(user=Depends(current_user)):
    with db() as conn:
        locais = [dict(r) for r in conn.execute("SELECT id,nome,ordem,version FROM locais WHERE ativo=1 ORDER BY ordem,nome")]
        causas = [dict(r) for r in conn.execute("SELECT id,nome,ordem,version FROM causas WHERE ativo=1 ORDER BY ordem,nome")]
        skus = [dict(r) for r in conn.execute("SELECT id,codigo,codigo_barras,descricao,categoria,version FROM skus WHERE ativo=1 ORDER BY descricao")]
        vasilhames = [dict(r) for r in conn.execute("SELECT id,codigo,descricao,categoria,ordem,version FROM vasilhames WHERE ativo=1 ORDER BY ordem,descricao")]
        versions = {
            "locais_version": conn.execute("SELECT COALESCE(MAX(version),1) v FROM locais").fetchone()["v"],
            "causas_version": conn.execute("SELECT COALESCE(MAX(version),1) v FROM causas").fetchone()["v"],
            "skus_version": conn.execute("SELECT COALESCE(MAX(version),1) v FROM skus").fetchone()["v"],
            "vasilhames_version": conn.execute("SELECT COALESCE(MAX(version),1) v FROM vasilhames").fetchone()["v"],
        }
    return {"locais": locais, "causas": causas, "skus": skus, "vasilhames": vasilhames, "versions": versions, "cached_at": now_utc()}


@app.get("/api/incidentes/duplicados")
def duplicates(local_id: int, tipo_evento: str, sku_id: int | None = None, vasilhame_id: int | None = None,
               hours: int = Query(4, ge=1, le=24), user=Depends(current_user)):
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    sql = """
        SELECT i.incident_uuid,i.codigo_r,i.data_codigo,i.tipo_evento,i.quantidade_boa,i.quantidade_descarte,
               i.quantidade_recuperavel,i.status,i.occurred_at_device,u.nome operador_nome,
               COALESCE(s.descricao,v.descricao) produto_descricao
        FROM incidentes i
        JOIN usuarios u ON i.operador_id=u.id
        LEFT JOIN skus s ON s.id=i.sku_id
        LEFT JOIN vasilhames v ON v.id=i.vasilhame_id
        WHERE i.local_id=? AND i.tipo_evento=? AND i.status IN ('aberto','em_tratamento','pendente_reembalagem','em_reembalagem')
          AND i.received_at_server>=?
    """
    params: list[Any] = [local_id, tipo_evento, cutoff]
    if tipo_evento == "queda_produtos" and sku_id is not None:
        sql += " AND i.sku_id=?"
        params.append(sku_id)
    if tipo_evento == "quebra_vasilhame" and vasilhame_id is not None:
        sql += " AND i.vasilhame_id=?"
        params.append(vasilhame_id)
    sql += " ORDER BY i.received_at_server DESC LIMIT 10"
    with db() as conn:
        rows = [dict(r) for r in conn.execute(sql, params)]
    return rows


@app.post("/api/incidentes")
def create_incident(data: IncidentCreate, user=Depends(require_role("operador", "gestor", "reembalagem"))):
    opid, iid = str(data.operation_id), str(data.incident_uuid)
    payload = data.model_dump(mode="json")
    with LOCK, db() as conn:
        existing = stored_operation(conn, opid)
        if existing:
            return existing
        try:
            create_operation(conn, opid, iid, "create_incident", None, payload)
        except sqlite3.IntegrityError:
            existing = stored_operation(conn, opid)
            if existing:
                return existing
            raise HTTPException(409, "Operação já existe")
        if conn.execute("SELECT 1 FROM incidentes WHERE incident_uuid=?", (iid,)).fetchone():
            result = incident_dict(conn, iid)
            finish_operation(conn, opid, result)
            return result
        # Aceita referências históricas desativadas, desde que existam no catálogo.
        references = [("locais", data.local_id), ("causas", data.causa_id)]
        references.append(("vasilhames", data.vasilhame_id) if data.tipo_evento == "quebra_vasilhame" else ("skus", data.sku_id))
        for table, value in references:
            if value is None or not conn.execute(f"SELECT 1 FROM {table} WHERE id=?", (value,)).fetchone():
                finish_operation(conn, opid, {"error": f"{table} inválido"}, "rejected", f"INVALID_{table.upper()}")
                raise HTTPException(422, f"Referência inválida: {table}")
        code, code_date = (None, None)
        status = "aberto"
        if data.quantidade_recuperavel > 0:
            code, code_date = next_r_code(conn)
        ts = now_utc()
        conn.execute(
            """
            INSERT INTO incidentes(incident_uuid,evento_origem_uuid,codigo_r,data_codigo,local_id,tipo_evento,sku_id,vasilhame_id,causa_id,
            quantidade_boa,quantidade_descarte,quantidade_recuperavel,status,version,operador_id,dispositivo_id,
            occurred_at_device,created_at_device,received_at_server,synced_at,created_at_server,updated_at_server,device_timezone)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?,?,?,?,?,?)
            """,
            (iid, str(data.evento_origem_uuid), code, code_date, data.local_id, data.tipo_evento, data.sku_id, data.vasilhame_id, data.causa_id,
             data.quantidade_boa, data.quantidade_descarte, data.quantidade_recuperavel, status, user["id"], data.dispositivo_id,
             data.occurred_at_device.isoformat(), data.created_at_device.isoformat(), ts, ts, ts, ts, data.device_timezone),
        )
        audit(conn, iid, user["id"], "CREATE", None, payload)
        result = incident_dict(conn, iid)
        finish_operation(conn, opid, result)
        return result


@app.get("/api/incidentes")
def list_incidents(status: str | None = None, limit: int = Query(100, ge=1, le=500), user=Depends(current_user)):
    sql = "SELECT incident_uuid FROM incidentes"
    params: list[Any] = []
    if status:
        sql += " WHERE status=?"
        params.append(status)
    sql += " ORDER BY received_at_server DESC LIMIT ?"
    params.append(limit)
    with db() as conn:
        ids = [r["incident_uuid"] for r in conn.execute(sql, params)]
        return [incident_dict(conn, iid) for iid in ids]


@app.get("/api/incidentes/por-codigo/{codigo}")
def by_code(codigo: str, data: str | None = None, user=Depends(current_user)):
    sql = "SELECT incident_uuid FROM incidentes WHERE upper(codigo_r)=upper(?)"
    params: list[Any] = [codigo]
    if data:
        sql += " AND data_codigo=?"
        params.append(data)
    sql += " ORDER BY CASE WHEN status IN ('pendente_reembalagem','em_reembalagem') THEN 0 ELSE 1 END, data_codigo DESC"
    with db() as conn:
        ids = [r["incident_uuid"] for r in conn.execute(sql, params)]
        return [incident_dict(conn, iid) for iid in ids]


@app.patch("/api/incidentes/{incident_uuid}")
def update_incident(incident_uuid: str, data: IncidentUpdate, user=Depends(require_role("operador", "gestor", "reembalagem"))):
    opid = str(data.operation_id)
    with LOCK, db() as conn:
        existing = stored_operation(conn, opid)
        if existing:
            return existing
        current = incident_dict(conn, incident_uuid)
        create_operation(conn, opid, incident_uuid, f"update_{data.mode}", data.base_version, data.model_dump(mode="json"))
        if current["version"] != data.base_version:
            result = {"error": "VERSION_CONFLICT", "current": current}
            finish_operation(conn, opid, result, "conflict", "VERSION_CONFLICT")
            raise HTTPException(409, result)
        before = current.copy()
        boa, descarte, recuperavel = current["quantidade_boa"], current["quantidade_descarte"], current["quantidade_recuperavel"]
        status = current["status"]
        if data.mode == "status":
            if not data.status or data.status not in ALLOWED_STATUSES:
                raise HTTPException(422, "Status inválido")
            status = data.status
        elif data.mode == "correct":
            boa = data.quantidade_boa if data.quantidade_boa is not None else boa
            descarte = data.quantidade_descarte if data.quantidade_descarte is not None else descarte
            recuperavel = data.quantidade_recuperavel if data.quantidade_recuperavel is not None else recuperavel
        elif data.mode == "add":
            boa += data.quantidade_boa or 0
            descarte += data.quantidade_descarte or 0
            recuperavel += data.quantidade_recuperavel or 0
        if recuperavel < current["total_reembalado"]:
            raise HTTPException(422, "Recuperável não pode ser menor que o total já reembalado")
        if recuperavel > 0 and not current["codigo_r"]:
            code, code_date = next_r_code(conn)
        else:
            code, code_date = current["codigo_r"], current["data_codigo"]
        new_version = current["version"] + 1
        conn.execute(
            "UPDATE incidentes SET quantidade_boa=?,quantidade_descarte=?,quantidade_recuperavel=?,status=?,codigo_r=?,data_codigo=?,version=?,updated_at_server=? WHERE incident_uuid=?",
            (boa, descarte, recuperavel, status, code, code_date, new_version, now_utc(), incident_uuid),
        )
        result = incident_dict(conn, incident_uuid)
        audit(conn, incident_uuid, user["id"], f"UPDATE_{data.mode.upper()}", before, result, data.motivo)
        finish_operation(conn, opid, result)
        return result


@app.post("/api/incidentes/{incident_uuid}/reembalagem")
def repack(incident_uuid: str, data: RepackCreate, user=Depends(require_role("reembalagem", "gestor"))):
    opid = str(data.operation_id)
    with LOCK, db() as conn:
        existing = stored_operation(conn, opid)
        if existing:
            return existing
        current = incident_dict(conn, incident_uuid)
        create_operation(conn, opid, incident_uuid, "register_repack_output", data.base_version, data.model_dump(mode="json"))
        if current["version"] != data.base_version:
            result = {"error": "VERSION_CONFLICT", "current": current}
            finish_operation(conn, opid, result, "conflict", "VERSION_CONFLICT")
            raise HTTPException(409, result)
        if current["status"] in ("cancelado", "fusionado", "concluido"):
            raise HTTPException(422, "Incidente não aceita reembalagem neste estado")
        new_total = current["total_reembalado"] + data.quantidade
        if new_total > current["quantidade_recuperavel"]:
            raise HTTPException(422, "Quantidade excede o saldo recuperável")
        if conn.execute("SELECT 1 FROM reembalagem_saidas WHERE operation_id=?", (opid,)).fetchone():
            return stored_operation(conn, opid)
        ts = now_utc()
        conn.execute(
            "INSERT INTO reembalagem_saidas(saida_uuid,incident_uuid,quantidade,operador_id,operation_id,processed_at,observacao,status) VALUES(?,?,?,?,?,?,?,'active')",
            (str(data.saida_uuid), incident_uuid, data.quantidade, user["id"], opid, ts, data.observacao),
        )
        status = "concluido" if new_total == current["quantidade_recuperavel"] else "em_reembalagem"
        version = current["version"] + 1
        conn.execute("UPDATE incidentes SET status=?,version=?,updated_at_server=? WHERE incident_uuid=?", (status, version, ts, incident_uuid))
        result = incident_dict(conn, incident_uuid)
        audit(conn, incident_uuid, user["id"], "REPACK_OUTPUT", current, result, data.observacao)
        finish_operation(conn, opid, result)
        return result


@app.post("/api/incidentes/{incident_uuid}/fusionar")
def merge(incident_uuid: str, data: MergeIn, user=Depends(require_role("gestor"))):
    opid, secondary_uuid = str(data.operation_id), str(data.secondary_uuid)
    if incident_uuid == secondary_uuid:
        raise HTTPException(422, "Incidentes devem ser diferentes")
    with LOCK, db() as conn:
        existing = stored_operation(conn, opid)
        if existing:
            return existing
        primary = incident_dict(conn, incident_uuid)
        secondary = incident_dict(conn, secondary_uuid)
        create_operation(conn, opid, incident_uuid, "merge_incidents", data.base_version_primary, data.model_dump(mode="json"))
        if primary["version"] != data.base_version_primary or secondary["version"] != data.base_version_secondary:
            result = {"error": "VERSION_CONFLICT", "primary": primary, "secondary": secondary}
            finish_operation(conn, opid, result, "conflict", "VERSION_CONFLICT")
            raise HTTPException(409, result)
        if data.mode == "principal":
            values = (primary["quantidade_boa"], primary["quantidade_descarte"], primary["quantidade_recuperavel"])
        elif data.mode == "secundario":
            values = (secondary["quantidade_boa"], secondary["quantidade_descarte"], secondary["quantidade_recuperavel"])
        elif data.mode == "sum":
            values = (primary["quantidade_boa"] + secondary["quantidade_boa"], primary["quantidade_descarte"] + secondary["quantidade_descarte"], primary["quantidade_recuperavel"] + secondary["quantidade_recuperavel"])
        else:
            if None in (data.quantidade_boa, data.quantidade_descarte, data.quantidade_recuperavel):
                raise HTTPException(422, "Valores manuais obrigatórios")
            values = (data.quantidade_boa, data.quantidade_descarte, data.quantidade_recuperavel)
        processed = primary["total_reembalado"] + secondary["total_reembalado"]
        if values[2] < processed:
            raise HTTPException(422, "Consolidado recuperável menor que o total já processado")
        # Preserve outputs by logically moving them to primary.
        conn.execute("UPDATE reembalagem_saidas SET incident_uuid=? WHERE incident_uuid=?", (incident_uuid, secondary_uuid))
        conn.execute(
            "UPDATE incidentes SET quantidade_boa=?,quantidade_descarte=?,quantidade_recuperavel=?,version=version+1,updated_at_server=? WHERE incident_uuid=?",
            (*values, now_utc(), incident_uuid),
        )
        conn.execute(
            "UPDATE incidentes SET status='fusionado',merged_into_incident_uuid=?,version=version+1,updated_at_server=? WHERE incident_uuid=?",
            (incident_uuid, now_utc(), secondary_uuid),
        )
        result = {"primary": incident_dict(conn, incident_uuid), "secondary": incident_dict(conn, secondary_uuid)}
        audit(conn, incident_uuid, user["id"], "MERGE_PRIMARY", primary, result["primary"], data.motivo)
        audit(conn, secondary_uuid, user["id"], "MERGED_INTO", secondary, result["secondary"], data.motivo)
        finish_operation(conn, opid, result)
        return result


@app.get("/api/reembalagem/pendentes")
def repack_pending(user=Depends(require_role("reembalagem", "gestor", "operador"))):
    with db() as conn:
        ids = [r["incident_uuid"] for r in conn.execute("SELECT incident_uuid FROM incidentes WHERE quantidade_recuperavel>0 AND status IN ('aberto','em_tratamento','pendente_reembalagem','em_reembalagem') ORDER BY received_at_server LIMIT 50")]
        return [incident_dict(conn, iid) for iid in ids]


@app.get("/api/dashboard/resumo")
def dashboard(user=Depends(require_role("gestor"))):
    day = business_date()
    with db() as conn:
        totals = dict(conn.execute(
            """SELECT COUNT(*) total_incidentes,COALESCE(SUM(quantidade_descarte),0) total_descarte,
            COALESCE(SUM(quantidade_recuperavel),0) total_recuperavel FROM incidentes
            WHERE date(received_at_server)=? AND status!='fusionado'""", (day,)).fetchone())
        pending = conn.execute("SELECT COUNT(*) n FROM incidentes WHERE status IN ('pendente_reembalagem','em_reembalagem')").fetchone()["n"]
        top_locais = [dict(r) for r in conn.execute(
            """SELECT l.nome,COUNT(*) incidentes,SUM(i.quantidade_descarte+i.quantidade_recuperavel) perdas
            FROM incidentes i JOIN locais l ON l.id=i.local_id WHERE date(i.received_at_server)=? AND i.status!='fusionado'
            GROUP BY l.id,l.nome ORDER BY perdas DESC LIMIT 5""", (day,))]
        top_causas = [dict(r) for r in conn.execute(
            """SELECT c.nome,COUNT(*) incidentes FROM incidentes i JOIN causas c ON c.id=i.causa_id
            WHERE date(i.received_at_server)=? AND i.status!='fusionado' GROUP BY c.id,c.nome ORDER BY incidentes DESC LIMIT 5""", (day,))]
    return {**totals, "recuperaveis_pendentes": pending, "top_locais": top_locais, "top_causas": top_causas}


@app.get("/api/relatorio/diario")
def daily_report(data: str | None = None, user=Depends(require_role("gestor"))):
    report_day = data or business_date()
    with db() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT i.*,l.nome local_nome,c.nome causa_nome,
            COALESCE(s.codigo,v.codigo) produto_codigo,COALESCE(s.descricao,v.descricao) produto_descricao,
            u.nome operador_nome
            FROM incidentes i JOIN locais l ON l.id=i.local_id JOIN causas c ON c.id=i.causa_id
            LEFT JOIN skus s ON s.id=i.sku_id LEFT JOIN vasilhames v ON v.id=i.vasilhame_id
            JOIN usuarios u ON u.id=i.operador_id WHERE date(i.occurred_at_device)=? ORDER BY i.occurred_at_device""", (report_day,))]
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumo"
    ws.append(["Data", "Incidentes", "Boa", "Descarte", "Recuperável"])
    valid = [r for r in rows if r["status"] != "fusionado"]
    ws.append([report_day, len(valid), sum(r["quantidade_boa"] for r in valid), sum(r["quantidade_descarte"] for r in valid), sum(r["quantidade_recuperavel"] for r in valid)])
    det = wb.create_sheet("Detalhamento")
    headers = ["incident_uuid", "evento_origem_uuid", "codigo_r", "data_codigo", "local", "tipo", "produto_codigo", "produto", "boa", "descarte", "recuperavel", "causa", "status", "operador", "ocorrido_em", "sincronizado_em"]
    det.append(headers)
    for r in rows:
        det.append([r["incident_uuid"], r["evento_origem_uuid"], r["codigo_r"], r["data_codigo"], r["local_nome"], r["tipo_evento"], r["produto_codigo"], r["produto_descricao"], r["quantidade_boa"], r["quantidade_descarte"], r["quantidade_recuperavel"], r["causa_nome"], r["status"], r["operador_nome"], r["occurred_at_device"], r["synced_at"]])
    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    return StreamingResponse(stream, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="solar_processos_internos_{report_day}.xlsx"'})


@app.post("/api/admin/{catalog}")
def create_catalog(catalog: Literal["locais", "causas", "vasilhames"], data: CatalogItem, user=Depends(require_role("gestor"))):
    with db() as conn:
        version = conn.execute(f"SELECT COALESCE(MAX(version),0)+1 v FROM {catalog}").fetchone()["v"]
        if catalog == "vasilhames":
            code = "VAS-" + re.sub(r"[^A-Z0-9]+", "-", unicodedata.normalize("NFKD", data.nome).encode("ascii", "ignore").decode().upper()).strip("-")[:32]
            cur = conn.execute(
                "INSERT INTO vasilhames(codigo,descricao,categoria,ativo,ordem,version) VALUES(?,?,?,1,?,?)",
                (code, data.nome, "vasilhame", data.ordem, version),
            )
            return {"id": cur.lastrowid, "nome": data.nome, "codigo": code, "version": version}
        cur = conn.execute(f"INSERT INTO {catalog}(nome,ativo,ordem,version) VALUES(?,1,?,?)", (data.nome, data.ordem, version))
        return {"id": cur.lastrowid, "nome": data.nome, "version": version}


@app.delete("/api/admin/{catalog}/{item_id}")
def deactivate_catalog(catalog: Literal["locais", "causas", "skus", "vasilhames"], item_id: int, user=Depends(require_role("gestor"))):
    with db() as conn:
        version = conn.execute(f"SELECT COALESCE(MAX(version),0)+1 v FROM {catalog}").fetchone()["v"]
        cur = conn.execute(f"UPDATE {catalog} SET ativo=0,version=? WHERE id=?", (version, item_id))
        if not cur.rowcount:
            raise HTTPException(404, "Item não encontrado")
    return {"ok": True, "version": version}


def normalize_header(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().lower().strip()
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def first_value(record: dict[str, Any], aliases: tuple[str, ...]) -> str:
    normalized = {normalize_header(k): v for k, v in record.items()}
    for alias in aliases:
        value = normalized.get(alias)
        if value is not None and str(value).strip() not in ("", "None"):
            return str(value).strip()
    return ""


@app.get("/api/admin/skus/template")
def sku_template(user=Depends(require_role("gestor"))):
    wb = Workbook()
    ws = wb.active
    ws.title = "SKUs"
    ws.append(["codigo", "descricao", "codigo_barras", "categoria"])
    ws.append(["123456", "Exemplo Produto 2L", "7890000000000", "Refrigerante"])
    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="modelo_importacao_skus_solar.xlsx"'},
    )


@app.post("/api/admin/skus/upload")
def upload_skus(file: UploadFile = File(...), user=Depends(require_role("gestor"))):
    content = file.file.read()
    name = file.filename or ""
    records: list[dict[str, Any]] = []
    headers_detected: list[str] = []
    if name.lower().endswith(".csv"):
        decoded = None
        for encoding in ("utf-8-sig", "latin-1"):
            try:
                decoded = content.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if decoded is None:
            raise HTTPException(422, "Não foi possível ler o CSV")
        dialect = csv.Sniffer().sniff(decoded[:4096], delimiters=",;	|")
        reader = csv.DictReader(io.StringIO(decoded), dialect=dialect)
        headers_detected = list(reader.fieldnames or [])
        records = list(reader)
    elif name.lower().endswith(".xlsx"):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            raise HTTPException(422, "Planilha vazia")
        headers_detected = [str(h or "").strip() for h in rows[0]]
        records = [dict(zip(headers_detected, row)) for row in rows[1:]]
    else:
        raise HTTPException(422, "Envie um arquivo CSV ou XLSX")

    code_aliases = (
        "codigo", "cod", "codigo_sku", "cod_sku", "sku", "material", "codigo_material",
        "cod_material", "item", "codigo_produto", "cod_produto",
    )
    description_aliases = (
        "descricao", "descricao_sku", "descricao_material", "produto", "nome_produto",
        "desc_material", "texto_breve_material", "denominacao",
    )
    barcode_aliases = (
        "codigo_barras", "cod_barras", "ean", "ean13", "gtin", "barcode", "codigo_de_barras",
    )
    category_aliases = (
        "categoria", "familia", "grupo", "grupo_mercadoria", "tipo", "classificacao", "segmento",
    )

    imported = updated = skipped = 0
    errors: list[dict[str, Any]] = []
    with db() as conn:
        version = conn.execute("SELECT COALESCE(MAX(version),0)+1 v FROM skus").fetchone()["v"]
        for row_number, rec in enumerate(records, start=2):
            codigo = first_value(rec, code_aliases)
            descricao = first_value(rec, description_aliases)
            if not codigo or not descricao:
                skipped += 1
                if len(errors) < 20:
                    errors.append({"linha": row_number, "erro": "Código ou descrição ausente"})
                continue
            barcode = first_value(rec, barcode_aliases) or None
            categoria = first_value(rec, category_aliases) or None
            existed = conn.execute("SELECT 1 FROM skus WHERE codigo=?", (codigo,)).fetchone() is not None
            conn.execute(
                """INSERT INTO skus(codigo,codigo_barras,descricao,categoria,ativo,version) VALUES(?,?,?,?,1,?)
                ON CONFLICT(codigo) DO UPDATE SET codigo_barras=excluded.codigo_barras,descricao=excluded.descricao,
                categoria=excluded.categoria,ativo=1,version=excluded.version""",
                (codigo, barcode, descricao, categoria, version),
            )
            if existed:
                updated += 1
            else:
                imported += 1
    return {
        "novos": imported,
        "atualizados": updated,
        "ignorados": skipped,
        "version": version,
        "cabecalhos_detectados": headers_detected,
        "erros": errors,
    }

