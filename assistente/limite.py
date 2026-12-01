"""Limite de mensagens por cliente (protege a cota gratuita da IA contra abuso ou loop)."""
import os
import time
from collections import deque


class LimitePorTelefone:
    """Janela deslizante: no maximo `maximo` mensagens a cada `janela_s` segundos por chave.
    checar() devolve "ok", "avisar" (primeira acima do limite) ou "ignorar" (acima e ja avisado)."""

    def __init__(self, maximo: int | None = None, janela_s: int | None = None, relogio=time.monotonic):
        self.maximo = maximo or int(os.getenv("LIMITE_MSGS", "30"))
        self.janela_s = janela_s or int(os.getenv("LIMITE_JANELA_S", "600"))
        self._relogio = relogio
        self._vistas: dict = {}
        self._avisados: set = set()

    def checar(self, chave) -> str:
        agora = self._relogio()
        fila = self._vistas.setdefault(chave, deque())
        while fila and agora - fila[0] > self.janela_s:
            fila.popleft()
        if len(fila) >= self.maximo:
            if chave in self._avisados:
                return "ignorar"
            self._avisados.add(chave)
            return "avisar"
        self._avisados.discard(chave)
        fila.append(agora)
        return "ok"
