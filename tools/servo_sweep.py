"""Sweep one servo on the PCA9685 slowly, then let it go limp.

    daemon/.venv/bin/python tools/servo_sweep.py --channel 0
"""

import argparse
import time

from smbus2 import SMBus

MODE1, PRESCALE, LED0_ON_L = 0x00, 0xFE, 0x06
OSC_HZ = 25_000_000


class PCA9685:
    def __init__(self, bus: SMBus, addr: int, freq: float = 50.0) -> None:
        self.bus, self.addr = bus, addr
        prescale = round(OSC_HZ / (4096 * freq)) - 1
        self.period_us = 1e6 * (prescale + 1) * 4096 / OSC_HZ
        bus.write_byte_data(addr, MODE1, 0x10)            # sleep, so the prescaler can be set
        bus.write_byte_data(addr, PRESCALE, prescale)
        bus.write_byte_data(addr, MODE1, 0x20)            # wake, auto-increment registers
        time.sleep(0.001)
        bus.write_byte_data(addr, MODE1, 0xA0)            # restart the PWM outputs

    def pulse_us(self, channel: int, us: float) -> None:
        off = max(0, min(4095, round(us / self.period_us * 4096)))
        self.bus.write_i2c_block_data(self.addr, LED0_ON_L + 4 * channel, [0, 0, off & 0xFF, off >> 8])

    def limp(self, channel: int) -> None:
        self.bus.write_i2c_block_data(self.addr, LED0_ON_L + 4 * channel, [0, 0, 0, 0x10])  # full off

    def sleep(self) -> None:
        self.bus.write_byte_data(self.addr, MODE1, 0x10)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bus", type=int, default=5)
    parser.add_argument("--addr", type=lambda s: int(s, 0), default=0x40)
    parser.add_argument("--channel", type=int, default=0)
    parser.add_argument("--min", type=float, default=1000, help="pulse in microseconds (about -45 degrees)")
    parser.add_argument("--max", type=float, default=2000, help="pulse in microseconds (about +45 degrees)")
    parser.add_argument("--cycles", type=int, default=2)
    args = parser.parse_args()
    lo, hi = max(600.0, args.min), min(2400.0, args.max)   # never beyond the MG90S's safe range

    with SMBus(args.bus) as bus:
        pca = PCA9685(bus, args.addr)
        print(f"PCA9685 at 0x{args.addr:02X} on bus {args.bus}: 50 Hz, channel {args.channel}")
        try:
            print("Centre (1500 us)")
            pca.pulse_us(args.channel, 1500)
            time.sleep(1.0)
            for cycle in range(1, args.cycles + 1):
                print(f"Sweep {cycle}: {lo:.0f} -> {hi:.0f} -> {lo:.0f} us")
                for us in list(range(1500, int(hi) + 1, 10)) + list(range(int(hi), int(lo) - 1, -10)) \
                        + list(range(int(lo), 1501, 10)):
                    pca.pulse_us(args.channel, us)
                    time.sleep(0.02)
            print("Back to centre")
            pca.pulse_us(args.channel, 1500)
            time.sleep(0.5)
        finally:
            pca.limp(args.channel)
            pca.sleep()
            print("Servo output off (limp); PCA9685 asleep")


if __name__ == "__main__":
    main()
