"""Compile the firmware a design brings, run its tests on this computer, and build it for the real chip where a toolchain is there."""
from __future__ import annotations

import functools
import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import Case, Tool, ToolProblem, command, first_version, run

# ------------------------------------------------------------------ the stand-in: the Arduino functions, on time and pins that belong to the test
ARDUINO_H = r"""#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <math.h>
#include <ctype.h>
#include <stdbool.h>
#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1
#define INPUT_PULLUP 2
#define INPUT_PULLDOWN 9
#define CHANGE 1
#define FALLING 2
#define RISING 3
#define LSBFIRST 0
#define MSBFIRST 1
#define DEFAULT 1
#define INTERNAL 3
#define EXTERNAL 0
#define DEC 10
#define HEX 16
#define OCT 8
#define BIN 2
#define PI 3.1415926535897932384626433832795
#define HALF_PI 1.5707963267948966192313216916398
#define TWO_PI 6.283185307179586476925286766559
#define DEG_TO_RAD 0.017453292519943295769236907684886
#define RAD_TO_DEG 57.295779513082320876798154814105
#define radians(d) ((d) * DEG_TO_RAD)
#define degrees(r) ((r) * RAD_TO_DEG)
#define sq(x) ((x) * (x))
#define constrain(v, lo, hi) ((v) < (lo) ? (lo) : ((v) > (hi) ? (hi) : (v)))
#define lowByte(w) ((uint8_t)((w) & 0xff))
#define highByte(w) ((uint8_t)((w) >> 8))
#define bitRead(v, b) (((v) >> (b)) & 1)
#define bitSet(v, b) ((v) |= (1UL << (b)))
#define bitClear(v, b) ((v) &= ~(1UL << (b)))
#define bitWrite(v, b, x) ((x) ? bitSet(v, b) : bitClear(v, b))
#define bit(b) (1UL << (b))
#define _BV(b) (1 << (b))
#define PROGMEM
#define PGM_P const char *
#define PSTR(s) (s)
#define pgm_read_byte(p) (*(const uint8_t *)(p))
#define pgm_read_word(p) (*(const uint16_t *)(p))
#define pgm_read_dword(p) (*(const uint32_t *)(p))
#define pgm_read_float(p) (*(const float *)(p))
#define pgm_read_ptr(p) (*(void *const *)(p))
#define memcpy_P memcpy
#define strcpy_P strcpy
#define strcmp_P strcmp
#define strlen_P strlen
#define snprintf_P snprintf
#define digitalPinToInterrupt(p) (p)
#define NOT_AN_INTERRUPT -1
#define interrupts() kn_irq(1)
#define noInterrupts() kn_irq(0)
#define sei() kn_irq(1)
#define cli() kn_irq(0)
#define ISR_NAME(x) x
#define IRAM_ATTR
#define ICACHE_RAM_ATTR
#define LED_BUILTIN KN_LED
enum { A0 = KN_A0, A1, A2, A3, A4, A5, A6, A7, A8, A9, A10, A11, A12, A13, A14, A15 };
typedef uint8_t byte;
typedef unsigned int word;
#ifdef __cplusplus
extern "C" {
#else
typedef bool boolean;
#define min(a, b) ((a) < (b) ? (a) : (b))
#define max(a, b) ((a) > (b) ? (a) : (b))
#endif
void pinMode(uint8_t pin, uint8_t mode);
void digitalWrite(uint8_t pin, uint8_t level);
int digitalRead(uint8_t pin);
int analogRead(uint8_t pin);
void analogWrite(uint8_t pin, int value);
void analogReference(uint8_t mode);
void analogReadResolution(int bits);
void analogWriteResolution(int bits);
unsigned long millis(void);
unsigned long micros(void);
void delay(unsigned long ms);
void delayMicroseconds(unsigned int us);
void yield(void);
void attachInterrupt(uint8_t pin, void (*fn)(void), int mode);
void detachInterrupt(uint8_t pin);
void kn_irq(int on);
#ifdef __cplusplus
}
#include <algorithm>
#include <functional>
#include <string>
#include <type_traits>
#include <vector>
typedef bool boolean;
using std::abs;
template <class A, class B> constexpr typename std::common_type<A, B>::type min(A a, B b) { return b < a ? b : a; }
template <class A, class B> constexpr typename std::common_type<A, B>::type max(A a, B b) { return a < b ? b : a; }
inline long map(long x, long a, long b, long c, long d) { return (x - a) * (d - c) / (b - a) + c; }
long random(long hi);
long random(long lo, long hi);
void randomSeed(unsigned long seed);
void tone(uint8_t pin, unsigned int hz, unsigned long ms = 0);
void noTone(uint8_t pin);
unsigned long pulseIn(uint8_t pin, uint8_t level, unsigned long timeout_us = 1000000UL);
void shiftOut(uint8_t data, uint8_t clock, uint8_t order, uint8_t value);
uint8_t shiftIn(uint8_t data, uint8_t clock, uint8_t order);
uint32_t analogReadMilliVolts(uint8_t pin);
double ledcSetup(uint8_t channel, double hz, uint8_t bits);
void ledcAttachPin(uint8_t pin, uint8_t channel);
bool ledcAttach(uint8_t pin, uint32_t hz, uint8_t bits);
void ledcWrite(uint8_t channel_or_pin, uint32_t duty);
class __FlashStringHelper;
#define F(s) (reinterpret_cast<const __FlashStringHelper *>(s))
class String {
  std::string s;
public:
  String(const char *c = "") : s(c ? c : "") {}
  String(const std::string &x) : s(x) {}
  String(const __FlashStringHelper *c) : s(reinterpret_cast<const char *>(c)) {}
  explicit String(char c) : s(1, c) {}
  explicit String(unsigned char v, unsigned char base = 10) : String((unsigned long)v, base) {}
  explicit String(int v, unsigned char base = 10) : String((long)v, base) {}
  explicit String(unsigned int v, unsigned char base = 10) : String((unsigned long)v, base) {}
  explicit String(long v, unsigned char base = 10);
  explicit String(unsigned long v, unsigned char base = 10);
  explicit String(float v, unsigned char digits = 2) : String((double)v, digits) {}
  explicit String(double v, unsigned char digits = 2);
  const char *c_str() const { return s.c_str(); }
  const std::string &std() const { return s; }
  unsigned int length() const { return s.size(); }
  bool isEmpty() const { return s.empty(); }
  void reserve(unsigned int n) { s.reserve(n); }
  char charAt(unsigned int i) const { return i < s.size() ? s[i] : 0; }
  void setCharAt(unsigned int i, char c) { if (i < s.size()) s[i] = c; }
  char operator[](unsigned int i) const { return charAt(i); }
  char &operator[](unsigned int i) { return s[i]; }
  template <class T> bool concat(const T &x) { *this += x; return true; }
  String &operator+=(const String &o) { s += o.s; return *this; }
  String &operator+=(const char *c) { s += c; return *this; }
  String &operator+=(const __FlashStringHelper *c) { s += reinterpret_cast<const char *>(c); return *this; }
  String &operator+=(char c) { s += c; return *this; }
  template <class T, class = typename std::enable_if<std::is_arithmetic<T>::value>::type> String &operator+=(T v) { return *this += String(v); }
  bool equals(const String &o) const { return s == o.s; }
  bool equalsIgnoreCase(const String &o) const { return s.size() == o.s.size() && std::equal(s.begin(), s.end(), o.s.begin(), [](char a, char b) { return tolower(a) == tolower(b); }); }
  bool operator==(const String &o) const { return s == o.s; }
  bool operator==(const char *c) const { return s == c; }
  bool operator!=(const String &o) const { return s != o.s; }
  bool operator<(const String &o) const { return s < o.s; }
  int compareTo(const String &o) const { return s.compare(o.s); }
  bool startsWith(const String &o) const { return s.compare(0, o.s.size(), o.s) == 0; }
  bool endsWith(const String &o) const { return s.size() >= o.s.size() && s.compare(s.size() - o.s.size(), o.s.size(), o.s) == 0; }
  int indexOf(char c, unsigned int from = 0) const { return (int)s.find(c, from); }
  int indexOf(const String &o, unsigned int from = 0) const { return (int)s.find(o.s, from); }
  int lastIndexOf(char c) const { return (int)s.rfind(c); }
  String substring(unsigned int a) const { return a < s.size() ? String(s.substr(a)) : String(); }
  String substring(unsigned int a, unsigned int b) const { return a < s.size() && b > a ? String(s.substr(a, b - a)) : String(); }
  void replace(const String &a, const String &b) { for (size_t i = 0; a.s.size() && (i = s.find(a.s, i)) != std::string::npos; i += b.s.size()) s.replace(i, a.s.size(), b.s); }
  void remove(unsigned int i, unsigned int n = 0xffffffff) { if (i < s.size()) s.erase(i, n); }
  void trim() { size_t a = s.find_first_not_of(" \t\r\n"), b = s.find_last_not_of(" \t\r\n"); s = a == std::string::npos ? "" : s.substr(a, b - a + 1); }
  void toLowerCase() { for (char &c : s) c = tolower(c); }
  void toUpperCase() { for (char &c : s) c = toupper(c); }
  long toInt() const { return strtol(s.c_str(), nullptr, 10); }
  float toFloat() const { return strtof(s.c_str(), nullptr); }
  double toDouble() const { return strtod(s.c_str(), nullptr); }
  void toCharArray(char *b, unsigned int n) const { if (n) { strncpy(b, s.c_str(), n - 1); b[n - 1] = 0; } }
};
inline String operator+(String a, const String &b) { a += b; return a; }
inline String operator+(String a, const char *b) { a += b; return a; }
inline String operator+(String a, char b) { a += b; return a; }
template <class T, class = typename std::enable_if<std::is_arithmetic<T>::value>::type> String operator+(String a, T v) { a += v; return a; }
class Print {
public:
  virtual ~Print() {}
  virtual size_t write(uint8_t c) = 0;
  virtual size_t write(const uint8_t *b, size_t n) { for (size_t i = 0; i < n; i++) write(b[i]); return n; }
  size_t write(const char *c) { return write((const uint8_t *)c, strlen(c)); }
  size_t write(const char *b, size_t n) { return write((const uint8_t *)b, n); }
  size_t print(const String &x) { return write(x.c_str()); }
  size_t print(const char *x) { return write(x); }
  size_t print(const __FlashStringHelper *x) { return write(reinterpret_cast<const char *>(x)); }
  size_t print(char c) { return write((uint8_t)c); }
  size_t print(double v, int digits = 2) { return print(String(v, digits)); }
  template <class T, class = typename std::enable_if<std::is_integral<T>::value>::type> size_t print(T v, int base = 10) { return std::is_signed<T>::value ? print(String((long)v, base)) : print(String((unsigned long)v, base)); }
  size_t println() { return write("\r\n"); }
  template <class T> size_t println(const T &x) { size_t n = print(x); return n + println(); }
  template <class T> size_t println(const T &x, int f) { size_t n = print(x, f); return n + println(); }
  int printf(const char *f, ...) __attribute__((format(printf, 2, 3)));
  virtual void flush() {}
};
class Stream : public Print {
public:
  virtual int available() = 0;
  virtual int read() = 0;
  virtual int peek() = 0;
  void setTimeout(unsigned long ms) { wait = ms; }
  String readStringUntil(char end);
  String readString();
  size_t readBytes(char *b, size_t n);
  size_t readBytesUntil(char end, char *b, size_t n);
  size_t readBytes(uint8_t *b, size_t n) { return readBytes((char *)b, n); }
  long parseInt();
  float parseFloat();
protected:
  unsigned long wait = 1000;
  int next();
};
class HardwareSerial : public Stream {
public:
  std::string in, out;
  long baud = 0;
  void begin(unsigned long b, int = 0, int = 0, int = 0) { baud = (long)b; }
  void end() { baud = 0; }
  int available() override { return (int)in.size(); }
  int availableForWrite() { return 63; }
  int read() override { if (in.empty()) return -1; int c = (uint8_t)in[0]; in.erase(0, 1); return c; }
  int peek() override { return in.empty() ? -1 : (uint8_t)in[0]; }
  size_t write(uint8_t c) override { out += (char)c; return 1; }
  using Print::write;
  operator bool() const { return true; }
};
extern HardwareSerial Serial, Serial1, Serial2, Serial3;
void setup();
void loop();
#endif
"""

