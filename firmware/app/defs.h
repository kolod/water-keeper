#ifndef APP_DEFS_H
#define APP_DEFS_H

#ifndef I2C_ADDRESS
#define I2C_ADDRESS 0x37
#endif

#ifndef F_CPU
#define F_CPU 1000000UL
#endif

#if I2C_ADDRESS < 0x08 || I2C_ADDRESS > 0x77
#error I2C_ADDRESS is outside the usable 7-bit range
#endif

#if defined(__AVR_ATmega328P__)
#define BOOTLOADER_ADDR 0x7C00u
#define MCU_STATUS_REG MCUSR
#define NORETURN __attribute__((noreturn))
/* Timer0 /64 free-running. */
#define timer0_start() do { TCCR0B = (uint8_t)((1 << CS01) | (1 << CS00)); } while (0)
#elif defined(__AVR_ATmega8A__) || defined(__AVR_ATmega8__)
#define BOOTLOADER_ADDR 0x1C00u
#define MCU_STATUS_REG MCUCSR
#define NORETURN __attribute__((noreturn))
#define timer0_start() do { TCCR0 = (uint8_t)((1 << CS01) | (1 << CS00)); } while (0)
#else
#error unsupported MCU
#endif

/* Microseconds per Timer0 tick at the /64 prescaler. */
#define TIMER0_US_PER_TICK (64UL * 1000000UL / F_CPU)

#endif /* APP_DEFS_H */
