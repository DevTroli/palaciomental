"""Entrega institucional permanece sob responsabilidade do Django."""

from fastapi import APIRouter, Response

from guardian_api.monitoring import enabled


def routes(monitor):
    router = APIRouter(prefix='/v1/guardiao/alertas/inbox')

    @router.get('')
    def pending():
        if not enabled():
            return []
        with monitor.connect() as connection:
            rows = connection.execute('''SELECT e.id, i.journey, i.tenant_host AS "tenantHost",
                i.started_at AS "startedAt", i.recovered_at AS "recoveredAt", e.created_at AS "createdAt"
                FROM guardiao.incident_alert_deliveries d JOIN guardiao.incident_alert_events e ON e.id=d.event_id
                JOIN guardiao.service_incidents i ON i.id=e.incident_id
                WHERE d.channel='inbox' AND d.status='pending' AND e.event_type='severe'
                AND d.next_attempt_at <= now() AND e.created_at >= now() - interval '24 hours'
                ORDER BY e.id LIMIT 20''').fetchall()
        for row in rows:
            if row['journey'].startswith(('organizacao:', 'sondagem:')):
                row['journey'] = 'organizacao'
        return rows

    @router.post('/{event_id}/{action}')
    def acknowledge(event_id: int, action: str):
        if action not in {'confirmar', 'rejeitar', 'falha'}:
            return Response(status_code=404)
        if not 0 < event_id <= 9223372036854775807:
            return Response(status_code=400)
        if not enabled():
            return Response(status_code=503)
        statements = {
            'confirmar': '''UPDATE guardiao.incident_alert_deliveries SET status='sent',sent_at=now()
                WHERE event_id=%s AND channel='inbox' AND status='pending' ''',
            'rejeitar': '''UPDATE guardiao.incident_alert_deliveries d SET status='failed',last_error='TENANT_NOT_FOUND'
                FROM guardiao.incident_alert_events e JOIN guardiao.service_incidents i ON i.id=e.incident_id
                WHERE d.event_id=e.id AND d.event_id=%s AND d.channel='inbox' AND d.status='pending'
                AND (i.journey='organizacao' OR i.journey LIKE 'organizacao:%%' OR i.journey LIKE 'sondagem:%%')''',
            'falha': '''UPDATE guardiao.incident_alert_deliveries SET attempts=attempts+1,
                status=CASE WHEN attempts+1 >= 3 THEN 'failed' ELSE 'pending' END,
                next_attempt_at=now()+(CASE WHEN attempts=0 THEN 1 ELSE 5 END * interval '1 minute'),
                last_error='INBOX_DELIVERY_FAILED' WHERE event_id=%s AND channel='inbox'
                AND status='pending' AND next_attempt_at <= now()''',
        }
        with monitor.connect() as connection:
            connection.execute(statements[action], (event_id,))
        return Response(status_code=204)

    return router
