"""Encode or decode the native assembler's bounded include pack."""

from struct import Struct


MAGIC = b"INVINC01"
HEADER = Struct("<8sHHI")
ENTRY = Struct("<HHHH")
PACK_LIMIT = 16384
MEMBER_LIMIT = 32
DEPTH_LIMIT = 8
EXPANSION_LIMIT = 128


def canonical_include_path(name):
    path = "/" + name.removeprefix("/")
    parts = path[1:].split("/")
    if (len(parts) > 8
            or any(not 1 <= len(part) <= 31 or part in (".", "..")
                   or any(not "!" <= char <= "~" or char in '"\\' for char in part) for part in parts)):
        raise ValueError("invalid typed volume include path")
    return path


def encode_include_pack(sources):
    """Encode a mapping from typed volume paths to source bytes."""
    count = len(sources)
    if not 1 <= count <= MEMBER_LIMIT:
        raise ValueError(f"include pack requires 1 to {MEMBER_LIMIT} members")
    entries = sorted((canonical_include_path(path), source) for path, source in sources.items())
    table = bytearray()
    payload = bytearray()
    payload_start = HEADER.size + count * ENTRY.size
    previous = ""
    for name, source in entries:
        if name == previous:
            raise ValueError(f"duplicate include pack path {name!r}")
        previous = name
        path = name.encode("ascii")
        path_start = payload_start + len(payload)
        text_start = path_start + len(path)
        if text_start + len(source) > PACK_LIMIT:
            raise ValueError(f"include pack exceeds {PACK_LIMIT} bytes")
        table.extend(ENTRY.pack(path_start, len(path), text_start, len(source)))
        payload.extend(path)
        payload.extend(source)
    return HEADER.pack(MAGIC, count, 0, payload_start + len(payload)) + table + payload


def decode_include_pack(image):
    """Return the sources from a canonical pack, rejecting malformed records."""
    if not HEADER.size <= len(image) <= PACK_LIMIT:
        raise ValueError("invalid include pack size")
    magic, count, reserved, total = HEADER.unpack_from(image)
    cursor = HEADER.size + count * ENTRY.size
    if (magic != MAGIC or reserved != 0 or total != len(image)
            or not 1 <= count <= MEMBER_LIMIT or cursor > total):
        raise ValueError("invalid include pack header")
    result = {}
    previous = ""
    for offset in range(HEADER.size, cursor, ENTRY.size):
        path_start, path_size, text_start, text_size = ENTRY.unpack_from(image, offset)
        end = text_start + text_size
        if path_start != cursor or text_start != cursor + path_size or end > total:
            raise ValueError("invalid include pack record range")
        try:
            path = image[path_start:text_start].decode("ascii")
        except UnicodeDecodeError as error:
            raise ValueError("invalid typed volume include path") from error
        if canonical_include_path(path) != path or path <= previous:
            raise ValueError("include pack paths must be absolute and strictly sorted")
        result[path] = bytes(image[text_start:end])
        previous = path
        cursor = end
    if cursor != total:
        raise ValueError("unexpected data at the end of the include pack")
    return result
