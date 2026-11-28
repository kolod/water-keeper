# Application

I2C slave for the ATmega328P and the ATmega8A. It is linked at address 0 and leaves the top 1024 bytes for the bootloader.

Default 7-bit address: `0x37`.

The only command is a one-byte write, `0x01`. The MCU clears the watchdog-reset flag, disables the watchdog, releases the bus, and jumps to the bootloader (`0x7C00` on the 328P, `0x1C00` on the ATmega8A). It does not reset. The bootloader then listens for about one second; a command to `0x32` in that window keeps it running.

```bash
cd firmware/app
make
```

Outputs are `build/app-atmega328p.hex` and `build/app-atmega8a.hex`. Program them through the bootloader, not over the boot section:

```bash
cd software
uv run flash --bus 2 --verify ../firmware/app/build/app-atmega328p.hex
```

From the host, enter the bootloader with one byte on the application address:

```python
from smbus2 import SMBus

with SMBus(2) as bus:
    bus.write_byte(0x37, 0x01)
```
