// Serial framebuffer receiver for the CrowPanel ESP32-S3 4.2" e-paper.
//
// Protocol (host -> device), all at 115200 baud on UART0 (CH340):
//   "EPD" <mode> <len:u16 LE> <payload[len]> <xor:u8>
//   mode 'F' : payload = 15000-byte 1bpp frame (400x300, MSB first, 1 = black), full refresh
//   mode 'P' : same payload, partial (fast) refresh
//   mode 'C' : len = 0, clear to white (full refresh)
//   mode 'S' : len = 0, put panel into deep sleep (hibernate)
//   mode '?' : len = 0, ping
// Device replies one line: "OK <mode> <ms>" or "ERR <reason>". Prints "READY crowpanel42 400x300" on boot.
#include <Arduino.h>
#include <SPI.h>
#include <GxEPD2_BW.h>

#define PIN_PWR  7   // e-paper power
#define PIN_PWR_MAIN 41  // main rail, needed on some board revisions
#define PIN_SCK  12
#define PIN_MOSI 11
#define PIN_CS   45
#define PIN_DC   46
#define PIN_RST  47
#define PIN_BUSY 48

static const int W = 400, H = 300, FRAME = W * H / 8;

#ifndef EPD_CLASS
#define EPD_CLASS GxEPD2_420_SE0420NQ04  // UC8276C (this unit); alt: GxEPD2_420_GYE042A87 (SSD1683)
#endif
GxEPD2_BW<EPD_CLASS, EPD_CLASS::HEIGHT> display(EPD_CLASS(PIN_CS, PIN_DC, PIN_RST, PIN_BUSY));

static uint8_t frame[FRAME];

static bool readExact(uint8_t *dst, size_t n, uint32_t timeoutMs) {
  uint32_t last = millis();
  size_t got = 0;
  while (got < n) {
    int avail = Serial.available();
    if (avail > 0) {
      got += Serial.readBytes(dst + got, min((size_t)avail, n - got));
      last = millis();
    } else if (millis() - last > timeoutMs) {
      return false;
    } else {
      delay(1);
    }
  }
  return true;
}

static void showFrame(bool partial) {
  if (partial) display.setPartialWindow(0, 0, W, H);
  else display.setFullWindow();
  display.fillScreen(GxEPD_WHITE);
  display.drawBitmap(0, 0, frame, W, H, GxEPD_BLACK);
  display.display(partial);
}

void setup() {
  pinMode(PIN_PWR_MAIN, OUTPUT);
  digitalWrite(PIN_PWR_MAIN, HIGH);
  pinMode(PIN_PWR, OUTPUT);
  digitalWrite(PIN_PWR, HIGH);
  delay(100);
  Serial.setRxBufferSize(FRAME + 64);
  Serial.begin(115200);
  SPI.begin(PIN_SCK, -1, PIN_MOSI, PIN_CS);
  display.init(0, true, 2, false);
  display.epd2.selectSPI(SPI, SPISettings(4000000, MSBFIRST, SPI_MODE0));
  display.setRotation(0);
  Serial.println("READY crowpanel42 400x300");
}

void loop() {
  // Sync on "EPD"
  static uint8_t sync = 0;
  if (!Serial.available()) { delay(2); return; }
  uint8_t c = Serial.read();
  const char *magic = "EPD";
  if (c == (uint8_t)magic[sync]) { if (++sync < 3) return; }
  else { sync = (c == 'E') ? 1 : 0; return; }
  sync = 0;

  uint8_t hdr[3];
  if (!readExact(hdr, 3, 500)) { Serial.println("ERR header-timeout"); return; }
  char mode = (char)hdr[0];
  uint16_t len = hdr[1] | (hdr[2] << 8);
  if (len > FRAME) { Serial.println("ERR too-long"); return; }
  if (len && !readExact(frame, len, 2000)) { Serial.println("ERR payload-timeout"); return; }
  uint8_t chk;
  if (!readExact(&chk, 1, 500)) { Serial.println("ERR checksum-timeout"); return; }
  uint8_t x = 0;
  for (uint16_t i = 0; i < len; i++) x ^= frame[i];
  if (x != chk) { Serial.println("ERR checksum"); return; }

  uint32_t t0 = millis();
  switch (mode) {
    case 'F':
    case 'P':
      if (len != FRAME) { Serial.println("ERR bad-frame-size"); return; }
      showFrame(mode == 'P');
      break;
    case 'C':
      memset(frame, 0, FRAME);
      showFrame(false);
      break;
    case 'S':
      display.hibernate();
      break;
    case '?':
      break;
    default:
      Serial.println("ERR unknown-mode");
      return;
  }
  Serial.printf("OK %c %lu\n", mode, (unsigned long)(millis() - t0));
}
