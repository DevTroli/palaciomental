"""Grava avisos para destinatários definidos pelos fluxos autorizados."""
from .models import Notification
from .rls import system_context


def create_notification(**fields):
    # Ações como aceitar colaboração notificam outra pessoa. A leitura continua
    # restrita ao destinatário; somente esta gravação usa o escopo interno.
    with system_context():
        return Notification.objects.create(**fields)
