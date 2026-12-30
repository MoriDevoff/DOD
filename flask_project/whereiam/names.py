from unicodedata import normalize


def name_key(name):
    return normalize("NFC", name.strip().casefold())