WIRE_H = r"""#pragma once
#include "Arduino.h"
class TwoWire : public Stream {
  std::vector<uint8_t> tx, rx;
  uint8_t to = 0;
public:
  void begin(int = 0, int = 0, uint32_t = 0) {}
  void end() {}
  void setClock(uint32_t) {}
  void beginTransmission(int a) { to = (uint8_t)a; tx.clear(); }
  uint8_t endTransmission(bool stop = true);
  uint8_t requestFrom(int a, int n, int stop = 1);
  size_t write(uint8_t c) override { tx.push_back(c); return 1; }
  using Print::write;
  int available() override { return (int)rx.size(); }
  int read() override { if (rx.empty()) return -1; int c = rx[0]; rx.erase(rx.begin()); return c; }
  int peek() override { return rx.empty() ? -1 : rx[0]; }
};
extern TwoWire Wire;
"""

SPI_H = r"""#pragma once
#include "Arduino.h"
#define SPI_MODE0 0
#define SPI_MODE1 4
#define SPI_MODE2 8
#define SPI_MODE3 12
#define SS 10
#define MOSI 11
#define MISO 12
#define SCK 13
struct SPISettings { SPISettings(uint32_t = 0, uint8_t = 0, uint8_t = 0) {} };
struct SPIClass {
  void begin(int = 0, int = 0, int = 0, int = 0) {}
  void end() {}
  void beginTransaction(SPISettings) {}
  void endTransaction() {}
  void setBitOrder(uint8_t) {}
  void setDataMode(uint8_t) {}
  void setClockDivider(uint8_t) {}
  uint8_t transfer(uint8_t v);
  uint16_t transfer16(uint16_t v) { uint16_t h = transfer(v >> 8); return (uint16_t)(h << 8 | transfer(v & 0xff)); }
  void transfer(void *b, size_t n) { for (size_t i = 0; i < n; i++) ((uint8_t *)b)[i] = transfer(((uint8_t *)b)[i]); }
};
extern SPIClass SPI;
"""

