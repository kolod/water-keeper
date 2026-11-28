# Radxa Cubie A7Z header I2C

The 40-pin header exposes two I2C buses. Both are disabled in the stock device tree. This board enables them with `board/twi2-twi7.dts`.

| Header pins | Signals | SoC pins | Controller | Device |
| --- | --- | --- | --- | --- |
| 3 and 5 | SDA, SCL | PJ23, PJ22 | TWI7 | `/dev/i2c-7` |
| 27 and 28 | SDA, SCL | PD17, PD16 | TWI2 | `/dev/i2c-2` |

Clock is 400 kHz. TWI2 is also wired to the display touch connector as `TP-SDA` and `TP-SCL`.

`armbian-config` only lists `i2c0` through `i2c3`. Those overlays turn on other controllers (PH, PD16 is not their pinmux, PE). None of them is TWI7, and the shipped `i2c2` overlay does not attach the header pinmux. There is no stock `i2c7` overlay for `sun60i-a733`.

## Pull-ups

Each of the four header lines has a 2.2 kΩ pull-up to `VCC33-LCD` (3.3 V), from the Cubie A7Z schematic V2.00:

| Lines | Resistors |
| --- | --- |
| TWI7 SDA and SCL (pins 3 and 5) | R30, R215 |
| TWI2 SDA and SCL (pins 27 and 28) | R51, R50 |

`VCC33-LCD` is PMIC switch `SWOUT1` (`axp8191-dc1sw1`). It boots disabled, so the pull-ups are unpowered until that switch is forced on. The other header pins have no discrete pull-up to 3.3 V.

## How the buses were enabled

`board/twi2-twi7.dts` does three things:

- sets `twi2` to `okay` and selects `twi2_pins_default` (PD16 SCL, PD17 SDA)
- sets `twi7` to `okay` and selects `twi7_pins_default` (PJ22 SCL, PJ23 SDA)
- marks `reg_dc1sw1` `regulator-always-on` and `regulator-boot-on`, which powers the pull-ups

Install and reboot:

```bash
sudo board/enable-header-i2c.sh
sudo reboot
```

The script runs `armbian-add-overlay` on `board/twi2-twi7.dts`, which stores `/boot/overlay-user/twi2-twi7.dtbo` and adds `user_overlays=twi2-twi7` to `/boot/armbianEnv.txt`. It also installs `/etc/udev/rules.d/99-i2c.rules`:

```
KERNEL=="i2c-[0-9]*", GROUP="i2c", MODE="0660"
```

User `alex` is in group `i2c`, so the nodes are usable without root after the reboot. The controller supply inside the SoC stays on `reg_dc1sw2`, the same rail the already-enabled TWI controllers use. `reg_dc1sw1` is only the external pull-up rail.
