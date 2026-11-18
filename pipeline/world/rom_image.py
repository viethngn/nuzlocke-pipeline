"""Read-only view of a GBA ROM file addressed by bus address (0x08000000 + offset)."""
from __future__ import annotations

import struct
from pathlib import Path

ROM_BASE = 0x08000000


class RomError(Exception):
    pass


class RomImage:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._data = self.path.read_bytes()

    @classmethod
    def from_bytes(cls, data: bytes) -> "RomImage":
        obj = cls.__new__(cls)
        obj.path = None
        obj._data = bytes(data)
        return obj

    def __len__(self) -> int:
        return len(self._data)

    def contains(self, addr: int, n: int = 1) -> bool:
        """The n bytes from bus address ``addr`` lie inside the ROM (n=1: the pointer itself points into it)."""
        return ROM_BASE <= addr and addr + n <= ROM_BASE + len(self._data)

    def bytes_at(self, addr: int, n: int) -> bytes:
        off = addr - ROM_BASE
        if off < 0 or n < 0 or off + n > len(self._data):
            raise RomError(f"read of {n} bytes at {addr:#010x} is outside the ROM")
        return self._data[off:off + n]

    def _unpack(self, fmt: str, addr: int):
        size = struct.calcsize(fmt)
        return struct.unpack("<" + fmt, self.bytes_at(addr, size))[0]

    def u8(self, addr: int) -> int:
        return self._unpack("B", addr)

    def u16(self, addr: int) -> int:
        return self._unpack("H", addr)

    def u32(self, addr: int) -> int:
        return self._unpack("I", addr)

    def s16(self, addr: int) -> int:
        return self._unpack("h", addr)

    def s32(self, addr: int) -> int:
        return self._unpack("i", addr)
