import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from app.main import app


def auth(client: TestClient, email: str, password: str) -> dict[str, str]:
    response = client.post('/api/auth/login', json={'email': email, 'password': password})
    assert response.status_code == 200, response.text
    return {'Authorization': f"Bearer {response.json()['access_token']}"}


def incident_payload(*, operation_id: str, incident_uuid: str, event_uuid: str, recoverable: int = 10):
    now = datetime.now(timezone.utc).isoformat()
    return {
        'operation_id': operation_id,
        'incident_uuid': incident_uuid,
        'evento_origem_uuid': event_uuid,
        'local_id': 1,
        'tipo_evento': 'queda_produtos',
        'sku_id': 1,
        'quantidade_boa': 4,
        'quantidade_descarte': 2,
        'quantidade_recuperavel': recoverable,
        'causa_id': 1,
        'occurred_at_device': now,
        'created_at_device': now,
        'device_timezone': 'America/Fortaleza',
        'dispositivo_id': 'pytest-device',
        'catalog_versions': {},
    }


def test_complete_operational_flow():
    with TestClient(app) as client:
        operator = auth(client, 'operador@solar.local', 'Operador123!')
        repacker = auth(client, 'reembalagem@solar.local', 'Reembala123!')
        manager = auth(client, 'gestor@solar.local', 'Gestor123!')

        incident_uuid = str(uuid.uuid4())
        event_uuid = str(uuid.uuid4())
        operation_id = str(uuid.uuid4())
        payload = incident_payload(operation_id=operation_id, incident_uuid=incident_uuid, event_uuid=event_uuid)

        created = client.post('/api/incidentes', json=payload, headers=operator)
        assert created.status_code == 200, created.text
        body = created.json()
        assert body['incident_uuid'] == incident_uuid
        assert body['codigo_r'].startswith('R-')
        assert body['version'] == 1
        assert body['saldo_recuperavel'] == 10

        # Same operation is idempotent and returns the original result.
        repeated = client.post('/api/incidentes', json=payload, headers=operator)
        assert repeated.status_code == 200, repeated.text
        assert repeated.json()['incident_uuid'] == incident_uuid
        assert repeated.json()['codigo_r'] == body['codigo_r']

        partial_op = str(uuid.uuid4())
        partial = client.post(
            f'/api/incidentes/{incident_uuid}/reembalagem',
            json={
                'operation_id': partial_op,
                'saida_uuid': str(uuid.uuid4()),
                'base_version': 1,
                'quantidade': 6,
                'observacao': 'Primeira saída parcial',
            },
            headers=repacker,
        )
        assert partial.status_code == 200, partial.text
        partial_body = partial.json()
        assert partial_body['status'] == 'em_reembalagem'
        assert partial_body['saldo_recuperavel'] == 4
        assert partial_body['version'] == 2

        # Replaying the same repack operation does not create a second output.
        replay = client.post(
            f'/api/incidentes/{incident_uuid}/reembalagem',
            json={
                'operation_id': partial_op,
                'saida_uuid': str(uuid.uuid4()),
                'base_version': 1,
                'quantidade': 6,
                'observacao': 'Replay',
            },
            headers=repacker,
        )
        assert replay.status_code == 200, replay.text
        assert replay.json()['saldo_recuperavel'] == 4

        # Stale base_version is rejected.
        conflict = client.patch(
            f'/api/incidentes/{incident_uuid}',
            json={
                'operation_id': str(uuid.uuid4()),
                'base_version': 1,
                'mode': 'correct',
                'quantidade_recuperavel': 8,
                'motivo': 'Teste de conflito',
            },
            headers=operator,
        )
        assert conflict.status_code == 409

        # Cannot process more than the remaining balance.
        too_much = client.post(
            f'/api/incidentes/{incident_uuid}/reembalagem',
            json={
                'operation_id': str(uuid.uuid4()),
                'saida_uuid': str(uuid.uuid4()),
                'base_version': 2,
                'quantidade': 5,
            },
            headers=repacker,
        )
        assert too_much.status_code == 422

        completed = client.post(
            f'/api/incidentes/{incident_uuid}/reembalagem',
            json={
                'operation_id': str(uuid.uuid4()),
                'saida_uuid': str(uuid.uuid4()),
                'base_version': 2,
                'quantidade': 4,
                'observacao': 'Saldo final',
            },
            headers=repacker,
        )
        assert completed.status_code == 200, completed.text
        assert completed.json()['status'] == 'concluido'
        assert completed.json()['saldo_recuperavel'] == 0

        lookup = client.get(f"/api/incidentes/por-codigo/{body['codigo_r']}", headers=operator)
        assert lookup.status_code == 200
        assert any(item['incident_uuid'] == incident_uuid for item in lookup.json())

        dashboard = client.get('/api/dashboard/resumo', headers=manager)
        assert dashboard.status_code == 200, dashboard.text
        assert 'total_incidentes' in dashboard.json()

        excel = client.get('/api/relatorio/diario', headers=manager)
        assert excel.status_code == 200, excel.text
        assert excel.headers['content-type'].startswith('application/vnd.openxmlformats')
        assert len(excel.content) > 1000
