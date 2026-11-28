/*
 * I2C slave bootloader for ATmega328P and ATmega8A.
 *
 * The host is the bus master. After reset the bootloader listens for about one
 * second (when F_CPU matches the real clock). Any valid command keeps it
 * running; otherwise it starts the application. An erased application
 * (first word 0xFFFF) stays in the bootloader.
 *
 * A command is one I2C write, then a later I2C read for the reply. The master
 * must wait for the reply to be ready: 1 ms for INFO/READ, 20 ms for WRITE,
 * and 1 s for CRC. GO needs no reply; the MCU jumps to address 0 shortly after
 * the write stops.
 *
 *   INFO  0x01                         -> 8 bytes
 *   WRITE 0x02 addr_lo addr_hi data[page]
 *   READ  0x03 addr_lo addr_hi         -> page bytes
 *   GO    0x04
 *   CRC   0x05                         -> crc_lo crc_hi (CRC-16/CCITT-FALSE of the app)
 *
 * INFO bytes: version, signature[3], page size, app size lo, app size hi, reserved.
 * WRITE/READ addresses are byte addresses and must be page aligned inside the
 * application region. The boot section cannot be overwritten from here.
 */

#include <avr/boot.h>
#include <avr/interrupt.h>
#include <avr/io.h>
#include <avr/pgmspace.h>
#include <stdbool.h>
#include <stdint.h>

#ifndef F_CPU
#define F_CPU 1000000UL
#endif

#ifndef I2C_ADDRESS
#define I2C_ADDRESS 0x32
#endif

#ifndef BOOT_BYTES
#error BOOT_BYTES must be set to the fuse-selected boot section size
#endif

#define CMD_INFO 0x01
#define CMD_WRITE 0x02
#define CMD_READ 0x03
#define CMD_GO 0x04
#define CMD_CRC 0x05

#define VERSION 1
#define APP_BYTES ((uint16_t)((FLASHEND + 1UL) - BOOT_BYTES))

#if I2C_ADDRESS < 0x08 || I2C_ADDRESS > 0x77
#error I2C_ADDRESS is outside the usable 7-bit range
#endif

#if defined(__AVR_ATmega328P__)
#define SIGNATURE_1 0x95
#define SIGNATURE_2 0x0F
#elif defined(__AVR_ATmega8A__) || defined(__AVR_ATmega8__)
#define SIGNATURE_1 0x93
#define SIGNATURE_2 0x07
#else
#error unsupported MCU
#endif

static uint8_t rx_buf[3 + SPM_PAGESIZE];
static uint8_t rx_len;
static uint8_t cmd_buf[3 + SPM_PAGESIZE];
static uint8_t cmd_len;
static volatile bool cmd_ready;
static uint8_t tx_buf[SPM_PAGESIZE];
static uint8_t tx_len;
static uint8_t tx_pos;
static uint16_t go_countdown;

static void twi_resume(void) {
    TWCR = (uint8_t)((1 << TWEN) | (1 << TWEA) | (1 << TWINT));
}

static void twi_init(void) {
    TWAR = (uint8_t)(I2C_ADDRESS << 1);
    twi_resume();
}

static void program_page(uint16_t addr, const uint8_t *data) {
    uint8_t i;

    boot_page_erase(addr);
    boot_spm_busy_wait();
    for (i = 0; i < SPM_PAGESIZE; i = (uint8_t)(i + 2)) {
        uint16_t word = (uint16_t)data[i] | ((uint16_t)data[i + 1] << 8);
        boot_page_fill(addr + i, word);
    }
    boot_page_write(addr);
    boot_spm_busy_wait();
    boot_rww_enable();
}

static uint16_t crc16_app(void) {
    uint16_t crc = 0xFFFF;
    uint16_t i;

    for (i = 0; i < APP_BYTES; i++) {
        uint8_t bit;
        crc ^= (uint16_t)pgm_read_byte((uint16_t)i) << 8;
        for (bit = 0; bit < 8; bit++) {
            if (crc & 0x8000) {
                crc = (uint16_t)((crc << 1) ^ 0x1021);
            } else {
                crc <<= 1;
            }
        }
    }
    return crc;
}

static void reply_status(uint8_t status) {
    tx_buf[0] = status;
    tx_len = 1;
    tx_pos = 0;
}

