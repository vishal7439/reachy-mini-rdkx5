"""A pretend PCA9685 for the servo backend tests: real registers, real bus timing, removable wires."""
import time

CHANNELS = 9


class Chip:
    def __init__(self) -> None:
        self.present = True
        self.power_on()

    def power_on(self) -> None:
        """Factory state after a power loss: asleep, no auto-increment, every output off."""
        self.registers = bytearray(256)
        self.registers[0x00], self.registers[0xFE] = 0x11, 0x1E
        for channel in range(16):
            self.registers[9 + 4 * channel] = 0x10

    def pulses(self):
        """{channel: microseconds} for every servo that gets a signal now."""
        r = self.registers
        if r[0] & 0x10:
            return {}
        return {c: (r[8 + 4 * c] + 256 * r[9 + 4 * c]) * 20000 / 4096 for c in range(CHANNELS)
                if not r[9 + 4 * c] & 0x10 and (r[8 + 4 * c] or r[9 + 4 * c])}


CHIP = Chip()


class SMBus:
    def __init__(self, bus: int) -> None:
        self.bus = bus

    def _transfer(self, size: int) -> None:
        time.sleep(size * 0.0001)  # a 100 kHz bus moves about ten bytes per millisecond
        if not CHIP.present:
            raise OSError(121, "Remote I/O error")

    def write_byte_data(self, address: int, register: int, value: int) -> None:
        self._transfer(3)
        CHIP.registers[register] = value & 0x7F if register == 0 else value  # RESTART clears itself

    def write_i2c_block_data(self, address: int, register: int, data) -> None:
        self._transfer(2 + len(data))
        step = 1 if CHIP.registers[0] & 0x20 else 0  # without auto-increment every byte lands in one place
        for i, value in enumerate(data):
            CHIP.registers[register + i * step] = value

    def read_byte_data(self, address: int, register: int) -> int:
        self._transfer(4)
        return CHIP.registers[register]

    def close(self) -> None:
        pass
