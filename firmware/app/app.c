/*
 * Application for ATmega328P and ATmega8A.
 *
 * I2C slave at 0x37.
 *
 *   BOOTLOADER  0x01 crc8                         -> jump to bootloader
 *   STATUS      0x02 crc8                         -> 5-byte reply (see API.md)
 *   SET_OUTPUTS 0x03 mask state crc8              -> reserved outputs only
 *   DISPENSE    0x04 portion_le time_ms_le crc8   -> add to dose
 *   CANCEL      0x05 crc8                         -> stop dispense, clear dose
 *
 * CRC-8 covers every byte before the CRC itself (including the command).
 * A command is one I2C write; STATUS then needs an I2C read for the reply.
 * BOOTLOADER does not reset. The host talks to the bootloader at 0x32 during
 * its listen window.
 *
 * PB1 portion pump, PB5 portion valve, PB6 tank fill pump are driven by the
 * control loop. Dispense: pump on, 500 ms later valve on; stop valve then pump.
 */

#include <avr/interrupt.h>
#include <avr/io.h>
#include <avr/wdt.h>
#include <stdbool.h>
#include <stdint.h>

#include "defs.h"

#define CMD_BOOTLOADER 0x01
#define CMD_STATUS 0x02
#define CMD_SET_OUTPUTS 0x03
#define CMD_DISPENSE 0x04
#define CMD_CANCEL 0x05

#define STATUS_LEN 5
#define RX_MAX 6
/* Max portion per DISPENSE: 6 litres at 450 pulses/litre. */
#define PORTION_MAX (6u * 450u)
#define VALVE_DELAY_MS 500u

#define IN_METER (1u << 2)
#define IN_LOW (1u << 4)
#define IN_HIGH (1u << 5)

#define OUT_PORTION_PUMP (1u << 1)
#define OUT_VALVE (1u << 5)
#define OUT_TANK_PUMP (1u << 6)
#define OUT_AUTO_MASK (uint8_t)(OUT_PORTION_PUMP | OUT_VALVE | OUT_TANK_PUMP)

enum {
    DISP_IDLE = 0,
    DISP_PRESSURIZE,
    DISP_RUN
};

static uint8_t rx_buf[RX_MAX];
static uint8_t rx_len;
static bool enter_boot;

static uint8_t tx_buf[STATUS_LEN];
static uint8_t tx_len;
static uint8_t tx_pos;

/* Remaining dose in water-meter pulses. STATUS reports this value. */
static uint16_t dose_count;
/* Active dispense time limit from the last DISPENSE command, milliseconds. */
static uint16_t dispense_time_ms;

static uint8_t disp_state;
static uint16_t valve_wait_ms;
static uint8_t meter_prev;
static uint8_t tcnt_last;
static uint16_t us_accum;

static inline void gpio_init(void) {
    /* PD0..PD7: isolated discrete inputs, no pull-up. */
    DDRD = 0x00;
    PORTD = 0x00;
    /* PB0..PB7: discrete outputs, start driven low. */
    DDRB = 0xFF;
    PORTB = 0x00;
}

static inline void time_init(void) {
    timer0_start();
    tcnt_last = TCNT0;
    us_accum = 0;
}

/* Returns milliseconds elapsed since the previous call. */
static inline uint16_t time_poll_ms(void) {
    uint8_t now = TCNT0;
    uint8_t dt = (uint8_t)(now - tcnt_last);
    uint32_t us;
    uint16_t ms;

    tcnt_last = now;
    if (dt == 0) {
        return 0;
    }
    us = (uint32_t)us_accum + (uint32_t)dt * TIMER0_US_PER_TICK;
    ms = (uint16_t)(us / 1000u);
    us_accum = (uint16_t)(us % 1000u);
    return ms;
}

