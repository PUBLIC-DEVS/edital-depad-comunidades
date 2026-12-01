"""Utilitários de numeração de documentos."""

_ROMAN_TABLE = [
    (1000, "M"),
    (900, "CM"),
    (500, "D"),
    (400, "CD"),
    (100, "C"),
    (90, "XC"),
    (50, "L"),
    (40, "XL"),
    (10, "X"),
    (9, "IX"),
    (5, "V"),
    (4, "IV"),
    (1, "I"),
]


def to_roman(number: int) -> str:
    """Converte um inteiro positivo em algarismo romano (ex.: 14 -> 'XIV').

    Para valores não inteiros ou menores que 1, devolve ``str(number)`` como
    fallback seguro, para nunca quebrar a renderização.
    """
    if not isinstance(number, int) or number <= 0:
        return str(number)
    parts = []
    for value, symbol in _ROMAN_TABLE:
        while number >= value:
            parts.append(symbol)
            number -= value
    return "".join(parts)
