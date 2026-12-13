#pragma once
// ============================================================================
//  ems_guard.h — bramka zapisów EMS (anty-zużycie pamięci falownika HIT G3).
//
//  Warstwy w kolejności (każdy lejek zapisu):
//    1. istniejące guardy topologiczne/świeżości  (bez zmian),
//    2. H   — żądana wartość == odczyt fizyczny   -> NIC nie wysyłamy,
//    3. limity tempa — okna przesuwne + cooldown  -> "rate_limited",
//    4. obserwator  — blokada wysyłki (okna zużywają się jak w symulacji),
//    5. wysyłka     — licznik "dispatched" + log INFO.
//
//  Liczniki są ulotne (RAM).  Progi ustawia on_boot() z substitutions.
//  Logi: tag "ems".  WARN dla limit/obserwator, INFO dla H i wysyłek.
//  Anty-flood: ~9 pełnych wpisów na (rejestr, powód) na minutę, potem skrót.
// ============================================================================

#include <cmath>
#include <cstdint>
#include <cstdio>

#include "esphome/core/hal.h"
#include "esphome/core/log.h"

class EmsWriteGuard {
 public:
  enum : uint8_t { kMaxRegs = 24, kCapBurst = 16, kCapHourly = 32, kCapDaily = 32 };

  void begin(uint16_t a_burst, uint16_t a_hourly, uint16_t a_daily, uint16_t b_burst,
             uint16_t b_hourly, uint16_t b_daily, uint32_t burst_window_ms,
             uint32_t hourly_window_ms, uint32_t daily_window_ms, uint32_t cooldown_ms) {
    this->a_burst_ = a_burst;
    this->a_hourly_ = a_hourly;
    this->a_daily_ = a_daily;
    this->b_burst_ = b_burst;
    this->b_hourly_ = b_hourly;
    this->b_daily_ = b_daily;
    this->burst_window_ms_ = burst_window_ms;
    this->hourly_window_ms_ = hourly_window_ms;
    this->daily_window_ms_ = daily_window_ms;
    this->cooldown_ms_ = cooldown_ms;
    ESP_LOGI("ems", "Bramka zapisów gotowa: A=%u/%u/%u B=%u/%u/%u okna %us/%us/%us cooldown %us",
             (unsigned) a_burst, (unsigned) a_hourly, (unsigned) a_daily, (unsigned) b_burst,
             (unsigned) b_hourly, (unsigned) b_daily, (unsigned) (burst_window_ms / 1000),
             (unsigned) (hourly_window_ms / 1000), (unsigned) (daily_window_ms / 1000),
             (unsigned) (cooldown_ms / 1000));
  }

  // ---------------------------------------------------------------- bramki
  // Pojedynczy rejestr (number / select).  true = pozwól wysłać.
  bool gate(uint16_t addr, float requested, float current, float eps, const char *label) {
    Reg *r = this->reg_(addr);
    if (r == nullptr) return true;
    char buf[112];
    const bool same = !std::isnan(current) && std::fabs(requested - current) <= eps;
    if (same) {
      this->counters_.no_change++;
      snprintf(buf, sizeof(buf), "H: pominięto zapis %u (%s): %.2f = odczyt %.2f",
               (unsigned) addr, label, requested, current);
      this->log_throttled_(r, addr, kNoChange, false, buf);
      return false;
    }
    if (!this->allowed_(*r, esphome::millis())) {
      this->counters_.rate_limited++;
      this->note_block_(addr, kRate);
      snprintf(buf, sizeof(buf), "LIMIT: wstrzymano zapis %u (%s): %.2f (odczyt %.2f)",
               (unsigned) addr, label, requested, current);
      this->log_throttled_(r, addr, kRate, true, buf);
      return false;
    }
    if (this->observer_) {
      this->counters_.observer_blocked++;
      this->note_block_(addr, kObserver);
      snprintf(buf, sizeof(buf), "OBSERWATOR: wstrzymano zapis %u (%s): %.2f",
               (unsigned) addr, label, requested);
      this->log_throttled_(r, addr, kObserver, true, buf);
      return false;
    }
    this->counters_.dispatched++;
    snprintf(buf, sizeof(buf), "WYSYŁKA: zapis %u (%s) = %.2f", (unsigned) addr, label, requested);
    this->log_throttled_(r, addr, kDispatch, false, buf);
    return true;
  }

