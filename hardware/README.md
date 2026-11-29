# Hardware I/O

| Pin | Function | Configuration |
| --- | --- | --- |
| PC0 | Other 1 connector, not used | |
| PC1 | Other 2 connector, not used | |
| PC2 | Other 3 connector, not used | |
| PC4 | SDA | I2C |
| PC5 | SCL | I2C |
| PC6 | Reset | input, no pull-up |
| PD0 | Isolated discrete input: Start button | input, no pull-up |
| PD1 | Isolated discrete input: Stop button | input, no pull-up |
| PD2 | Isolated discrete input: water meter (450 pulses per litre) | input, no pull-up |
| PD3 | Isolated discrete input: reserved | input, no pull-up |
| PD4 | Isolated discrete input: tank low water level (`0` = low, blocks dispense) | input, no pull-up |
| PD5 | Isolated discrete input: tank high water level (`0` = high, tank pump off) | input, no pull-up |
| PD6 | Isolated discrete input: door limit switch (unused) | input, no pull-up |
| PD7 | Isolated discrete input: reserved | input, no pull-up |
| PB0 | Discrete output: reserved | output |
| PB1 | Discrete output: portion pump | output |
| PB2 | Discrete output: reserved | output |
| PB3 | Discrete output: reserved | output |
| PB4 | Discrete output: reserved | output |
| PB5 | Discrete output: portion valve | output |
| PB6 | Discrete output: tank fill pump | output |
| PB7 | Discrete output: reserved | output |

## Behaviour

- **Tank fill pump (PB6):** on while the high-level sensor is not active (`PD5 != 0`). Independent of portion dispense.
- **Portion dispense:** blocked while the low-level sensor is active (`PD4 == 0`). The portion pump (PB1) must not run in that state.
- **Dispense sequence:** turn on portion pump (PB1), wait 0.5 s, then open valve (PB5). Stop in reverse: close valve, then stop pump. The valve needs pressure to open.