EEPROM_H = r"""#pragma once
#include "Arduino.h"
struct EEPROMClass {
  std::vector<uint8_t> d = std::vector<uint8_t>(1024, 0xff);
  bool begin(size_t n = 0) { if (n) d.resize(n, 0xff); return true; }
  bool commit() { return true; }
  void end() {}
  uint16_t length() { return (uint16_t)d.size(); }
  uint8_t read(int i) { return d.at(i); }
  void write(int i, uint8_t v) { d.at(i) = v; }
  void update(int i, uint8_t v) { d.at(i) = v; }
  template <class T> T &get(int i, T &t) { d.at(i + sizeof(T) - 1); memcpy((void *)&t, &d[i], sizeof(T)); return t; }
  template <class T> const T &put(int i, const T &t) { d.at(i + sizeof(T) - 1); memcpy(&d[i], (const void *)&t, sizeof(T)); return t; }
};
extern EEPROMClass EEPROM;
"""

SERVO_H = r"""#pragma once
#include "Arduino.h"
class Servo {
  int pin = -1, lo = 544, hi = 2400, us = 1500;
public:
  uint8_t attach(int p, int a = 544, int b = 2400) { pin = p; lo = a; hi = b; pinMode(p, OUTPUT); return 0; }
  void detach() { pin = -1; }
  bool attached() { return pin >= 0; }
  void write(int deg) { if (deg >= 544) { writeMicroseconds(deg); return; } writeMicroseconds(lo + constrain(deg, 0, 180) * (hi - lo) / 180); }
  void writeMicroseconds(int v);
  int read() { return (us - lo) * 180 / (hi - lo); }
  int readMicroseconds() { return us; }
};
"""