  // Blok 4300-4306 (lub inny zestaw pól): wszystkie pola zgodne -> nic.
  bool gate_block(uint16_t addr, const float *requested, const float *current, uint8_t count,
                  float eps, const char *label) {
    Reg *r = this->reg_(addr);
    if (r == nullptr) return true;
    char buf[112];
    bool same = true;
    for (uint8_t i = 0; i < count; i++) {
      if (!std::isnan(current[i]) && std::fabs(requested[i] - current[i]) > eps) {
        same = false;
        break;
      }
    }
    if (same) {
      this->counters_.no_change++;
      snprintf(buf, sizeof(buf), "H: pominięto blok %u (%s): wszystkie pola bez zmian",
               (unsigned) addr, label);
      this->log_throttled_(r, addr, kNoChange, false, buf);
      return false;
    }
    if (!this->allowed_(*r, esphome::millis())) {
      this->counters_.rate_limited++;
      this->note_block_(addr, kRate);
      snprintf(buf, sizeof(buf), "LIMIT: wstrzymano blok %u (%s)", (unsigned) addr, label);
      this->log_throttled_(r, addr, kRate, true, buf);
      return false;
    }
    if (this->observer_) {
      this->counters_.observer_blocked++;
      this->note_block_(addr, kObserver);
      snprintf(buf, sizeof(buf), "OBSERWATOR: wstrzymano blok %u (%s)", (unsigned) addr, label);
      this->log_throttled_(r, addr, kObserver, true, buf);
      return false;
    }
    this->counters_.dispatched++;
    snprintf(buf, sizeof(buf), "WYSYŁKA: blok %u (%s)", (unsigned) addr, label);
    this->log_throttled_(r, addr, kDispatch, false, buf);
    return true;
  }

  // Polecenie jednorazowe bez odczytu porównawczego (np. przycisk 3004).
  bool gate_command(uint16_t addr, const char *label) {
    Reg *r = this->reg_(addr);
    if (r == nullptr) return true;
    char buf[112];
    if (!this->allowed_(*r, esphome::millis())) {
      this->counters_.rate_limited++;
      this->note_block_(addr, kRate);
      snprintf(buf, sizeof(buf), "LIMIT: wstrzymano polecenie %u (%s)", (unsigned) addr, label);
      this->log_throttled_(r, addr, kRate, true, buf);
      return false;
    }
    if (this->observer_) {
      this->counters_.observer_blocked++;
      this->note_block_(addr, kObserver);
      snprintf(buf, sizeof(buf), "OBSERWATOR: wstrzymano polecenie %u (%s)", (unsigned) addr, label);
      this->log_throttled_(r, addr, kObserver, true, buf);
      return false;
    }
    this->counters_.dispatched++;
    snprintf(buf, sizeof(buf), "WYSYŁKA: polecenie %u (%s)", (unsigned) addr, label);
    this->log_throttled_(r, addr, kDispatch, false, buf);
    return true;
  }

  // ------------------------------------------------------------- obserwator
  void set_observer(bool on) {
    if (on == this->observer_) return;
    this->observer_ = on;
    this->reset_windows_();
    ESP_LOGI("ems", "OBSERWATOR %s — okna liczników wyzerowane",
             on ? "WŁĄCZONY (zapisy wstrzymane)" : "WYŁĄCZONY (zapisy dozwolone)");
  }
  bool observer() const { return this->observer_; }

