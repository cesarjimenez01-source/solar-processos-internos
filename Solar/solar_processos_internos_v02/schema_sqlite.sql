CREATE TABLE IF NOT EXISTS usuarios (
 id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
 password_hash TEXT NOT NULL, papel TEXT NOT NULL CHECK(papel IN ('operador','gestor','reembalagem')), ativo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS locais (
 id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, ativo INTEGER NOT NULL DEFAULT 1, ordem INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS causas (
 id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, ativo INTEGER NOT NULL DEFAULT 1, ordem INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS skus (
 id INTEGER PRIMARY KEY AUTOINCREMENT, codigo TEXT UNIQUE NOT NULL, codigo_barras TEXT, descricao TEXT NOT NULL,
 categoria TEXT, ativo INTEGER NOT NULL DEFAULT 1, version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS vasilhames (
 id INTEGER PRIMARY KEY AUTOINCREMENT, codigo TEXT UNIQUE NOT NULL, descricao TEXT NOT NULL,
 categoria TEXT NOT NULL DEFAULT 'vasilhame', ativo INTEGER NOT NULL DEFAULT 1, ordem INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS codigo_diario (data_codigo TEXT PRIMARY KEY, ultimo_numero INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS incidentes (
 incident_uuid TEXT PRIMARY KEY, evento_origem_uuid TEXT NOT NULL, codigo_r TEXT, data_codigo TEXT,
 local_id INTEGER NOT NULL REFERENCES locais(id), tipo_evento TEXT NOT NULL CHECK(tipo_evento IN ('quebra_vasilhame','queda_produtos')),
 sku_id INTEGER REFERENCES skus(id), vasilhame_id INTEGER REFERENCES vasilhames(id), causa_id INTEGER NOT NULL REFERENCES causas(id),
 quantidade_boa INTEGER NOT NULL DEFAULT 0 CHECK(quantidade_boa>=0), quantidade_descarte INTEGER NOT NULL DEFAULT 0 CHECK(quantidade_descarte>=0),
 quantidade_recuperavel INTEGER NOT NULL DEFAULT 0 CHECK(quantidade_recuperavel>=0),
 status TEXT NOT NULL DEFAULT 'aberto' CHECK(status IN ('aberto','em_tratamento','pendente_reembalagem','em_reembalagem','concluido','cancelado','fusionado')),
 merged_into_incident_uuid TEXT REFERENCES incidentes(incident_uuid), version INTEGER NOT NULL DEFAULT 1,
 operador_id INTEGER NOT NULL REFERENCES usuarios(id), dispositivo_id TEXT,
 occurred_at_device TEXT NOT NULL, created_at_device TEXT NOT NULL, received_at_server TEXT NOT NULL,
 synced_at TEXT NOT NULL, created_at_server TEXT NOT NULL, updated_at_server TEXT NOT NULL, device_timezone TEXT NOT NULL,
 CHECK(quantidade_boa+quantidade_descarte+quantidade_recuperavel>0),
 CHECK((tipo_evento='quebra_vasilhame' AND vasilhame_id IS NOT NULL AND sku_id IS NULL) OR
       (tipo_evento='queda_produtos' AND sku_id IS NOT NULL AND vasilhame_id IS NULL)),
 UNIQUE(data_codigo,codigo_r)
);
CREATE INDEX IF NOT EXISTS idx_incidentes_evento ON incidentes(evento_origem_uuid);
CREATE INDEX IF NOT EXISTS idx_incidentes_local_tipo_status ON incidentes(local_id,tipo_evento,status);
CREATE INDEX IF NOT EXISTS idx_incidentes_codigo ON incidentes(data_codigo,codigo_r);
CREATE TABLE IF NOT EXISTS sync_operations (
 operation_id TEXT PRIMARY KEY, incident_uuid TEXT NOT NULL, operation_type TEXT NOT NULL, base_version INTEGER,
 payload TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('received','processed','rejected','conflict')),
 error_code TEXT, created_at TEXT NOT NULL, processed_at TEXT, result TEXT
);
CREATE INDEX IF NOT EXISTS idx_sync_incident ON sync_operations(incident_uuid);
CREATE TABLE IF NOT EXISTS reembalagem_saidas (
 saida_uuid TEXT PRIMARY KEY, incident_uuid TEXT NOT NULL REFERENCES incidentes(incident_uuid), quantidade INTEGER NOT NULL CHECK(quantidade>0),
 operador_id INTEGER NOT NULL REFERENCES usuarios(id), operation_id TEXT UNIQUE NOT NULL REFERENCES sync_operations(operation_id),
 processed_at TEXT NOT NULL, observacao TEXT, status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','voided')),
 voided_by INTEGER REFERENCES usuarios(id), voided_at TEXT, void_reason TEXT
);
CREATE TABLE IF NOT EXISTS auditoria (
 id INTEGER PRIMARY KEY AUTOINCREMENT, incident_uuid TEXT, usuario_id INTEGER REFERENCES usuarios(id), acao TEXT NOT NULL,
 dados_anteriores TEXT, dados_novos TEXT, motivo TEXT, created_at TEXT NOT NULL
);
