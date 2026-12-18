// The Aetheris handheld's screens on an ESP32 + the 2-inch ST7789 SPI LCD (240 x 320, used landscape 320 x 240).
// Plays every screen that rig/aetheris_ui.py draws, one after another (rig/esp32_screens.py packs them into
// screens.h). Pictures only: no camera, no model, no buttons. Bench demo on prints in a model eye, not a diagnosis.
// Built-in SPI library only; same LCD start-up as the Pi driver (rig/aetheris/displays.py, ST7789Display).
//
// Steps:
//   1. python rig/esp32_screens.py export        (writes screens.h next to this file; it is not in git)
//   2. Arduino IDE: Tools -> Board -> esp32 -> ESP32 Dev Module, Tools -> Port -> the ESP32's COM port,
//      Tools -> Partition Scheme -> "Huge APP (3MB No OTA/1MB SPIFFS)" (screens.h is too big for the default).
//   3. Upload. If it stalls at "Connecting...", hold the ESP32's BOOT button until it starts.
//
// Wiring (ESP32 DevKit, VSPI):
//   LCD VCC -> 3V3   GND -> GND   DIN -> GPIO23   CLK -> GPIO18   CS -> GPIO5   DC -> GPIO16   RST -> GPIO17
//   BL -> GPIO4 (or 3V3: backlight always on)

#include <SPI.h>
#include "screens.h"

const int PIN_CS = 5, PIN_DC = 16, PIN_RST = 17, PIN_BL = 4;
SPISettings lcdSpi(40000000, MSBFIRST, SPI_MODE0);     // 40 MHz, as on the Pi

// MADCTL 0x60 = landscape. Upside down: 0xA0. Red and blue swapped: add 0x08 (0x68 or 0xA8).
const uint8_t MADCTL = 0x60;
const bool INVERT = true;          // this panel shows true colours with inversion on; false if colours look negative

// DC low = the next byte is a command; DC high = data.
void command(uint8_t c, const uint8_t* data = nullptr, int n = 0) {
  SPI.beginTransaction(lcdSpi);
  digitalWrite(PIN_CS, LOW);
  digitalWrite(PIN_DC, LOW);
  SPI.transfer(c);
  if (n > 0) {
    digitalWrite(PIN_DC, HIGH);
    for (int i = 0; i < n; i++) SPI.transfer(data[i]);
  }
  digitalWrite(PIN_CS, HIGH);
  SPI.endTransaction();
}

// Unpack one screen straight to the panel. Words (rig/esp32_screens.py pack()): n < 0x8000 = n copies of the
// next colour; n >= 0x8000 = (n - 0x8000) colours as they are. Sent 256 pixels at a time.
uint16_t line[256];

void drawScreen(const Screen& s) {
  uint8_t cols[] = {0, 0, 319 >> 8, 319 & 0xFF};
  uint8_t rows[] = {0, 0, 0, 239};
  command(0x2A, cols, 4);          // CASET: columns 0..319
  command(0x2B, rows, 4);          // RASET: rows 0..239
  command(0x2C);                   // RAMWR: pixels follow
  SPI.beginTransaction(lcdSpi);
  digitalWrite(PIN_CS, LOW);
  digitalWrite(PIN_DC, HIGH);
  int fill = 0;
  const uint16_t* p = SCREEN_DATA + s.start;
  const uint16_t* end = p + s.words;
  while (p < end) {
    uint16_t head = *p++;
    bool literal = head & 0x8000;
    uint16_t count = head & 0x7FFF;
    uint16_t color = literal ? 0 : *p++;
    while (count--) {
      uint16_t c = literal ? *p++ : color;
      line[fill++] = (uint16_t)((c >> 8) | (c << 8));    // the panel wants the high byte first
      if (fill == 256) {
        SPI.writeBytes((uint8_t*)line, sizeof(line));
        fill = 0;
      }
    }
  }
  if (fill) SPI.writeBytes((uint8_t*)line, fill * 2);
  digitalWrite(PIN_CS, HIGH);
  SPI.endTransaction();
}

void setup() {
  pinMode(PIN_CS, OUTPUT);  digitalWrite(PIN_CS, HIGH);
  pinMode(PIN_DC, OUTPUT);
  pinMode(PIN_RST, OUTPUT);
  pinMode(PIN_BL, OUTPUT);  digitalWrite(PIN_BL, HIGH);  // backlight on
  SPI.begin();                                           // VSPI: SCK 18, MOSI 23

  digitalWrite(PIN_RST, HIGH); delay(10);               // hardware reset
  digitalWrite(PIN_RST, LOW);  delay(10);
  digitalWrite(PIN_RST, HIGH); delay(120);
  uint8_t colmod = 0x55, madctl = MADCTL;
  command(0x01); delay(150);        // SWRESET
  command(0x11); delay(120);        // SLPOUT: leave sleep
  command(0x3A, &colmod, 1);        // COLMOD: 16-bit colour
  command(0x36, &madctl, 1);        // MADCTL: landscape
  command(INVERT ? 0x21 : 0x20);    // INVON / INVOFF
  command(0x13);                    // NORON
  command(0x29); delay(20);         // DISPON
}

void loop() {
  for (int i = 0; i < SCREEN_COUNT; i++) {
    drawScreen(SCREENS[i]);
    delay(HOLD_MS);
  }
}
