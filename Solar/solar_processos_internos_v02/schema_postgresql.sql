-- Solar Processos Internos - esquema PostgreSQL de referência
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE TABLE usuarios (
 id BIGSERIAL PRIMARY KEY, nome TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
 password_hash TEXT NOT NULL, papel TEXT NOT NULL CHECK (papel IN ('operador','gestor','reembalagem')), ativo BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE TABLE locais (id BIGSERIAL PRIMARY KEY,nome TEXT NOT NULL,ativo BOOLEAN NOT NULL DEFAULT TRUE,ordem INT NOT NULL DEFAULT 0,version INT NOT NULL DEFAULT 1);
CREATE TABLE causas (id BIGSERIAL PRIMARY KEY,nome TEXT NOT NULL,ativo BOOLEAN NOT NULL DEFAULT TRUE,ordem INT NOT NULL DEFAULT 0,version INT NOT NULL DEFAULT 1);
CREATE TABLE skus (id BIGSERIAL PRIMARY KEY,codigo TEXT UNIQUE NOT NULL,codigo_barras TEXT,descricao TEXT NOT NULL,categoria TEXT,ativo BOOLEAN NOT NULL DEFAULT TRUE,version INT NOT NULL DEFAULT 1);
CREATE TABLE vasilhames (id BIGSERIAL PRIMARY KEY,codigo TEXT UNIQUE NOT NULL,descricao TEXT NOT NULL,categoria TEXT NOT NULL DEFAULT 'vasilhame',ativo BOOLEAN NOT NULL DEFAULT TRUE,ordem INT NOT NULL DEFAULT 0,version INT NOT NULL DEFAULT 1);
CREATE TABLE codigo_diario (data_codigo DATE PRIMARY KEY,ultimo_numero INT NOT NULL);
CREATE TABLE incidentes (
 incident_uuid UUID PRIMARY KEY,evento_origem_uuid UUID NOT NULL,codigo_r TEXT,data_codigo DATE,
 local_id BIGINT NOT NULL REFERENCES locais(id),tipo_evento TEXT NOT NULL CHECK(tipo_evento IN ('quebra_vasilhame','queda_produtos')),
 sku_id BIGINT REFERENCES skus(id),vasilhame_id BIGINT REFERENCES vasilhames(id),causa_id BIGINT NOT NULL REFERENCES causas(id),
 quantidade_boa INT NOT NULL DEFAULT 0 CHECK(quantidade_boa>=0),quantidade_descarte INT NOT NULL DEFAULT 0 CHECK(quantidade_descarte>=0),quantidade_recuperavel INT NOT NULL DEFAULT 0 CHECK(quantidade_recuperavel>=0),
 status TEXT NOT NULL DEFAULT 'aberto' CHECK(status IN ('aberto','em_tratamento','pendente_reembalagem','em_reembalagem','concluido','cancelado','fusionado')),
 merged_into_incident_uuid UUID REFERENCES incidentes(incident_uuid),version INT NOT NULL DEFAULT 1,operador_id BIGINT NOT NULL REFERENCES usuarios(id),dispositivo_id TEXT,
 occurred_at_device TIMESTAMPTZ NOT NULL,created_at_device TIMESTAMPTZ NOT NULL,received_at_server TIMESTAMPTZ NOT NULL,synced_at TIMESTAMPTZ NOT NULL,created_at_server TIMESTAMPTZ NOT NULL,updated_at_server TIMESTAMPTZ NOT NULL,device_timezone TEXT NOT NULL,
 CHECK(quantidade_boa+quantidade_descarte+quantidade_recuperavel>0),
 CHECK((tipo_evento='quebra_vasilhame' AND vasilhame_id IS NOT NULL AND sku_id IS NULL) OR (tipo_evento='queda_produtos' AND sku_id IS NOT NULL AND vasilhame_id IS NULL)),
 UNIQUE(data_codigo,codigo_r)
);
CREATE TABLE sync_operations(operation_id UUID PRIMARY KEY,incident_uuid UUID NOT NULL,operation_type TEXT NOT NULL,base_version INT,payload JSONB NOT NULL,status TEXT NOT NULL CHECK(status IN ('received','processed','rejected','conflict')),error_code TEXT,created_at TIMESTAMPTZ NOT NULL,processed_at TIMESTAMPTZ,result JSONB);
CREATE TABLE reembalagem_saidas(saida_uuid UUID PRIMARY KEY,incident_uuid UUID NOT NULL REFERENCES incidentes(incident_uuid),quantidade INT NOT NULL CHECK(quantidade>0),operador_id BIGINT NOT NULL REFERENCES usuarios(id),operation_id UUID UNIQUE NOT NULL REFERENCES sync_operations(operation_id),processed_at TIMESTAMPTZ NOT NULL,observacao TEXT,status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','voided')),voided_by BIGINT REFERENCES usuarios(id),voided_at TIMESTAMPTZ,void_reason TEXT);
CREATE TABLE auditoria(id BIGSERIAL PRIMARY KEY,incident_uuid UUID,usuario_id BIGINT REFERENCES usuarios(id),acao TEXT NOT NULL,dados_anteriores JSONB,dados_novos JSONB,motivo TEXT,created_at TIMESTAMPTZ NOT NULL);
