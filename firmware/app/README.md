# Application

I2C slave for the ATmega328P and the ATmega8A. It is linked at address 0 and leaves the top 1024 bytes for the bootloader.

Default 7-bit address: `0x37`.

I2C commands are documented in [API.md](API.md). `0x01` jumps to the bootloader (`0x7C00` on the 328P, `0x1C00` on the ATmega8A) without a reset. `0x02` returns discrete I/O and the dose counter. `0x03` updates discrete outputs under a bit mask. `0x04` adds a portion to the dose (capped at `6 * 450` pulses) with a time limit. `0x05` cancels dispense. The bootloader then listens for about one second; a command to `0x32` in that window keeps it running.

```bash
cd firmware/app
make
```

Outputs are `build/app-atmega328p.hex` and `build/app-atmega8a.hex`. Program them through the bootloader, not over the boot section:

```bash
cd software
uv run flash --bus 2 --verify ../firmware/app/build/app-atmega328p.hex
```

From the host, enter the bootloader (command `0x01` plus CRC-8 of that byte):

```python
from smbus2 import SMBus

def crc8(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc

with SMBus(2) as bus:
    bus.write_i2c_block_data(0x37, 0x01, [crc8(bytes([0x01]))])
```
