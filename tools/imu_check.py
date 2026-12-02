"""Read the MPU6050 (or a compatible MPU-6500-family chip) for 10 seconds and show live values.

    brain/venv/bin/python tools/imu_check.py --bus 0
"""

import argparse
import math
import sys
import time

from smbus2 import SMBus

CHIPS = {0x68: "MPU6050", 0x70: "MPU6500", 0x71: "MPU9250", 0x73: "MPU9255"}


def signed(hi: int, lo: int) -> int:
    value = (hi << 8) | lo
    return value - 65536 if value > 32767 else value


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bus", type=int, default=5, help="I2C bus number (5 = pins 3 and 5)")
    parser.add_argument("--addr", type=lambda s: int(s, 0), default=0x68)
    parser.add_argument("--seconds", type=float, default=10)
    args = parser.parse_args()

    with SMBus(args.bus) as bus:
        who = bus.read_byte_data(args.addr, 0x75)
        chip = CHIPS.get(who, f"MPU-6500 family (WHO_AM_I 0x{who:02X})")
        print(f"Found {chip} on bus {args.bus} at 0x{args.addr:02X}")
        bus.write_byte_data(args.addr, 0x6B, 0x00)   # wake up (it starts asleep)
        bus.write_byte_data(args.addr, 0x1C, 0x00)   # accelerometer +-2 g
        bus.write_byte_data(args.addr, 0x1B, 0x00)   # gyroscope +-250 deg/s
        time.sleep(0.1)

        good = errors = 0
        end = time.monotonic() + args.seconds
        while time.monotonic() < end:
            try:
                d = bus.read_i2c_block_data(args.addr, 0x3B, 14)
            except OSError:
                errors += 1
                print("  read failed (loose wire?)")
                time.sleep(0.1)
                continue
            good += 1
            ax, ay, az = (signed(d[i], d[i + 1]) / 16384.0 for i in (0, 2, 4))
            raw_t = signed(d[6], d[7])
            temp = raw_t / 340.0 + 36.53 if who == 0x68 else raw_t / 333.87 + 21.0
            gx, gy, gz = (signed(d[i], d[i + 1]) / 131.0 for i in (8, 10, 12))
            pitch = math.degrees(math.atan2(-ax, math.hypot(ay, az)))
            roll = math.degrees(math.atan2(ay, az))
            if good % 25 == 1:
                print(f"  accel g {ax:+.2f} {ay:+.2f} {az:+.2f} | gyro deg/s {gx:+6.1f} {gy:+6.1f} {gz:+6.1f}"
                      f" | pitch {pitch:+5.1f} roll {roll:+5.1f} | {temp:.1f} C")
            time.sleep(0.02)
        print(f"{good} good readings, {errors} failed, in {args.seconds:.0f} s")
        sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
