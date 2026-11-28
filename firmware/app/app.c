/*
 * Application for ATmega328P and ATmega8A.
 *
 * I2C slave at 0x37. The only command is a one-byte write, 0x01. It disables
 * the watchdog and jumps to the bootloader. There is no reset. The host then
 * talks to the bootloader at 0x32 during its listen window.
 */

#include <avr/interrupt.h>
#include <avr/io.h>
#include <avr/wdt.h>
#include <stdbool.h>
#include <stdint.h>

#ifndef I2C_ADDRESS
#define I2C_ADDRESS 0x37
#endif

#define CMD_BOOTLOADER 0x01

#if I2C_ADDRESS < 0x08 || I2C_ADDRESS > 0x77
#error I2C_ADDRESS is outside the usable 7-bit range
#endif

#if defined(__AVR_ATmega328P__)
#define BOOTLOADER_ADDR 0x7C00u
#elif defined(__AVR_ATmega8A__) || defined(__AVR_ATmega8__)
#define BOOTLOADER_ADDR 0x1C00u
#else
#error unsupported MCU
#endif

static uint8_t rx_len;
static uint8_t rx_byte;
static bool enter_boot;

static void twi_resume(void) {
    TWCR = (uint8_t)((1 << TWEN) | (1 << TWEA) | (1 << TWINT));
}

static void twi_init(void) {
    TWAR = (uint8_t)(I2C_ADDRESS << 1);
    twi_resume();
}

static void jump_to_bootloader(void) __attribute__((noreturn));
static void jump_to_bootloader(void) {
    cli();
    /* WDRF blocks a watchdog disable until it is cleared. */
#if defined(__AVR_ATmega328P__)
    MCUSR = (uint8_t)(MCUSR & ~(1 << WDRF));
#else
    MCUCSR = (uint8_t)(MCUCSR & ~(1 << WDRF));
#endif
    wdt_disable();
    cli();
    TWCR = 0;
    /* IJMP takes a word address. Both parts enter at the boot section. */
    __asm__ __volatile__("ldi r30, %0\n\t"
                         "ldi r31, %1\n\t"
                         "ijmp\n\t" ::"M"((uint8_t)((BOOTLOADER_ADDR >> 1) & 0xFF)),
                         "M"((uint8_t)((BOOTLOADER_ADDR >> 1) >> 8)));
    for (;;) {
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
        if (rx_len == 0) {
            rx_byte = TWDR;
        }
        if (rx_len < 0xFF) {
            rx_len++;
        }
        twi_resume();
        break;
    case 0xA0: /* STOP or repeated START */
        if (rx_len == 1 && rx_byte == CMD_BOOTLOADER) {
            enter_boot = true;
        }
        rx_len = 0;
        twi_resume();
        break;
    case 0xA8: /* SLA+R, ACK */
    case 0xB8: /* byte sent, ACK */
        TWDR = 0xFF;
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
#if defined(__AVR_ATmega328P__)
    MCUSR = 0;
#else
    MCUCSR = 0;
#endif
    wdt_disable();
    twi_init();

    for (;;) {
        twi_poll();
        if (enter_boot) {
            jump_to_bootloader();
        }
    }
}
