# Host software

Python tools for the Radxa host: flash the AVR over the I2C bootloader, run the
vending automaton, and talk to the SHT3x sensor.

```bash
cd software
uv sync
```

Default buses on the Cubie A7Z header: `/dev/i2c-2` (pins 27/28) and
`/dev/i2c-7` (pins 3/5). Application address `0x37`, bootloader `0x32`,
SHT3x `0x44`, LCD PCF8574 `0x27`.

## Install as a daemon

Installs systemd services for the automaton and the web UI (builds the Svelte
frontend with `npm` and enables both units). If `npm` is missing, the installer
asks whether to skip the web UI or abort so you can install Node/npm first:

```bash
cd software
uv run install --bus 2
uv run install --bus 2 --lcd-addr 0x3F
uv run install --bus 2 --web-port 8080
uv run install --bus 2 --no-web        # automaton only
uv run install --bus 2 --user          # user units instead of system
uv run install --remove
```

System install writes `/etc/systemd/system/water-keeper.service` and
`water-keeper-web.service`, keeps the DB in `/var/lib/water-keeper/water.db`,
and runs as the current user (`i2c` supplementary group for the automaton).
Manage with `systemctl status water-keeper` / `water-keeper-web` and
`journalctl -u water-keeper -f`.

I2C tools (`water`, `board`, `flash`, `sht3x`, `lcd`) refuse to start while the
automaton daemon is running and print how to stop it
(`sudo systemctl stop water-keeper`).

## Web UI

Svelte monitoring/settings panel served by FastAPI from the same SQLite DB.
`uv run install` builds and starts it by default on `http://0.0.0.0:8080`.

Roles:

- `admin` — full access, including users
- `service` — settings and logs; cannot create users or change roles
- `user` — read-only

Default account after first DB init: `admin` / `admin`. Change it under
**Користувачі → Мій пароль** (or the per-user **Пароль** button).

Manual run (without the systemd unit):

```bash
cd software/web
npm ci
npm run build
cd ..
uv sync
uv run web --db /var/lib/water-keeper/water.db --host 0.0.0.0 --port 8080
```

For frontend development with API proxy:

```bash
uv run web --db water.db --port 8080
cd web && npm run dev -- --port 5173
```

## Automaton

Polls the board at 10 Hz and the SHT3x once a minute. The 20×4 HD44780 shows
only customer messages (ready / dispense / pause / no water), redraws the full
screen on each update, and is fully re-initialized once a minute. Settings and
logs live in SQLite (`water.db` by default).

```bash
uv run settings --db water.db show
uv run settings --db water.db set --dose-litres 1.5 --heat-on-c 4 --heat-off-c 7
uv run water --bus 2 --db water.db
uv run water --bus 2 --db water.db --lcd-addr 0x3F
uv run water --bus 2 --db water.db --no-lcd
```

- **Start (PD0):** dispense the configured dose
- **Pause (PD1):** cancel the current dose and block new starts until Start
- **PB7 heater:** on at `heat_on_c`, off at `heat_off_c` (must be higher)

The database stores total water dispensed, hourly consumption, climate samples,
and door open/close events.

## LCD

```bash
uv run lcd --bus 2
uv run lcd --bus 2 --text "АВТОМАТ ВОДИ" --text "Готово"
```

## Flash

```bash
uv run flash --bus 2 --verify ../firmware/app/build/app-atmega328p.hex
```

## Board control

```bash
uv run board --bus 2 status
uv run board --bus 2 dispense --litres 1 --timeout-ms 30000
uv run board --bus 2 cancel
uv run board --bus 2 outputs --mask 0x80 --state 0x80
uv run board --bus 2 bootloader
```

## SHT3x humidity sensor

```bash
uv run sht3x --bus 2
uv run sht3x --bus 2 --addr 0x45 --repeat medium --poll 1
```

Application commands are documented in [`../firmware/app/API.md`](../firmware/app/API.md).