/* CRC-8, poly 0x07, init 0x00, no xorout (CRC-8/SMBUS). */
static inline uint8_t crc8(const uint8_t *data, uint8_t len) {
    uint8_t crc = 0;

    while (len--) {
        uint8_t bit;
        crc ^= *data++;
        for (bit = 0; bit < 8; bit++) {
            if (crc & 0x80) {
                crc = (uint8_t)((crc << 1) ^ 0x07);
            } else {
                crc <<= 1;
            }
        }
    }
    return crc;
}

static inline void prepare_status(void) {
    tx_buf[0] = PIND;
    tx_buf[1] = PORTB;
    tx_buf[2] = (uint8_t)dose_count;
    tx_buf[3] = (uint8_t)(dose_count >> 8);
    tx_buf[4] = crc8(tx_buf, 4);
    tx_len = STATUS_LEN;
    tx_pos = 0;
}

static inline void apply_outputs(uint8_t mask, uint8_t state) {
    /* Portion pump/valve and tank pump are owned by the control loop. */
    mask = (uint8_t)(mask & (uint8_t)~OUT_AUTO_MASK);
    PORTB = (uint8_t)((PORTB & (uint8_t)~mask) | (state & mask));
}

static inline uint16_t le16(const uint8_t *p) {
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static inline void add_portion(uint16_t portion) {
    uint32_t sum;

    if (portion > PORTION_MAX) {
        portion = PORTION_MAX;
    }
    sum = (uint32_t)dose_count + portion;
    dose_count = sum > 0xFFFFu ? 0xFFFFu : (uint16_t)sum;
}

static inline bool low_level(void) {
    return (PIND & IN_LOW) == 0;
}

static inline bool high_level(void) {
    return (PIND & IN_HIGH) == 0;
}

static inline void outs_set(uint8_t mask, bool on) {
    if (on) {
        PORTB = (uint8_t)(PORTB | mask);
    } else {
        PORTB = (uint8_t)(PORTB & (uint8_t)~mask);
    }
}

static inline void dispense_stop(bool clear_dose) {
    outs_set(OUT_VALVE, false);
    outs_set(OUT_PORTION_PUMP, false);
    disp_state = DISP_IDLE;
    valve_wait_ms = 0;
    if (clear_dose) {
        dose_count = 0;
        dispense_time_ms = 0;
    }
}

static inline void control_step(uint16_t elapsed_ms) {
    uint8_t meter = (uint8_t)(PIND & IN_METER);
    bool timed_out = false;

    /* Tank fill pump: on until high level, independent of portion. */
    outs_set(OUT_TANK_PUMP, !high_level());

    /* dispense_time_ms == 0 means no time limit. */
    if (elapsed_ms != 0 && dispense_time_ms != 0) {
        if (elapsed_ms >= dispense_time_ms) {
            dispense_time_ms = 0;
            timed_out = true;
        } else {
            dispense_time_ms = (uint16_t)(dispense_time_ms - elapsed_ms);
        }
    }

    switch (disp_state) {
    case DISP_IDLE:
        if (dose_count != 0 && !low_level()) {
            outs_set(OUT_PORTION_PUMP, true);
            outs_set(OUT_VALVE, false);
            valve_wait_ms = 0;
            disp_state = DISP_PRESSURIZE;
        }
        break;

    case DISP_PRESSURIZE:
        if (low_level()) {
            dispense_stop(false);
            break;
        }
        if (dose_count == 0 || timed_out) {
            dispense_stop(true);
            break;
        }
        valve_wait_ms = (uint16_t)(valve_wait_ms + elapsed_ms);
        if (valve_wait_ms >= VALVE_DELAY_MS) {
            outs_set(OUT_VALVE, true);
            disp_state = DISP_RUN;
        }
        break;

    case DISP_RUN:
        if (low_level()) {
            dispense_stop(false);
            break;
        }
        if (dose_count == 0 || timed_out) {
            dispense_stop(true);
            break;
        }
        /* Falling edge on the water meter decrements the remaining dose. */
        if (meter_prev != 0 && meter == 0) {
            dose_count--;
            if (dose_count == 0) {
                dispense_stop(true);
            }
        }
        break;

    default:
        dispense_stop(true);
        break;
    }

    meter_prev = meter;
}

static inline void twi_resume(void) {
    TWCR = (uint8_t)((1 << TWEN) | (1 << TWEA) | (1 << TWINT));
}

static inline void twi_init(void) {
    TWAR = (uint8_t)(I2C_ADDRESS << 1);
    twi_resume();
}

static void NORETURN jump_to_bootloader(void) {
    cli();
    /* WDRF blocks a watchdog disable until it is cleared. */
    MCU_STATUS_REG = (uint8_t)(MCU_STATUS_REG & ~(1 << WDRF));
    wdt_disable();
    cli();
    TWCR = 0;

    /* IJMP takes a word address. Both parts enter at the boot section. */
    __asm__ __volatile__(
        "ldi r30, %0\n\t"
        "ldi r31, %1\n\t"
        "ijmp\n\t" ::"M"((uint8_t)((BOOTLOADER_ADDR >> 1) & 0xFF)),
        "M"((uint8_t)((BOOTLOADER_ADDR >> 1) >> 8)));
    for (;;) {
    }
}

static inline bool crc_ok(void) {
    return rx_len >= 2 && crc8(rx_buf, (uint8_t)(rx_len - 1)) == rx_buf[rx_len - 1];
}

static void handle_write(void) {
    tx_len = 0;
    tx_pos = 0;

    if (!crc_ok()) {
        return;
    }

    if (rx_len == 2 && rx_buf[0] == CMD_BOOTLOADER) {
        enter_boot = true;
        return;
    }
    if (rx_len == 2 && rx_buf[0] == CMD_STATUS) {
        prepare_status();
        return;
    }
    if (rx_len == 4 && rx_buf[0] == CMD_SET_OUTPUTS) {
        apply_outputs(rx_buf[1], rx_buf[2]);
        return;
    }
    if (rx_len == 6 && rx_buf[0] == CMD_DISPENSE) {
        add_portion(le16(&rx_buf[1]));
        dispense_time_ms = le16(&rx_buf[3]);
        return;
    }
    if (rx_len == 2 && rx_buf[0] == CMD_CANCEL) {
        dispense_stop(true);
    }
}

static void twi_poll(void) {
    uint8_t status;

    if ((TWCR & (1 << TWINT)) == 0) {
        return;
    }

    status = (uint8_t)(TWSR & 0xF8);
    switch (status) {
    case 0x60: /* SLA+W, ACK */
    case 0x68:
        rx_len = 0;
        twi_resume();
        break;
    case 0x80: /* data received, ACK */
        if (rx_len < RX_MAX) {
            rx_buf[rx_len++] = TWDR;
        }
        twi_resume();
        break;
    case 0xA0: /* STOP or repeated START */
        handle_write();
        rx_len = 0;
        twi_resume();
        break;
    case 0xA8: /* SLA+R, ACK */
        tx_pos = 0;
        TWDR = (tx_pos < tx_len) ? tx_buf[tx_pos++] : 0xFF;
        twi_resume();
        break;
    case 0xB8: /* byte sent, ACK */
        TWDR = (tx_pos < tx_len) ? tx_buf[tx_pos++] : 0xFF;
        twi_resume();
        break;
    case 0xC0: /* byte sent, NACK */
    case 0xC8:
        twi_resume();
        break;
    default:
        rx_len = 0;
        twi_init();
        break;
    }
}

int main(void) {
    MCU_STATUS_REG = 0;
    wdt_disable();
    gpio_init();
    time_init();
    meter_prev = (uint8_t)(PIND & IN_METER);
    twi_init();

    for (;;) {
        uint16_t elapsed_ms = time_poll_ms();
        twi_poll();
        control_step(elapsed_ms);
        if (enter_boot) {
            dispense_stop(false);
            jump_to_bootloader();
        }
    }
}
