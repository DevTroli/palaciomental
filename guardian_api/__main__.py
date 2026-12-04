"""Entradas explícitas para API e processamento em segundo plano."""

import argparse
import asyncio
import ipaddress
import os


def trusted_proxies(value):
    entries = [entry.strip() for entry in value.split(',') if entry.strip()]
    for entry in entries:
        try:
            ipaddress.ip_network(entry, strict=False)
        except ValueError as error:
            raise ValueError('Configure somente IPs ou redes dos proxies confiáveis') from error
        if ipaddress.ip_network(entry, strict=False).prefixlen == 0:
            raise ValueError('Não é permitido confiar em todas as origens')
    return ','.join(entries)


def proxy_configuration(env):
    if env.get('TRUST_RAILWAY_PROXY', '').lower() != 'true':
        return trusted_proxies(env.get('FORWARDED_ALLOW_IPS', ''))
    if not all(env.get(key) for key in ('RAILWAY_PROJECT_ID', 'RAILWAY_SERVICE_ID',
                                      'RAILWAY_ENVIRONMENT_ID')):
        raise ValueError('Confiança no ambiente Railway exige contexto de implantação')
    if env.get('FORWARDED_ALLOW_IPS', '').strip():
        raise ValueError('Escolha confiança no ambiente Railway ou uma lista de proxies')
    # Ativação explícita: ambiente com serviços confiáveis e sem proxy TCP público.
    # Esses requisitos de rede devem ser conferidos no Railway antes da ativação.
    return '*'


def main():
    parser = argparse.ArgumentParser(description='Guardião de Contexto')
    parser.add_argument('mode', choices=('api', 'worker', 'migrate'), default='api', nargs='?')
    args = parser.parse_args()
    if args.mode == 'migrate':
        from guardian_api.migrate import main as migrate
        migrate()
        return
    if args.mode == 'worker':
        from guardian_api.worker import run
        asyncio.run(run())
        return
    import uvicorn
    proxies = proxy_configuration(os.environ)
    # O container precisa receber tráfego do proxy Railway pela interface de rede.
    uvicorn.run('guardian_api.app:create_service_app', factory=True, host='0.0.0.0',  # nosec B104
                port=int(os.environ.get('PORT', '8080')), workers=1,
                proxy_headers=bool(proxies), forwarded_allow_ips=proxies,
                access_log=False)


if __name__ == '__main__':
    main()