static void handle_command(const uint8_t *cmd, uint8_t len) {
    uint16_t addr;

    tx_len = 0;
    tx_pos = 0;
    if (len == 0) {
        return;
    }

    switch (cmd[0]) {
    case CMD_INFO:
        tx_buf[0] = VERSION;
        tx_buf[1] = 0x1E;
        tx_buf[2] = SIGNATURE_1;
        tx_buf[3] = SIGNATURE_2;
        tx_buf[4] = SPM_PAGESIZE;
        tx_buf[5] = (uint8_t)APP_BYTES;
        tx_buf[6] = (uint8_t)(APP_BYTES >> 8);
        tx_buf[7] = 0;
        tx_len = 8;
        break;
    case CMD_WRITE:
        if (len != (uint8_t)(3 + SPM_PAGESIZE)) {
            reply_status(0x01);
            break;
        }
        addr = (uint16_t)cmd[1] | ((uint16_t)cmd[2] << 8);
        if ((addr & (SPM_PAGESIZE - 1)) != 0 ||
            addr > APP_BYTES - SPM_PAGESIZE) {
            reply_status(0x02);
            break;
        }
        program_page(addr, &cmd[3]);
        reply_status(0x00);
        break;
    case CMD_READ:
        if (len != 3) {
            reply_status(0x01);
            break;
        }
        addr = (uint16_t)cmd[1] | ((uint16_t)cmd[2] << 8);
        if ((addr & (SPM_PAGESIZE - 1)) != 0 ||
            addr > APP_BYTES - SPM_PAGESIZE) {
            reply_status(0x02);
            break;
        }
        for (tx_len = 0; tx_len < SPM_PAGESIZE; tx_len++) {
            tx_buf[tx_len] = pgm_read_byte((uint16_t)(addr + tx_len));
        }
        break;
    case CMD_GO:
        reply_status(0x00);
        go_countdown = 4000;
        break;
    case CMD_CRC: {
        uint16_t crc = crc16_app();
        tx_buf[0] = (uint8_t)crc;
        tx_buf[1] = (uint8_t)(crc >> 8);
        tx_len = 2;
        break;
    }
    default:
        reply_status(0x03);
        break;
    }
}

/* Returns true when a full command has been accepted. */
static bool twi_poll(void) {
    uint8_t status;
    bool accepted = false;

    if (cmd_ready) {
        uint8_t len = cmd_len;
        cmd_ready = false;
        handle_command(cmd_buf, len);
        accepted = true;
    }

    if ((TWCR & (1 << TWINT)) == 0) {
        return accepted;
    }

    status = (uint8_t)(TWSR & 0xF8);
    switch (status) {
    case 0x60: /* SLA+W, ACK */
    case 0x68:
        rx_len = 0;
        twi_resume();
        break;
    case 0x80: /* data received, ACK */
        if (rx_len < sizeof rx_buf) {
            rx_buf[rx_len++] = TWDR;
        }
        twi_resume();
        break;
    case 0xA0: /* STOP or repeated START */
        if (rx_len > 0 && !cmd_ready) {
            uint8_t i;
            cmd_len = rx_len;
            for (i = 0; i < rx_len; i++) {
                cmd_buf[i] = rx_buf[i];
            }
            cmd_ready = true;
        }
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
    return accepted;
}

static void leave(void) __attribute__((noreturn));
static void leave(void) {
    cli();
    TWCR = 0;
    /* IJMP uses a word address. Z = 0 is the application reset vector. */
    __asm__ __volatile__(
        "ldi r30, 0\n\t"
        "ldi r31, 0\n\t"
        "ijmp\n\t" ::: "r30", "r31");
    for (;;) {
    }
}

void boot_main(void) __attribute__((noreturn));
void boot_main(void) {
    /* No crt0, so BSS is not cleared. */
    rx_len = 0;
    cmd_len = 0;
    cmd_ready = false;
    tx_len = 0;
    tx_pos = 0;
    go_countdown = 0;

    bool stay = pgm_read_word(0) == 0xFFFF;
    uint16_t outer = (uint16_t)(F_CPU / 4000UL);
    uint8_t inner = 0;

    twi_init();

    while (stay || outer != 0) {
        if (twi_poll()) {
            stay = true;
        }
        if (go_countdown != 0 && --go_countdown == 0) {
            leave();
        }
        if (!stay) {
            if (++inner == 200) {
                inner = 0;
                outer--;
            }
        }
    }
    leave();
}

#if defined(__AVR_ATmega328P__)
__attribute__((section(".vectors"), naked, used, noinline))
void reset_entry(void) {
    __asm__ __volatile__(
        "cli\n\t"
        "clr r1\n\t"
        "out 0x34, r1\n\t" /* MCUSR */
        "ldi r16, 0x18\n\t" /* WDCE | WDE */
        "sts 0x60, r16\n\t" /* WDTCSR */
        "sts 0x60, r1\n\t"
        "rjmp boot_main\n\t");
}
#elif defined(__AVR_ATmega8A__) || defined(__AVR_ATmega8__)
__attribute__((section(".vectors"), naked, used, noinline))
void reset_entry(void) {
    __asm__ __volatile__(
        "cli\n\t"
        "clr r1\n\t"
        "out 0x34, r1\n\t" /* MCUCSR */
        "ldi r16, 0x18\n\t" /* WDCE | WDE */
        "out 0x21, r16\n\t" /* WDTCR */
        "out 0x21, r1\n\t"
        "rjmp boot_main\n\t");
}
#endif
