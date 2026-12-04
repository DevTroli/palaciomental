"""Usa somente o schema existente do Guardião; não executa DDL."""

import os


class LinkRepository:
    def connect(self):
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(
            host=os.environ['POSTGRES_HOST'], port=os.environ['POSTGRES_PORT'],
            dbname=os.environ['POSTGRES_DB'], user=os.environ['POSTGRES_USER'],
            password=os.environ['POSTGRES_PASSWORD'], connect_timeout=5,
            options='-c statement_timeout=5000', row_factory=dict_row)

    def enqueue(self, links):
        with self.connect() as connection, connection.cursor() as cursor:
            cursor.executemany('''
                INSERT INTO guardiao.link_check (link_id, url) VALUES (%(link_id)s, %(url)s)
                ON CONFLICT (link_id) DO UPDATE SET
                  url = EXCLUDED.url, status = NULL, checked_at = NULL, failed_cycles = 0,
                  last_cycle_id = NULL, url_revision = guardiao.link_check.url_revision + 1,
                  lease_id = NULL, lease_until = NULL,
                  next_check_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                WHERE guardiao.link_check.url IS DISTINCT FROM EXCLUDED.url
                ''', links)

    def results(self, ids):
        if not ids:
            return []
        with self.connect() as connection:
            return connection.execute('''
                SELECT link_id, status, checked_at, failed_cycles
                FROM guardiao.link_check WHERE link_id = ANY(%s)
                ''', (ids,)).fetchall()

    def delete(self, link_id):
        with self.connect() as connection:
            connection.execute('DELETE FROM guardiao.link_check WHERE link_id = %s', (link_id,))

    def claim(self, lease_id, now, until):
        with self.connect() as connection:
            return connection.execute('''
                WITH due AS (
                  SELECT link_id FROM guardiao.link_check
                  WHERE next_check_at <= %s AND (lease_until IS NULL OR lease_until <= %s)
                  ORDER BY next_check_at, link_id FOR UPDATE SKIP LOCKED LIMIT 1
                )
                UPDATE guardiao.link_check AS link SET lease_id = %s, lease_until = %s
                FROM due WHERE link.link_id = due.link_id
                RETURNING link.link_id, link.url, link.url_revision, link.lease_id
                ''', (now, now, lease_id, until)).fetchone()

    def acquire_domain(self, host, lease_id, until):
        with self.connect() as connection:
            return connection.execute('''
                INSERT INTO guardiao.domain_lease(host, lease_id, lease_until) VALUES (%s, %s, %s)
                ON CONFLICT (host) DO UPDATE SET lease_id = EXCLUDED.lease_id, lease_until = EXCLUDED.lease_until
                WHERE guardiao.domain_lease.lease_until <= CURRENT_TIMESTAMP
                ''', (host, lease_id, until)).rowcount == 1

    def release_domain(self, host, lease_id):
        with self.connect() as connection:
            connection.execute('DELETE FROM guardiao.domain_lease WHERE host = %s AND lease_id = %s',
                               (host, lease_id))

    def release_claim(self, claim):
        with self.connect() as connection:
            connection.execute('''UPDATE guardiao.link_check SET lease_id = NULL, lease_until = NULL
                WHERE link_id = %(link_id)s AND url_revision = %(url_revision)s AND lease_id = %(lease_id)s''', claim)

    def complete(self, claim, status, checked_at, next_check_at):
        with self.connect() as connection:
            return connection.execute('''
                UPDATE guardiao.link_check SET status = %(status)s::varchar, checked_at = %(checked)s,
                  next_check_at = %(next)s, last_cycle_id = %(lease_id)s,
                  lease_id = NULL, lease_until = NULL,
                  failed_cycles = CASE WHEN %(status)s::varchar IN ('QUEBRADO', 'SEM_RESPOSTA')
                    THEN LEAST(failed_cycles + 1, 3) ELSE 0 END, updated_at = CURRENT_TIMESTAMP
                WHERE link_id = %(link_id)s AND url_revision = %(url_revision)s
                  AND lease_id = %(lease_id)s AND lease_until > %(checked)s
                  AND (checked_at IS NULL OR checked_at < %(checked)s)
                ''', {**claim, 'status': status, 'checked': checked_at, 'next': next_check_at}).rowcount == 1
