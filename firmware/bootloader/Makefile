# I2C bootloader images for the two supported MCUs.
# F_CPU must match the clock the chip actually runs at. Factory fuses are 1 MHz.

F_CPU ?= 1000000
I2C_ADDRESS ?= 0x32

CC := avr-gcc
OBJCOPY := avr-objcopy
SIZE := avr-size

CFLAGS := -Os -std=gnu11 -Wall -Wextra -Werror -ffunction-sections -fdata-sections \
	-fno-jump-tables -mcall-prologues -DF_CPU=$(F_CPU)UL -DI2C_ADDRESS=$(I2C_ADDRESS)
LDFLAGS := -nostartfiles -Wl,--gc-sections -Wl,-u,reset_entry

BUILD := build

.PHONY: all clean

all: $(BUILD)/bootloader-atmega328p.hex $(BUILD)/bootloader-atmega8a.hex

$(BUILD):
	mkdir -p $(BUILD)

# 1024-byte boot section. 328P link address 0x7C00, BOOTSZ=10, BOOTRST programmed.
$(BUILD)/bootloader-atmega328p.elf: bootloader.c | $(BUILD)
	$(CC) -mmcu=atmega328p $(CFLAGS) -DBOOT_BYTES=1024 $(LDFLAGS) \
		-Wl,--section-start=.text=0x7C00 -o $@ $<

# 1024-byte boot section. ATmega8A link address 0x1C00, BOOTSZ=01, BOOTRST programmed.
$(BUILD)/bootloader-atmega8a.elf: bootloader.c | $(BUILD)
	$(CC) -mmcu=atmega8a $(CFLAGS) -DBOOT_BYTES=1024 $(LDFLAGS) \
		-Wl,--section-start=.text=0x1C00 -o $@ $<

%.hex: %.elf
	$(OBJCOPY) -O ihex -R .eeprom $< $@
	$(SIZE) $<
	@text=$$($(SIZE) -A $< | awk '/^\.text /{print $$2}'); \
	limit=1024; \
	echo "$$(basename $<) uses $$text bytes, boot section $$limit"; \
	test "$$text" -le "$$limit"

clean:
	rm -rf $(BUILD)
