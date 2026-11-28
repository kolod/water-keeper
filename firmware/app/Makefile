# Application images for ATmega328P and ATmega8A.
# Linked at address 0. The boot section above it is the I2C bootloader.

F_CPU ?= 1000000
I2C_ADDRESS ?= 0x37

CC := avr-gcc
OBJCOPY := avr-objcopy
SIZE := avr-size

CFLAGS := -Os -std=gnu11 -Wall -Wextra -Werror -ffunction-sections -fdata-sections \
	-fno-jump-tables -mcall-prologues -DF_CPU=$(F_CPU)UL -DI2C_ADDRESS=$(I2C_ADDRESS)
LDFLAGS := -Wl,--gc-sections

BUILD := build

.PHONY: all clean

all: $(BUILD)/app-atmega328p.hex $(BUILD)/app-atmega8a.hex

$(BUILD):
	mkdir -p $(BUILD)

# Application region is everything below the 1024-byte boot section.
$(BUILD)/app-atmega328p.elf: app.c | $(BUILD)
	$(CC) -mmcu=atmega328p $(CFLAGS) $(LDFLAGS) -o $@ app.c

$(BUILD)/app-atmega8a.elf: app.c | $(BUILD)
	$(CC) -mmcu=atmega8a $(CFLAGS) $(LDFLAGS) -o $@ app.c

%.hex: %.elf
	$(OBJCOPY) -O ihex -R .eeprom $< $@
	$(SIZE) $<
	@flash=$$($(SIZE) -A $< | awk '/^\.(text|data) /{s += $$2} END {print s}'); \
	limit=$$(echo $< | grep -q atmega8a && echo 7168 || echo 31744); \
	echo "$$(basename $<) uses $$flash bytes, application limit $$limit"; \
	test "$$flash" -le "$$limit"

clean:
	rm -rf $(BUILD)
