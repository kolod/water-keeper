# Application I2C API

7-bit slave address: `0x37`.

A command is one I2C write. Commands that return data need a later I2C read.

CRC-8: polynomial `0x07`, init `0x00`, no final XOR (CRC-8/SMBUS).  
On every write, the last byte is CRC-8 of all preceding bytes (including the command). Wrong length or CRC leaves the device unchanged.

## Enter bootloader

**Write** two bytes:

| Byte | Content |
| --- | --- |
| 0 | `0x01` |
| 1 | CRC-8 of byte 0 |

After STOP, the application disables the watchdog, releases the bus, and jumps to the bootloader. There is no reset. No reply is sent.

The bootloader then listens at `0x32` for about one second. A command in that window keeps it running.

## Read status

**Write** two bytes, then **read** 5 bytes.

Write:

| Byte | Content |
| --- | --- |
| 0 | `0x02` |
| 1 | CRC-8 of byte 0 |

Reply (snapshot taken when the write completes):

| Byte | Content |
| --- | --- |
| 0 | Discrete inputs `PIND` (PD0..PD7) |
| 1 | Discrete outputs `PORTB` (PB0..PB7) |
| 2 | Dose counter low byte (`uint16_t`, little-endian) |
| 3 | Dose counter high byte |
| 4 | CRC-8 of bytes 0..3 |

## Set discrete outputs

**Write** four bytes:

| Byte | Content |
| --- | --- |
| 0 | `0x03` |
| 1 | Mask — bits set to `1` are updated |
| 2 | New output state (applied under the mask) |
| 3 | CRC-8 of bytes 0..2 |

Effect: `PORTB = (PORTB & ~mask) | (state & mask)`, excluding auto-driven bits `PB1` (portion pump), `PB5` (valve), and `PB6` (tank pump). No reply is sent.

## Dispense portion

**Write** six bytes:

| Byte | Content |
| --- | --- |
| 0 | `0x04` |
| 1–2 | Portion in water-meter pulses (`uint16_t`, little-endian) |
| 3–4 | Time limit in milliseconds (`uint16_t`, little-endian) |
| 5 | CRC-8 of bytes 0..4 |

The portion is clamped to at most `6 * 450` pulses (6 litres), then added to the current dose counter (saturates at `0xFFFF`). The time limit replaces the active dispense timeout; `0` means no time limit. No reply is sent.

While `dose_count > 0` and the low-level sensor is inactive (`PD4 != 0`), the controller runs the portion pump (`PB1`), waits 500 ms, then opens the valve (`PB5`). Falling edges on the water meter (`PD2`) decrement `dose_count`. Stop order is valve then pump. Low level pauses dispense and keeps the remaining dose; timeout or dose complete stops and clears the dose.

The tank fill pump (`PB6`) runs whenever the high-level sensor is inactive (`PD5 != 0`), independent of dispense.

## Cancel dispense

**Write** two bytes:

| Byte | Content |
| --- | --- |
| 0 | `0x05` |
| 1 | CRC-8 of byte 0 |

Stops the portion pump/valve sequence and clears the remaining dose. No reply is sent.

A bare read with no prior command returns `0xFF` bytes.
