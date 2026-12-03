"""Normalização de nomes para casamento tolerante (acentos, caixa, pontuação)."""

import re
import unicodedata


def normalize_name(value: str | None) -> str:
    """Reduz um nome a uma forma canônica para comparação.

    Remove acentos, caixa e pontuação e colapsa espaços, de modo que variações
    como "São Gonçalo", "Sao Goncalo" e "sao  gonçalo" resultem na mesma chave
    ("sao goncalo"). Usado para deduplicar municípios digitados livremente e para
    o autocomplete, evitando que um erro de grafia crie um município novo.
    """
    text = (value or "").strip().lower()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()
