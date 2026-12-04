"""Entregas persistentes, com fallback e limite de três tentativas."""

import asyncio
from datetime import datetime, timezone
import os
import re

import aiohttp

from guardian_api.monitoring import Monitoring, email_fallback
from guardian_api.public_status import journey_name


def valid_discord(url):
    return bool(re.fullmatch(r'https://discord\.com/api/webhooks/[0-9]+/[A-Za-z0-9._-]+', url))


class Sender:
    def __init__(self):
        self.discord = os.environ.get('STATUS_ALERT_DISCORD_WEBHOOK', '').strip()
        self.key = os.environ.get('RESEND_API_KEY', '').strip()
        self.origin = os.environ.get('DEFAULT_FROM_EMAIL', '').strip()
        self.recipient = os.environ.get('STATUS_ALERT_EMAIL_TO', '').strip()

    @property
    def email_configured(self):
        return bool(self.key and self.origin and self.recipient)

    async def send(self, channel, delivery):
        if channel == 'discord' and not valid_discord(self.discord):
            return 'REJECTED'
        state = {'recovered': 'Recuperado', 'extended': 'Incidente prolongado'}.get(delivery['event_type'], 'Incidente aberto')
        message = (f"Palácio Mental · {state}\nJornada: {journey_name(delivery['journey'])}"
                   f"\nCategoria: disponibilidade\nHorário: {delivery['created_at'].isoformat()}"
                   '\nConsulte a página pública de status para acompanhar o acesso.')
        headers = {}
        if channel == 'discord':
            target = self.discord
            body = {'content': message, 'allowed_mentions': {'parse': []}}
        else:
            target = 'https://api.resend.com/emails'
            body = {'from': self.origin, 'to': [self.recipient], 'subject': 'Palácio Mental: ' + state, 'text': message}
            headers = {'Authorization': 'Bearer ' + self.key, 'Idempotency-Key': f"pm-incident/{delivery['event_id']}"}
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5), trust_env=False,
                                             cookie_jar=aiohttp.DummyCookieJar()) as session:
                async with session.post(target, json=body, headers=headers, allow_redirects=False) as response:
                    if 200 <= response.status < 300:
                        return 'SENT'
                    return 'RETRY' if response.status == 429 or response.status >= 500 else 'REJECTED'
        except (OSError, TimeoutError, aiohttp.ClientError, ValueError):
            # Sem idempotência no Discord, timeout pode ocorrer após a entrega.
            return 'RETRY' if channel == 'email' else 'UNKNOWN'


def process(channel, monitor, sender):
    with monitor.connect() as connection:
        delivery = connection.execute('''SELECT d.event_id,d.attempts,e.event_type,e.created_at,i.journey
            FROM guardiao.incident_alert_deliveries d JOIN guardiao.incident_alert_events e ON e.id=d.event_id
            JOIN guardiao.service_incidents i ON i.id=e.incident_id
            WHERE d.channel=%s AND d.status='pending' AND d.next_attempt_at <= now()
            ORDER BY d.next_attempt_at,d.event_id FOR UPDATE OF d SKIP LOCKED LIMIT 1''', (channel,)).fetchone()
        if not delivery:
            return
        outcome = asyncio.run(sender.send(channel, delivery))
        attempts = delivery['attempts'] + 1
        status = 'sent' if outcome == 'SENT' else 'pending' if outcome == 'RETRY' and attempts < 3 else 'failed'
        connection.execute('''UPDATE guardiao.incident_alert_deliveries SET status=%s,attempts=%s,
            next_attempt_at=now()+(%s * interval '1 minute'),last_error=%s,
            sent_at=CASE WHEN %s='sent' THEN now() ELSE NULL END WHERE event_id=%s AND channel=%s''',
                           (status, attempts, 1 if attempts == 1 else 5, None if outcome == 'SENT' else outcome,
                            status, delivery['event_id'], channel))
        if channel == 'discord' and status == 'failed':
            email_fallback(connection, delivery['event_id'], datetime.now(timezone.utc))


def dispatch(monitor=None, sender=None):
    monitor, sender = monitor or Monitoring(), sender or Sender()
    with monitor.connect() as connection:
        connection.execute('''UPDATE guardiao.incident_alert_deliveries d SET status='expired'
            FROM guardiao.incident_alert_events e WHERE d.event_id=e.id AND d.channel='inbox'
            AND d.status='pending' AND e.created_at < now() - interval '24 hours' ''')
    if valid_discord(sender.discord) or sender.email_configured:
        process('discord', monitor, sender)
    if sender.email_configured:
        process('email', monitor, sender)