BENCH_H = r"""#pragma once
#include "Arduino.h"
#include <array>
typedef std::vector<uint8_t> bytes;
namespace bench {
struct Edge { double ms; int level; };
void start();                                          // setup()
void run_ms(double ms);                                // loop() again and again for this long
void wait_ms(double ms);                               // time goes by and loop() is not called
double now_ms();                                       // since the test began
void clock_ms(unsigned long v);                        // millis() says this from now on, to test its return to 0 after 49.7 days
void digital(int pin, int level);                      // what is connected to an input; fires interrupts
void digital(int pin, std::function<int()> f);
void analog(int pin, int counts);
void analog(int pin, std::function<double()> counts);
void volts(int pin, double v);
int level(int pin);                                    // what the firmware puts on an output
double duty(int pin);                                  // 0 to 1, from analogWrite, ledcWrite or digitalWrite
int mode(int pin);
double tone_hz(int pin);
int servo_us(int pin);
std::vector<Edge> edges(int pin);                      // every change of an output
void every(double ms, std::function<void()> f);        // call this as time goes by: a model of the motor, the heater, the room
void type(const std::string &s, int port = 0);         // into Serial
std::string said(int port = 0);                        // what Serial printed since the last call
std::array<uint8_t, 256> &i2c_chip(int address);       // a chip with registers: the first byte written picks the register, the next ones are stored, reads go on from there
void i2c(int address, std::function<bytes(const bytes &written, int wanted)> f);
void spi(std::function<uint8_t(uint8_t)> f);
void report(const char *name, double v);               // a number for the design
void trace(const char *name, double v);                // one point of a curve against time
void check(bool ok, const char *what, const std::string &got, const char *file, int line);
std::string text(const String &v);
std::string text(const std::string &v);
std::string text(const char *v);
std::string text(double v);
struct Test { Test(const char *name, void (*f)()); };
}
#define KN_J2(a, b) a##b
#define KN_J(a, b) KN_J2(a, b)
#define TEST(name) static void KN_J(kn_test_, __LINE__)(); static bench::Test KN_J(kn_reg_, __LINE__)(name, KN_J(kn_test_, __LINE__)); static void KN_J(kn_test_, __LINE__)()
#define CHECK(x) bench::check((x), #x, "", __FILE__, __LINE__)
#define CHECK_EQ(a, b) do { auto kn_a = (a); auto kn_b = (b); bench::check(kn_a == kn_b, #a " == " #b, bench::text(kn_a) + " and " + bench::text(kn_b), __FILE__, __LINE__); } while (0)
#define CHECK_NEAR(a, b, tol) do { double kn_a = (a), kn_b = (b), kn_t = (tol); bench::check(fabs(kn_a - kn_b) <= kn_t, #a " near " #b, bench::text(kn_a) + " and " + bench::text(kn_b) + ", allowed " + bench::text(kn_t), __FILE__, __LINE__); } while (0)
"""

