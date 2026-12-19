// Frame receiver for the CrowPanel ESP32-S3 4.2" e-paper, over USB serial and/or Wi-Fi TCP.
//
// The same framed protocol is accepted on UART0 (CH340, 115200 baud) and on TCP port 3333:
//   "EPD" <mode> <len:u16 LE> <payload[len]> <xor:u8>
//   mode 'F' : payload = 15000-byte 1bpp frame (400x300, MSB first, 1 = black), full refresh
//   mode 'P' : same payload, partial (fast) refresh
//   mode 'C' : len = 0, clear to white (full refresh)
//   mode 'S' : len = 0, put panel into deep sleep (hibernate)
//   mode '?' : len = 0, ping; replies "INFO ..." line (wifi state, ip) before OK
//   mode 'W' : payload = "ssid\npassword", store Wi-Fi credentials in NVS and connect
//              (empty payload = forget credentials, Wi-Fi off)
// Device replies one line: "OK <mode> <ms>" or "ERR <reason>". Prints "READY crowpanel42 400x300" on boot.
// mDNS: crowpanel.local, service _epd._tcp on port 3333.
#include <Arduino.h>
#include <SPI.h>
#include <WiFi.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include <GxEPD2_BW.h>

#define PIN_PWR      7   // e-paper power
#define PIN_PWR_MAIN 41  // main rail, needed on some board revisions
#define PIN_SCK      12
#define PIN_MOSI     11
#define PIN_CS       45
#define PIN_DC       46
#define PIN_RST      47
#define PIN_BUSY     48

#define HOSTNAME "crowpanel"
#define TCP_PORT 3333

static const int W = 400, H = 300, FRAME = W * H / 8;

#ifndef EPD_CLASS
#define EPD_CLASS GxEPD2_420_SE0420NQ04  // UC8276C (this unit); alt: GxEPD2_420_GYE042A87 (SSD1683)
#endif
GxEPD2_BW<EPD_CLASS, EPD_CLASS::HEIGHT> display(EPD_CLASS(PIN_CS, PIN_DC, PIN_RST, PIN_BUSY));

static uint8_t frame[FRAME];
static Preferences prefs;
static WiFiServer server(TCP_PORT);
static bool mdnsStarted = false;

static bool readExact(Stream &io, uint8_t *dst, size_t n, uint32_t timeoutMs) {
  uint32_t last = millis();
  size_t got = 0;
  while (got < n) {
    int avail = io.available();
    if (avail > 0) {
      got += io.readBytes(dst + got, min((size_t)avail, n - got));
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

static void wifiStart() {
  String ssid = prefs.getString("ssid", "");
  if (ssid.isEmpty()) { WiFi.mode(WIFI_OFF); return; }
  WiFi.mode(WIFI_STA);
  WiFi.setHostname(HOSTNAME);
  WiFi.setAutoReconnect(true);
  WiFi.setSleep(false);  // no modem power-save: cuts per-frame latency jitter
  WiFi.begin(ssid.c_str(), prefs.getString("pass", "").c_str());
}

static void wifiPoll() {
  if (WiFi.status() == WL_CONNECTED && !mdnsStarted) {
    if (MDNS.begin(HOSTNAME)) {
      MDNS.addService("epd", "tcp", TCP_PORT);
      mdnsStarted = true;
    }
    server.begin();
    server.setNoDelay(true);
    Serial.printf("WIFI connected ip=%s\n", WiFi.localIP().toString().c_str());
  }
}

static void printInfo(Stream &io) {
  String ssid = prefs.getString("ssid", "");
  io.printf("INFO wifi=%s ssid=%s ip=%s rssi=%d host=%s.local port=%d\n",
            WiFi.status() == WL_CONNECTED ? "connected" : (ssid.isEmpty() ? "unconfigured" : "connecting"),
            ssid.c_str(), WiFi.localIP().toString().c_str(), WiFi.RSSI(), HOSTNAME, TCP_PORT);
}

// Handle one command if the stream starts one. Returns after replying, or immediately if no data.
static void handle(Stream &io, uint8_t &sync) {
  while (io.available()) {
    uint8_t c = io.read();
    const char *magic = "EPD";
    if (c == (uint8_t)magic[sync]) { if (++sync < 3) continue; }
    else { sync = (c == 'E') ? 1 : 0; continue; }
    sync = 0;

    uint8_t hdr[3];
    if (!readExact(io, hdr, 3, 500)) { io.println("ERR header-timeout"); return; }
    char mode = (char)hdr[0];
    uint16_t len = hdr[1] | (hdr[2] << 8);
    if (len > FRAME) { io.println("ERR too-long"); return; }
    if (len && !readExact(io, frame, len, 3000)) { io.println("ERR payload-timeout"); return; }
    uint8_t chk;
    if (!readExact(io, &chk, 1, 500)) { io.println("ERR checksum-timeout"); return; }
    uint8_t x = 0;
    for (uint16_t i = 0; i < len; i++) x ^= frame[i];
    if (x != chk) { io.println("ERR checksum"); return; }

    uint32_t t0 = millis();
    switch (mode) {
      case 'F':
      case 'P':
        if (len != FRAME) { io.println("ERR bad-frame-size"); return; }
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
        printInfo(io);
        break;
      case 'W': {
        String s((const char *)frame, len);
        int nl = s.indexOf('\n');
        String ssid = nl < 0 ? s : s.substring(0, nl);
        String pass = nl < 0 ? "" : s.substring(nl + 1);
        prefs.putString("ssid", ssid);
        prefs.putString("pass", pass);
        WiFi.disconnect(true);
        mdnsStarted = false;
        wifiStart();
        if (ssid.length()) {
          uint32_t t = millis();
          while (WiFi.status() != WL_CONNECTED && millis() - t < 15000) delay(100);
          wifiPoll();
        }
        printInfo(io);
        if (ssid.length() && WiFi.status() != WL_CONNECTED) { io.println("ERR wifi-connect-failed"); return; }
        break;
      }
      default:
        io.println("ERR unknown-mode");
        return;
    }
    io.printf("OK %c %lu\n", mode, (unsigned long)(millis() - t0));
    return;
  }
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
  prefs.begin("epd", false);
  wifiStart();
  Serial.println("READY crowpanel42 400x300");
}

void loop() {
  static uint8_t serialSync = 0;
  static WiFiClient client;
  static uint8_t clientSync = 0;

  handle(Serial, serialSync);

  wifiPoll();
  if (mdnsStarted) {
    if (!client || !client.connected()) {
      WiFiClient next = server.available();
      if (next) { client = next; clientSync = 0; }
    }
    if (client && client.connected()) handle(client, clientSync);
  }
  delay(2);
}
