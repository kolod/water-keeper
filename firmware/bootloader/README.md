# I2C bootloader

Slave bootloader for the ATmega328P and the ATmega8A. The Linux board is the I2C master and writes a new application into the MCU. The bootloader itself is installed once, over ISP.

Default 7-bit address: `0x32`.

| MCU | Boot size | Link address | Application |
| --- | --- | --- | --- |
| ATmega328P | 1024 bytes | `0x7C00` | 31744 bytes |
| ATmega8A | 1024 bytes | `0x1C00` | 7168 bytes |

After reset the bootloader listens for about one second when `F_CPU` matches the real clock, then jumps to the application. A valid command keeps it in the bootloader. If the first application word is `0xFFFF`, it waits until the host sends `GO`. The application enters this same path by jumping to the boot section after it has disabled the watchdog.

## Build

`F_CPU` is the clock the chip runs at, not the clock you intend to use later. Factory fuses are 1 MHz on both parts (ATmega328P because `CKDIV8` is set). The listen window scales with `compiled F_CPU / real F_CPU`.

```bash
cd firmware/bootloader
make
make F_CPU=8000000
make F_CPU=16000000 I2C_ADDRESS=0x32
```

Outputs are `build/bootloader-atmega328p.hex` and `build/bootloader-atmega8a.hex`.

## ISP install

Program the bootloader, then set `BOOTRST` and `BOOTSZ` so reset enters that section. `SPIEN` stays programmed. These high fuses match the sizes above and leave EEPROM unpreserved:

```bash
avrdude -c usbasp -p m328p -U flash:w:build/bootloader-atmega328p.hex:i -U hfuse:w:0xD4:m
avrdude -c usbasp -p m8 -U flash:w:build/bootloader-atmega8a.hex:i -U hfuse:w:0xD2:m
```

`0xD4` on the 328P and `0xD2` on the ATmega8A are a 1024-byte boot section with boot reset.

Optional lock bits stop the application from writing the boot section, and still allow ISP:

```bash
avrdude -c usbasp -p m328p -U lock:w:0xCF:m
avrdude -c usbasp -p m8 -U lock:w:0xCF:m
```

Internal 8 MHz, slow start-up, no divide-by-8 (328P only):

```bash
avrdude -c usbasp -p m328p -U lfuse:w:0xE2:m
avrdude -c usbasp -p m8 -U lfuse:w:0xE4:m
```

Rebuild the bootloader with the same `F_CPU` after changing the clock fuses. On the ATmega8A the reset value of `OSCCAL` is the 1 MHz calibration byte even when the 8 MHz RC is selected, so that clock is uncalibrated until the application loads the 8 MHz byte.

## Update an application

Reset the MCU during the wait. `--bus 2` is header TWI2 (pins 27 and 28). `--bus 7` is header TWI7 (pins 3 and 5).

From `software/`:

```bash
uv run flash --bus 2 --verify app.hex
```

Other Python code can call the same updater directly:

```python
from water.flash import flash

flash(2, "app.hex", verify=True)
```

The tool writes full pages, reads back when `--verify` is set, checks a CRC-16/CCITT-FALSE of the whole application region, then sends `GO`.

Commands are a write, a pause, then a separate read:

| Command | Write | Wait | Read |
| --- | --- | --- | --- |
| `0x01` INFO | 1 byte | 1 ms | 8 bytes |
| `0x02` WRITE | `3 + page` bytes, address little-endian | 20 ms | 1 status byte, `0x00` on success |
| `0x03` READ | command and address | 1 ms | one page |
| `0x04` GO | 1 byte | none | starts the application |
| `0x05` CRC | 1 byte | 1 s | CRC low, CRC high |

Page writes run while the bus is idle. The master has to allow that pause; the slave does not clock-stretch through the flash programming time.
