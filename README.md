# Water Keeper

Water vending machine: AVR board with an I2C firmware stack, a Radxa Cubie A7Z
host (control loop, climate, LCD, SQLite), and a monitoring web UI.

## Layout

| Path | Contents |
| --- | --- |
| [`hardware/`](hardware/README.md) | AVR pin map, tank/portion/heater behaviour, LCD |
| [`firmware/bootloader/`](firmware/bootloader/README.md) | I2C bootloader (`0x32`) |
| [`firmware/app/`](firmware/app/README.md) | Application firmware (`0x37`); see [API.md](firmware/app/API.md) |
| [`software/`](software/README.md) | Host automaton, flash tools, systemd install, web UI |
| [`board/`](RADXA-CUBIE-A7Z.md) | Cubie A7Z header I2C overlays (`twi2` / `twi7`) |

## Quick start (host)

Enable header I2C (once), then install the daemons:

```bash
sudo board/enable-header-i2c.sh
sudo reboot

cd software
uv sync
uv run install --bus 2
```

That starts `water-keeper` (automaton) and `water-keeper-web` (UI on port 8080,
default login `admin` / `admin`). Shared DB: `/var/lib/water-keeper/water.db`.

Flash the AVR application over I2C:

```bash
cd firmware/app && make
cd ../../software
uv run flash --bus 2 --verify ../firmware/app/build/app-atmega328p.hex
```

## License

GNU GPL v3 — see [LICENSE](LICENSE).