RUNNER = r"""#include "bench.h"
#include "Wire.h"
#include "SPI.h"
#include "EEPROM.h"
#include "Servo.h"
#include <map>
#include <memory>
#include <stdarg.h>
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>
__attribute__((weak)) void setup() {}
__attribute__((weak)) void loop() {}
HardwareSerial Serial, Serial1, Serial2, Serial3;
TwoWire Wire;
SPIClass SPI;
EEPROMClass EEPROM;
namespace {
typedef uint64_t u64;
struct Pin {
  int mode = -1, out = 0, in = 0, irq = 0, servo = 0;
  bool driven = false, wrote = false, pending = false;
  double duty = 0, hz = 0;
  void (*fn)() = nullptr;
  std::function<int()> digital;
  std::function<double()> analog;
  std::vector<bench::Edge> edges;
};
struct Every { double next, step; std::function<void()> f; };
Pin pins[256];
std::vector<Every> events;
u64 now = 0, offset = 0;
bool inside = false, irq_on = true, in_irq = false;
int adc_max = KN_ADC, adc_bits = KN_ADC == 4095 ? 12 : 10, pwm_max = 255;
struct Ledc { int max = 255; std::vector<int> pins; bool set = false; } ledc[32];
std::map<int, int> ledc_pin;
std::map<int, std::function<bytes(const bytes &, int)>> chips;
std::function<uint8_t(uint8_t)> spi_chip;
struct Case { std::string name; void (*f)(); };
std::vector<Case> &all() { static std::vector<Case> a; return a; }
struct Curve { std::vector<double> t, v; };
std::map<std::string, Curve> curves;
std::map<std::string, double> numbers;
std::vector<std::string> wrong, notes;
int checks = 0, bad = 0;
double longest = 0;

void note(const std::string &s) { if (std::find(notes.begin(), notes.end(), s) == notes.end() && notes.size() < 12) notes.push_back(s); }
void fire(Pin &p) { if (!p.fn) return; if (!irq_on || in_irq) { p.pending = true; return; } in_irq = true; p.fn(); in_irq = false; }
void pass(double us) {
  u64 end = now + (u64)llround(us);
  if (inside) { now = end; return; }
  for (;;) {
    Every *e = nullptr;
    for (auto &x : events) if (x.next <= (double)end && (!e || x.next < e->next)) e = &x;
    if (!e) break;
    if ((double)now < e->next) now = (u64)llround(e->next);
    e->next += e->step;
    auto f = e->f;
    inside = true; f(); inside = false;
  }
  if (now < end) now = end;
}
void set_out(int n, int v, double duty) {
  Pin &p = pins[n];
  if (p.mode != OUTPUT && !(p.mode == INPUT_PULLUP && v)) note("pin " + std::to_string(n) + " is written and was never set to OUTPUT");
  if (!p.wrote || p.out != v) if (p.edges.size() < 2000000 && (p.wrote || v)) p.edges.push_back({now / 1000.0, v});
  p.out = v; p.duty = duty; p.wrote = true;
}
int adc_pin(int n) { return KN_AVR && n < A0 ? n + A0 : n; }
}  // namespace

extern "C" {
void pinMode(uint8_t n, uint8_t m) { pins[n].mode = m; }
void digitalWrite(uint8_t n, uint8_t v) { set_out(n, v ? 1 : 0, v ? 1 : 0); pass(1); }
int digitalRead(uint8_t n) {
  pass(1);
  Pin &p = pins[n];
  if (p.digital) return p.digital() ? HIGH : LOW;
  if (p.driven) return p.in;
  if (p.mode == OUTPUT) return p.out;
  if (p.mode == INPUT_PULLUP) return HIGH;
  if (p.mode != INPUT_PULLDOWN) note("pin " + std::to_string(n) + " is read, and nothing in the test drives it");
  return LOW;
}
int analogRead(uint8_t n) {
  n = (uint8_t)adc_pin(n);
  pass(KN_AVR ? 104 : 20);
  Pin &p = pins[n];
  double v = 0;
  if (p.analog) v = p.analog(); else note("analogue pin " + std::to_string(n) + (KN_AVR ? " (A" + std::to_string(n - A0) + ")" : "") + " is read, and nothing in the test drives it");
  return (int)lround(std::min(std::max(v, 0.0), (double)adc_max));
}
void analogWrite(uint8_t n, int v) { pins[n].mode = OUTPUT; v = v < 0 ? 0 : v > pwm_max ? pwm_max : v; set_out(n, v > 0, (double)v / pwm_max); pass(1); }
void analogReference(uint8_t) {}
void analogReadResolution(int b) { adc_bits = b; adc_max = (1 << b) - 1; }
void analogWriteResolution(int b) { pwm_max = (1 << b) - 1; }
unsigned long millis(void) { pass(1); return (unsigned long)(uint32_t)((now + offset) / 1000); }
unsigned long micros(void) { pass(1); return (unsigned long)(uint32_t)(now + offset); }
void delay(unsigned long ms) { pass(ms * 1000.0); }
void delayMicroseconds(unsigned int us) { pass(us); }
void yield(void) { pass(1); }
void attachInterrupt(uint8_t n, void (*f)(void), int m) { pins[n].fn = f; pins[n].irq = m; }
void detachInterrupt(uint8_t n) { pins[n].fn = nullptr; }
void kn_irq(int on) { irq_on = on; if (on) for (auto &p : pins) if (p.pending) { p.pending = false; fire(p); } }
}
static uint32_t seed = 1;
static uint32_t rnd() { seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5; return seed; }
long random(long hi) { return hi > 0 ? (long)(rnd() % (uint32_t)hi) : 0; }
long random(long lo, long hi) { return lo >= hi ? lo : lo + random(hi - lo); }
void randomSeed(unsigned long s) { seed = s ? (uint32_t)s : 1; }
void tone(uint8_t n, unsigned int hz, unsigned long) { pins[n].mode = OUTPUT; pins[n].hz = hz; }
void noTone(uint8_t n) { pins[n].hz = 0; }
unsigned long pulseIn(uint8_t n, uint8_t v, unsigned long limit) {
  u64 t0 = now;
  while (digitalRead(n) == v) if (now - t0 > limit) return 0;
  while (digitalRead(n) != v) if (now - t0 > limit) return 0;
  u64 a = now;
  while (digitalRead(n) == v) if (now - t0 > limit) return 0;
  return (unsigned long)(now - a);
}
void shiftOut(uint8_t d, uint8_t c, uint8_t order, uint8_t v) { for (int i = 0; i < 8; i++) { digitalWrite(d, order == LSBFIRST ? v >> i & 1 : v >> (7 - i) & 1); digitalWrite(c, HIGH); digitalWrite(c, LOW); } }
uint8_t shiftIn(uint8_t d, uint8_t c, uint8_t order) { uint8_t v = 0; for (int i = 0; i < 8; i++) { digitalWrite(c, HIGH); int b = digitalRead(d); v |= order == LSBFIRST ? b << i : b << (7 - i); digitalWrite(c, LOW); } return v; }
uint32_t analogReadMilliVolts(uint8_t n) { return (uint32_t)lround(analogRead(n) * KN_VREF * 1000.0 / adc_max); }
double ledcSetup(uint8_t ch, double hz, uint8_t b) { ledc[ch % 32].max = (1 << b) - 1; ledc[ch % 32].set = true; return hz; }
void ledcAttachPin(uint8_t n, uint8_t ch) { pins[n].mode = OUTPUT; ledc[ch % 32].pins.push_back(n); ledc[ch % 32].set = true; }
bool ledcAttach(uint8_t n, uint32_t, uint8_t b) { pins[n].mode = OUTPUT; ledc_pin[n] = (1 << b) - 1; return true; }
void ledcWrite(uint8_t x, uint32_t v) {
  if (ledc_pin.count(x)) { set_out(x, v > 0, std::min(1.0, (double)v / ledc_pin[x])); return; }
  if (x >= 32 || !ledc[x].set) { note("ledcWrite to " + std::to_string(x) + ", which was never set up with ledcAttach or ledcSetup"); return; }
  for (int n : ledc[x].pins) set_out(n, v > 0, std::min(1.0, (double)v / ledc[x].max));
}
String::String(long v, unsigned char base) { if (base == 10) s = std::to_string(v); else s = String((unsigned long)v, base).s; }
String::String(unsigned long v, unsigned char base) { char b[70]; int i = 69; b[i] = 0; if (base < 2) base = 10; do b[--i] = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"[v % base]; while (v /= base); s = b + i; }
String::String(double v, unsigned char d) { char b[64]; if (isnan(v)) s = "nan"; else if (isinf(v)) s = "inf"; else if (fabs(v) > 4294967040.0) s = "ovf"; else { snprintf(b, sizeof b, "%.*f", d, v); s = b; } }
int Print::printf(const char *f, ...) { char b[1024]; va_list a; va_start(a, f); int n = vsnprintf(b, sizeof b, f, a); va_end(a); write(b); return n; }
int Stream::next() { u64 t0 = now; while (!available()) { if (now - t0 >= (u64)wait * 1000) return -1; pass(100); } return read(); }
String Stream::readStringUntil(char e) { std::string s; int c; while ((c = next()) >= 0 && c != e) s += (char)c; return String(s); }
String Stream::readString() { std::string s; int c; while ((c = next()) >= 0) s += (char)c; return String(s); }
size_t Stream::readBytes(char *b, size_t n) { size_t i = 0; int c; while (i < n && (c = next()) >= 0) b[i++] = (char)c; return i; }
size_t Stream::readBytesUntil(char e, char *b, size_t n) { size_t i = 0; int c; while (i < n && (c = next()) >= 0 && c != e) b[i++] = (char)c; return i; }
float Stream::parseFloat() { std::string s; for (;;) { int c = peek(); if (c < 0) { u64 t0 = now; while (!available() && now - t0 < (u64)wait * 1000) pass(100); if (!available()) break; continue; } if (isdigit(c) || c == '-' || c == '.') s += (char)read(); else if (s.empty()) read(); else break; } return strtof(s.c_str(), nullptr); }
long Stream::parseInt() { std::string s; for (;;) { int c = peek(); if (c < 0) { u64 t0 = now; while (!available() && now - t0 < (u64)wait * 1000) pass(100); if (!available()) break; continue; } if (isdigit(c) || (c == '-' && s.empty())) s += (char)read(); else if (s.empty()) read(); else break; } return strtol(s.c_str(), nullptr, 10); }
uint8_t TwoWire::endTransmission(bool) { pass(90 + 90.0 * tx.size()); auto c = chips.find(to); if (c == chips.end()) { note("I2C: nothing answers at address " + std::to_string(to)); return 2; } c->second(tx, 0); return 0; }
uint8_t TwoWire::requestFrom(int a, int n, int) { pass(90 + 90.0 * n); rx.clear(); auto c = chips.find(a); if (c == chips.end()) { note("I2C: nothing answers at address " + std::to_string(a)); return 0; } rx = c->second(bytes(), n); rx.resize(std::min<size_t>(rx.size(), n)); return (uint8_t)rx.size(); }
uint8_t SPIClass::transfer(uint8_t v) { pass(2); if (!spi_chip) { note("SPI: nothing answers"); return 0xff; } return spi_chip(v); }
void Servo::writeMicroseconds(int v) { us = v; if (pin < 0) { note("a servo is moved before attach()"); return; } pins[pin].servo = v; }

namespace bench {
static HardwareSerial &port(int i) { return i == 1 ? Serial1 : i == 2 ? Serial2 : i == 3 ? Serial3 : Serial; }
void start() { u64 t = now; setup(); longest = std::max(longest, 0.0 * (now - t)); }
void run_ms(double ms) { u64 end = now + (u64)llround(ms * 1000); while (now < end) { u64 t = now; loop(); longest = std::max(longest, (now - t) / 1000.0); pass(now == t ? 20 : 4); } }
void wait_ms(double ms) { pass(ms * 1000); }
double now_ms() { return now / 1000.0; }
void clock_ms(unsigned long v) { offset = (u64)v * 1000 - now; }
void digital(int n, int v) {
  Pin &p = pins[n];
  int was = p.driven ? p.in : p.mode == INPUT_PULLUP ? 1 : 0;
  p.driven = true; p.in = v ? 1 : 0; p.digital = nullptr;
  if (was != p.in && p.fn && (p.irq == CHANGE || (p.irq == RISING) == (p.in == 1))) fire(p);
}
void digital(int n, std::function<int()> f) { pins[n].digital = f; pins[n].driven = true; }
void analog(int n, int c) { pins[adc_pin(n)].analog = [c] { return (double)c; }; }
void analog(int n, std::function<double()> f) { pins[adc_pin(n)].analog = f; }
void volts(int n, double v) { pins[adc_pin(n)].analog = [v] { return v / KN_VREF * adc_max; }; }
int level(int n) { return pins[n].out; }
double duty(int n) { return pins[n].duty; }
int mode(int n) { return pins[n].mode; }
double tone_hz(int n) { return pins[n].hz; }
int servo_us(int n) { return pins[n].servo; }
std::vector<Edge> edges(int n) { return pins[n].edges; }
void every(double ms, std::function<void()> f) { events.push_back({now + ms * 1000, std::max(ms * 1000, 1.0), f}); }
void type(const std::string &s, int i) { port(i).in += s; }
std::string said(int i) { std::string s; s.swap(port(i).out); return s; }
void i2c(int a, std::function<bytes(const bytes &, int)> f) { chips[a] = f; }
std::array<uint8_t, 256> &i2c_chip(int a) {
  auto regs = std::make_shared<std::array<uint8_t, 256>>(); regs->fill(0);
  auto at = std::make_shared<uint8_t>(0);
  chips[a] = [regs, at](const bytes &w, int n) { bytes r; if (!w.empty()) { *at = w[0]; for (size_t i = 1; i < w.size(); i++) (*regs)[(*at)++] = w[i]; } while (n-- > 0) r.push_back((*regs)[(*at)++]); return r; };
  return *regs;
}
void spi(std::function<uint8_t(uint8_t)> f) { spi_chip = f; }
void report(const char *k, double v) { numbers[k] = v; }
void trace(const char *k, double v) { auto &c = curves[k]; if (c.t.size() < 20000) { c.t.push_back(now / 1e6); c.v.push_back(v); } }
void check(bool ok, const char *what, const std::string &got, const char *file, int line) {
  checks++;
  if (ok) return;
  bad++;
  const char *f = strrchr(file, '/');
  char at[40]; snprintf(at, sizeof at, " (at %.6g ms)", now_ms());
  if (wrong.size() < 12) wrong.push_back(std::string(f ? f + 1 : file) + ":" + std::to_string(line) + ": " + what + (got.empty() ? "" : ": " + got) + at);
}
std::string text(const String &v) { return "\"" + v.std() + "\""; }
std::string text(const std::string &v) { return "\"" + v + "\""; }
std::string text(const char *v) { return std::string("\"") + v + "\""; }
std::string text(double v) { char b[40]; snprintf(b, sizeof b, "%.10g", v); return b; }
Test::Test(const char *n, void (*f)()) { all().push_back({n, f}); }
}  // namespace bench

static std::string js(const std::string &s) { std::string o = "\""; char b[8]; for (unsigned char c : s) { if (c == '"' || c == '\\') { o += '\\'; o += (char)c; } else if (c < 32 || c > 126) { snprintf(b, sizeof b, "\\u%04x", c); o += b; } else o += (char)c; } return o + "\""; }
static std::string js(double v) { char b[40]; if (!std::isfinite(v)) return "null"; snprintf(b, sizeof b, "%.9g", v); return b; }
template <class T> static std::string js(const std::vector<T> &x) { std::string o = "["; for (size_t i = 0; i < x.size(); i++) o += (i ? "," : "") + js(x[i]); return o + "]"; }
static void save(const Case &c, const std::string &died) {
  FILE *f = fopen("results.jsonl", "a");
  std::string o = "{\"name\":" + js(c.name) + ",\"died\":" + js(died) + ",\"checks\":" + js((double)checks) + ",\"failed\":" + js((double)bad) + ",\"ms\":" + js(now / 1000.0) + ",\"loop_ms\":" + js(longest) + ",\"wrong\":" + js(wrong) + ",\"notes\":" + js(notes) + ",\"serial\":" + js(Serial.out.substr(0, 4000)) + ",\"numbers\":{";
  bool first = true;
  for (auto &n : numbers) { o += (first ? "" : ",") + js(n.first) + ":" + js(n.second); first = false; }
  o += "},\"traces\":{"; first = true;
  for (auto &n : curves) { o += (first ? "" : ",") + js(n.first) + ":{\"t\":" + js(n.second.t) + ",\"v\":" + js(n.second.v) + "}"; first = false; }
  fputs((o + "}}\n").c_str(), f); fclose(f);
}
int main(int, char **argv) {
  int limit = atoi(argv[1]), i = 0;
  for (auto &c : all()) {
    fflush(stdout);
    pid_t p = fork();
    if (!p) {
      std::string log = "said_" + std::to_string(i) + ".txt";
      if (!freopen(log.c_str(), "w", stdout)) _exit(3);
      dup2(fileno(stdout), 2);
      alarm(limit);
      std::string died;
      try { c.f(); } catch (const std::exception &e) { died = std::string("an exception: ") + e.what(); } catch (...) { died = "an exception"; }
      save(c, died);
      fflush(stdout);
      _exit(0);
    }
    int st = 0;
    waitpid(p, &st, 0);
    if (WIFSIGNALED(st)) save(c, WTERMSIG(st) == SIGALRM ? "timeout" : std::string("signal ") + strsignal(WTERMSIG(st)));
    else if (WEXITSTATUS(st)) save(c, "exit " + std::to_string(WEXITSTATUS(st)));
    i++;
  }
  return 0;
}
"""

STUBS = {"Arduino.h": ARDUINO_H, "Wire.h": WIRE_H, "SPI.h": SPI_H, "EEPROM.h": EEPROM_H, "Servo.h": SERVO_H, "ESP32Servo.h": '#pragma once\n#include "Servo.h"\n', "bench.h": BENCH_H, "avr/pgmspace.h": '#pragma once\n#include "Arduino.h"\n', "avr/io.h": '#pragma once\n#include "Arduino.h"\n',
         "avr/interrupt.h": '#pragma once\n#include "Arduino.h"\n', "avr/wdt.h": '#pragma once\n#define WDTO_1S 6\n#define WDTO_2S 7\n#define WDTO_4S 8\n#define WDTO_8S 9\n#define wdt_enable(x) ((void)(x))\n#define wdt_reset() ((void)0)\n#define wdt_disable() ((void)0)\n',
         "util/delay.h": '#pragma once\n#include "Arduino.h"\n#define _delay_ms(x) delayMicroseconds((unsigned)((x) * 1000.0))\n#define _delay_us(x) delayMicroseconds((unsigned)(x))\n'}
CODE = (".c", ".cpp", ".cc", ".cxx", ".ino")
HEADS = (".h", ".hpp", ".hh", ".inc")
"""