  // --------------------------------------------------------------- odczyty
  float count_dispatched() const { return static_cast<float>(this->counters_.dispatched); }
  float count_no_change() const { return static_cast<float>(this->counters_.no_change); }
  float count_rate_limited() const { return static_cast<float>(this->counters_.rate_limited); }
  float count_observer_blocked() const {
    return static_cast<float>(this->counters_.observer_blocked);
  }
  bool blocked_within(uint32_t window_ms) const {
    return this->last_block_ms_ != 0 &&
           static_cast<uint32_t>(esphome::millis() - this->last_block_ms_) <= window_ms;
  }
  const char *last_blocked_text() const { return this->last_blocked_; }

 private:
  enum Reason : uint8_t { kNone = 0, kNoChange = 1, kRate = 2, kObserver = 3, kDispatch = 4 };

  struct Counters {
    uint32_t dispatched = 0;
    uint32_t no_change = 0;
    uint32_t rate_limited = 0;
    uint32_t observer_blocked = 0;
  };

  struct Reg {
    uint16_t addr = 0;
    uint8_t tier = 1;
    uint8_t n_burst = 0;
    uint8_t n_hourly = 0;
    uint8_t n_daily = 0;
    uint32_t cooldown_until = 0;
    uint32_t last_log_ms = 0;
    uint8_t last_reason = kNone;
    uint16_t suppressed = 0;
    uint32_t burst[kCapBurst] = {};
    uint32_t hourly[kCapHourly] = {};
    uint32_t daily[kCapDaily] = {};
  };

  Reg regs_[kMaxRegs];
  uint8_t n_regs_ = 0;
  Counters counters_;
  bool observer_ = false;
  uint16_t a_burst_ = 4;
  uint16_t a_hourly_ = 8;
  uint16_t a_daily_ = 24;
  uint16_t b_burst_ = 6;
  uint16_t b_hourly_ = 12;
  uint16_t b_daily_ = 24;
  uint32_t burst_window_ms_ = 120000;
  uint32_t hourly_window_ms_ = 3600000;
  uint32_t daily_window_ms_ = 86400000;
  uint32_t cooldown_ms_ = 600000;
  uint32_t last_block_ms_ = 0;
  char last_blocked_[64] = "—";

  // Tier A (ciaśniejszy): rejestry sterowane automatyką RCEm.
  static bool is_tier_a_(uint16_t addr) { return addr == 259 || addr == 306; }

  Reg *reg_(uint16_t addr) {
    for (uint8_t i = 0; i < this->n_regs_; i++) {
      if (this->regs_[i].addr == addr) return &this->regs_[i];
    }
    if (this->n_regs_ >= kMaxRegs) {
      ESP_LOGE("ems", "Bramka zapisów: brak slotu dla rejestru %u (limit %u)",
               (unsigned) addr, (unsigned) kMaxRegs);
      return nullptr;
    }
    Reg *r = &this->regs_[this->n_regs_++];
    r->addr = addr;
    r->tier = is_tier_a_(addr) ? 0 : 1;
    return r;
  }

  static void update_count_(const uint32_t *timestamps, uint8_t n, uint32_t now, uint32_t window,
                            uint16_t *out) {
    uint16_t c = 0;
    for (uint8_t i = 0; i < n; i++) {
      if (static_cast<uint32_t>(now - timestamps[i]) <= window) c++;
      else break;
    }
    *out = c;
  }

  static void push_(uint32_t *timestamps, uint8_t &n, uint8_t cap, uint32_t now) {
    const uint8_t top = (n < cap) ? n : static_cast<uint8_t>(cap - 1);
    for (uint8_t i = top; i > 0; i--) timestamps[i] = timestamps[i - 1];
    if (n < cap) n++;
    timestamps[0] = now;
  }

  static void prune_(uint32_t *timestamps, uint8_t &n, uint32_t now, uint32_t window) {
    while (n > 0 && static_cast<uint32_t>(now - timestamps[n - 1]) > window) n--;
  }

