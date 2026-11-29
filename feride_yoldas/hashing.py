"""Metin anahtarı: eklentideki FY.Hash (src/Util.lua) ile birebir aynı algoritma."""


def lua_hash(text: str | bytes) -> str:
    data = text.encode("utf-8") if isinstance(text, str) else text
    h1, h2 = 5381, 7
    for b in data:
        h1 = (h1 * 33 + b) % 2147483629
        h2 = (h2 * 131 + b) % 2147483587
    return f"{h1}-{h2}"