  bool allowed_(Reg &r, uint32_t now) {
    if (r.cooldown_until != 0 && static_cast<int32_t>(now - r.cooldown_until) < 0) {
      return false;
    }
    this->prune_(r.burst, r.n_burst, now, this->daily_window_ms_);
    this->prune_(r.hourly, r.n_hourly, now, this->daily_window_ms_);
    this->prune_(r.daily, r.n_daily, now, this->daily_window_ms_);
    uint16_t n_burst = 0, n_hourly = 0, n_daily = 0;
    this->update_count_(r.burst, r.n_burst, now, this->burst_window_ms_, &n_burst);
    this->update_count_(r.hourly, r.n_hourly, now, this->hourly_window_ms_, &n_hourly);
    this->update_count_(r.daily, r.n_daily, now, this->daily_window_ms_, &n_daily);
    const uint16_t lim_burst = (r.tier == 0) ? this->a_burst_ : this->b_burst_;
    const uint16_t lim_hourly = (r.tier == 0) ? this->a_hourly_ : this->b_hourly_;
    const uint16_t lim_daily = (r.tier == 0) ? this->a_daily_ : this->b_daily_;
    if (n_burst >= lim_burst) {
      r.cooldown_until = now + this->cooldown_ms_;
      return false;
    }
    if (n_hourly >= lim_hourly) return false;
    if (n_daily >= lim_daily) return false;
    this->push_(r.burst, r.n_burst, kCapBurst, now);
    this->push_(r.hourly, r.n_hourly, kCapHourly, now);
    this->push_(r.daily, r.n_daily, kCapDaily, now);
    return true;
  }

  void note_block_(uint16_t addr, uint8_t reason) {
    this->last_block_ms_ = esphome::millis();
    const uint32_t count =
        (reason == kObserver) ? this->counters_.observer_blocked : this->counters_.rate_limited;
    snprintf(this->last_blocked_, sizeof(this->last_blocked_), "%u — %s (#%u)",
             (unsigned) addr, (reason == kObserver) ? "obserwator" : "limit tempa",
             (unsigned) count);
  }

  void log_throttled_(Reg *r, uint16_t addr, uint8_t reason, bool warn, const char *msg) {
    const uint32_t now = esphome::millis();
    if (r->last_reason == reason && static_cast<uint32_t>(now - r->last_log_ms) < 60000UL) {
      r->suppressed++;
      if (r->suppressed <= 8) this->emit_(warn, msg);
      return;
    }
    if (r->suppressed > 8) {
      char summary[96];
      snprintf(summary, sizeof(summary),
               "… %u zdarzeń powtórzono (rejestr %u, powód %u) w ostatniej minucie",
               (unsigned) r->suppressed, (unsigned) addr, (unsigned) reason);
      ESP_LOGI("ems", "%s", summary);
    }
    r->last_reason = reason;
    r->last_log_ms = now;
    r->suppressed = 0;
    this->emit_(warn, msg);
  }

  static void emit_(bool warn, const char *msg) {
    if (warn) {
      ESP_LOGW("ems", "%s", msg);
    } else {
      ESP_LOGI("ems", "%s", msg);
    }
  }

  void reset_windows_() {
    for (uint8_t i = 0; i < this->n_regs_; i++) {
      Reg &r = this->regs_[i];
      r.n_burst = 0;
      r.n_hourly = 0;
      r.n_daily = 0;
      r.cooldown_until = 0;
      r.last_log_ms = 0;
      r.last_reason = kNone;
      r.suppressed = 0;
    }
    this->last_block_ms_ = 0;
    this->last_blocked_[0] = '\0';
  }
};

// Pojedyncza instancja bramy zapisów (zastępuje usunięty wpis globals:
// z esphome: includes: w YAML — w ESPHome 2026.9.1 nagłówki z includes:
// są dołączane na końcu bloku include, po deklaracjach zmiennych
// globalnych, więc typ zdefiniowany w nagłówku użytkownika nie mógłby być
// użyty w globals:. Wszystkie lambdy, które z niej korzystają, znajdują
// się w generated main.cpp za dyrektywą #include "ems_guard.h".
inline EmsWriteGuard &ems_guard() {
  static EmsWriteGuard instance;
  return instance;
}
